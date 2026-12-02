from cloudpulse_core.ids import IdPrefix, is_valid_id, new_id


def test_new_id_has_prefix_and_is_valid() -> None:
    value = new_id(IdPrefix.INCIDENT)
    assert value.startswith("inc_")
    assert len(value) == len("inc_") + 26
    assert is_valid_id(value, IdPrefix.INCIDENT)


def test_ids_sort_by_creation_time() -> None:
    earlier = new_id(IdPrefix.EVENT, timestamp_ms=1_700_000_000_000)
    later = new_id(IdPrefix.EVENT, timestamp_ms=1_700_000_000_001)
    assert earlier < later


def test_ids_are_unique() -> None:
    ids = {new_id(IdPrefix.EVENT, timestamp_ms=1) for _ in range(1000)}
    assert len(ids) == 1000


def test_is_valid_id_rejects_wrong_prefix_and_garbage() -> None:
    value = new_id(IdPrefix.INCIDENT)
    assert not is_valid_id(value, IdPrefix.EVENT)
    assert not is_valid_id("inc_not-a-ulid", IdPrefix.INCIDENT)
    assert not is_valid_id("inc", IdPrefix.INCIDENT)
