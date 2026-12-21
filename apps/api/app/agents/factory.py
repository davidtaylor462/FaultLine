import json
from functools import lru_cache

from app.agents.gateway import LlmGateway, LlmRequest, Provider, SemanticCache
from app.agents.hypothesis import rule_based_hypothesis
from app.agents.providers import AnthropicProvider
from app.agents.remediation import LoggingExecutor, RemediationExecutor, WebhookExecutor
from app.core.config import get_settings
from app.core.redis import get_redis
from app.services.embeddings import hash_embedding
from app.services.ratelimit import TokenBucket


def _rules(req: LlmRequest) -> str:
    return json.dumps(rule_based_hypothesis(req.metadata["context"]))


@lru_cache
def get_gateway() -> LlmGateway:
    """Primary -> secondary model -> deterministic rules. With no API key configured the chain
    is empty and every synthesis uses the rule-based path, so the demo runs offline."""
    s = get_settings()
    providers: list[Provider] = []
    if s.anthropic_api_key:
        providers = [AnthropicProvider(s.anthropic_api_key, s.primary_model),
                     AnthropicProvider(s.anthropic_api_key, s.fallback_model)]
    r = get_redis()
    return LlmGateway(
        providers, fallback=_rules, embedder=hash_embedding,
        cache=SemanticCache(r, threshold=s.semantic_cache_threshold),
        limiter=TokenBucket(r, s.llm_ratelimit_capacity, s.llm_ratelimit_refill_per_sec),
        timeout_seconds=s.llm_timeout_seconds,
    )


@lru_cache
def get_executor() -> RemediationExecutor:
    url = get_settings().rollback_webhook_url
    return WebhookExecutor(url) if url else LoggingExecutor()
