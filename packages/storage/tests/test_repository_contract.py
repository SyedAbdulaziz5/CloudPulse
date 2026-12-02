"""One behavioural contract, run against every storage backend.

The in-memory backend always runs. The DynamoDB backend runs against DynamoDB
Local (see the root conftest for how unavailability is handled).
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

import pytest

from cloudpulse_core.models import (
    Environment,
    Incident,
    IncidentEvent,
    IncidentEventKind,
    IncidentStatus,
    Severity,
)
from cloudpulse_storage import (
    AlreadyExistsError,
    InvalidCursorError,
    NotFoundError,
    PageRequest,
    Repositories,
    StorageUnavailableError,
    VersionConflictError,
    dynamodb_repositories,
    memory_repositories,
)
from cloudpulse_storage.dynamodb import create_client

if TYPE_CHECKING:
    from mypy_boto3_dynamodb import DynamoDBClient

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


@pytest.fixture(params=["memory", pytest.param("dynamodb", marks=pytest.mark.integration)])
def repos(request: pytest.FixtureRequest) -> Iterator[Repositories]:
    if request.param == "memory":
        yield memory_repositories()
        return
    client: DynamoDBClient = request.getfixturevalue("dynamodb_client")
    table: str = request.getfixturevalue("dynamodb_table")
    yield dynamodb_repositories(client, table)


def incident(minutes: int = 0, **overrides: object) -> Incident:
    at = T0 + timedelta(minutes=minutes)
    data: dict[str, object] = {
        "title": f"Incident at +{minutes}m",
        "severity": Severity.HIGH,
        "environment": Environment.PROD,
        "first_detected_at": at,
        "last_updated_at": at,
    }
    return Incident.model_validate(data | overrides)


def timeline_entry(incident_id: str, minutes: int) -> IncidentEvent:
    return IncidentEvent(
        incident_id=incident_id,
        kind=IncidentEventKind.NOTE,
        message=f"note {minutes}",
        occurred_at=T0 + timedelta(minutes=minutes),
    )


def test_create_and_get_round_trip(repos: Repositories) -> None:
    created = repos.incidents.create(incident())
    fetched = repos.incidents.get(created.id)
    assert fetched == created


def test_create_duplicate_id_fails(repos: Repositories) -> None:
    item = repos.incidents.create(incident())
    with pytest.raises(AlreadyExistsError):
        repos.incidents.create(item)


def test_get_missing_raises_not_found(repos: Repositories) -> None:
    with pytest.raises(NotFoundError):
        repos.incidents.get("inc_missing")


def test_versioned_update_increments_version(repos: Repositories) -> None:
    item = repos.incidents.create(incident())
    updated = repos.incidents.update(item.with_status(IncidentStatus.INVESTIGATING))
    assert updated.version == 2
    assert repos.incidents.get(item.id).status is IncidentStatus.INVESTIGATING


def test_stale_update_is_rejected(repos: Repositories) -> None:
    item = repos.incidents.create(incident())
    repos.incidents.update(item.with_status(IncidentStatus.INVESTIGATING))
    stale = item.with_status(IncidentStatus.RESOLVED)  # still version 1
    with pytest.raises(VersionConflictError):
        repos.incidents.update(stale)


def test_update_missing_raises_not_found(repos: Repositories) -> None:
    with pytest.raises(NotFoundError):
        repos.incidents.update(incident())


def test_list_is_newest_first_and_paginates_without_gaps(repos: Repositories) -> None:
    created = [repos.incidents.create(incident(minutes=m)) for m in range(7)]
    seen: list[str] = []
    cursor: str | None = None
    pages = 0
    while True:
        page = repos.incidents.list(PageRequest(limit=3, cursor=cursor))
        seen += [i.id for i in page.items]
        pages += 1
        cursor = page.next_cursor
        if cursor is None:
            break
    assert pages == 3
    assert seen == [i.id for i in reversed(created)]


def test_list_filters(repos: Repositories) -> None:
    repos.incidents.create(incident(minutes=1, severity=Severity.LOW))
    high = repos.incidents.create(incident(minutes=2, severity=Severity.CRITICAL))
    staging = repos.incidents.create(
        incident(minutes=3, severity=Severity.CRITICAL, environment=Environment.STAGING)
    )
    page = repos.incidents.list(filters={"severity": "critical"})
    assert [i.id for i in page.items] == [staging.id, high.id]
    page = repos.incidents.list(filters={"severity": "critical", "environment": "prod"})
    assert [i.id for i in page.items] == [high.id]


def test_filtered_pagination(repos: Repositories) -> None:
    for m in range(10):
        repos.incidents.create(
            incident(minutes=m, severity=Severity.CRITICAL if m % 2 else Severity.LOW)
        )
    first = repos.incidents.list(PageRequest(limit=3), filters={"severity": "critical"})
    assert len(first.items) == 3
    assert first.next_cursor
    second = repos.incidents.list(
        PageRequest(limit=3, cursor=first.next_cursor), filters={"severity": "critical"}
    )
    assert len(second.items) == 2
    assert second.next_cursor is None
    assert all(i.severity is Severity.CRITICAL for i in first.items + second.items)


def test_filters_reflect_updates(repos: Repositories) -> None:
    item = repos.incidents.create(incident())
    repos.incidents.update(item.with_status(IncidentStatus.INVESTIGATING))
    assert repos.incidents.list(filters={"status": "open"}).items == []
    assert len(repos.incidents.list(filters={"status": "investigating"}).items) == 1


def test_unknown_filter_is_rejected(repos: Repositories) -> None:
    with pytest.raises(ValueError, match="unsupported filter"):
        repos.incidents.list(filters={"colour": "red"})


def test_list_by_parent(repos: Repositories) -> None:
    a = repos.incidents.create(incident(minutes=1))
    b = repos.incidents.create(incident(minutes=2))
    for m in range(3):
        repos.incident_events.create(timeline_entry(a.id, m))
    repos.incident_events.create(timeline_entry(b.id, 0))

    page = repos.incident_events.list_by_parent(a.id)
    assert [e.message for e in page.items] == ["note 2", "note 1", "note 0"]
    assert len(repos.incident_events.list_by_parent(b.id).items) == 1
    assert repos.incident_events.list_by_parent("inc_none").items == []


def test_garbage_cursor_is_rejected(repos: Repositories) -> None:
    with pytest.raises(InvalidCursorError):
        repos.incidents.list(PageRequest(cursor="garbage!!"))


def test_ping_succeeds(repos: Repositories) -> None:
    repos.ping()


def test_dynamodb_ping_fails_when_unreachable() -> None:
    client = create_client("us-east-1", endpoint_url="http://127.0.0.1:9", timeout_seconds=0.5)
    repos = dynamodb_repositories(client, "missing")
    with pytest.raises(StorageUnavailableError):
        repos.ping()


@pytest.mark.integration
def test_dynamodb_ping_fails_for_missing_table(dynamodb_client: DynamoDBClient) -> None:
    repos = dynamodb_repositories(dynamodb_client, "cloudpulse-does-not-exist")
    with pytest.raises(StorageUnavailableError):
        repos.ping()
