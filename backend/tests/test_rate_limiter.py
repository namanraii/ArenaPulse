import pytest

from app.utils import security
from app.utils.security import RateLimiter


@pytest.mark.asyncio
async def test_rate_limiter_in_memory():
    # Capacity 2, refill 1.0 (so window is 2 seconds)
    limiter = RateLimiter(key_prefix="test", capacity=2, refill_rate=1.0)

    # First request should pass
    assert limiter._is_allowed_in_memory("user1") is True
    # Second request should pass
    assert limiter._is_allowed_in_memory("user1") is True
    # Third request should fail (limit reached)
    assert limiter._is_allowed_in_memory("user1") is False

    # Different user should pass
    assert limiter._is_allowed_in_memory("user2") is True


class _FakeSortedSetRedis:
    """Minimal in-process stand-in for the Redis sorted-set calls RateLimiter uses."""

    def __init__(self, now: float) -> None:
        self.now = now
        self.zsets: dict[str, dict[str, float]] = {}

    async def time(self) -> list[int]:
        seconds = int(self.now)
        return [seconds, int(round((self.now - seconds) * 1_000_000))]

    async def zremrangebyscore(self, key: str, low: float, high: float) -> int:
        zset = self.zsets.get(key, {})
        stale = [member for member, score in zset.items() if low <= score <= high]
        for member in stale:
            del zset[member]
        return len(stale)

    async def zcard(self, key: str) -> int:
        return len(self.zsets.get(key, {}))

    async def zadd(self, key: str, mapping: dict[str, float]) -> int:
        zset = self.zsets.setdefault(key, {})
        added = sum(1 for member in mapping if member not in zset)
        zset.update(mapping)
        return added

    async def expire(self, key: str, seconds: int) -> bool:
        return True


@pytest.mark.asyncio
async def test_rate_limiter_redis_counts_requests_with_same_timestamp(monkeypatch):
    """Requests landing on the same Redis TIME value must each count toward the limit."""
    fake = _FakeSortedSetRedis(now=1_700_000_000.5)

    async def fake_get_redis():
        return fake

    monkeypatch.setattr(security, "get_redis", fake_get_redis)
    limiter = RateLimiter(key_prefix="test", capacity=2, refill_rate=1.0)

    assert await limiter.is_allowed("user1") is True
    assert await limiter.is_allowed("user1") is True
    assert await limiter.is_allowed("user1") is False
    assert await limiter.is_allowed("user2") is True


@pytest.mark.asyncio
async def test_rate_limiter_redis_window_expires(monkeypatch):
    fake = _FakeSortedSetRedis(now=1_700_000_000.0)

    async def fake_get_redis():
        return fake

    monkeypatch.setattr(security, "get_redis", fake_get_redis)
    limiter = RateLimiter(key_prefix="test", capacity=1, refill_rate=1.0)

    assert await limiter.is_allowed("user1") is True
    fake.now += 0.5
    assert await limiter.is_allowed("user1") is False
    fake.now += 1.0  # first request is now outside the 1-second window
    assert await limiter.is_allowed("user1") is True
