from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

import pytest
from fastapi import Query
from fastapi.testclient import TestClient

from cloudpulse_api.main import create_app
from cloudpulse_api.pagination import PageDep, PageResponse
from cloudpulse_storage import (
    NotFoundError,
    StorageUnavailableError,
    VersionConflictError,
    memory_repositories,
)
from cloudpulse_storage.pagination import encode_cursor

from .conftest import make_settings


@pytest.fixture
def app_client() -> Iterator[TestClient]:
    """App with extra routes that raise, to exercise the error handlers."""
    app = create_app(make_settings(), memory_repositories())

    @app.get("/_test/not-found")
    def _nf() -> None:
        raise NotFoundError("incident", "inc_x")

    @app.get("/_test/conflict")
    def _conflict() -> None:
        raise VersionConflictError("incident", "inc_x", 3)

    @app.get("/_test/storage")
    def _storage() -> None:
        raise StorageUnavailableError("boom: secret internals")

    @app.get("/_test/crash")
    def _crash() -> None:
        raise RuntimeError("secret internals")

    @app.get("/_test/validate")
    def _validate(n: Annotated[int, Query(ge=1)]) -> dict[str, int]:
        return {"n": n}

    @app.get("/_test/page")
    def _page(page: PageDep) -> dict[str, object]:
        return {"limit": page.limit, "cursor": page.cursor}

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def test_request_id_is_generated_and_echoed(app_client: TestClient) -> None:
    response = app_client.get("/health")
    request_id = response.headers["x-request-id"]
    assert len(request_id) == 32


def test_well_formed_incoming_request_id_is_kept(app_client: TestClient) -> None:
    response = app_client.get("/health", headers={"X-Request-ID": "trace-abc_123"})
    assert response.headers["x-request-id"] == "trace-abc_123"


def test_malformed_incoming_request_id_is_replaced(app_client: TestClient) -> None:
    response = app_client.get("/health", headers={"X-Request-ID": "bad id\nwith newline"})
    assert response.headers["x-request-id"] != "bad id\nwith newline"


def assert_error(response, status: int, code: str) -> dict[str, object]:  # type: ignore[no-untyped-def]
    assert response.status_code == status
    error = response.json()["error"]
    assert error["code"] == code
    assert error["request_id"] == response.headers["x-request-id"]
    return error  # type: ignore[no-any-return]


def test_unknown_route_uses_error_format(app_client: TestClient) -> None:
    assert_error(app_client.get("/nope"), 404, "not_found")


def test_domain_errors_map_to_http(app_client: TestClient) -> None:
    assert_error(app_client.get("/_test/not-found"), 404, "not_found")
    assert_error(app_client.get("/_test/conflict"), 409, "version_conflict")


def test_internal_details_are_not_leaked(app_client: TestClient) -> None:
    storage = assert_error(app_client.get("/_test/storage"), 503, "storage_unavailable")
    crash = assert_error(app_client.get("/_test/crash"), 500, "internal_error")
    assert "secret" not in str(storage["message"])
    assert "secret" not in str(crash["message"])


def test_validation_errors_list_locations(app_client: TestClient) -> None:
    error = assert_error(app_client.get("/_test/validate?n=0"), 422, "validation_error")
    assert error["details"][0]["location"] == ["query", "n"]  # type: ignore[index]


def test_page_params(app_client: TestClient) -> None:
    assert app_client.get("/_test/page").json() == {"limit": 25, "cursor": None}
    assert app_client.get("/_test/page?limit=5&cursor=abc").json() == {"limit": 5, "cursor": "abc"}
    assert_error(app_client.get("/_test/page?limit=1000"), 422, "validation_error")


def test_page_response_envelope() -> None:
    from cloudpulse_storage import Page

    response = PageResponse[int].from_page(Page(items=[1, 2], next_cursor=encode_cursor("k")))
    assert response.items == [1, 2]
    assert response.next_cursor
