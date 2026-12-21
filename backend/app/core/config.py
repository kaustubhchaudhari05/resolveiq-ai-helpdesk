"""Application settings, read from environment variables (and backend/.env)."""

from enum import StrEnum
from typing import Annotated

from pydantic import Field, SecretStr, ValidationError, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Environment(StrEnum):
    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogLevel(StrEnum):
    DEBUG = "DEBUG"
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"


class AiProvider(StrEnum):
    # Scripted, deterministic answers: tests and running without a model.
    FAKE = "fake"
    # A local open-source model served by Ollama (docker compose service "ollama").
    OLLAMA = "ollama"


class ConfigError(Exception):
    """Raised at startup when the configuration is invalid. Lists every problem."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        frozen=True,
    )

    app_env: Environment = Environment.DEVELOPMENT
    log_level: LogLevel = LogLevel.INFO
    # Comma-separated list of allowed browser origins.
    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: ["http://localhost:5173"]
    )
    # Connection URLs contain credentials: SecretStr keeps them out of repr/logs.
    database_url: SecretStr
    redis_url: SecretStr = SecretStr("redis://127.0.0.1:6380/0")
    health_check_timeout_seconds: float = Field(default=2.0, gt=0, le=30)
    # OpenID Connect (Keycloak). The issuer must equal the tokens' "iss" claim exactly.
    oidc_issuer: str
    oidc_audience: str = Field(default="resolveiq-api", min_length=1)
    # Where to download signing keys; defaults to the issuer's Keycloak certs endpoint.
    oidc_jwks_url: str | None = None
    # AI assistance. Core ticket workflows never depend on it.
    ai_provider: AiProvider = AiProvider.FAKE
    # Model name as the provider knows it, e.g. qwen3.5:4b-q4_K_M for Ollama.
    ai_model: str | None = Field(default=None, min_length=1, max_length=200)
    # Per attempt; small local models on a CPU can need a minute for a summary.
    ai_timeout_seconds: float = Field(default=120.0, gt=0, le=600)
    ai_max_output_tokens: int = Field(default=1024, ge=16, le=16_384)
    # Longer input is refused (LLM_INPUT_TOO_LARGE), never silently cut.
    ai_max_input_chars: int = Field(default=20_000, ge=100, le=500_000)
    # Extra attempts after a timeout, overload or connection failure.
    ai_max_retries: int = Field(default=2, ge=0, le=5)
    ollama_base_url: str = "http://127.0.0.1:11434"
    # Embedding model for the knowledge base, e.g. qwen3-embedding:0.6b for Ollama.
    # Optional: without it, indexing fails with LLM_NOT_CONFIGURED and the rest of
    # the app keeps working. Changing it means re-indexing the documents.
    ai_embedding_model: str | None = Field(default=None, min_length=1, max_length=200)
    # Instruction put in front of search questions (not documents) for
    # instruction-tuned embedding models: "Instruct: <this>\nQuery: <question>".
    # Empty = questions are embedded as they are.
    ai_embedding_query_instruction: str | None = Field(default=None, min_length=1, max_length=500)
    # Chunks whose cosine similarity to the question is below this are treated
    # as unrelated. Depends on the embedding model; 0.6 measured for
    # qwen3-embedding:0.6b (related questions 0.67-0.87, unrelated <= 0.54).
    ai_retrieval_min_score: float = Field(default=0.6, ge=-1, le=1)

    @field_validator("database_url")
    @classmethod
    def _check_database_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith("postgresql+asyncpg://"):
            raise ValueError("must start with postgresql+asyncpg://")
        return value

    @field_validator("redis_url")
    @classmethod
    def _check_redis_url(cls, value: SecretStr) -> SecretStr:
        if not value.get_secret_value().startswith(("redis://", "rediss://")):
            raise ValueError("must start with redis:// or rediss://")
        return value

    @field_validator(
        "ai_model", "ai_embedding_model", "ai_embedding_query_instruction", mode="before"
    )
    @classmethod
    def _blank_model_is_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("oidc_issuer", "oidc_jwks_url", "ollama_base_url", mode="before")
    @classmethod
    def _normalise_url(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip().rstrip("/")
            return value or None
        return value

    @field_validator("oidc_issuer", "oidc_jwks_url", "ollama_base_url")
    @classmethod
    def _check_http_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value

    @model_validator(mode="after")
    def _require_model_for_real_provider(self) -> "Settings":
        if self.ai_provider is not AiProvider.FAKE and self.ai_model is None:
            raise ValueError(f"AI_MODEL is required when AI_PROVIDER={self.ai_provider.value}")
        return self

    @model_validator(mode="after")
    def _require_https_in_production(self) -> "Settings":
        if self.app_env is Environment.PRODUCTION:
            for name in ("oidc_issuer", "oidc_jwks_url"):
                value = getattr(self, name)
                if value is not None and not value.startswith("https://"):
                    raise ValueError(f"{name.upper()} must use https:// in production")
        return self

    @field_validator("log_level", mode="before")
    @classmethod
    def _upper_log_level(cls, value: object) -> object:
        return value.upper() if isinstance(value, str) else value

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [origin.strip() for origin in value.split(",") if origin.strip()]
        return value

    @field_validator("cors_origins")
    @classmethod
    def _check_origins(cls, origins: list[str]) -> list[str]:
        for origin in origins:
            if origin == "*":
                raise ValueError("'*' is not allowed; list explicit origins")
            if not origin.startswith(("http://", "https://")):
                raise ValueError(f"origin must start with http:// or https://: {origin!r}")
        return origins

    @property
    def jwks_url(self) -> str:
        return self.oidc_jwks_url or f"{self.oidc_issuer}/protocol/openid-connect/certs"

    @property
    def docs_enabled(self) -> bool:
        return self.app_env is not Environment.PRODUCTION


def load_settings(**overrides: object) -> Settings:
    """Load and validate settings, raising one ConfigError that lists every problem."""
    try:
        return Settings(**overrides)  # type: ignore[arg-type]
    except ValidationError as exc:
        problems = [
            f"{'.'.join(str(part) for part in error['loc']).upper() or 'CONFIG'}: {error['msg']}"
            for error in exc.errors()
        ]
        raise ConfigError("Invalid configuration:\n  " + "\n  ".join(problems)) from None
