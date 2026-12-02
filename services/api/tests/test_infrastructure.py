from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from cloudpulse_core.providers import ProviderUnavailableError

BASE = "/api/v1/infrastructure"


def test_overview(client: TestClient) -> None:
    body = client.get(f"{BASE}/overview").json()
    assert body["origin"] == "simulated"
    assert body["resource_count"] == 30 == sum(body["health_counts"].values())
    orders = next(
        s for s in body["services"] if (s["service"], s["environment"]) == ("orders", "prod")
    )
    assert orders["requests"] > 0
    prod = client.get(f"{BASE}/overview", params={"environment": "prod"}).json()
    assert prod["resource_count"] == 10
    assert {s["environment"] for s in prod["services"]} == {"prod"}


def test_overview_does_not_count_a_request_twice(client: TestClient) -> None:
    body = client.get(f"{BASE}/overview", params={"environment": "prod"}).json()
    payments = next(s for s in body["services"] if s["service"] == "payments")
    # ~11 requests/s for 15 minutes at no more than ~1.6x load; API plus Lambda would double it.
    assert 0 < payments["requests"] < 11 * 900 * 1.6


def test_resources_paginate_without_gaps(client: TestClient) -> None:
    seen: list[str] = []
    params: dict[str, str | int] = {"limit": 7}
    while True:
        body = client.get(f"{BASE}/resources", params=params).json()
        seen += [r["id"] for r in body["items"]]
        if not body["next_cursor"]:
            break
        params["cursor"] = body["next_cursor"]
    assert len(seen) == len(set(seen)) == 30


def test_resource_filters(client: TestClient) -> None:
    params = {"environment": "prod", "type": "database", "service": "orders"}
    items = client.get(f"{BASE}/resources", params=params).json()["items"]
    assert [r["name"] for r in items] == ["orders-db-prod"]
    unknown = client.get(f"{BASE}/resources", params={"health": "unknown"}).json()["items"]
    assert {r["type"] for r in unknown} == {"sqs_queue", "dynamodb_table"}
    assert client.get(f"{BASE}/resources", params={"type": "toaster"}).status_code == 422


def database_id(client: TestClient) -> str:
    params = {"environment": "prod", "type": "database"}
    return str(client.get(f"{BASE}/resources", params=params).json()["items"][0]["id"])


def test_resource_metrics_with_range_and_unsupported(client: TestClient) -> None:
    url = f"{BASE}/resources/{database_id(client)}"
    assert client.get(url).json()["health"] == "healthy"
    end = datetime.now(UTC)
    params = {
        "start": (end - timedelta(days=2)).isoformat(),
        "end": end.isoformat(),
        "metric": ["cpu_utilization", "memory_utilization"],
    }
    cpu, memory = client.get(f"{url}/metrics", params=params).json()["series"]
    assert cpu["availability"] == "available"
    assert cpu["period_seconds"] == 1800
    assert memory["availability"] == "unsupported"
    assert memory["points"] == []


@pytest.mark.parametrize(
    "params",
    [
        {"start": "2026-12-02T10:00:00Z", "end": "2026-12-02T09:00:00Z"},
        {"start": "2026-01-01T00:00:00Z", "end": "2026-12-02T09:00:00Z"},
        {"start": "2026-12-02T10:00:00", "end": "2026-12-02T11:00:00"},  # no timezone
        {"start": "2026-12-02T10:00:00", "end": "2026-12-02T11:00:00Z"},
        {"end": "0001-01-01T00:00:00Z"},
    ],
)
def test_bad_time_ranges_are_422(client: TestClient, params: dict[str, str]) -> None:
    response = client.get(f"{BASE}/resources/{database_id(client)}/metrics", params=params)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_error"


def test_unknown_resource_is_404(client: TestClient) -> None:
    response = client.get(f"{BASE}/resources/res_nope/metrics")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_provider_outage_is_503_but_api_stays_ready(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> None:
        raise ProviderUnavailableError("CloudWatch request failed (Throttling)")

    resources = client.app.state.container.providers.resources  # type: ignore[attr-defined]
    monkeypatch.setattr(resources, "list_resources", broken)
    monkeypatch.setattr(resources, "ping", broken)
    response = client.get(f"{BASE}/overview")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "provider_unavailable"
    ready = client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json()["checks"][1]["state"] == "unavailable"
