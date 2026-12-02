"""Health of each external integration (CloudWatch, Bedrock, Cost Explorer, ...)."""

from __future__ import annotations

from pydantic import Field

from cloudpulse_core.clock import utc_now
from cloudpulse_core.models.base import DomainModel, LongText, ShortText, UtcDatetime
from cloudpulse_core.models.enums import IntegrationState, OperatingMode


class IntegrationStatus(DomainModel):
    name: ShortText = Field(description="Integration identifier, e.g. 'dynamodb', 'bedrock'.")
    state: IntegrationState
    mode: OperatingMode
    message: LongText = ""
    latency_ms: int | None = Field(default=None, ge=0)
    last_checked_at: UtcDatetime = Field(default_factory=utc_now)
