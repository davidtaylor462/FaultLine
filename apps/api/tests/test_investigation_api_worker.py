import json
import uuid
from datetime import UTC, datetime

from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from sqlalchemy import func, select

from app.agents import orchestrator as orch
from app.agents.remediation import LoggingExecutor
from app.api.deps import get_publisher  # noqa: F401
from app.core.config import get_settings
from app.models import InvestigationRun, ServiceEvent
from app.models.enums import RunState
from app.services.chaos import SCENARIOS, run_scenario
from app.services.queue import SqsPublisher
from app.workers.handlers import WorkerDeps, handle_message
from app.workers.runner import extract_context, poll_once
from tests.agent_helpers import make_gateway, session_factory
from tests.factories import make_service, make_team, make_user

H = {"Idempotency-Key": "approve-0001"}


async def paused_run(session, fake_redis):
    incident, _ = await run_scenario(session, SCENARIOS["db_connection_exhaustion"])
    run = await orch.create_run(session, incident.id)
    await orch.advance(session, run.id, make_gateway(fake_redis))
    return incident, run.id


async def test_get_run_shows_checkpoints_and_proposal(client, session, fake_redis) -> None:
    _, run_id = await paused_run(session, fake_redis)
    body = (await client.get(f"/api/v1/investigations/{run_id}")).json()
    assert body["state"] == "AWAITING_APPROVAL" and len(body["checkpoints"]) == 6
    assert body["proposed_remediation"]["service"] == "orders-api" and body["citation_valid"] is True


async def test_approve_enqueues_command_once_even_on_replay(client, session, fake_redis, publisher) -> None:
    eng = await make_user(session, await make_team(session, "sre"))
    _, run_id = await paused_run(session, fake_redis)
    first = await client.post(f"/api/v1/investigations/{run_id}/approve", json={"user_id": str(eng.id)}, headers=H)
    replay = await client.post(f"/api/v1/investigations/{run_id}/approve", json={"user_id": str(eng.id)}, headers=H)
    assert (first.status_code, replay.status_code) == (202, 200) and replay.json()["status"] == "duplicate"
    cmds = [b for q, b in publisher.sent if q == get_settings().sqs_agent_queue]
    assert cmds == [{"type": "investigation.approved", "run_id": str(run_id)}]


async def test_approve_error_codes(client, session, fake_redis) -> None:
    team = await make_team(session, "sre")
    viewer, eng = await make_user(session, team, "viewer"), await make_user(session, team)
    _, run_id = await paused_run(session, fake_redis)
    url = f"/api/v1/investigations/{run_id}/approve"
    assert (await client.post(url, json={"user_id": str(viewer.id)}, headers=H)).status_code == 403
    assert (await client.post(url, json={"user_id": str(eng.id)})).status_code == 422  # no key
    assert (await client.post(f"/api/v1/investigations/{uuid.uuid4()}/approve",
                              json={"user_id": str(eng.id)}, headers=H)).status_code == 404
    assert (await client.post(f"/api/v1/investigations/{run_id}/reject",
                              json={"user_id": str(eng.id), "reason": "no"})).json() == {"status": "REJECTED"}
    assert (await client.post(url, json={"user_id": str(eng.id)}, headers=H)).status_code == 409


async def test_start_endpoint_creates_run_and_enqueues_resume(client, session, publisher) -> None:
    incident, _ = await run_scenario(session, SCENARIOS["bad_config_rotation"])
    r = await client.post("/api/v1/investigations", json={"incident_id": str(incident.id)})
    assert r.status_code == 201 and r.json()["state"] == "INIT"
    assert publisher.sent[-1][1] == {"type": "investigation.resume", "run_id": r.json()["run_id"]}
    assert (await client.post("/api/v1/investigations", json={"incident_id": str(uuid.uuid4())})).status_code == 404


def deps(session, fake_redis) -> WorkerDeps:
    return WorkerDeps(session_factory(session), make_gateway(fake_redis), LoggingExecutor())


async def test_worker_runs_chaos_to_approval_to_execution_end_to_end(session, fake_redis) -> None:
    d = deps(session, fake_redis)
    eng = await make_user(session, await make_team(session, "sre"))
    incident, _ = await run_scenario(session, SCENARIOS["db_connection_exhaustion"])
    await handle_message({"type": "incident.opened", "incident_id": str(incident.id)}, d)
    await handle_message({"type": "incident.opened", "incident_id": str(incident.id)}, d)  # redelivery
    runs = (await session.execute(select(InvestigationRun).where(InvestigationRun.incident_id == incident.id))).scalars().all()
    assert len(runs) == 1 and runs[0].state == RunState.AWAITING_APPROVAL
    await orch.approve(session, runs[0].id, eng.id, "approve-0001")
    await handle_message({"type": "investigation.approved", "run_id": str(runs[0].id)}, d)
    assert (await session.get(InvestigationRun, runs[0].id, populate_existing=True)).state == RunState.EXECUTED


async def test_worker_persists_event_batches_idempotently(session, fake_redis) -> None:
    svc = await make_service(session, "orders", await make_team(session, "t"))
    ev = {"id": str(uuid.uuid4()), "service_id": str(svc.id), "occurred_at": datetime.now(UTC).isoformat(),
          "event_type": "log", "severity": "error", "message": "boom", "attributes": {}}
    for _ in range(2):
        await handle_message({"events": [ev]}, deps(session, fake_redis))
    n = (await session.execute(select(func.count()).select_from(ServiceEvent).where(ServiceEvent.service_id == svc.id))).scalar_one()
    assert n == 1


async def test_failed_message_is_not_deleted_and_trace_context_is_continued(session, fake_redis) -> None:
    prov = TracerProvider()
    trace.set_tracer_provider(prov) if not isinstance(trace.get_tracer_provider(), TracerProvider) else None
    with prov.get_tracer("t").start_as_current_span("api") as span:
        attrs = SqsPublisher.trace_attributes()
        trace_id = span.get_span_context().trace_id
    msg = {"MessageAttributes": attrs}
    assert trace.get_current_span(extract_context(msg)).get_span_context().trace_id == trace_id

    class Sqs:
        def __init__(self) -> None:
            self.deleted: list[str] = []
            self.backoff: dict[str, int] = {}

        def receive_message(self, **kw):
            bad = {"Body": json.dumps({"type": "investigation.resume", "run_id": str(uuid.uuid4())}),
                   "ReceiptHandle": "bad", "MessageAttributes": attrs,
                   "Attributes": {"ApproximateReceiveCount": "3"}}
            good = {"Body": json.dumps({"events": []}), "ReceiptHandle": "good", "MessageAttributes": attrs}
            return {"Messages": [bad, good]}

        def delete_message(self, QueueUrl, ReceiptHandle):
            self.deleted.append(ReceiptHandle)

        def change_message_visibility(self, QueueUrl, ReceiptHandle, VisibilityTimeout):
            self.backoff[ReceiptHandle] = VisibilityTimeout

    sqs = Sqs()
    assert await poll_once(sqs, "q", deps(session, fake_redis), wait=0) == 1
    assert sqs.deleted == ["good"]  # the failing message stays on the queue for redelivery
    assert sqs.backoff == {"bad": 40}  # 5 * 2**3 seconds: exponential backoff on the 3rd receive
