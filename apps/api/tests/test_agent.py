import asyncio
import json
import uuid

import pytest
from sqlalchemy import select

from app.agents import orchestrator as orch
from app.agents.remediation import LoggingExecutor
from app.agents.steps import STEPS
from app.models import AgentCheckpoint, Incident, InvestigationRun, LlmTrace
from app.models.enums import IncidentStatus, RunState
from app.realtime.broadcaster import RedisBroadcaster
from app.services.chaos import SCENARIOS, run_scenario
from tests.agent_helpers import ScriptedProvider, make_gateway
from tests.factories import make_team, make_user

STEP_ORDER = ["INIT", "BLAST_RADIUS", "CORRELATE_EVENTS", "GRAPHRAG_RETRIEVE", "SYNTHESIZE_HYPOTHESIS", "AWAITING_APPROVAL"]


async def start(session, scenario="db_connection_exhaustion"):
    incident, _ = await run_scenario(session, SCENARIOS[scenario])
    run = await orch.create_run(session, incident.id)
    return incident, run


async def checkpoints(session, run_id):
    return (await session.execute(select(AgentCheckpoint).where(AgentCheckpoint.run_id == run_id)
                                  .order_by(AgentCheckpoint.seq))).scalars().all()


async def test_full_run_without_llm_uses_rule_fallback_and_pauses_for_approval(session, fake_redis) -> None:
    incident, run = await start(session)
    run = await orch.advance(session, run.id, make_gateway(fake_redis))
    assert run.state == RunState.AWAITING_APPROVAL
    cps = await checkpoints(session, run.id)
    assert [c.step_name.value for c in cps] == STEP_ORDER and [c.seq for c in cps] == [1, 2, 3, 4, 5, 6]
    assert all(c.otel_span_id is None or len(c.otel_span_id) == 16 for c in cps)
    h = run.context["hypothesis"]
    assert run.context["citation_valid"] is True and h["source"] == "rule-based"
    assert run.proposed_remediation == {"action": "rollback", "service": "orders-api", "bad_sha": "a91f3c",
                                        "rationale": h["remediation"]["rationale"]}
    # blast radius of postgres-primary was computed and persisted for later steps
    assert {"orders-api", "checkout-gateway", "web-frontend"} <= {b["name"] for b in run.context["blast_radius"]}
    assert any(c["title"] == "Postgres connection pool exhaustion" for c in run.context["chunks"])
    llm = (await session.execute(select(LlmTrace).where(LlmTrace.run_id == run.id))).scalars().all()
    assert len(llm) == 1 and llm[0].fallback_used and llm[0].provider == "rules" and llm[0].checkpoint_id == cps[4].id
    assert (await session.get(Incident, incident.id)).status == IncidentStatus.INVESTIGATING


@pytest.mark.parametrize("scenario,service,sha", [
    ("bad_config_rotation", "auth-service", "7be20d"),
    ("redis_eviction_storm", "orders-api", "31cc9e"),
])
async def test_other_scenarios_find_the_right_deploy(session, fake_redis, scenario, service, sha) -> None:
    _, run = await start(session, scenario)
    run = await orch.advance(session, run.id, make_gateway(fake_redis))
    assert (run.proposed_remediation["service"], run.proposed_remediation["bad_sha"]) == (service, sha)


async def test_llm_answer_is_used_when_citations_are_valid(session, fake_redis) -> None:
    p = ScriptedProvider(["good"])
    _, run = await start(session)
    run = await orch.advance(session, run.id, make_gateway(fake_redis, [p]))
    assert run.context["hypothesis"]["source"] == "llm" and p.calls == 1
    llm = (await session.execute(select(LlmTrace).where(LlmTrace.run_id == run.id))).scalars().one()
    assert (llm.model, llm.prompt_tokens, llm.completion_tokens) == ("scripted-model", 500, 120)


async def test_invalid_citations_self_correct_once(session, fake_redis) -> None:
    p = ScriptedProvider(["bad_ids", "good"])
    _, run = await start(session)
    run = await orch.advance(session, run.id, make_gateway(fake_redis, [p]))
    assert p.calls == 2 and run.context["synthesis_attempts"] == 2 and run.context["citation_valid"] is True
    assert run.proposed_remediation is not None
    synth = (await checkpoints(session, run.id))[4]
    assert synth.tool_calls[0]["validation_errors"] and synth.tool_calls[1]["self_correction"] is True


