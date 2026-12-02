from __future__ import annotations

from fastapi.testclient import TestClient

from cloudpulse_api.main import create_app
from cloudpulse_core.models import OperatingMode
from cloudpulse_providers import simulation_providers
from cloudpulse_storage import memory_repositories

from .conftest import make_settings


def test_system_info_in_demo_mode_flags_simulated_data(client: TestClient) -> None:
    body = client.get("/api/v1/system/info").json()
    assert body["mode"] == "demo"
    assert body["data_is_simulated"] is True
    assert body["storage_backend"] == "memory"
    assert body["integrations"][0]["state"] == "connected"


def test_system_info_in_aws_mode() -> None:
    app = create_app(
        make_settings(mode=OperatingMode.AWS), memory_repositories(), simulation_providers()
    )  # injected so the test never contacts AWS
    with TestClient(app) as client:
        body = client.get("/api/v1/system/info").json()
    assert body["mode"] == "aws"
    assert body["data_is_simulated"] is False


def test_openapi_documents_endpoints(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    assert {"/health", "/health/ready", "/api/v1/system/info"} <= set(paths)
