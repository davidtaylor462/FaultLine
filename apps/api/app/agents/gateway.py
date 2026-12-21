"""Production LLM gateway: semantic cache -> rate limit -> circuit-broken provider chain ->
deterministic fallback, with every call traced (OTel span + LlmTraceData callback)."""

import asyncio
import hashlib
import json
import logging
import math
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Protocol

import redis.asyncio as redis
from opentelemetry import trace

from app.services.ratelimit import TokenBucket

log = logging.getLogger(__name__)
tracer = trace.get_tracer("faultline.llm_gateway")


# ---- types ------------------------------------------------------------------------------------
@dataclass
class LlmRequest:
    system: str
    prompt: str
    cache_scope: str = ""  # cache entries only match within the same scope (e.g. same evidence set)
    metadata: dict[str, Any] = field(default_factory=dict)  # never sent to a provider
    max_tokens: int = 1500
    use_cache: bool = True


@dataclass
class ProviderResult:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    ttft_ms: int | None = None


class ProviderError(Exception):
    pass


class ProviderRateLimited(ProviderError):
    pass


class Provider(Protocol):
    name: str
    model: str

    async def complete(self, req: LlmRequest) -> ProviderResult: ...


@dataclass
class LlmTraceData:
    provider: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    latency_ms: int
    ttft_ms: int | None
    cache_hit: bool
    fallback_used: bool
    error: str | None
    trace_id: str | None
    span_id: str | None


@dataclass
class LlmResult:
    text: str
    trace: LlmTraceData

    @property
    def cache_hit(self) -> bool:
        return self.trace.cache_hit

    @property
    def fallback_used(self) -> bool:
        return self.trace.fallback_used


OnTrace = Callable[[LlmTraceData], Awaitable[None] | None]
Fallback = Callable[[LlmRequest], str]


# ---- circuit breaker ---------------------------------------------------------------------------
class CircuitBreaker:
    """closed -> (N consecutive failures) -> open -> (after recovery) -> half-open, which lets a
    single probe through; probe success closes it, failure re-opens it."""

    def __init__(self, failure_threshold: int = 3, recovery_seconds: float = 30.0,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.failure_threshold, self.recovery_seconds, self._clock = failure_threshold, recovery_seconds, clock
        self.failures = 0
        self._opened_at: float | None = None
        self._probing = False

    @property
    def state(self) -> str:
        if self._opened_at is None:
            return "closed"
        return "half_open" if self._clock() - self._opened_at >= self.recovery_seconds else "open"

    def allow(self) -> bool:
        s = self.state
        if s == "closed":
            return True
        if s == "half_open" and not self._probing:
            self._probing = True
            return True
        return False

    def record_success(self) -> None:
        self.failures, self._opened_at, self._probing = 0, None, False

    def record_failure(self) -> None:
        self.failures += 1
        was_probe, self._probing = self._probing, False
        if was_probe or self.failures >= self.failure_threshold:
            self._opened_at = self._clock()


# ---- semantic cache ----------------------------------------------------------------------------
def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b, strict=False))
    na, nb = math.sqrt(sum(x * x for x in a)), math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


class SemanticCache:
    """Redis-backed. A hit needs cosine(prompt, cached prompt) > threshold *within a namespace*
    (system prompt + models + cache_scope). Lookup is a bounded linear scan (<= max_entries)."""

    def __init__(self, client: redis.Redis, threshold: float = 0.94, ttl_seconds: int = 3600,
                 max_entries: int = 100) -> None:
        self._r, self.threshold, self._ttl, self._max = client, threshold, ttl_seconds, max_entries

    async def lookup(self, ns: str, vec: list[float]) -> dict[str, Any] | None:
        raw = await self._r.hgetall(f"semcache:{ns}")
        best, best_sim = None, self.threshold
        for blob in raw.values():
            entry = json.loads(blob)
            sim = cosine(vec, entry["e"])
            if sim > best_sim:
                best, best_sim = entry, sim
        return best

    async def store(self, ns: str, vec: list[float], text: str, model: str,
                    prompt_tokens: int, completion_tokens: int) -> None:
        key = f"semcache:{ns}"
        entry = {"e": [round(x, 5) for x in vec], "t": text, "m": model,
                 "pt": prompt_tokens, "ct": completion_tokens, "ts": time.time()}
        await self._r.hset(key, hashlib.sha256(text.encode()).hexdigest()[:16], json.dumps(entry))
        await self._r.expire(key, self._ttl)
        if await self._r.hlen(key) > self._max:
            entries = {k: json.loads(v)["ts"] for k, v in (await self._r.hgetall(key)).items()}
            await self._r.hdel(key, min(entries, key=entries.__getitem__))


