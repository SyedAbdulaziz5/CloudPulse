from __future__ import annotations

from fastapi.testclient import TestClient

from cloudpulse_api.main import create_app
from cloudpulse_storage import StorageUnavailableError, memory_repositories

from .conftest import make_settings


def test_liveness(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readiness_ok_with_working_storage(client: TestClient) -> None:
    response = client.get("/health/ready")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready"
    assert body["checks"][0]["name"] == "storage:memory"
    assert body["checks"][0]["state"] == "connected"


def test_readiness_503_when_storage_down(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    repos = memory_repositories()

    def broken_ping() -> None:
        raise StorageUnavailableError("connection refused")

    monkeypatch.setattr(repos.incidents, "ping", broken_ping)
    with TestClient(create_app(make_settings(), repos)) as client:
        response = client.get("/health/ready")
    assert response.status_code == 503
    body = response.json()
    assert body["status"] == "not_ready"
    assert body["checks"][0]["state"] == "unavailable"
    assert "connection refused" not in response.text  # internals are logged, not returned
