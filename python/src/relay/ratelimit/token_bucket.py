"""Per-key token bucket in Redis, updated atomically by a Lua script.

The bucket holds up to ``capacity`` tokens and refills at ``capacity / 60`` tokens per
second, so ``capacity`` is both the per-minute limit and the allowed burst.
"""

import math
import time
from dataclasses import dataclass

from redis.asyncio import Redis

# KEYS[1] bucket key. ARGV: capacity, refill_per_s, now_s, cost.
# Returns {allowed (0/1), tokens_left (string), retry_after_s (string)}.
_LUA = """
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local now = tonumber(ARGV[3])
local cost = tonumber(ARGV[4])

local state = redis.call('HMGET', KEYS[1], 'tokens', 'ts')
local tokens = tonumber(state[1])
local ts = tonumber(state[2])
if tokens == nil then
  tokens = capacity
  ts = now
end

local elapsed = math.max(0, now - ts)
tokens = math.min(capacity, tokens + elapsed * rate)

local allowed = 0
local retry_after = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry_after = (cost - tokens) / rate
end

redis.call('HSET', KEYS[1], 'tokens', tokens, 'ts', now)
redis.call('EXPIRE', KEYS[1], math.ceil(capacity / rate) + 1)
return {allowed, tostring(tokens), tostring(retry_after)}
"""


@dataclass(frozen=True, slots=True)
class BucketResult:
    allowed: bool
    remaining: int
    retry_after_s: int


class TokenBucket:
    def __init__(self, redis: Redis) -> None:
        self._redis = redis
        self._script = redis.register_script(_LUA)

    async def take(
        self, key: str, per_minute: int, *, cost: int = 1, now: float | None = None
    ) -> BucketResult:
        if per_minute <= 0:
            raise ValueError("per_minute must be positive")
        now_s = time.time() if now is None else now
        allowed, tokens, retry_after = await self._script(
            keys=[f"ratelimit:{key}"], args=[per_minute, per_minute / 60, now_s, cost]
        )
        return BucketResult(
            allowed=bool(int(allowed)),
            remaining=math.floor(float(tokens)),
            retry_after_s=math.ceil(float(retry_after)),
        )
