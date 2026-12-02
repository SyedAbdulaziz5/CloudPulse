"""Incidents and their timeline."""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, new_id
from cloudpulse_core.models.base import DomainModel, LongText, NonEmptyStr, ShortText, UtcDatetime
from cloudpulse_core.models.enums import (
    Environment,
    IncidentEventKind,
    IncidentStatus,
    Severity,
)

ALLOWED_STATUS_TRANSITIONS: dict[IncidentStatus, frozenset[IncidentStatus]] = {
    IncidentStatus.OPEN: frozenset(
        {IncidentStatus.INVESTIGATING, IncidentStatus.MITIGATED, IncidentStatus.RESOLVED}
    ),
    IncidentStatus.INVESTIGATING: frozenset({IncidentStatus.MITIGATED, IncidentStatus.RESOLVED}),
    IncidentStatus.MITIGATED: frozenset({IncidentStatus.INVESTIGATING, IncidentStatus.RESOLVED}),
    # A resolved incident can be reopened if the problem recurs.
    IncidentStatus.RESOLVED: frozenset({IncidentStatus.OPEN}),
}


class InvalidStatusTransitionError(ValueError):
    def __init__(self, current: IncidentStatus, target: IncidentStatus) -> None:
        super().__init__(f"cannot move incident from '{current}' to '{target}'")
        self.current = current
        self.target = target


def can_transition(current: IncidentStatus, target: IncidentStatus) -> bool:
    return target in ALLOWED_STATUS_TRANSITIONS[current]


class Incident(DomainModel):
    """A group of correlated infrastructure events that needs attention."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.INCIDENT))
    title: ShortText
    summary: LongText = ""
    severity: Severity
    status: IncidentStatus = IncidentStatus.OPEN
    environment: Environment
    primary_resource_id: NonEmptyStr | None = None
    resource_ids: list[str] = Field(default_factory=list)
    event_ids: list[str] = Field(default_factory=list)
    detectors: list[str] = Field(
        default_factory=list, description="Names of the detection rules that contributed."
    )
    correlation_key: str = Field(
        default="", description="Stable key used to attach new events to an existing incident."
    )
    first_detected_at: UtcDatetime
    last_updated_at: UtcDatetime = Field(default_factory=utc_now)
    resolved_at: UtcDatetime | None = None
    version: int = Field(default=1, ge=1, description="Optimistic-concurrency version.")

    @model_validator(mode="after")
    def _check_consistency(self) -> Incident:
        if self.last_updated_at < self.first_detected_at:
            raise ValueError("last_updated_at cannot be before first_detected_at")
        if self.status is IncidentStatus.RESOLVED and self.resolved_at is None:
            raise ValueError("resolved incidents must have resolved_at")
        if self.status is not IncidentStatus.RESOLVED and self.resolved_at is not None:
            raise ValueError("only resolved incidents may have resolved_at")
        if self.primary_resource_id and self.primary_resource_id not in self.resource_ids:
            raise ValueError("primary_resource_id must be one of resource_ids")
        return self

    def with_status(self, target: IncidentStatus, at: UtcDatetime | None = None) -> Incident:
        """Return a copy moved to ``target``; raises on an illegal transition."""
        if not can_transition(self.status, target):
            raise InvalidStatusTransitionError(self.status, target)
        when = at or utc_now()
        # Re-validate the whole model (model_copy would skip validation).
        return Incident.model_validate(
            self.model_dump()
            | {
                "status": target,
                "last_updated_at": when,
                "resolved_at": when if target is IncidentStatus.RESOLVED else None,
            }
        )


class IncidentEvent(DomainModel):
    """One entry in an incident's timeline (audit trail)."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.INCIDENT_EVENT))
    incident_id: NonEmptyStr
    kind: IncidentEventKind
    occurred_at: UtcDatetime = Field(default_factory=utc_now)
    actor: ShortText = Field(default="system", description="'system' or the acting user's name.")
    message: LongText
    infrastructure_event_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
