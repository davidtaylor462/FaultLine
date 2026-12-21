import json
from contextlib import asynccontextmanager

from app.agents.factory import _rules
from app.agents.gateway import LlmGateway, LlmRequest, ProviderResult, SemanticCache
from app.agents.hypothesis import rule_based_hypothesis
from app.services.embeddings import hash_embedding


class ScriptedProvider:
    """name/model are fixed; `mode` controls what each call returns."""

    def __init__(self, modes: list[str]) -> None:
        self.name, self.model, self.modes, self.calls = "scripted", "scripted-model", list(modes), 0

    async def complete(self, req: LlmRequest) -> ProviderResult:
        mode = self.modes[min(self.calls, len(self.modes) - 1)]
        self.calls += 1
        good = rule_based_hypothesis(req.metadata["context"])
        good["source"] = "llm"
        if mode == "bad_ids":
            good["claims"] = [{"text": "made up", "event_ids": ["00000000-0000-0000-0000-000000000000"], "chunk_ids": []}]
        elif mode == "bad_sha":
            good["remediation"]["bad_sha"] = "deadbeef"
        elif mode == "no_cites":
            good["claims"] = [{"text": "trust me", "event_ids": [], "chunk_ids": []}]
        return ProviderResult(f"```json\n{json.dumps(good)}\n```", prompt_tokens=500, completion_tokens=120)


def make_gateway(fake_redis, providers=()) -> LlmGateway:
    return LlmGateway(list(providers), fallback=_rules, embedder=hash_embedding,
                      cache=SemanticCache(fake_redis), timeout_seconds=5)


def session_factory(session):
    @asynccontextmanager
    async def factory():
        yield session

    return factory
