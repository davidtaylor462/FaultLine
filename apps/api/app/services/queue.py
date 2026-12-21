import asyncio
import json
from typing import Any, Protocol

from opentelemetry import propagate

SQS_BATCH_LIMIT = 10


class Publisher(Protocol):
    async def publish(self, queue: str, bodies: list[dict[str, Any]]) -> None: ...


class SqsPublisher:
    """Sends JSON bodies to SQS, carrying the W3C `traceparent` in MessageAttributes so the
    worker can continue the same trace."""

    def __init__(self, client: Any) -> None:
        self._c = client
        self._urls: dict[str, str] = {}

    def _url(self, queue: str) -> str:
        if queue not in self._urls:
            self._urls[queue] = self._c.get_queue_url(QueueName=queue)["QueueUrl"]
        return self._urls[queue]

    @staticmethod
    def trace_attributes() -> dict[str, dict[str, str]]:
        carrier: dict[str, str] = {}
        propagate.inject(carrier)
        return {k: {"DataType": "String", "StringValue": v} for k, v in carrier.items()}

    def _send(self, queue: str, bodies: list[dict[str, Any]]) -> None:
        url, attrs = self._url(queue), self.trace_attributes()
        for i in range(0, len(bodies), SQS_BATCH_LIMIT):
            entries = [
                {"Id": str(n), "MessageBody": json.dumps(b, default=str), "MessageAttributes": attrs}
                for n, b in enumerate(bodies[i : i + SQS_BATCH_LIMIT])
            ]
            resp = self._c.send_message_batch(QueueUrl=url, Entries=entries)
            if resp.get("Failed"):
                raise RuntimeError(f"SQS rejected {len(resp['Failed'])} message(s): {resp['Failed']}")

    async def publish(self, queue: str, bodies: list[dict[str, Any]]) -> None:
        await asyncio.to_thread(self._send, queue, bodies)


class InMemoryPublisher:
    def __init__(self) -> None:
        self.sent: list[tuple[str, dict[str, Any]]] = []
        self.fail = False

    async def publish(self, queue: str, bodies: list[dict[str, Any]]) -> None:
        if self.fail:
            raise RuntimeError("queue unavailable")
        self.sent.extend((queue, b) for b in bodies)
