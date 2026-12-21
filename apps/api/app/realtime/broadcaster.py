import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import redis.asyncio as redis


class RedisBroadcaster:
    """Fan-out over Redis pub/sub: a worker publishes once, and every API task holding a
    WebSocket for that incident receives it. API tasks stay stateless."""

    def __init__(self, client: redis.Redis) -> None:
        self._r = client

    @staticmethod
    def channel(incident_id: uuid.UUID | str) -> str:
        return f"incident:{incident_id}"

    async def publish(self, incident_id: uuid.UUID | str, message: dict[str, Any]) -> int:
        return int(await self._r.publish(self.channel(incident_id), json.dumps(message, default=str)))

    @asynccontextmanager
    async def subscribe(self, incident_id: uuid.UUID | str) -> AsyncIterator[AsyncIterator[str]]:
        pubsub = self._r.pubsub()
        await pubsub.subscribe(self.channel(incident_id))  # subscribed before we yield

        async def messages() -> AsyncIterator[str]:
            while True:
                m = await pubsub.get_message(ignore_subscribe_messages=True, timeout=1.0)
                if m is not None:
                    data = m["data"]
                    yield data.decode() if isinstance(data, bytes) else data

        try:
            yield messages()
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()