# ---- gateway -----------------------------------------------------------------------------------
class LlmGateway:
    def __init__(
        self,
        providers: list[Provider],
        *,
        fallback: Fallback,
        embedder: Callable[[str], list[float]],
        cache: SemanticCache | None = None,
        limiter: TokenBucket | None = None,
        timeout_seconds: float = 30.0,
        prices_per_mtok: dict[str, tuple[float, float]] | None = None,
        breaker_factory: Callable[[], CircuitBreaker] = CircuitBreaker,
    ) -> None:
        self.providers, self._fallback, self._embed = providers, fallback, embedder
        self._cache, self._limiter, self._timeout = cache, limiter, timeout_seconds
        self._prices = prices_per_mtok or {}  # model -> ($/Mtok input, $/Mtok output); unset = 0
        self.breakers = {p.name: breaker_factory() for p in providers}

    def embed(self, text: str) -> list[float]:
        return self._embed(text)

    def _cost(self, model: str, pt: int, ct: int) -> float:
        pin, pout = self._prices.get(model, (0.0, 0.0))
        return (pt * pin + ct * pout) / 1_000_000

    def _namespace(self, req: LlmRequest) -> str:
        models = ",".join(p.model for p in self.providers)
        return hashlib.sha256(f"{req.system}|{req.cache_scope}|{models}".encode()).hexdigest()[:24]

    async def complete(self, req: LlmRequest, *, on_trace: OnTrace | None = None) -> LlmResult:
        with tracer.start_as_current_span("llm.complete") as span:
            started = time.perf_counter()
            text = provider = model = None
            pt = ct = 0
            ttft: int | None = None
            cache_hit = fallback_used = False
            errors: list[str] = []
            vec: list[float] | None = None
            ns = self._namespace(req)

            if self._cache and req.use_cache:
                try:
                    vec = self._embed(req.prompt)
                    hit = await self._cache.lookup(ns, vec)
                    if hit:
                        text, model, provider, cache_hit = hit["t"], hit["m"], "semantic-cache", True
                except Exception:  # a cache outage must never fail the request
                    log.exception("semantic cache lookup failed")

            if text is None:
                for i, p in enumerate(self.providers):
                    if not self.breakers[p.name].allow():
                        errors.append(f"{p.name}: circuit open")
                        continue
                    try:
                        if self._limiter:
                            ok, _ = await self._limiter.acquire(f"llm:{p.name}")
                            if not ok:
                                raise ProviderRateLimited("local token bucket empty")
                        res = await asyncio.wait_for(p.complete(req), self._timeout)
                    except (ProviderError, TimeoutError) as e:
                        self.breakers[p.name].record_failure()
                        errors.append(f"{p.name}: {type(e).__name__}")
                        continue
                    self.breakers[p.name].record_success()
                    text, provider, model = res.text, p.name, p.model
                    pt, ct, ttft = res.prompt_tokens, res.completion_tokens, res.ttft_ms
                    fallback_used = i > 0
                    if self._cache and req.use_cache and vec is not None:
                        try:
                            await self._cache.store(ns, vec, text, model, pt, ct)
                        except Exception:
                            log.exception("semantic cache store failed")
                    break

            if text is None:  # every provider failed or is open: deterministic rule-based answer
                text, provider, model, fallback_used = self._fallback(req), "rules", "rule-based", True

            ctx = span.get_span_context()
            data = LlmTraceData(
                provider=provider or "", model=model or "", prompt_tokens=pt, completion_tokens=ct,
                cost_usd=self._cost(model or "", pt, ct), latency_ms=int((time.perf_counter() - started) * 1000),
                ttft_ms=ttft, cache_hit=cache_hit, fallback_used=fallback_used,
                error="; ".join(errors) or None,
                trace_id=format(ctx.trace_id, "032x") if ctx.is_valid else None,
                span_id=format(ctx.span_id, "016x") if ctx.is_valid else None,
            )
            span.set_attributes({
                "llm.provider": data.provider, "llm.model": data.model, "llm.cache_hit": cache_hit,
                "llm.fallback_used": fallback_used, "llm.prompt_tokens": pt, "llm.completion_tokens": ct,
                "llm.cost_usd": data.cost_usd, "llm.latency_ms": data.latency_ms,
            })
            if on_trace:
                maybe = on_trace(data)
                if asyncio.iscoroutine(maybe):
                    await maybe
            return LlmResult(text=text, trace=data)
