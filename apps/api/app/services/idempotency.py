import redis.asyncio as redis


class IdempotencyStore:
    """`SET key NX EX ttl`: the first caller to claim a key wins; replays see it as taken."""

    def __init__(self, client: redis.Redis, ttl_seconds: int) -> None:
        self._r, self._ttl = client, ttl_seconds

    @staticmethod
    def _k(scope: str, key: str) -> str:
        return f"idem:{scope}:{key}"

    async def claim(self, scope: str, key: str) -> bool:
        return bool(await self._r.set(self._k(scope, key), "1", nx=True, ex=self._ttl))

    async def release(self, scope: str, key: str) -> None:
        """Free the key when the work failed, so the client's retry isn't swallowed."""
        await self._r.delete(self._k(scope, key))
