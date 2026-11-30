"""Tests for environment-backed settings."""

from __future__ import annotations

import pytest

from backend.config import Settings

THROTTLE_ENV = (
    "OFFERPILOT_LOGIN_IP_WINDOW_SECONDS",
    "OFFERPILOT_LOGIN_IP_LIMIT",
    "OFFERPILOT_LOGIN_EMAIL_WINDOW_SECONDS",
    "OFFERPILOT_LOGIN_EMAIL_LIMIT",
    "OFFERPILOT_LOGIN_LOCK_SECONDS",
)
MODEL_ENV = (
    "OFFERPILOT_MODEL_PROVIDER",
    "OFFERPILOT_MODEL_NAME",
    "OFFERPILOT_MODEL_API_URL",
    "OFFERPILOT_MODEL_API_KEY",
    "OFFERPILOT_MODEL_TIMEOUT_SECONDS",
    "OFFERPILOT_CONFIG_FILE",
)
CSRF_ENV = ("OFFERPILOT_ALLOWED_ORIGINS",)


def test_login_throttle_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)
    settings = Settings.from_env()
    assert settings.login_ip_window_seconds == 300
    assert settings.login_ip_limit == 60
    assert settings.login_email_window_seconds == 900
    assert settings.login_email_limit == 5
    assert settings.login_lock_seconds == 900


def test_login_throttle_environment_overrides(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv("OFFERPILOT_LOGIN_IP_WINDOW_SECONDS", "120")
    monkeypatch.setenv("OFFERPILOT_LOGIN_IP_LIMIT", "0")
    monkeypatch.setenv("OFFERPILOT_LOGIN_EMAIL_WINDOW_SECONDS", "600")
    monkeypatch.setenv("OFFERPILOT_LOGIN_EMAIL_LIMIT", "3")
    monkeypatch.setenv("OFFERPILOT_LOGIN_LOCK_SECONDS", "60")
    settings = Settings.from_env()
    assert settings.login_ip_window_seconds == 120
    assert settings.login_ip_limit == 0
    assert settings.login_email_window_seconds == 600
    assert settings.login_email_limit == 3
    assert settings.login_lock_seconds == 60


@pytest.mark.parametrize(
    ("name", "value", "message"),
    [
        ("OFFERPILOT_LOGIN_IP_WINDOW_SECONDS", "0", "must be a positive integer"),
        ("OFFERPILOT_LOGIN_IP_LIMIT", "-1", "must be a non-negative integer"),
        ("OFFERPILOT_LOGIN_EMAIL_WINDOW_SECONDS", "0", "must be a positive integer"),
        ("OFFERPILOT_LOGIN_EMAIL_LIMIT", "-1", "must be a non-negative integer"),
        ("OFFERPILOT_LOGIN_LOCK_SECONDS", "0", "must be a positive integer"),
        (
            "OFFERPILOT_LOGIN_IP_WINDOW_SECONDS",
            "3153600001",
            "must not exceed 3153600000",
        ),
    ],
)
def test_login_throttle_validation(
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    value: str,
    message: str,
) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv(name, value)
    with pytest.raises(RuntimeError, match=message):
        Settings.from_env()


def test_allowed_origins_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv(
        "OFFERPILOT_ALLOWED_ORIGINS",
        " https://App.Example.com:443 , http://localhost:5173 , ",
    )

    settings = Settings.from_env()

    assert settings.allowed_origins == (
        "https://app.example.com",
        "http://localhost:5173",
    )


def test_allowed_origins_default_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)

    assert Settings.from_env().allowed_origins == ()


@pytest.mark.parametrize(
    "value",
    [
        "https://example.com/path",
        "https://example.com?query=1",
        "null",
        "ftp://example.com",
        "example.com",
        "https://example.com:bad",
    ],
)
def test_allowed_origins_validation(
    monkeypatch: pytest.MonkeyPatch, value: str
) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv("OFFERPILOT_ALLOWED_ORIGINS", value)

    with pytest.raises(RuntimeError, match="invalid origin"):
        Settings.from_env()


def _prepare_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OFFERPILOT_DATABASE_URL", "postgresql://unused")
    for name in (*THROTTLE_ENV, *MODEL_ENV, *CSRF_ENV):
        monkeypatch.delenv(name, raising=False)


def test_model_settings_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv("OFFERPILOT_MODEL_PROVIDER", "测试服务商")
    monkeypatch.setenv("OFFERPILOT_MODEL_NAME", "test-model")
    monkeypatch.setenv("OFFERPILOT_MODEL_API_URL", "https://model.example/v1")
    monkeypatch.setenv("OFFERPILOT_MODEL_API_KEY", "test-key")
    monkeypatch.setenv("OFFERPILOT_MODEL_TIMEOUT_SECONDS", "240")

    settings = Settings.from_env()

    assert settings.model_provider == "测试服务商"
    assert settings.model_name == "test-model"
    assert settings.model_api_url == "https://model.example/v1"
    assert settings.model_api_key == "test-key"
    assert settings.model_timeout_seconds == 240.0


def test_model_settings_defaults(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)

    settings = Settings.from_env()

    assert settings.model_name == ""
    assert settings.model_api_url == ""
    assert settings.model_api_key == ""
    assert settings.model_timeout_seconds == 180.0
    assert settings.config_file is None


def test_config_file_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv("OFFERPILOT_CONFIG_FILE", " /srv/offerpilot/config.yaml ")

    assert Settings.from_env().config_file == "/srv/offerpilot/config.yaml"


@pytest.mark.parametrize(
    ("value", "message"),
    [
        ("0", "must be a positive number"),
        ("-1", "must be a positive number"),
        ("abc", "must be a number"),
        ("nan", "must be finite"),
        ("inf", "must be finite"),
    ],
)
def test_model_timeout_validation(
    monkeypatch: pytest.MonkeyPatch, value: str, message: str
) -> None:
    _prepare_env(monkeypatch)
    monkeypatch.setenv("OFFERPILOT_MODEL_TIMEOUT_SECONDS", value)

    with pytest.raises(RuntimeError, match=message):
        Settings.from_env()
