"""Provider interfaces: the only way business logic reads infrastructure data.

Implementations live in ``packages/providers`` (simulation and AWS).
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from enum import StrEnum

from pydantic import Field, model_validator

from cloudpulse_core.metric_catalog import CATALOG, definition_for
from cloudpulse_core.models import (
    CostRecord,
    DataOrigin,
    InfrastructureResource,
    MetricName,
    MetricStatistic,
    MetricUnit,
)
from cloudpulse_core.models.base import DomainModel, UtcDatetime

MAX_WINDOW = timedelta(days=31)
MAX_LOG_ENTRIES = 500


class ProviderError(Exception):
    """Base class for provider failures."""


class ProviderUnavailableError(ProviderError):
    """The source could not be queried. The message is safe to show to users."""


class ResourceNotFoundError(ProviderError):
    def __init__(self, resource_id: str) -> None:
        super().__init__(f"resource '{resource_id}' was not found")


class TimeWindow(DomainModel):
    start: UtcDatetime
    end: UtcDatetime

    @model_validator(mode="after")
    def _check(self) -> TimeWindow:
        if self.end <= self.start:
            raise ValueError("end must be after start")
        if self.end - self.start > MAX_WINDOW:
            raise ValueError(f"time range cannot exceed {MAX_WINDOW.days} days")
        return self


def choose_period(window: TimeWindow, now: datetime) -> int:
    """Seconds per data point: enough detail to chart, within CloudWatch retention
    (1-minute data is kept 15 days, 5-minute data 63 days)."""
    length, age = window.end - window.start, now - window.start
    if length > timedelta(days=7) or age > timedelta(days=62):
        return 3600
    if length > timedelta(days=1):
        return 1800
    if length > timedelta(hours=3) or age > timedelta(days=14):
        return 300
    return 60


class MetricAvailability(StrEnum):
    AVAILABLE = "available"
    NO_DATA = "no_data"  # supported, but the source returned nothing for this window
    UNSUPPORTED = "unsupported"  # this resource type does not expose the metric
    ERROR = "error"  # the source failed for this metric


class MetricPoint(DomainModel):
    timestamp: UtcDatetime = Field(description="Start of the aggregation period.")
    value: float = Field(allow_inf_nan=False)


class MetricSeries(DomainModel):
    resource_id: str
    metric: MetricName
    statistic: MetricStatistic | None = None
    unit: MetricUnit | None = None
    period_seconds: int
    availability: MetricAvailability
    reason: str | None = Field(default=None, description="Why there is no data, if so.")
    points: list[MetricPoint] = Field(default_factory=list)
    origin: DataOrigin


class LogLevel(StrEnum):
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


class LogEntry(DomainModel):
    timestamp: UtcDatetime
    resource_id: str
    level: LogLevel
    message: str
    origin: DataOrigin


class LogSearchResult(DomainModel):
    available: bool = True
    reason: str | None = None
    entries: list[LogEntry] = Field(default_factory=list, description="Newest first.")
    truncated: bool = False


class Deployment(DomainModel):
    id: str
    resource_id: str
    deployed_at: UtcDatetime
    version: str | None = None
    actor: str | None = None
    description: str
    origin: DataOrigin


class ResourceProvider(ABC):
    @abstractmethod
    def list_resources(self) -> list[InfrastructureResource]:
        """All monitored resources. ``health`` is UNKNOWN; it is derived from metrics."""

    @abstractmethod
    def ping(self) -> None:
        """Raise ProviderUnavailableError if the source cannot be reached."""

    def get_resource(self, resource_id: str) -> InfrastructureResource:
        for resource in self.list_resources():
            if resource.id == resource_id:
                return resource
        raise ResourceNotFoundError(resource_id)


class MetricsProvider(ABC):
    @abstractmethod
    def get_series(
        self,
        resources: Sequence[InfrastructureResource],
        window: TimeWindow,
        metrics: Sequence[MetricName] | None = None,
    ) -> dict[str, list[MetricSeries]]:
        """Series per resource ID. ``metrics=None`` means everything the type exposes.

        Explicitly requested metrics the type lacks come back as UNSUPPORTED.
        """


class LogsProvider(ABC):
    @abstractmethod
    def search(
        self,
        resource: InfrastructureResource,
        window: TimeWindow,
        text: str | None = None,
        limit: int = 100,
    ) -> LogSearchResult:
        """Log entries containing ``text``, newest first."""


class DeploymentProvider(ABC):
    @abstractmethod
    def list_deployments(
        self, resources: Sequence[InfrastructureResource], window: TimeWindow
    ) -> list[Deployment]:
        """Deployments of the given resources, newest first."""


class CostProvider(ABC):
    @abstractmethod
    def daily_costs(self, start: date, end: date) -> list[CostRecord]:
        """Cost records for complete days in ``[start, end)``."""


@dataclass(frozen=True, slots=True)
class Providers:
    origin: DataOrigin
    resources: ResourceProvider
    metrics: MetricsProvider
    logs: LogsProvider
    deployments: DeploymentProvider
    costs: CostProvider | None  # None until the source has a cost integration


def requested_metrics(
    resource: InfrastructureResource, metrics: Sequence[MetricName] | None
) -> list[MetricName]:
    if metrics is None:
        return [d.metric for d in CATALOG[resource.type]]
    return list(dict.fromkeys(metrics))


def unsupported_series(
    resource: InfrastructureResource, metric: MetricName, period: int
) -> MetricSeries | None:
    """An UNSUPPORTED series if the resource type lacks ``metric``, else None."""
    if definition_for(resource.type, metric):
        return None
    return MetricSeries(
        resource_id=resource.id,
        metric=metric,
        period_seconds=period,
        availability=MetricAvailability.UNSUPPORTED,
        reason=f"{resource.type.value} does not expose {metric.value}",
        origin=resource.origin,
    )
