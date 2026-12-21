import httpx

from app.agents.gateway import LlmRequest, ProviderError, ProviderRateLimited, ProviderResult


class AnthropicProvider:
    """Thin Messages API client. Maps HTTP failures onto the gateway's error taxonomy so the
    circuit breaker and fallback routing treat 429/5xx/timeouts uniformly."""

    def __init__(self, api_key: str, model: str, base_url: str = "https://api.anthropic.com",
                 client: httpx.AsyncClient | None = None) -> None:
        self.name, self.model = f"anthropic:{model}", model
        self._key, self._base = api_key, base_url
        self._client = client or httpx.AsyncClient(timeout=60)

    async def complete(self, req: LlmRequest) -> ProviderResult:
        try:
            r = await self._client.post(
                f"{self._base}/v1/messages",
                headers={"x-api-key": self._key, "anthropic-version": "2023-06-01"},
                json={"model": self.model, "max_tokens": req.max_tokens, "system": req.system,
                      "messages": [{"role": "user", "content": req.prompt}]},
            )
        except httpx.TimeoutException as e:
            raise TimeoutError(str(e)) from e
        except httpx.HTTPError as e:
            raise ProviderError(str(e)) from e
        if r.status_code == 429:
            raise ProviderRateLimited("429 from provider")
        if r.status_code >= 400:
            raise ProviderError(f"HTTP {r.status_code}")
        body = r.json()
        usage = body.get("usage", {})
        return ProviderResult(
            text="".join(b.get("text", "") for b in body.get("content", [])),
            prompt_tokens=usage.get("input_tokens", 0),
            completion_tokens=usage.get("output_tokens", 0),
        )
