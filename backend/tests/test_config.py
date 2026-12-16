import json
import logging

import pytest

from app.core.config import ConfigError, Environment, LogLevel
from app.core.logging import JsonFormatter
from tests.conftest import UNUSED_DATABASE_URL, make_app, make_settings


def test_defaults() -> None:
    settings = make_settings(app_env="development")

    assert settings.app_env is Environment.DEVELOPMENT
    assert settings.log_level is LogLevel.INFO
    assert settings.cors_origins == ["http://localhost:5173"]
    assert settings.docs_enabled


def test_reads_environment_variables(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    monkeypatch.setenv("CORS_ORIGINS", " http://a.example , https://b.example ,")
    monkeypatch.setenv("DATABASE_URL", UNUSED_DATABASE_URL)
    monkeypatch.setenv("REDIS_URL", "redis://cache.example:6379/2")
    monkeypatch.setenv("OIDC_ISSUER", "https://id.example/realms/resolveiq/")
    monkeypatch.setenv("OIDC_AUDIENCE", "custom-api")

    from app.core.config import load_settings

    settings = load_settings(_env_file=None)

    assert settings.app_env is Environment.PRODUCTION
    assert settings.log_level is LogLevel.DEBUG
    assert settings.cors_origins == ["http://a.example", "https://b.example"]
    assert settings.database_url.get_secret_value() == UNUSED_DATABASE_URL
    assert settings.redis_url.get_secret_value() == "redis://cache.example:6379/2"
    assert settings.oidc_issuer == "https://id.example/realms/resolveiq"
    assert settings.oidc_audience == "custom-api"


def test_oidc_issuer_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OIDC_ISSUER", raising=False)
    from app.core.config import load_settings

    with pytest.raises(ConfigError, match="OIDC_ISSUER"):
        load_settings(_env_file=None, database_url=UNUSED_DATABASE_URL)


def test_jwks_url_defaults_to_keycloak_certs_endpoint() -> None:
    settings = make_settings(
        oidc_issuer="http://localhost:8180/realms/resolveiq/", oidc_jwks_url=""
    )

    assert settings.oidc_issuer == "http://localhost:8180/realms/resolveiq"
    assert settings.jwks_url == (
        "http://localhost:8180/realms/resolveiq/protocol/openid-connect/certs"
    )


def test_jwks_url_can_be_set_separately() -> None:
    settings = make_settings(oidc_jwks_url="http://127.0.0.1:8180/realms/r/certs")

    assert settings.jwks_url == "http://127.0.0.1:8180/realms/r/certs"


@pytest.mark.parametrize("field", ["oidc_issuer", "oidc_jwks_url"])
def test_oidc_urls_need_http_scheme(field: str) -> None:
    with pytest.raises(ConfigError, match=field.upper()):
        make_settings(**{field: "keycloak.test/realms/resolveiq"})


def test_production_requires_https_for_oidc() -> None:
    with pytest.raises(ConfigError, match="OIDC_ISSUER must use https"):
        make_settings(app_env="production", oidc_issuer="http://id.example/realms/r")


def test_reports_every_problem_at_once() -> None:
    with pytest.raises(ConfigError) as exc_info:
        make_settings(app_env="staging", log_level="loud", cors_origins="*")

    message = str(exc_info.value)
    assert "APP_ENV" in message
    assert "LOG_LEVEL" in message
    assert "CORS_ORIGINS" in message


def test_database_url_is_required(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DATABASE_URL", raising=False)
    from app.core.config import load_settings

    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_settings(_env_file=None)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("database_url", "postgresql://user:pw@localhost/db"),
        ("database_url", "sqlite:///x.db"),
        ("redis_url", "http://localhost:6379"),
    ],
)
def test_rejects_wrong_url_scheme(field: str, value: str) -> None:
    with pytest.raises(ConfigError, match=field.upper()) as exc_info:
        make_settings(**{field: value})
    assert "pw@" not in str(exc_info.value)


def test_connection_urls_are_hidden_in_repr() -> None:
    settings = make_settings(database_url="postgresql+asyncpg://u:topsecret@h/db")
    assert "topsecret" not in repr(settings)
    assert "topsecret" not in str(settings.model_dump())


def test_rejects_origin_without_scheme() -> None:
    with pytest.raises(ConfigError, match="CORS_ORIGINS"):
        make_settings(cors_origins="localhost:5173")


def test_settings_are_immutable() -> None:
    settings = make_settings()
    with pytest.raises(ValueError, match="frozen"):
        settings.app_env = Environment.PRODUCTION  # type: ignore[misc]


def test_docs_disabled_in_production() -> None:
    from fastapi.testclient import TestClient

    app = make_app(app_env="production")
    with TestClient(app) as client:
        assert client.get("/api/v1/openapi.json").status_code == 404
        assert client.get("/api/v1/docs").status_code == 404


def test_json_formatter_includes_extra_fields() -> None:
    record = logging.LogRecord("app", logging.INFO, __file__, 1, "hello", (), None)
    record.requestId = "abc"

    entry = json.loads(JsonFormatter().format(record))

    assert entry["message"] == "hello"
    assert entry["level"] == "info"
    assert entry["requestId"] == "abc"
    assert entry["time"].endswith("+00:00")


def test_json_formatter_survives_unserialisable_fields() -> None:
    circular: dict[str, object] = {}
    circular["self"] = circular
    record = logging.LogRecord("app", logging.INFO, __file__, 1, "hello", (), None)
    record.data = circular

    entry = json.loads(JsonFormatter().format(record))

    assert entry["message"] == "hello"
    assert "data" not in entry
    assert "logError" in entry


def test_json_formatter_drops_uvicorn_color_message() -> None:
    record = logging.LogRecord("uvicorn.error", logging.INFO, __file__, 1, "started", (), None)
    record.color_message = "\x1b[36mstarted\x1b[0m"

    entry = json.loads(JsonFormatter().format(record))

    assert "color_message" not in entry
