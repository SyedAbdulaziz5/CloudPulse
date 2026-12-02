from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal

import pytest
from pydantic import ValidationError

from cloudpulse_core.models import (
    ALLOWED_STATUS_TRANSITIONS,
    Confidence,
    CostAnomaly,
    CostAnomalySource,
    DataOrigin,
    Environment,
    EventSource,
    EvidenceKind,
    EvidenceReference,
    Incident,
    IncidentStatus,
    InfrastructureEvent,
    InfrastructureResource,
    InvalidStatusTransitionError,
    Investigation,
    InvestigationEngine,
    InvestigationReport,
    InvestigationStatus,
    RecommendedAction,
    ResourceType,
    Severity,
    SuspectedCause,
    can_transition,
)

T0 = datetime(2026, 12, 1, 10, 0, tzinfo=UTC)


def make_incident(**overrides: object) -> Incident:
    data: dict[str, object] = {
        "title": "API error spike",
        "severity": Severity.HIGH,
        "environment": Environment.PROD,
        "resource_ids": ["res_a"],
        "primary_resource_id": "res_a",
        "first_detected_at": T0,
        "last_updated_at": T0,
    }
    return Incident.model_validate(data | overrides)


# --- timestamps -----------------------------------------------------------


def test_naive_datetimes_are_rejected() -> None:
    with pytest.raises(ValidationError, match="timezone-aware"):
        make_incident(first_detected_at=datetime(2026, 12, 1, 10, 0))


def test_aware_datetimes_are_normalised_to_utc() -> None:
    plus_five = timezone(timedelta(hours=5))
    incident = make_incident(
        first_detected_at=datetime(2026, 12, 1, 15, 0, tzinfo=plus_five),
        last_updated_at=datetime(2026, 12, 1, 15, 0, tzinfo=plus_five),
    )
    assert incident.first_detected_at == T0
    assert incident.first_detected_at.tzinfo == UTC


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match="extra"):
        make_incident(unexpected="x")


# --- incidents ------------------------------------------------------------


def test_incident_rejects_update_before_detection() -> None:
    with pytest.raises(ValidationError, match="last_updated_at"):
        make_incident(last_updated_at=T0 - timedelta(minutes=1))


def test_primary_resource_must_be_listed() -> None:
    with pytest.raises(ValidationError, match="primary_resource_id"):
        make_incident(primary_resource_id="res_other")


def test_resolved_requires_resolved_at() -> None:
    with pytest.raises(ValidationError, match="resolved_at"):
        make_incident(status=IncidentStatus.RESOLVED)


@pytest.mark.parametrize("current", list(IncidentStatus))
@pytest.mark.parametrize("target", list(IncidentStatus))
def test_status_transition_rules(current: IncidentStatus, target: IncidentStatus) -> None:
    assert can_transition(current, target) == (target in ALLOWED_STATUS_TRANSITIONS[current])


def test_with_status_resolves_and_reopens() -> None:
    incident = make_incident()
    resolved = incident.with_status(IncidentStatus.RESOLVED, at=T0 + timedelta(hours=1))
    assert resolved.status is IncidentStatus.RESOLVED
    assert resolved.resolved_at == T0 + timedelta(hours=1)
    assert incident.status is IncidentStatus.OPEN  # original untouched

    reopened = resolved.with_status(IncidentStatus.OPEN, at=T0 + timedelta(hours=2))
    assert reopened.resolved_at is None


def test_illegal_transition_raises() -> None:
    incident = make_incident()
    with pytest.raises(InvalidStatusTransitionError):
        incident.with_status(IncidentStatus.OPEN)


# --- infrastructure -------------------------------------------------------


def test_event_fingerprint_is_deterministic_for_duplicates() -> None:
    kwargs: dict[str, object] = {
        "source": EventSource.CLOUDWATCH_ALARM,
        "type": "alarm_state_change",
        "title": "5XX alarm",
        "resource_id": "res_api",
        "environment": Environment.PROD,
        "occurred_at": T0,
        "origin": DataOrigin.SIMULATED,
    }
    first = InfrastructureEvent.model_validate(kwargs)
    duplicate = InfrastructureEvent.model_validate(kwargs)
    other = InfrastructureEvent.model_validate(kwargs | {"occurred_at": T0 + timedelta(seconds=1)})
    assert first.id != duplicate.id
    assert first.fingerprint == duplicate.fingerprint
    assert first.fingerprint != other.fingerprint


