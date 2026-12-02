"""Recommendations and human approval decisions."""

from __future__ import annotations

from pydantic import Field

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, new_id
from cloudpulse_core.models.base import DomainModel, LongText, NonEmptyStr, ShortText, UtcDatetime
from cloudpulse_core.models.enums import (
    ActorRole,
    ApprovalDecision,
    RecommendationMode,
    RecommendationStatus,
    RiskLevel,
)


class Recommendation(DomainModel):
    id: str = Field(default_factory=lambda: new_id(IdPrefix.RECOMMENDATION))
    incident_id: NonEmptyStr
    investigation_id: str | None = None
    title: ShortText
    rationale: LongText
    mode: RecommendationMode = RecommendationMode.ADVISORY
    action_type: str | None = Field(
        default=None, description="Allowlisted action identifier when mode is allowlisted_action."
    )
    risk: RiskLevel = RiskLevel.LOW
    status: RecommendationStatus = RecommendationStatus.PROPOSED
    evidence_ids: list[str] = Field(default_factory=list)
    created_at: UtcDatetime = Field(default_factory=utc_now)
    updated_at: UtcDatetime = Field(default_factory=utc_now)
    version: int = Field(default=1, ge=1)


class Approval(DomainModel):
    """An immutable record of a human decision on a recommendation."""

    id: str = Field(default_factory=lambda: new_id(IdPrefix.APPROVAL))
    recommendation_id: NonEmptyStr
    incident_id: NonEmptyStr
    decision: ApprovalDecision
    actor: ShortText
    actor_role: ActorRole
    comment: LongText = ""
    decided_at: UtcDatetime = Field(default_factory=utc_now)