@pytest.mark.parametrize("bad", ["bad_ids", "bad_sha", "no_cites"])
async def test_persistently_invalid_output_surfaces_low_confidence_and_no_remediation(session, fake_redis, bad) -> None:
    p = ScriptedProvider([bad])
    _, run = await start(session)
    run = await orch.advance(session, run.id, make_gateway(fake_redis, [p]))
    assert p.calls == 2  # one attempt + exactly one self-correction
    assert run.context["citation_valid"] is False and run.proposed_remediation is None
    assert run.context["hypothesis"]["confidence"] <= 0.2 and run.state == RunState.AWAITING_APPROVAL
    with pytest.raises(orch.Conflict, match="no remediation"):
        await orch.approve(session, run.id, (await make_user(session, await make_team(session, "t"))).id, "key-00001")


async def test_crashed_worker_resumes_from_last_checkpoint(session, fake_redis, monkeypatch) -> None:
    _, run = await start(session)
    run_id = run.id

    async def boom(c):
        raise RuntimeError("worker died")

    original = STEPS[RunState.GRAPHRAG_RETRIEVE]
    monkeypatch.setitem(STEPS, RunState.GRAPHRAG_RETRIEVE, boom)
    with pytest.raises(RuntimeError):
        await orch.advance(session, run_id, make_gateway(fake_redis))
    await session.rollback()
    mid = await session.get(InvestigationRun, run_id, populate_existing=True)
    assert mid.state == RunState.CORRELATE_EVENTS
    assert [c.step_name.value for c in await checkpoints(session, run_id)] == STEP_ORDER[:3]

    monkeypatch.setitem(STEPS, RunState.GRAPHRAG_RETRIEVE, original)
    done = await orch.advance(session, run_id, make_gateway(fake_redis))
    assert done.state == RunState.AWAITING_APPROVAL
    assert [c.step_name.value for c in await checkpoints(session, run_id)] == STEP_ORDER  # no duplicates
    again = await orch.advance(session, run_id, make_gateway(fake_redis))  # idempotent when paused
    assert len(await checkpoints(session, again.id)) == 6


async def test_each_checkpoint_is_broadcast_to_the_incident_channel(session, fake_redis) -> None:
    incident, run = await start(session)
    b = RedisBroadcaster(fake_redis)
    async with b.subscribe(incident.id) as stream:
        await orch.advance(session, run.id, make_gateway(fake_redis), b)
        msgs = [json.loads(await asyncio.wait_for(anext(stream), 2)) for _ in range(5)]
    assert [m["step"] for m in msgs] == STEP_ORDER[1:]
    assert msgs[-1]["state"] == "AWAITING_APPROVAL" and msgs[3]["confidence"] is not None


async def test_approve_then_execute_is_idempotent_and_marks_incident_mitigated(session, fake_redis) -> None:
    team = await make_team(session, "sre")
    eng = await make_user(session, team)
    incident, run = await start(session)
    await orch.advance(session, run.id, make_gateway(fake_redis))
    calls = []

    class Spy(LoggingExecutor):
        async def execute(self, remediation, idempotency_key):
            calls.append(idempotency_key)
            return await super().execute(remediation, idempotency_key)

    assert await orch.approve(session, run.id, eng.id, "approve-0001") is True
    assert await orch.approve(session, run.id, eng.id, "approve-0001") is False  # replay
    with pytest.raises(orch.Conflict):
        await orch.approve(session, run.id, eng.id, "different-key")
    done = await orch.execute_approved(session, run.id, Spy())
    await orch.execute_approved(session, run.id, Spy())  # SQS redelivery
    assert done.state == RunState.EXECUTED and calls == [str(run.id)]
    assert (await session.get(Incident, incident.id, populate_existing=True)).status == IncidentStatus.MITIGATED
    assert (await checkpoints(session, run.id))[-1].step_name == RunState.EXECUTED


async def test_cannot_execute_without_approval_and_viewers_cannot_decide(session, fake_redis) -> None:
    team = await make_team(session, "sre")
    viewer = await make_user(session, team, "viewer")
    _, run = await start(session)
    await orch.advance(session, run.id, make_gateway(fake_redis))
    with pytest.raises(orch.Conflict):
        await orch.execute_approved(session, run.id, LoggingExecutor())
    with pytest.raises(orch.Forbidden):
        await orch.approve(session, run.id, viewer.id, "approve-0001")
    with pytest.raises(orch.Forbidden):
        await orch.approve(session, run.id, uuid.uuid4(), "approve-0001")


async def test_reject_is_terminal(session, fake_redis) -> None:
    eng = await make_user(session, await make_team(session, "sre"))
    _, run = await start(session)
    await orch.advance(session, run.id, make_gateway(fake_redis))
    r = await orch.reject(session, run.id, eng.id, "wrong service")
    assert r.state == RunState.REJECTED
    with pytest.raises(orch.Conflict):
        await orch.approve(session, run.id, eng.id, "approve-0001")