def test_source_supplied_fingerprint_is_kept() -> None:
    event = InfrastructureEvent(
        source=EventSource.DEPLOYMENT,
        type="deploy",
        title="Deploy v42",
        environment=Environment.PROD,
        occurred_at=T0,
        fingerprint="deploy-42",
        origin=DataOrigin.AWS,
    )
    assert event.fingerprint == "deploy-42"


def test_resource_cannot_depend_on_itself() -> None:
    with pytest.raises(ValidationError, match="itself"):
        InfrastructureResource(
            id="res_x",
            name="orders-api",
            type=ResourceType.API_GATEWAY,
            environment=Environment.PROD,
            service="orders",
            depends_on=["res_x"],
            origin=DataOrigin.SIMULATED,
        )


# --- investigations -------------------------------------------------------


def evidence(eid: str = "evd_1") -> EvidenceReference:
    return EvidenceReference(
        id=eid, kind=EvidenceKind.METRIC_WINDOW, source="get_cloudwatch_metrics", summary="p95 up"
    )


def report(**overrides: object) -> InvestigationReport:
    data: dict[str, object] = {
        "summary": "DB connections exhausted",
        "severity": Severity.HIGH,
        "window_start": T0,
        "window_end": T0 + timedelta(minutes=30),
        "affected_resource_ids": ["res_db"],
        "suspected_root_cause": SuspectedCause(
            description="Pool exhausted", evidence_ids=["evd_1"], confidence=Confidence.MEDIUM
        ),
        "confidence": Confidence.MEDIUM,
        "evidence": [evidence()],
    }
    return InvestigationReport.model_validate(data | overrides)


def test_report_accepts_grounded_conclusions() -> None:
    assert report().suspected_root_cause is not None


def test_report_rejects_citations_of_unknown_evidence() -> None:
    with pytest.raises(ValidationError, match="unknown evidence"):
        report(
            recommended_actions=[
                RecommendedAction(title="Raise pool", rationale="...", evidence_ids=["evd_ghost"])
            ]
        )


def test_root_cause_must_cite_evidence() -> None:
    with pytest.raises(ValidationError, match="at least one"):
        report(
            suspected_root_cause=SuspectedCause(
                description="Guess", evidence_ids=[], confidence=Confidence.LOW
            )
        )


def test_insufficient_evidence_report_cannot_name_a_cause() -> None:
    with pytest.raises(ValidationError, match="insufficient"):
        report(confidence=Confidence.INSUFFICIENT_EVIDENCE)
    ok = report(confidence=Confidence.INSUFFICIENT_EVIDENCE, suspected_root_cause=None)
    assert ok.suspected_root_cause is None


def test_investigation_state_rules() -> None:
    with pytest.raises(ValidationError, match="must have a report"):
        Investigation(
            incident_id="inc_1",
            engine=InvestigationEngine.RULE_BASED,
            status=InvestigationStatus.COMPLETED,
        )
    with pytest.raises(ValidationError, match="record an error"):
        Investigation(
            incident_id="inc_1",
            engine=InvestigationEngine.RULE_BASED,
            status=InvestigationStatus.FAILED,
        )
    with pytest.raises(ValidationError, match="no model_id"):
        Investigation(
            incident_id="inc_1", engine=InvestigationEngine.RULE_BASED, model_id="some-model"
        )


# --- costs ----------------------------------------------------------------


def test_cost_anomaly_impact_and_period() -> None:
    anomaly = CostAnomaly(
        source=CostAnomalySource.LOCAL_DETECTOR,
        service="AWS Lambda",
        period_start=date(2026, 11, 30),
        period_end=date(2026, 12, 1),
        expected_amount=Decimal("12.50"),
        actual_amount=Decimal("40.25"),
        origin=DataOrigin.SIMULATED,
    )
    assert anomaly.impact_amount == Decimal("27.75")
    assert anomaly.model_dump(mode="json")["impact_amount"] == "27.75"

    with pytest.raises(ValidationError, match="period_end"):
        CostAnomaly.model_validate(
            anomaly.model_dump(exclude={"impact_amount"}) | {"period_end": date(2026, 11, 1)}
        )


def test_money_rejects_negative_amounts() -> None:
    with pytest.raises(ValidationError):
        CostAnomaly(
            source=CostAnomalySource.LOCAL_DETECTOR,
            service="S3",
            period_start=date(2026, 12, 1),
            period_end=date(2026, 12, 1),
            expected_amount=Decimal("-1"),
            actual_amount=Decimal("1"),
            origin=DataOrigin.SIMULATED,
        )
