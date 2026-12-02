import pytest

from cloudpulse_storage import InvalidCursorError, PageRequest
from cloudpulse_storage.pagination import decode_cursor, encode_cursor


def test_cursor_round_trip() -> None:
    key = "2026-12-01T10:00:00.000000Z#inc_01J"
    assert decode_cursor(encode_cursor(key)) == key


@pytest.mark.parametrize("bad", ["", "not base64!!", "eyJ4IjoxfQ", "bnVsbA"])
def test_invalid_cursors_are_rejected(bad: str) -> None:
    with pytest.raises(InvalidCursorError):
        decode_cursor(bad)


@pytest.mark.parametrize("limit", [0, 101])
def test_page_limit_bounds(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        PageRequest(limit=limit)
