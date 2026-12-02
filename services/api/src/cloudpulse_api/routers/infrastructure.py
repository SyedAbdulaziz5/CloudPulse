"""Infrastructure overview, resource inventory and resource metrics."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field, ValidationError

from cloudpulse_api.container import Container, ContainerDep
from cloudpulse_api.pagination import PageDep, PageResponse
from cloudpulse_core.clock import utc_now
from cloudpulse_core.health import evaluate_health, traffic
from cloudpulse_core.models import (
    DataOrigin,
    Environment,
    HealthStatus,
    InfrastructureResource,
    MetricName,
    ResourceType,
)
from cloudpulse_core.providers import MetricSeries, TimeWindow
from cloudpulse_storage.pagination import decode_cursor, encode_cursor

router = APIRouter(prefix="/api/v1/infrastructure", tags=["infrastructure"])

HEALTH_WINDOW = timedelta(minutes=15)


def _window(start: datetime | None, end: datetime | None) -> TimeWindow:
    """Validated time range; defaults to the last hour."""
    try:
        until = end or utc_now()
        return TimeWindow(start=start or until - timedelta(hours=1), end=until)
    except (ValidationError, OverflowError) as exc:
        message = "invalid time range"
        if isinstance(exc, ValidationError):
            message = exc.errors()[0]["msg"].removeprefix("Value error, ")
        raise HTTPException(422, message) from exc


class ServiceSummary(BaseModel):
    service: str
    environment: Environment
    health: HealthStatus
    resource_count: int
    requests: float | None = Field(
        description="API requests, or function/bucket calls for services without an API; "
        "null without data."
    )
    errors: float | None
    error_rate_percent: float | None


class InfrastructureOverview(BaseModel):
    origin: DataOrigin
    generated_at: datetime
    window_start: datetime
    window_end: datetime
    resource_count: int
    health_counts: dict[HealthStatus, int]
    services: list[ServiceSummary]


class ResourceMetrics(BaseModel):
    resource: InfrastructureResource
    window_start: datetime
    window_end: datetime
    generated_at: datetime
    series: list[MetricSeries]


_WORST_FIRST = (
    HealthStatus.CRITICAL,
    HealthStatus.WARNING,
    HealthStatus.HEALTHY,
    HealthStatus.UNKNOWN,
)


def _with_health(
    container: Container, resources: list[InfrastructureResource], now: datetime
) -> tuple[list[InfrastructureResource], dict[str, list[MetricSeries]], TimeWindow]:
    window = TimeWindow(start=now - HEALTH_WINDOW, end=now)
    series = container.providers.metrics.get_series(resources, window)
    graded = [r.model_copy(update={"health": evaluate_health(series[r.id])}) for r in resources]
    return graded, series, window


@router.get("/overview", summary="Health and traffic over the last 15 minutes")
def overview(
    container: ContainerDep, environment: Environment | None = None
) -> InfrastructureOverview:
    now = utc_now()
    resources = [
        r
        for r in container.providers.resources.list_resources()
        if environment is None or r.environment is environment
    ]
    graded, series, window = _with_health(container, resources, now)

    groups: dict[tuple[Environment, str], list[InfrastructureResource]] = {}
    for resource in graded:
        groups.setdefault((resource.environment, resource.service), []).append(resource)
    services = []
    for (env, service), members in sorted(groups.items()):
        # An API call that triggers a function is one request: prefer the entry point.
        entry_points = [r for r in members if r.type is ResourceType.API_GATEWAY] or members
        counts = [c for r in entry_points if (c := traffic(series[r.id]))]
        requests = sum(c[0] for c in counts) if counts else None
        errors = sum(c[1] for c in counts) if counts else None
        rate = round(100 * errors / requests, 3) if requests and errors is not None else None
        health = next(h for h in _WORST_FIRST if any(r.health is h for r in members))
        services.append(
            ServiceSummary(
                service=service,
                environment=env,
                health=health,
                resource_count=len(members),
                requests=requests,
                errors=errors,
                error_rate_percent=rate,
            )
        )
    return InfrastructureOverview(
        origin=container.providers.origin,
        generated_at=now,
        window_start=window.start,
        window_end=window.end,
        resource_count=len(graded),
        health_counts={h: sum(r.health is h for r in graded) for h in HealthStatus},
        services=services,
    )


def _sort_key(resource: InfrastructureResource) -> str:
    return f"{resource.environment.value}/{resource.service}/{resource.name}#{resource.id}"


@router.get("/resources", summary="Resource inventory with current health")
def list_resources(
    container: ContainerDep,
    page: PageDep,
    environment: Environment | None = None,
    resource_type: Annotated[ResourceType | None, Query(alias="type")] = None,
    service: Annotated[str | None, Query(max_length=200)] = None,
    health: HealthStatus | None = None,
) -> PageResponse[InfrastructureResource]:
    after = decode_cursor(page.cursor) if page.cursor else ""
    matches = sorted(
        (
            r
            for r in container.providers.resources.list_resources()
            if (environment is None or r.environment is environment)
            and (resource_type is None or r.type is resource_type)
            and (service is None or r.service == service)
            and _sort_key(r) > after
        ),
        key=_sort_key,
    )
    if health is None:
        # Only the returned page needs metrics; with a health filter, every match does.
        more = len(matches) > page.limit
        items, _, _ = _with_health(container, matches[: page.limit], utc_now())
    else:
        graded, _, _ = _with_health(container, matches, utc_now())
        matches = [r for r in graded if r.health is health]
        more = len(matches) > page.limit
        items = matches[: page.limit]
    return PageResponse(
        items=items, next_cursor=encode_cursor(_sort_key(items[-1])) if more else None
    )


@router.get("/resources/{resource_id}", summary="One resource with current health")
def get_resource(container: ContainerDep, resource_id: str) -> InfrastructureResource:
    resource = container.providers.resources.get_resource(resource_id)
    return _with_health(container, [resource], utc_now())[0][0]


@router.get("/resources/{resource_id}/metrics", summary="Metric history of a resource")
def resource_metrics(
    container: ContainerDep,
    resource_id: str,
    start: Annotated[datetime | None, Query(description="ISO 8601 with timezone.")] = None,
    end: Annotated[datetime | None, Query(description="Defaults to now.")] = None,
    metric: Annotated[
        list[MetricName] | None, Query(description="Repeatable. Defaults to all supported.")
    ] = None,
) -> ResourceMetrics:
    """Metrics the resource type does not expose are returned as `unsupported`, never invented."""
    window = _window(start, end)
    resource = container.providers.resources.get_resource(resource_id)
    graded, _, _ = _with_health(container, [resource], utc_now())
    series = container.providers.metrics.get_series([resource], window, metric)
    return ResourceMetrics(
        resource=graded[0],
        window_start=window.start,
        window_end=window.end,
        generated_at=utc_now(),
        series=series[resource.id],
    )
