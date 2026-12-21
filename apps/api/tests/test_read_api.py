import asyncio

from app.agents import orchestrator as orch
from app.api import chaos as chaos_api
from app.api.deps import get_session_factory
from app.main import app
from app.services.chaos import SCENARIOS, run_scenario
from tests.agent_helpers import ScriptedProvider, make_gateway, session_factory


async def seeded_run(session, fake_redis, providers=()):
    incident, _ = await run_scenario(session, SCENARIOS["db_connection_exhaustion"])
    run = await orch.create_run(session, incident.id)
    await orch.advance(session, run.id, make_gateway(fake_redis, providers))
    return incident, run


async def test_topology_users_and_incident_list(client, session, fake_redis) -> None:
    incident, run = await seeded_run(session, fake_redis)
    topo = (await client.get("/api/v1/topology")).json()
    names = {n["name"] for n in topo["nodes"]}
    assert {"web-frontend", "postgres-primary"} <= names and len(topo["edges"]) >= 9
    users = (await client.get("/api/v1/users")).json()
    assert {u["role"] for u in users} >= {"engineer", "viewer"}
    inc = (await client.get("/api/v1/incidents")).json()
    mine = next(i for i in inc if i["id"] == str(incident.id))
    assert mine["root_service"] == "postgres-primary" and mine["run_state"] == "AWAITING_APPROVAL"


async def test_incident_detail_blast_radius_and_404(client, session, fake_redis) -> None:
    incident, run = await seeded_run(session, fake_redis)
    d = (await client.get(f"/api/v1/incidents/{incident.id}")).json()
    hops = {b["name"]: b["hops"] for b in d["blast_radius"]}
    assert hops["orders-api"] == 1 and hops["web-frontend"] == 3 and d["run_id"] == str(run.id)
    assert (await client.get("/api/v1/incidents/00000000-0000-0000-0000-000000000000")).status_code == 404


async def test_event_histogram_and_deploy_markers(client, session, fake_redis) -> None:
    incident, _ = await seeded_run(session, fake_redis)
    h = (await client.get(f"/api/v1/incidents/{incident.id}/events?bucket_seconds=30")).json()
    assert h["buckets"] and sum(b["total"] for b in h["buckets"]) > 20
    assert any("orders-api" in b["counts"] for b in h["buckets"])
    assert [d["sha"] for d in h["deploys"]] == ["a91f3c"]


async def test_run_detail_exposes_evidence_for_citation_pills(client, session, fake_redis) -> None:
    _, run = await seeded_run(session, fake_redis)
    body = (await client.get(f"/api/v1/investigations/{run.id}")).json()
    chunk_ids = {c["chunk_id"] for c in body["evidence"]["chunks"]}
    claim_chunks = {x for c in body["hypothesis"]["claims"] for x in c["chunk_ids"]}
    assert claim_chunks and claim_chunks <= chunk_ids and body["evidence"]["deploys"][0]["diff"]


async def test_llm_metrics_aggregate_cache_fallback_and_p95(client, session, fake_redis) -> None:
    await seeded_run(session, fake_redis, [ScriptedProvider(["good"])])
    await seeded_run(session, fake_redis)  # rule fallback run
    m = (await client.get("/api/v1/observability/llm")).json()
    assert m["calls"] == 2 and m["fallback_count"] == 1 and m["p95_latency_ms"] is not None
    assert m["prompt_tokens"] == 500 and {r["provider"] for r in m["recent"]} == {"scripted", "rules"}


async def test_waterfall_has_queue_steps_and_llm_children(client, session, fake_redis) -> None:
    _, run = await seeded_run(session, fake_redis, [ScriptedProvider(["good"])])
    w = (await client.get(f"/api/v1/investigations/{run.id}/waterfall")).json()
    names = [s["name"] for s in w["spans"] if s["parent"] is None]
    assert names == ["Queue wait + dispatch", "BLAST_RADIUS", "CORRELATE_EVENTS", "GRAPHRAG_RETRIEVE",
                     "SYNTHESIZE_HYPOTHESIS", "AWAITING_APPROVAL"]
    child = next(s for s in w["spans"] if s["parent"])
    assert child["name"] == "LLM scripted-model" and child["attrs"]["prompt_tokens"] == 500
    starts = [s["start_ms"] for s in w["spans"] if s["parent"] is None]
    assert starts == sorted(starts) and w["total_ms"] >= starts[-1]
    assert (await client.get("/api/v1/investigations/00000000-0000-0000-0000-000000000000/waterfall")).status_code == 404


async def test_inline_chaos_runs_investigation_without_a_worker(client, session, fake_redis, publisher, monkeypatch) -> None:
    monkeypatch.setattr(chaos_api, "get_gateway", lambda: make_gateway(fake_redis))
    monkeypatch.setattr(chaos_api.get_settings(), "inline_investigation_delay", 0)
    app.dependency_overrides[get_session_factory] = lambda: session_factory(session)
    r = await client.post("/api/v1/chaos/scenarios/bad_config_rotation?inline=true")
    await asyncio.gather(*chaos_api.BACKGROUND)
    inc = (await client.get(f"/api/v1/incidents/{r.json()['incident_id']}")).json()
    assert inc["run_state"] == "AWAITING_APPROVAL"
    assert publisher.sent == []  # nothing queued: the API did the work itself


async def test_inline_approve_executes_without_a_worker(client, session, fake_redis, publisher) -> None:
    from app.api import investigations as inv_api
    from tests.factories import make_team, make_user

    eng = await make_user(session, await make_team(session, "sre"))
    _, run = await seeded_run(session, fake_redis)
    app.dependency_overrides[get_session_factory] = lambda: session_factory(session)
    r = await client.post(f"/api/v1/investigations/{run.id}/approve?inline=true",
                          json={"user_id": str(eng.id)}, headers={"Idempotency-Key": "approve-0001"})
    await asyncio.gather(*inv_api.BACKGROUND)
    assert r.status_code == 202
    assert (await client.get(f"/api/v1/investigations/{run.id}")).json()["state"] == "EXECUTED"
    assert publisher.sent == []
