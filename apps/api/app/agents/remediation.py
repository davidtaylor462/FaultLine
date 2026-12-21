import logging
from typing import Any, Protocol

import httpx

log = logging.getLogger(__name__)


class RemediationExecutor(Protocol):
    async def execute(self, remediation: dict[str, Any], idempotency_key: str) -> dict[str, Any]: ...


class LoggingExecutor:
    """Dry run: records what would happen. Default when no webhook is configured."""

    async def execute(self, remediation: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        log.warning("dry-run remediation", extra={"remediation": remediation})
        return {"dry_run": True, "remediation": remediation}


class WebhookExecutor:
    def __init__(self, url: str, client: httpx.AsyncClient | None = None) -> None:
        self._url, self._client = url, client or httpx.AsyncClient(timeout=15)

    async def execute(self, remediation: dict[str, Any], idempotency_key: str) -> dict[str, Any]:
        r = await self._client.post(self._url, json=remediation, headers={"Idempotency-Key": idempotency_key})
        r.raise_for_status()
        return {"status_code": r.status_code}
