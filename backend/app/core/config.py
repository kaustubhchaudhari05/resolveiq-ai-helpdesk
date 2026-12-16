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

    @field_validator("oidc_issuer", "oidc_jwks_url", mode="before")
    @classmethod
    def _normalise_url(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip().rstrip("/")
            return value or None
        return value

    @field_validator("oidc_issuer", "oidc_jwks_url")
    @classmethod
    def _check_http_url(cls, value: str | None) -> str | None:
        if value is not None and not value.startswith(("http://", "https://")):
            raise ValueError("must start with http:// or https://")
        return value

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
