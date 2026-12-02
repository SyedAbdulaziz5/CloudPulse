"""Stable, sortable identifiers.

IDs are ULIDs (48-bit millisecond timestamp + 80 bits of randomness, Crockford
base32) with a short entity prefix, e.g. ``inc_01JE8Z3V6Q4K2N0B7W5X9Y1C2D``.
They sort by creation time, which keeps DynamoDB sort keys and log output in
chronological order, and the prefix makes an ID's type obvious when debugging.
"""

from __future__ import annotations

import hashlib
import secrets
import time
from enum import StrEnum

_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
_ULID_LEN = 26


class IdPrefix(StrEnum):
    RESOURCE = "res"
    EVENT = "evt"
    INCIDENT = "inc"
    INCIDENT_EVENT = "ine"
    INVESTIGATION = "inv"
    TOOL_EXECUTION = "tex"
    EVIDENCE = "evd"
    RECOMMENDATION = "rec"
    APPROVAL = "apr"
    COST_ANOMALY = "can"


def _ulid(timestamp_ms: int | None = None) -> str:
    ts = int(time.time() * 1000) if timestamp_ms is None else timestamp_ms
    if not 0 <= ts < 2**48:
        raise ValueError("timestamp out of ULID range")
    return _encode((ts << 80) | secrets.randbits(80))


def _encode(value: int) -> str:
    chars = []
    for _ in range(_ULID_LEN):
        chars.append(_CROCKFORD[value & 0x1F])
        value >>= 5
    return "".join(reversed(chars))


def new_id(prefix: IdPrefix, timestamp_ms: int | None = None) -> str:
    """Return a new prefixed ULID, e.g. ``inc_01JE8Z...``."""
    return f"{prefix.value}_{_ulid(timestamp_ms)}"


def stable_id(prefix: IdPrefix, key: str) -> str:
    """Return the same ID every time for ``key`` (e.g. an ARN).

    Used for things CloudPulse observes rather than creates. Same format as
    ``new_id`` but hash-based, so these IDs do not sort by time.
    """
    value = int.from_bytes(hashlib.sha256(key.encode()).digest()[:16])
    return f"{prefix.value}_{_encode(value)}"


def is_valid_id(value: str, prefix: IdPrefix) -> bool:
    head, sep, body = value.partition("_")
    return (
        sep == "_"
        and head == prefix.value
        and len(body) == _ULID_LEN
        and all(c in _CROCKFORD for c in body)
    )
