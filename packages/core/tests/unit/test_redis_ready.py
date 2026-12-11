from typing import Any

import pytest
from adp_core.redis import redis_readiness_check


class _FakeRedis:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.pinged = 0
        self.closed = False

    async def ping(self) -> bool:
        self.pinged += 1
        if self.fail:
            raise ConnectionError("down")
        return True

    async def aclose(self) -> None:
        self.closed = True


async def test_redis_readiness_check_pings_and_closes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRedis()
    seen: dict[str, Any] = {}

    def from_url(url: str, **kwargs: Any) -> _FakeRedis:
        seen["url"] = url
        return fake

    monkeypatch.setattr("adp_core.redis.Redis.from_url", from_url)
    check = redis_readiness_check("redis://example:6379/0")
    assert check.name == "redis"
    await check.check()
    assert fake.pinged == 1
    assert fake.closed
    assert seen["url"] == "redis://example:6379/0"


async def test_redis_readiness_check_raises_when_down(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = _FakeRedis(fail=True)
    monkeypatch.setattr("adp_core.redis.Redis.from_url", lambda url, **kw: fake)
    with pytest.raises(ConnectionError):
        await redis_readiness_check("redis://x:1/0").check()
    assert fake.closed
