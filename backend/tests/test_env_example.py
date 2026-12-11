"""Keeps backend/.env.example in step with the Settings model."""

from pathlib import Path

from app.core.config import Settings

ENV_EXAMPLE = Path(__file__).resolve().parents[1] / ".env.example"


def example_keys() -> set[str]:
    keys = set()
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            keys.add(line.split("=", 1)[0].strip())
    return keys


def test_env_example_lists_exactly_the_settings() -> None:
    settings_keys = {name.upper() for name in Settings.model_fields}

    assert example_keys() == settings_keys


def test_env_example_contains_no_real_secrets() -> None:
    text = ENV_EXAMPLE.read_text(encoding="utf-8")
    database_line = next(line for line in text.splitlines() if line.startswith("DATABASE_URL="))

    assert ":change-me@" in database_line
