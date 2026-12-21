from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from functools import lru_cache

import boto3
from fastapi import Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.redis import get_redis
from app.realtime.broadcaster import RedisBroadcaster
from app.services.idempotency import IdempotencyStore
from app.services.queue import Publisher, SqsPublisher
from app.services.ratelimit import TokenBucket


@lru_cache
def get_publisher() -> Publisher:
    s = get_settings()
    return SqsPublisher(boto3.client("sqs", region_name=s.aws_region, endpoint_url=s.aws_endpoint_url))


def get_bucket(r: Redis = Depends(get_redis)) -> TokenBucket:
    s = get_settings()
    return TokenBucket(r, s.ratelimit_capacity, s.ratelimit_refill_per_sec)


def get_idempotency(r: Redis = Depends(get_redis)) -> IdempotencyStore:
    return IdempotencyStore(r, get_settings().idempotency_ttl_seconds)


def get_broadcaster(r: Redis = Depends(get_redis)) -> RedisBroadcaster:
    return RedisBroadcaster(r)


def client_identity(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for")
    return fwd.split(",")[0].strip() if fwd else (request.client.host if request.client else "unknown")


SessionFactory = Callable[[], AbstractAsyncContextManager[AsyncSession]]


def get_session_factory() -> SessionFactory:
    from app.db.session import SessionLocal

    @asynccontextmanager
    async def factory() -> AsyncIterator[AsyncSession]:
        async with SessionLocal() as s:
            yield s

    return factory
