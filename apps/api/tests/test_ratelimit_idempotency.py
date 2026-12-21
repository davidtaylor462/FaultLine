import asyncio

from app.services.idempotency import IdempotencyStore
from app.services.ratelimit import TokenBucket


async def test_bucket_allows_burst_then_rejects_then_refills(fake_redis) -> None:
    b = TokenBucket(fake_redis, capacity=3, refill_per_sec=20)
    results = [await b.acquire("ip1") for _ in range(4)]
    assert [r[0] for r in results] == [True, True, True, False]
    assert 0 < results[3][1] <= 0.1  # ~1 token / 20 per sec
    await asyncio.sleep(0.12)
    assert (await b.acquire("ip1"))[0] is True


async def test_bucket_is_per_identity(fake_redis) -> None:
    b = TokenBucket(fake_redis, capacity=1, refill_per_sec=0.001)
    assert (await b.acquire("a"))[0] and (await b.acquire("b"))[0]
    assert not (await b.acquire("a"))[0]


async def test_idempotency_claim_once_and_release(fake_redis) -> None:
    s = IdempotencyStore(fake_redis, ttl_seconds=60)
    assert await s.claim("ingest", "key-12345") is True
    assert await s.claim("ingest", "key-12345") is False
    assert await s.claim("other", "key-12345") is True  # scoped
    await s.release("ingest", "key-12345")
    assert await s.claim("ingest", "key-12345") is True
    assert 0 < await fake_redis.ttl("idem:ingest:key-12345") <= 60
