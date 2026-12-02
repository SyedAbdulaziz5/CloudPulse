"""Infrastructure resources, metric samples and infrastructure events."""

from __future__ import annotations

import hashlib
from typing import Any

from pydantic import Field, model_validator

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, new_id
from cloudpulse_core.models.base import DomainModel, NonEmptyStr, ShortText, UtcDatetime
from cloudpulse_core.models.enums import (
    DataOrigin,
    Environment,
    EventSource,
    HealthStatus,
    MetricName,
    MetricStatistic,
    MetricUnit,
    ResourceType,
    Severity,
)


class InfrastructureResource(DomainModel):
    """A monitored AWS resource (or its simulated equivalent)."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.RESOURCE))
    name: ShortText
    type: ResourceType
    environment: Environment
    service: ShortText = Field(description="Logical application/service the resource belongs to.")
    region: ShortText = "us-east-1"
    arn: NonEmptyStr | None = None
    tags: dict[str, str] = Field(default_factory=dict)
    health: HealthStatus = HealthStatus.UNKNOWN
    depends_on: list[str] = Field(
        default_factory=list, description="IDs of resources this one calls (used for correlation)."
    )
    origin: DataOrigin
    created_at: UtcDatetime = Field(default_factory=utc_now)
    updated_at: UtcDatetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _no_self_dependency(self) -> InfrastructureResource:
        if self.id in self.depends_on:
            raise ValueError("a resource cannot depend on itself")
        return self


class MetricSample(DomainModel):
    """One data point of a metric time series.

    Metric samples are read from CloudWatch or the simulation provider on demand
    and are not persisted by CloudPulse (CloudWatch is the system of record).
    """

    resource_id: NonEmptyStr
    metric: MetricName
    statistic: MetricStatistic
    unit: MetricUnit
    timestamp: UtcDatetime
    value: float = Field(allow_inf_nan=False)
    origin: DataOrigin


class InfrastructureEvent(DomainModel):
    """A normalised infrastructure signal: alarm, deployment, detector finding, etc."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.EVENT))
    source: EventSource
    type: ShortText = Field(description="Source-specific event type, e.g. 'alarm_state_change'.")
    title: ShortText
    resource_id: NonEmptyStr | None = None
    environment: Environment
    severity: Severity = Severity.LOW
    occurred_at: UtcDatetime
    received_at: UtcDatetime = Field(default_factory=utc_now)
    detail: dict[str, Any] = Field(default_factory=dict)
    fingerprint: str = Field(
        default="",
        description="Deduplication key. Derived from source, type, resource and occurrence time "
        "when not supplied by the source.",
    )
    origin: DataOrigin

    @model_validator(mode="after")
    def _default_fingerprint(self) -> InfrastructureEvent:
        if not self.fingerprint:
            raw = "|".join(
                [
                    self.source.value,
                    self.type,
                    self.resource_id or "-",
                    self.occurred_at.isoformat(),
                ]
            )
            # Bypass validate_assignment recursion by writing through __dict__.
            self.__dict__["fingerprint"] = hashlib.sha256(raw.encode()).hexdigest()[:32]
        return self
