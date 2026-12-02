"""Backend-agnostic cursor pagination.

A cursor is an opaque, URL-safe token encoding the sort key of the last item
returned. Both backends order items by the same sort key, so cursors behave the
same regardless of storage.
"""

from __future__ import annotations

import base64
import binascii
import json
from dataclasses import dataclass, field

from cloudpulse_storage.errors import InvalidCursorError

MAX_PAGE_SIZE = 100
DEFAULT_PAGE_SIZE = 25


@dataclass(frozen=True, slots=True)
class PageRequest:
    limit: int = DEFAULT_PAGE_SIZE
    cursor: str | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.limit <= MAX_PAGE_SIZE:
            raise ValueError(f"limit must be between 1 and {MAX_PAGE_SIZE}")


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None = None
    extra: dict[str, object] = field(default_factory=dict)


def encode_cursor(sort_key: str) -> str:
    raw = json.dumps({"k": sort_key}, separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str) -> str:
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.urlsafe_b64decode(padded.encode()))
        key = payload["k"]
    except (binascii.Error, ValueError, KeyError, TypeError) as exc:
        raise InvalidCursorError() from exc
    if not isinstance(key, str) or not key:
        raise InvalidCursorError()
    return key
