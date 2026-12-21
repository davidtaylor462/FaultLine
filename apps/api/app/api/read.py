import uuid
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.steps import EVENT_WINDOW
from app.db.session import get_session
from app.models import (
    AgentCheckpoint,
    Incident,
    InvestigationRun,
    LlmTrace,
    ServiceEdge,
    ServiceNode,
    Team,
    User,
)
from app.models import ServiceEvent as ServiceEvent_
from app.models.enums import EventType
from app.services.topology import get_blast_radius

router = APIRouter(prefix="/api/v1", tags=["read"])


@router.get("/topology")
async def topology(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    nodes = (await session.execute(
        select(ServiceNode.id, ServiceNode.name, ServiceNode.tier, Team.name)
        .join(Team, Team.id == ServiceNode.team_id).order_by(ServiceNode.name))).all()
    edges = (await session.execute(select(ServiceEdge))).scalars().all()
    return {
        "nodes": [{"id": str(i), "name": n, "tier": t.value, "team": team} for i, n, t, team in nodes],
        "edges": [{"source": str(e.source_service_id), "target": str(e.target_service_id),
                   "protocol": e.protocol, "criticality": e.criticality.value} for e in edges],
    }


@router.get("/users")
async def users(session: AsyncSession = Depends(get_session)) -> list[dict[str, str]]:
    rows = (await session.execute(select(User).order_by(User.name))).scalars().all()
    return [{"id": str(u.id), "name": u.name, "role": u.role.value} for u in rows]


@router.get("/incidents")
async def list_incidents(session: AsyncSession = Depends(get_session)) -> list[dict[str, Any]]:
    latest = (select(InvestigationRun.incident_id, func.max(InvestigationRun.created_at).label("m"))
              .group_by(InvestigationRun.incident_id).subquery())
    rows = (await session.execute(
        select(Incident, ServiceNode.name, InvestigationRun.id, InvestigationRun.state)
        .join(ServiceNode, ServiceNode.id == Incident.root_service_id)
        .outerjoin(latest, latest.c.incident_id == Incident.id)
        .outerjoin(InvestigationRun, (InvestigationRun.incident_id == Incident.id)
                   & (InvestigationRun.created_at == latest.c.m))
        .order_by(Incident.created_at.desc()).limit(50))).all()
    return [{"id": str(i.id), "title": i.title, "status": i.status.value, "severity": i.severity.value,
             "root_service": svc, "opened_at": i.opened_at, "run_id": str(rid) if rid else None,
             "run_state": st.value if st else None} for i, svc, rid, st in rows]


async def _incident_or_404(session: AsyncSession, incident_id: uuid.UUID) -> Incident:
    inc = await session.get(Incident, incident_id)
    if inc is None:
        raise HTTPException(404, "incident not found")
    return inc


@router.get("/incidents/{incident_id}")
async def incident_detail(incident_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    inc = await _incident_or_404(session, incident_id)
    root = await session.get(ServiceNode, inc.root_service_id)
    assert root is not None
    radius = await get_blast_radius(session, root.id)
    run = (await session.execute(select(InvestigationRun).where(InvestigationRun.incident_id == inc.id)
                                 .order_by(InvestigationRun.created_at.desc()).limit(1))).scalars().first()
    return {
        "id": str(inc.id), "title": inc.title, "status": inc.status.value, "severity": inc.severity.value,
        "opened_at": inc.opened_at, "root_service": {"id": str(root.id), "name": root.name},
        "blast_radius": [{"service_id": str(r.service_id), "name": r.name, "hops": r.hops, "team": r.team_name}
                         for r in radius],
        "run_id": str(run.id) if run else None, "run_state": run.state.value if run else None,
    }


@router.get("/incidents/{incident_id}/events")
async def incident_events(incident_id: uuid.UUID, bucket_seconds: int = Query(10, ge=1, le=300),
                          session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Warn+ log/anomaly counts per time bucket per service, plus deploy markers."""
    inc = await _incident_or_404(session, incident_id)
    root = await session.get(ServiceNode, inc.root_service_id)
    assert root is not None
    ids = [root.id, *(r.service_id for r in await get_blast_radius(session, root.id))]
    lo, hi = inc.opened_at - EVENT_WINDOW, inc.opened_at + timedelta(minutes=5)
    rows = (await session.execute(text("""
        SELECT date_bin(make_interval(secs => :b), e.occurred_at, TIMESTAMPTZ '2000-01-01') AS bucket,
               n.name AS service, count(*) AS n
        FROM service_events e JOIN service_nodes n ON n.id = e.service_id
        WHERE e.service_id = ANY(:ids) AND e.occurred_at BETWEEN :lo AND :hi
          AND e.event_type <> 'deploy' AND e.severity IN ('warn','error','fatal')
        GROUP BY 1, 2 ORDER BY 1"""), {"b": bucket_seconds, "ids": ids, "lo": lo, "hi": hi})).all()
    buckets: dict[Any, dict[str, int]] = {}
    for b, svc, n in rows:
        buckets.setdefault(b, {})[svc] = n
    deploys = (await session.execute(
        select(ServiceEvent_.occurred_at, ServiceNode.name, ServiceEvent_.message, ServiceEvent_.attributes)
        .join(ServiceNode, ServiceNode.id == ServiceEvent_.service_id)
        .where(ServiceEvent_.service_id.in_(ids), ServiceEvent_.event_type == EventType.DEPLOY,
               ServiceEvent_.occurred_at.between(lo, hi)).order_by(ServiceEvent_.occurred_at))).all()
    return {
        "bucket_seconds": bucket_seconds,
        "buckets": [{"t": t, "counts": c, "total": sum(c.values())} for t, c in sorted(buckets.items())],
        "deploys": [{"t": t, "service": s, "message": m, "sha": a.get("sha")} for t, s, m, a in deploys],
    }


@router.get("/observability/llm")
async def llm_metrics(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    agg = (await session.execute(select(
        func.count(), func.count().filter(LlmTrace.cache_hit), func.count().filter(LlmTrace.fallback_used),
        func.percentile_cont(0.95).within_group(LlmTrace.latency_ms),
        func.coalesce(func.sum(LlmTrace.cost_usd), 0), func.coalesce(func.sum(LlmTrace.prompt_tokens), 0),
        func.coalesce(func.sum(LlmTrace.completion_tokens), 0)))).one()
    calls, hits, fallbacks, p95, cost, pt, ct = agg
    recent = (await session.execute(select(LlmTrace).order_by(LlmTrace.created_at.desc()).limit(20))).scalars().all()
    return {
        "calls": calls, "cache_hits": hits, "cache_hit_rate": (hits / calls) if calls else 0.0,
        "fallback_count": fallbacks, "p95_latency_ms": float(p95) if p95 is not None else None,
        "total_cost_usd": float(cost), "prompt_tokens": int(pt), "completion_tokens": int(ct),
        "recent": [{"id": str(t.id), "created_at": t.created_at, "provider": t.provider, "model": t.model,
                    "latency_ms": t.latency_ms, "cache_hit": t.cache_hit, "fallback_used": t.fallback_used,
                    "error": t.error, "run_id": str(t.run_id) if t.run_id else None} for t in recent],
    }


_KIND = {"BLAST_RADIUS": "graph", "CORRELATE_EVENTS": "events", "GRAPHRAG_RETRIEVE": "retrieval",
         "SYNTHESIZE_HYPOTHESIS": "llm", "AWAITING_APPROVAL": "approval", "EXECUTED": "exec",
         "REJECTED": "approval", "INIT": "init"}


@router.get("/investigations/{run_id}/waterfall")
async def waterfall(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    """Execution waterfall assembled from recorded step timings and LLM traces (ms from incident open)."""
    run = await session.get(InvestigationRun, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    inc = await session.get(Incident, run.incident_id)
    assert inc is not None
    cps = (await session.execute(select(AgentCheckpoint).where(AgentCheckpoint.run_id == run_id)
                                 .order_by(AgentCheckpoint.seq))).scalars().all()
    llm = (await session.execute(select(LlmTrace).where(LlmTrace.run_id == run_id)
                                 .order_by(LlmTrace.created_at))).scalars().all()
    first = cps[0].started_at or cps[0].created_at
    origin = min(inc.opened_at, first)
    def ms(d: datetime) -> int:
        return max(0, int((d - origin).total_seconds() * 1000))

    spans: list[dict[str, Any]] = [{"id": "queue", "name": "Queue wait + dispatch", "kind": "queue", "parent": None,
                                    "start_ms": 0, "duration_ms": ms(first), "attrs": {}}]
    for cp in cps[1:]:
        start = ms(cp.started_at or cp.created_at)
        sid = f"s{cp.seq}"
        spans.append({"id": sid, "name": cp.step_name.value, "kind": _KIND.get(cp.step_name.value, "other"),
                      "parent": None, "start_ms": start, "duration_ms": cp.duration_ms or 0,
                      "attrs": {"tools": [t.get("tool") for t in cp.tool_calls], "otel_span_id": cp.otel_span_id}})
        cursor = start
        for t in (x for x in llm if x.checkpoint_id == cp.id):
            spans.append({"id": f"l{t.id}", "name": f"LLM {t.model}", "kind": "llm", "parent": sid,
                          "start_ms": cursor, "duration_ms": t.latency_ms,
                          "attrs": {"cache_hit": t.cache_hit, "fallback_used": t.fallback_used,
                                    "ttft_ms": t.ttft_ms, "prompt_tokens": t.prompt_tokens,
                                    "completion_tokens": t.completion_tokens, "error": t.error}})
            cursor += t.latency_ms
    return {"run_id": str(run.id), "trace_id": run.trace_id,
            "total_ms": max((s["start_ms"] + s["duration_ms"] for s in spans), default=0), "spans": spans}

