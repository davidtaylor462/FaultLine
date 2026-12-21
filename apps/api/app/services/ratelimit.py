
import redis.asyncio as redis

# Atomic token bucket. State lives in one Redis hash so every API task shares the same budget.
# Uses Redis server TIME so API clock skew can't mint tokens.
_LUA = """
local key, capacity, rate, cost = KEYS[1], tonumber(ARGV[1]), tonumber(ARGV[2]), tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local s = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(s[1]) or capacity
local ts = tonumber(s[2]) or now
tokens = math.min(capacity, tokens + math.max(0, now - ts) * rate)
local allowed = 0
local retry = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry = (cost - tokens) / rate
end
redis.call('HSET', key, 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', key, math.ceil(capacity / rate) + 1)
return {allowed, tostring(retry)}
"""


class TokenBucket:
    def __init__(self, client: redis.Redis, capacity: int, refill_per_sec: float) -> None:
        self._r, self._capacity, self._rate = client, capacity, refill_per_sec

    async def acquire(self, identity: str, cost: int = 1) -> tuple[bool, float]:
        """Returns (allowed, retry_after_seconds)."""
        allowed, retry = await self._r.eval(  # type: ignore[misc]
            _LUA, 1, f"rl:{identity}", self._capacity, self._rate, cost
        )
        return bool(int(allowed)), float(retry)


