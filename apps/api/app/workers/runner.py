"""SQS long-poll loop: `python -m app.workers.runner`. Continues the producer's trace from the
`traceparent` message attribute, deletes a message only after it was handled."""

import asyncio
import json
import logging
from typing import Any

import boto3
from opentelemetry import propagate, trace

from app.agents.factory import get_executor, get_gateway
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.redis import get_redis
from app.core.telemetry import configure_telemetry
from app.db.session import SessionLocal
from app.realtime.broadcaster import RedisBroadcaster
from app.workers.handlers import WorkerDeps, handle_message

log = logging.getLogger(__name__)
tracer = trace.get_tracer("faultline.worker")


def extract_context(message: dict[str, Any]):  # type: ignore[no-untyped-def]
    attrs = message.get("MessageAttributes", {})
    carrier = {k: v["StringValue"] for k, v in attrs.items() if "StringValue" in v}
    return propagate.extract(carrier)


async def process(message: dict[str, Any], deps: WorkerDeps) -> None:
    with tracer.start_as_current_span("worker.handle", context=extract_context(message)):
        await handle_message(json.loads(message["Body"]), deps)


def backoff_seconds(receive_count: int, base: int = 5, cap: int = 900) -> int:
    """Exponential backoff via visibility timeout: 10s, 20s, 40s ... capped at 15 min."""
    return min(cap, base * 2 ** max(receive_count, 1))


async def poll_once(sqs: Any, queue_url: str, deps: WorkerDeps, wait: int = 20) -> int:
    resp = await asyncio.to_thread(
        sqs.receive_message, QueueUrl=queue_url, MaxNumberOfMessages=10, WaitTimeSeconds=wait,
        MessageAttributeNames=["All"], AttributeNames=["ApproximateReceiveCount"])
    done = 0
    for m in resp.get("Messages", []):
        try:
            await process(m, deps)
        except Exception:
            log.exception("message failed; backing off before redelivery")
            received = int(m.get("Attributes", {}).get("ApproximateReceiveCount", "1"))
            await asyncio.to_thread(
                sqs.change_message_visibility, QueueUrl=queue_url, ReceiptHandle=m["ReceiptHandle"],
                VisibilityTimeout=backoff_seconds(received))
            continue
        await asyncio.to_thread(sqs.delete_message, QueueUrl=queue_url, ReceiptHandle=m["ReceiptHandle"])
        done += 1
    return done


async def main() -> None:
    s = get_settings()
    configure_logging(s.log_level)
    configure_telemetry(s)
    sqs = boto3.client("sqs", region_name=s.aws_region, endpoint_url=s.aws_endpoint_url)
    urls = [sqs.get_queue_url(QueueName=q)["QueueUrl"] for q in (s.sqs_events_queue, s.sqs_agent_queue)]
    deps = WorkerDeps(SessionLocal, get_gateway(), get_executor(), RedisBroadcaster(get_redis()))
    await asyncio.gather(*(_loop(sqs, u, deps) for u in urls))


async def _loop(sqs: Any, url: str, deps: WorkerDeps) -> None:
    while True:
        await poll_once(sqs, url, deps)


if __name__ == "__main__":
    asyncio.run(main())
