"""Cost records and cost anomalies. Money is always Decimal, never float."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Annotated

from pydantic import Field, computed_field, model_validator

from cloudpulse_core.clock import utc_now
from cloudpulse_core.ids import IdPrefix, new_id
from cloudpulse_core.models.base import DomainModel, LongText, ShortText, UtcDatetime
from cloudpulse_core.models.enums import (
    CostAnomalySource,
    CostAnomalyStatus,
    DataOrigin,
    Environment,
)

Money = Annotated[Decimal, Field(max_digits=14, decimal_places=4)]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]


class CostRecord(DomainModel):
    """Unblended cost for one service (and optionally environment) on one day."""

    day: date
    service: ShortText
    environment: Environment | None = None
    amount: Money = Field(ge=0)
    currency: Currency = "USD"
    origin: DataOrigin


class CostAnomaly(DomainModel):
    id: str = Field(default_factory=lambda: new_id(IdPrefix.COST_ANOMALY))
    source: CostAnomalySource
    service: ShortText
    environment: Environment | None = None
    period_start: date
    period_end: date
    expected_amount: Money = Field(ge=0)
    actual_amount: Money = Field(ge=0)
    currency: Currency = "USD"
    root_causes: list[LongText] = Field(
        default_factory=list, description="Causes as reported by the source; never invented."
    )
    status: CostAnomalyStatus = CostAnomalyStatus.OPEN
    detected_at: UtcDatetime = Field(default_factory=utc_now)
    origin: DataOrigin

    @computed_field  # type: ignore[prop-decorator]
    @property
    def impact_amount(self) -> Decimal:
        return self.actual_amount - self.expected_amount

    @model_validator(mode="after")
    def _check_period(self) -> CostAnomaly:
        if self.period_end < self.period_start:
            raise ValueError("period_end cannot be before period_start")
        return self
