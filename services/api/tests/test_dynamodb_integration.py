"""The real wiring: API -> settings -> DynamoDB Local."""

from __future__ import annotations

import uuid

import pytest
from fastapi.testclient import TestClient

from cloudpulse_api.main import create_app
from cloudpulse_api.settings import StorageBackend

from .conftest import make_settings


@pytest.mark.integration
def test_api_creates_table_and_reports_ready(dynamodb_endpoint: str) -> None:
    table = f"cloudpulse-apitest-{uuid.uuid4().hex[:10]}"
    settings = make_settings(
        storage_backend=StorageBackend.DYNAMODB,
        dynamodb_endpoint=dynamodb_endpoint,
        dynamodb_table=table,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health/ready")
        assert response.status_code == 200, response.text
        check = response.json()["checks"][0]
        assert check["name"] == "storage:dynamodb"
        assert table in check["message"]
        app.state.container.repositories.incidents._client.delete_table(TableName=table)


def test_api_starts_but_is_not_ready_when_dynamodb_is_down() -> None:
    settings = make_settings(
        storage_backend=StorageBackend.DYNAMODB,
        dynamodb_endpoint="http://127.0.0.1:9",
        aws_timeout_seconds=0.5,
    )
    with TestClient(create_app(settings)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/health/ready").status_code == 503
