from __future__ import annotations

import json
import logging

import pytest

from cloudpulse_api.logging_config import JsonFormatter, request_id_var
from cloudpulse_api.settings import Settings


def make(**env: str) -> Settings:
    return Settings(_env_file=None, **env)  # type: ignore[arg-type]


def test_defaults_are_demo_mode_and_local() -> None:
    settings = make()
    assert settings.mode.value == "demo"
    assert settings.auto_create_table is True


def test_env_vars_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDPULSE_MODE", "aws")
    monkeypatch.setenv("CLOUDPULSE_ENV", "prod")
    monkeypatch.setenv("CLOUDPULSE_CORS_ORIGINS", "https://a.example, https://b.example")
    monkeypatch.setenv("AWS_REGION", "eu-west-1")
    monkeypatch.setenv("CLOUDPULSE_DYNAMODB_ENDPOINT", "")
    settings = Settings(_env_file=None)  # type: ignore[call-arg]
    assert settings.mode.value == "aws"
    assert settings.cors_origins == ["https://a.example", "https://b.example"]
    assert settings.aws_region == "eu-west-1"
    assert settings.dynamodb_endpoint is None
    assert settings.auto_create_table is False  # never auto-create tables outside local/test


def test_invalid_mode_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("CLOUDPULSE_MODE", "production")
    with pytest.raises(ValueError, match="mode"):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_json_formatter_includes_request_id_and_redacts_secrets() -> None:
    record = logging.makeLogRecord(
        {
            "name": "test",
            "levelname": "INFO",
            "levelno": logging.INFO,
            "msg": "hello %s",
            "args": ("world",),
            "table": "t1",
            "api_token": "abc123",
        }
    )
    token = request_id_var.set("req-1")
    try:
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert payload["message"] == "hello world"
    assert payload["request_id"] == "req-1"
    assert payload["table"] == "t1"
    assert payload["api_token"] == "[REDACTED]"
