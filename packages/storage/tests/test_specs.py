"""Guards that each spec's declared filter names match what it actually stores."""

from datetime import UTC, date, datetime

import pytest
from pydantic import BaseModel

from cloudpulse_core.models import (
    ActorRole,
    Approval,
    ApprovalDecision,
    CostAnomaly,
    CostAnomalySource,
    DataOrigin,
    Environment,
    EventSource,
    Incident,
    IncidentEvent,
    IncidentEventKind,
    InfrastructureEvent,
    InfrastructureResource,
    Investigation,
    InvestigationEngine,
    Recommendation,
    ResourceType,
    Severity,
)
from cloudpulse_storage.specs import ALL_SPECS

T0 = datetime(2026, 12, 1, tzinfo=UTC)

SAMPLES: dict[str, BaseModel] = {
    "incident": Incident(
        title="x", severity=Severity.LOW, environment=Environment.DEV, first_detected_at=T0
    ),
    "incident_event": IncidentEvent(incident_id="inc_1", kind=IncidentEventKind.NOTE, message="m"),
    "infra_event": InfrastructureEvent(
        source=EventSource.MANUAL,
        type="t",
        title="x",
        environment=Environment.DEV,
        occurred_at=T0,
        origin=DataOrigin.SIMULATED,
    ),
    "resource": InfrastructureResource(
        name="r",
        type=ResourceType.S3_BUCKET,
        environment=Environment.DEV,
        service="s",
        origin=DataOrigin.SIMULATED,
    ),
    "investigation": Investigation(incident_id="inc_1", engine=InvestigationEngine.RULE_BASED),
    "recommendation": Recommendation(incident_id="inc_1", title="t", rationale="r"),
    "approval": Approval(
        recommendation_id="rec_1",
        incident_id="inc_1",
        decision=ApprovalDecision.APPROVED,
        actor="a",
        actor_role=ActorRole.APPROVER,
    ),
    "cost_anomaly": CostAnomaly(
        source=CostAnomalySource.LOCAL_DETECTOR,
        service="S3",
        period_start=date(2026, 12, 1),
        period_end=date(2026, 12, 1),
        expected_amount=1,
        actual_amount=2,
        origin=DataOrigin.SIMULATED,
    ),
}


@pytest.mark.parametrize("spec", ALL_SPECS, ids=lambda s: s.name)
def test_declared_filter_names_match_stored_filters(spec) -> None:  # type: ignore[no-untyped-def]
    sample = SAMPLES[spec.name]
    assert set(spec.filters(sample)) == set(spec.filter_names)
    assert "#" not in spec.entity_id(sample)
