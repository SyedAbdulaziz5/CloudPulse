"""AI / rule-based incident investigations and their evidence."""

from __future__ import annotations

from typing import Any

from pydantic import Field, model_validator

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, new_id
from cloudpulse_core.models.base import DomainModel, LongText, NonEmptyStr, ShortText, UtcDatetime
from cloudpulse_core.models.enums import (
    Confidence,
    EvidenceKind,
    InvestigationEngine,
    InvestigationStatus,
    Severity,
    ToolExecutionStatus,
)


class EvidenceReference(DomainModel):
    """A pointer to concrete data retrieved by a tool. Conclusions must cite these."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.EVIDENCE))
    kind: EvidenceKind
    source: ShortText = Field(description="Tool or system that produced it.")
    summary: LongText
    resource_id: str | None = None
    window_start: UtcDatetime | None = None
    window_end: UtcDatetime | None = None
    uri: NonEmptyStr | None = Field(default=None, description="e.g. s3:// location of a snapshot.")
    captured_at: UtcDatetime = Field(default_factory=utc_now)

    @model_validator(mode="after")
    def _check_window(self) -> EvidenceReference:
        if self.window_start and self.window_end and self.window_end < self.window_start:
            raise ValueError("window_end cannot be before window_start")
        return self


class ToolExecution(DomainModel):
    """Audit record of one investigation tool call."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.TOOL_EXECUTION))
    tool: ShortText
    arguments: dict[str, Any] = Field(default_factory=dict)
    status: ToolExecutionStatus
    started_at: UtcDatetime
    duration_ms: int = Field(ge=0)
    result_summary: LongText = ""
    evidence_ids: list[str] = Field(default_factory=list)
    error: LongText | None = None


class SuspectedCause(DomainModel):
    description: LongText
    evidence_ids: list[str] = Field(default_factory=list)
    confidence: Confidence


class RecommendedAction(DomainModel):
    title: ShortText
    rationale: LongText
    evidence_ids: list[str] = Field(default_factory=list)


class InvestigationReport(DomainModel):
    """Structured investigation output. Every conclusion references evidence IDs."""

    summary: LongText
    severity: Severity
    window_start: UtcDatetime
    window_end: UtcDatetime
    affected_resource_ids: list[str]
    suspected_root_cause: SuspectedCause | None = Field(
        default=None, description="None when evidence is insufficient to name a cause."
    )
    alternative_explanations: list[SuspectedCause] = Field(default_factory=list)
    confidence: Confidence
    evidence: list[EvidenceReference] = Field(default_factory=list)
    recommended_actions: list[RecommendedAction] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    steps_performed: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def _check_grounding(self) -> InvestigationReport:
        if self.window_end < self.window_start:
            raise ValueError("window_end cannot be before window_start")
        known = {e.id for e in self.evidence}
        cited: list[str] = []
        if self.suspected_root_cause:
            cited += self.suspected_root_cause.evidence_ids
        for alt in self.alternative_explanations:
            cited += alt.evidence_ids
        for action in self.recommended_actions:
            cited += action.evidence_ids
        unknown = sorted(set(cited) - known)
        if unknown:
            raise ValueError(f"report cites unknown evidence ids: {unknown}")
        if self.suspected_root_cause and not self.suspected_root_cause.evidence_ids:
            raise ValueError("a suspected root cause must cite at least one piece of evidence")
        if self.confidence is Confidence.INSUFFICIENT_EVIDENCE and self.suspected_root_cause:
            raise ValueError("insufficient-evidence reports must not name a root cause")
        return self


class Investigation(DomainModel):
    id: str = Field(default_factory=lambda: new_id(IdPrefix.INVESTIGATION))
    incident_id: NonEmptyStr
    engine: InvestigationEngine
    model_id: str | None = Field(default=None, description="LLM model ID when engine is an LLM.")
    status: InvestigationStatus = InvestigationStatus.QUEUED
    requested_by: ShortText = "system"
    created_at: UtcDatetime = Field(default_factory=utc_now)
    started_at: UtcDatetime | None = None
    completed_at: UtcDatetime | None = None
    report: InvestigationReport | None = None
    tool_executions: list[ToolExecution] = Field(default_factory=list)
    error: LongText | None = None

    @model_validator(mode="after")
    def _check_state(self) -> Investigation:
        if self.status is InvestigationStatus.COMPLETED and self.report is None:
            raise ValueError("completed investigations must have a report")
        if self.status is InvestigationStatus.FAILED and not self.error:
            raise ValueError("failed investigations must record an error")
        if self.engine is InvestigationEngine.RULE_BASED and self.model_id:
            raise ValueError("rule-based investigations have no model_id")
        return self
