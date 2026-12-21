import asyncio

from app.agents.gateway import (
    CircuitBreaker,
    LlmGateway,
    LlmRequest,
    ProviderError,
    ProviderRateLimited,
    ProviderResult,
    SemanticCache,
)
from app.services.embeddings import hash_embedding
from app.services.ratelimit import TokenBucket


class Fake:
    def __init__(self, name: str, *, behavior="ok", text="answer") -> None:
        self.name, self.model, self.behavior, self.text, self.calls = name, f"{name}-model", behavior, text, 0

    async def complete(self, req: LlmRequest) -> ProviderResult:
        self.calls += 1
        if self.behavior == "timeout":
            await asyncio.sleep(1)
        if self.behavior == "429":
            raise ProviderRateLimited("429")
        if self.behavior == "error":
            raise ProviderError("500")
        return ProviderResult(self.text, prompt_tokens=100, completion_tokens=20)


def gw(providers, fake_redis=None, **kw) -> LlmGateway:
    cache = SemanticCache(fake_redis, threshold=0.94) if fake_redis is not None else None
    return LlmGateway(providers, fallback=lambda r: "RULES", embedder=hash_embedding, cache=cache,
                      timeout_seconds=0.05, **kw)


BASE = "postgres connection pool exhaustion after orders-api deploy caused checkout gateway timeouts and rising latency"
REQ = LlmRequest(system="sys", prompt=BASE)


async def test_records_tokens_cost_latency_and_calls_on_trace() -> None:
    seen = []
    g = gw([Fake("p")], prices_per_mtok={"p-model": (3.0, 15.0)})
    r = await g.complete(REQ, on_trace=seen.append)
    t = r.trace
    assert (t.provider, t.model, t.prompt_tokens, t.completion_tokens) == ("p", "p-model", 100, 20)
    assert abs(t.cost_usd - (100 * 3 + 20 * 15) / 1e6) < 1e-12
    assert t.latency_ms >= 0 and not t.cache_hit and not t.fallback_used and seen == [t]


async def test_semantic_cache_hits_on_near_duplicate_and_skips_provider(fake_redis) -> None:
    p = Fake("p")
    g = gw([p], fake_redis)
    first = await g.complete(REQ)
    near = LlmRequest(system="sys", prompt=BASE + " today")
    second = await g.complete(near)
    assert not first.cache_hit and second.cache_hit and second.text == first.text
    assert p.calls == 1 and second.trace.prompt_tokens == 0 and second.trace.provider == "semantic-cache"
    unrelated = await g.complete(LlmRequest(system="sys", prompt="tls certificate expired on ingress"))
    assert not unrelated.cache_hit and p.calls == 2


async def test_cache_is_isolated_by_scope_and_system(fake_redis) -> None:
    p = Fake("p")
    g = gw([p], fake_redis)
    await g.complete(LlmRequest(system="s", prompt=REQ.prompt, cache_scope="incident-A"))
    other = await g.complete(LlmRequest(system="s", prompt=REQ.prompt, cache_scope="incident-B"))
    assert not other.cache_hit and p.calls == 2
    bypass = await g.complete(LlmRequest(system="s", prompt=REQ.prompt, cache_scope="incident-B", use_cache=False))
    assert not bypass.cache_hit and p.calls == 3


async def test_falls_back_to_secondary_on_timeout_and_429() -> None:
    for behavior in ("timeout", "429", "error"):
        primary, secondary = Fake("primary", behavior=behavior), Fake("secondary", text="from-secondary")
        r = await gw([primary, secondary]).complete(REQ)
        assert r.text == "from-secondary" and r.fallback_used and r.trace.model == "secondary-model"
        assert "primary" in (r.trace.error or "")


async def test_all_providers_failing_yields_deterministic_rule_answer() -> None:
    r = await gw([Fake("a", behavior="error"), Fake("b", behavior="429")]).complete(REQ)
    assert r.text == "RULES" and r.fallback_used and r.trace.provider == "rules"
    assert (await gw([]).complete(REQ)).text == "RULES"  # no providers configured at all


async def test_circuit_opens_then_half_open_probe_recovers() -> None:
    now = [0.0]
    flaky = Fake("flaky", behavior="error")
    g = gw([flaky], breaker_factory=lambda: CircuitBreaker(3, 30, clock=lambda: now[0]))
    for _ in range(3):
        await g.complete(REQ)
    assert flaky.calls == 3 and g.breakers["flaky"].state == "open"
    r = await g.complete(REQ)  # open: provider not even called
    assert flaky.calls == 3 and "circuit open" in r.trace.error
    now[0] = 31.0
    assert g.breakers["flaky"].state == "half_open"
    flaky.behavior = "ok"
    assert (await g.complete(REQ)).text == "answer" and g.breakers["flaky"].state == "closed"


async def test_failed_probe_reopens_circuit() -> None:
    now = [0.0]
    p = Fake("p", behavior="error")
    g = gw([p], breaker_factory=lambda: CircuitBreaker(1, 10, clock=lambda: now[0]))
    await g.complete(REQ)
    now[0] = 11.0
    await g.complete(REQ)  # probe fails
    assert g.breakers["p"].state == "open" and p.calls == 2


async def test_outbound_rate_limit_routes_to_next_provider(fake_redis) -> None:
    primary, secondary = Fake("primary"), Fake("secondary", text="s")
    g = gw([primary, secondary], limiter=TokenBucket(fake_redis, capacity=1, refill_per_sec=0.001))
    first = await g.complete(LlmRequest(system="s", prompt="one"))
    second = await g.complete(LlmRequest(system="s", prompt="two"))
    assert first.trace.provider == "primary" and second.trace.provider == "secondary"
