"""Base model configuration shared by all domain models."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, Field

from cloudpulse_core.clock import ensure_utc

UtcDatetime = Annotated[datetime, AfterValidator(ensure_utc)]
"""Timezone-aware datetime, normalised to UTC. Naive datetimes are rejected."""

NonEmptyStr = Annotated[str, Field(min_length=1, max_length=512)]
ShortText = Annotated[str, Field(min_length=1, max_length=200)]
LongText = Annotated[str, Field(max_length=10_000)]


class DomainModel(BaseModel):
    """Strict, immutable-by-convention base: unknown fields are rejected."""

    model_config = ConfigDict(
        extra="forbid",
        validate_assignment=True,
        str_strip_whitespace=True,
        use_enum_values=False,
    )
