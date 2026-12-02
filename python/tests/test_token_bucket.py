import pytest
from fakeredis import FakeAsyncRedis

from relay.ratelimit.token_bucket import TokenBucket


async def test_allows_burst_up_to_capacity_then_blocks(redis: FakeAsyncRedis) -> None:
    bucket = TokenBucket(redis)
    now = 1_000.0
    results = [await bucket.take("k", per_minute=5, now=now) for _ in range(6)]
    assert [r.allowed for r in results] == [True] * 5 + [False]
    assert results[4].remaining == 0
    # 5 per minute refills one token every 12 seconds.
    assert results[5].retry_after_s == 12


async def test_refills_over_time(redis: FakeAsyncRedis) -> None:
    bucket = TokenBucket(redis)
    for _ in range(5):
        await bucket.take("k", per_minute=5, now=1_000.0)
    assert not (await bucket.take("k", per_minute=5, now=1_011.0)).allowed
    assert (await bucket.take("k", per_minute=5, now=1_012.0)).allowed


async def test_refill_is_capped_at_capacity(redis: FakeAsyncRedis) -> None:
    bucket = TokenBucket(redis)
    await bucket.take("k", per_minute=3, now=0.0)
    later = await bucket.take("k", per_minute=3, now=10_000.0)
    assert later.remaining == 2


async def test_buckets_are_independent(redis: FakeAsyncRedis) -> None:
    bucket = TokenBucket(redis)
    assert (await bucket.take("a", per_minute=1, now=0.0)).allowed
    assert not (await bucket.take("a", per_minute=1, now=0.0)).allowed
    assert (await bucket.take("b", per_minute=1, now=0.0)).allowed


async def test_bucket_key_expires(redis: FakeAsyncRedis) -> None:
    await TokenBucket(redis).take("k", per_minute=60, now=0.0)
    ttl = await redis.ttl("ratelimit:k")
    assert 0 < ttl <= 61


async def test_rejects_non_positive_limit(redis: FakeAsyncRedis) -> None:
    with pytest.raises(ValueError):
        await TokenBucket(redis).take("k", per_minute=0)
