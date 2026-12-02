"""How each persisted entity maps onto storage keys.

Every entity is stored once and reachable three ways:

* by ID                         (primary key)
* all of its type, newest first (``type`` index, ordered by ``sort_key``)
* by parent, newest first       (``parent`` index, e.g. timeline of one incident)

``filters`` are low-cardinality attributes (status, severity, environment) that
list queries can filter on.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel

from cloudpulse_core.clock import isoformat_z
from cloudpulse_core.models import (
    Approval,
    CostAnomaly,
    Incident,
    IncidentEvent,
    InfrastructureEvent,
    InfrastructureResource,
    Investigation,
    Recommendation,
)


@dataclass(frozen=True, slots=True)
class EntitySpec[T: BaseModel]:
    name: str
    model: type[T]
    sort_value: Callable[[T], str]
    parent: Callable[[T], str | None] = lambda _: None
    filters: Callable[[T], dict[str, str]] = lambda _: {}
    filter_names: tuple[str, ...] = ()
    versioned: bool = False

    def entity_id(self, entity: T) -> str:
        value = getattr(entity, "id", None)
        if not isinstance(value, str) or not value:
            raise ValueError(f"{self.name} entity has no id")
        return value

    def sort_key(self, entity: T) -> str:
        """Unique, chronologically sortable key: '<timestamp>#<id>'."""
        return f"{self.sort_value(entity)}#{self.entity_id(entity)}"

    def version(self, entity: T) -> int:
        value = getattr(entity, "version", 1)
        return int(value)


INCIDENTS = EntitySpec(
    name="incident",
    model=Incident,
    sort_value=lambda e: isoformat_z(e.first_detected_at),
    filters=lambda e: {
        "status": e.status.value,
        "severity": e.severity.value,
        "environment": e.environment.value,
    },
    versioned=True,
    filter_names=("status", "severity", "environment"),
)

INCIDENT_EVENTS = EntitySpec(
    name="incident_event",
    model=IncidentEvent,
    sort_value=lambda e: isoformat_z(e.occurred_at),
    parent=lambda e: e.incident_id,
    filters=lambda e: {"kind": e.kind.value},
    filter_names=("kind",),
)

INFRA_EVENTS = EntitySpec(
    name="infra_event",
    model=InfrastructureEvent,
    sort_value=lambda e: isoformat_z(e.occurred_at),
    parent=lambda e: e.resource_id,
    filters=lambda e: {
        "source": e.source.value,
        "environment": e.environment.value,
        "severity": e.severity.value,
    },
    filter_names=("source", "environment", "severity"),
)

RESOURCES = EntitySpec(
    name="resource",
    model=InfrastructureResource,
    sort_value=lambda e: isoformat_z(e.created_at),
    filters=lambda e: {
        "type": e.type.value,
        "environment": e.environment.value,
        "health": e.health.value,
        "service": e.service,
    },
    filter_names=("type", "environment", "health", "service"),
)

INVESTIGATIONS = EntitySpec(
    name="investigation",
    model=Investigation,
    sort_value=lambda e: isoformat_z(e.created_at),
    parent=lambda e: e.incident_id,
    filters=lambda e: {"status": e.status.value, "engine": e.engine.value},
    filter_names=("status", "engine"),
)

RECOMMENDATIONS = EntitySpec(
    name="recommendation",
    model=Recommendation,
    sort_value=lambda e: isoformat_z(e.created_at),
    parent=lambda e: e.incident_id,
    filters=lambda e: {"status": e.status.value, "risk": e.risk.value},
    versioned=True,
    filter_names=("status", "risk"),
)

APPROVALS = EntitySpec(
    name="approval",
    model=Approval,
    sort_value=lambda e: isoformat_z(e.decided_at),
    parent=lambda e: e.recommendation_id,
    filters=lambda e: {"decision": e.decision.value, "incident_id": e.incident_id},
    filter_names=("decision", "incident_id"),
)

COST_ANOMALIES = EntitySpec(
    name="cost_anomaly",
    model=CostAnomaly,
    sort_value=lambda e: isoformat_z(e.detected_at),
    filters=lambda e: {"status": e.status.value, "service": e.service},
    filter_names=("status", "service"),
)


ALL_SPECS: tuple[EntitySpec[Any], ...] = (
    INCIDENTS,
    INCIDENT_EVENTS,
    INFRA_EVENTS,
    RESOURCES,
    INVESTIGATIONS,
    RECOMMENDATIONS,
    APPROVALS,
    COST_ANOMALIES,
)
