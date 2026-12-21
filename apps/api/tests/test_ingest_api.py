import json
from datetime import UTC, datetime

from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy import select

from app.core.config import get_settings
from app.models import ServiceEvent
from app.services.events import persist_events
from app.services.queue import SqsPublisher
from tests.factories import make_service, make_team

H = {"Idempotency-Key": "batch-0001"}


def body(svc: str, n: int = 1) -> dict:
    return {"events": [{"service": svc, "event_type": "log", "severity": "error", "message": f"boom {i}"}
                       for i in range(n)]}


async def test_ingest_accepts_and_enqueues(client, session, publisher) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    r = await client.post("/api/v1/ingest/events", json=body(svc.name, 3), headers=H)
    assert r.status_code == 202 and r.json() == {"status": "accepted", "accepted": 3}
    queue, msg = publisher.sent[0]
    assert queue == get_settings().sqs_events_queue
    assert len(msg["events"]) == 3 and msg["events"][0]["service_id"] == str(svc.id)
    assert msg["events"][0]["id"] != msg["events"][1]["id"]


async def test_duplicate_idempotency_key_is_not_reenqueued(client, session, publisher) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    first = await client.post("/api/v1/ingest/events", json=body(svc.name), headers=H)
    again = await client.post("/api/v1/ingest/events", json=body(svc.name), headers=H)
    assert first.status_code == 202
    assert again.status_code == 200 and again.json()["status"] == "duplicate"
    assert len(publisher.sent) == 1


async def test_large_batch_is_split_into_messages(client, session, publisher) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    r = await client.post("/api/v1/ingest/events", json=body(svc.name, 250), headers=H)
    assert r.json()["accepted"] == 250
    assert [len(m["events"]) for _, m in publisher.sent] == [100, 100, 50]


async def test_publish_failure_releases_key_so_retry_succeeds(client, session, publisher) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    publisher.fail = True
    assert (await client.post("/api/v1/ingest/events", json=body(svc.name), headers=H)).status_code == 503
    publisher.fail = False
    retry = await client.post("/api/v1/ingest/events", json=body(svc.name), headers=H)
    assert retry.status_code == 202


async def test_validation_errors(client, session) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    assert (await client.post("/api/v1/ingest/events", json=body(svc.name))).status_code == 422  # no key
    r = await client.post("/api/v1/ingest/events", json=body("nope"), headers=H)
    assert r.status_code == 422 and "nope" in r.text
    # An invalid request must not burn the idempotency key.
    assert (await client.post("/api/v1/ingest/events", json=body(svc.name), headers=H)).status_code == 202


async def test_rate_limit_returns_429_with_retry_after(client, session, monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "ratelimit_capacity", 2)
    monkeypatch.setattr(get_settings(), "ratelimit_refill_per_sec", 0.01)
    svc = await make_service(session, "orders", await make_team(session, "t"))
    codes = [
        (await client.post("/api/v1/ingest/events", json=body(svc.name), headers={"Idempotency-Key": f"key-{i:05d}"})).status_code
        for i in range(3)
    ]
    assert codes == [202, 202, 429]
    r = await client.post("/api/v1/ingest/events", json=body(svc.name), headers={"Idempotency-Key": "key-99999"})
    assert int(r.headers["retry-after"]) >= 1


async def test_persist_is_idempotent_on_redelivery_and_partitioned(session) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    wire = json.loads(json.dumps({"id": "7d1d8a3e-0000-4000-8000-000000000001", "service_id": str(svc.id),
                                  "occurred_at": datetime.now(UTC).isoformat(), "event_type": "log",
                                  "severity": "error", "message": "x", "attributes": {}}))
    wire["occurred_at"] = datetime.fromisoformat(wire["occurred_at"])
    assert await persist_events(session, [wire]) == 1
    assert await persist_events(session, [wire]) == 0  # SQS at-least-once redelivery
    assert len((await session.execute(select(ServiceEvent).where(ServiceEvent.service_id == svc.id))).all()) == 1


def test_sqs_publisher_propagates_traceparent_and_batches() -> None:
    class FakeSqs:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def get_queue_url(self, QueueName: str) -> dict:
            return {"QueueUrl": f"http://sqs/{QueueName}"}

        def send_message_batch(self, **kw) -> dict:
            self.calls.append(kw)
            return {}

    fake = FakeSqs()
    pub = SqsPublisher(fake)
    with TracerProvider().get_tracer("t").start_as_current_span("req") as span:
        pub._send("q", [{"n": i} for i in range(23)])
        trace_id = format(span.get_span_context().trace_id, "032x")
    assert [len(c["Entries"]) for c in fake.calls] == [10, 10, 3]
    tp = fake.calls[0]["Entries"][0]["MessageAttributes"]["traceparent"]["StringValue"]
    assert tp.split("-")[1] == trace_id
