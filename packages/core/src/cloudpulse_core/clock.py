"""Time helpers. CloudPulse stores and compares timestamps in UTC only."""

from __future__ import annotations

from datetime import UTC, datetime


def utc_now() -> datetime:
    return datetime.now(UTC)


def ensure_utc(value: datetime) -> datetime:
    """Reject naive datetimes and normalise aware ones to UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("datetime must be timezone-aware")
    return value.astimezone(UTC)


def isoformat_z(value: datetime) -> str:
    """Fixed-width ISO-8601 UTC string, safe for lexicographic sorting."""
    return ensure_utc(value).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
