import uuid

import pytest
from adp_core.ids import uuid7


def test_uuid7_version_variant_and_timestamp() -> None:
    u = uuid7(1_700_000_000_123)
    assert u.version == 7
    assert u.variant == uuid.RFC_4122
    assert u.int >> 80 == 1_700_000_000_123


def test_uuid7_time_ordered_and_unique() -> None:
    a = uuid7(1000)
    b = uuid7(1001)
    assert a < b
    assert len({uuid7() for _ in range(1000)}) == 1000


def test_uuid7_rejects_out_of_range() -> None:
    with pytest.raises(ValueError):
        uuid7(1 << 48)
