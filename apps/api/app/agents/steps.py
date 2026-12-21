"""One handler per state-machine step. Handlers are pure(ish): they read the DB / gateway and
return a StepOutput; the orchestrator owns checkpointing, state transitions and commits."""

import hashlib
import json
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.gateway import LlmGateway, LlmRequest, LlmTraceData
from app.agents.hypothesis import (
    evidence_ids,
    parse_hypothesis,
    rule_based_hypothesis,
    validate_hypothesis,
)
from app.models import Incident, InvestigationRun, ServiceEvent, ServiceNode
from app.models.enums import EventType, RunState, Severity
from app.services.search import hybrid_search
from app.services.topology import get_blast_radius

EVENT_WINDOW = timedelta(minutes=30)
SYSTEM_PROMPT = (
    "You are an incident investigator. Using ONLY the evidence provided, return a single JSON object: "
    '{"root_cause": str, "confidence": 0-1, "claims": [{"text": str, "event_ids": [str], "chunk_ids": [str]}], '
    '"remediation": null | {"action": "rollback", "service": str, "bad_sha": str, "rationale": str}}. '
    "Every claim MUST cite at least one event_id or chunk_id copied verbatim from the evidence. "
    "Never invent ids or shas."
)


@dataclass
class StepContext:
    session: AsyncSession
    run: InvestigationRun
    incident: Incident
    data: dict[str, Any]  # accumulated run context (read-only view for the step)
    gateway: LlmGateway
    traces: list[LlmTraceData] = field(default_factory=list)


@dataclass
class StepOutput:
    context: dict[str, Any] = field(default_factory=dict)
    tool_calls: list[dict[str, Any]] = field(default_factory=list)
    reasoning: str = ""
    citations: list[dict[str, Any]] = field(default_factory=list)
    confidence: float | None = None


async def blast_radius_step(c: StepContext) -> StepOutput:
    root = await c.session.get(ServiceNode, c.incident.root_service_id)
    assert root is not None
    impacted = await get_blast_radius(c.session, root.id)
    br = [{"service_id": str(i.service_id), "name": i.name, "hops": i.hops, "team": i.team_name} for i in impacted]
    teams = sorted({i.team_name for i in impacted})
    return StepOutput(
        context={"incident": {"id": str(c.incident.id), "title": c.incident.title, "root_service": root.name,
                              "root_service_id": str(root.id), "team_id": str(c.incident.team_id)},
                 "blast_radius": br},
        tool_calls=[{"tool": "get_blast_radius", "args": {"service": root.name, "max_depth": 5},
                     "result_count": len(br)}],
        reasoning=f"{root.name} degraded; {len(br)} dependent services impacted across teams {teams}.",
    )


async def correlate_events_step(c: StepContext) -> StepOutput:
    root = c.data["incident"]["root_service"]
    names = {root, *(b["name"] for b in c.data["blast_radius"])}
    nodes = (await c.session.execute(select(ServiceNode.id, ServiceNode.name).where(ServiceNode.name.in_(names)))).all()
    by_id = {n.id: n.name for n in nodes}
    lo, hi = c.incident.opened_at - EVENT_WINDOW, c.incident.opened_at + timedelta(minutes=5)
    rows = (await c.session.execute(
        select(ServiceEvent).where(ServiceEvent.service_id.in_(by_id), ServiceEvent.occurred_at.between(lo, hi))
        .order_by(ServiceEvent.occurred_at.desc()).limit(1000)
    )).scalars().all()

    deploys = [{"event_id": str(e.id), "service": by_id[e.service_id], "sha": e.attributes.get("sha"),
                "message": e.message, "occurred_at": e.occurred_at.isoformat(), "diff": e.attributes.get("diff")}
               for e in rows if e.event_type == EventType.DEPLOY]
    bad = [e for e in rows if e.event_type != EventType.DEPLOY
           and e.severity in (Severity.ERROR, Severity.FATAL)]
    spikes = []
    for svc in sorted({by_id[e.service_id] for e in bad}):
        evs = [e for e in bad if by_id[e.service_id] == svc]
        top = Counter(e.message for e in evs).most_common(1)[0][0]
        spikes.append({"service": svc, "count": len(evs), "top_message": top,
                       "event_ids": [str(e.id) for e in evs[:5]]})
    spikes.sort(key=lambda s: -s["count"])
    return StepOutput(
        context={"deploys": deploys, "error_spikes": spikes},
        tool_calls=[{"tool": "query_service_events", "args": {"services": sorted(names), "window_min": 30},
                     "result_count": len(rows)}],
        reasoning=f"{len(deploys)} deploy(s) and {len(spikes)} service(s) with error bursts in the window.",
        citations=[{"event_id": d["event_id"]} for d in deploys],
    )


def _fts_query(c: dict[str, Any]) -> str:
    words: list[str] = [c["incident"]["root_service"]]
    for s in c["error_spikes"][:3]:
        words += re.findall(r"[A-Za-z]{4,}", s["top_message"])
    seen: list[str] = []
    for w in words:
        if w.lower() not in seen:
            seen.append(w.lower())
    return " or ".join(seen[:12])


async def graphrag_retrieve_step(c: StepContext) -> StepOutput:
    import uuid

    text = " ".join([c.data["incident"]["title"], *(s["top_message"] for s in c.data["error_spikes"][:3])])
    hits = await hybrid_search(c.session, team_id=uuid.UUID(c.data["incident"]["team_id"]),
                               query_text=_fts_query(c.data), query_embedding=c.gateway.embed(text), limit=5)
    chunks = [{"chunk_id": str(h.chunk_id), "title": h.title, "content": h.content, "score": round(h.score, 5)}
              for h in hits]
    return StepOutput(
        context={"chunks": chunks},
        tool_calls=[{"tool": "hybrid_search", "args": {"query": text[:200]}, "result_count": len(chunks)}],
        reasoning=f"Retrieved {len(chunks)} runbook/postmortem chunk(s); top: {chunks[0]['title'] if chunks else 'none'}.",
        citations=[{"chunk_id": ch["chunk_id"]} for ch in chunks],
    )


def _prompt(ctx: dict[str, Any]) -> str:
    return "EVIDENCE:\n" + json.dumps({k: ctx[k] for k in ("incident", "blast_radius", "deploys", "error_spikes", "chunks")}, indent=1)


async def synthesize_step(c: StepContext) -> StepOutput:
    ctx = c.data
    events, chunks = evidence_ids(ctx)
    scope = hashlib.sha256(",".join(sorted(events | chunks)).encode()).hexdigest()[:16]
    req = LlmRequest(system=SYSTEM_PROMPT, prompt=_prompt(ctx), cache_scope=scope, metadata={"context": ctx})
    result = await c.gateway.complete(req, on_trace=c.traces.append)
    hypothesis = parse_hypothesis(result.text)
    errors = validate_hypothesis(hypothesis, ctx)
    attempts = 1
    tool_calls: list[dict[str, Any]] = [{"tool": "llm", "model": result.trace.model, "cache_hit": result.cache_hit,
                                         "fallback_used": result.fallback_used, "validation_errors": errors}]
    if errors:  # self-correct once, bypassing the cache
        fix = LlmRequest(system=SYSTEM_PROMPT, use_cache=False, cache_scope=scope, metadata={"context": ctx},
                         prompt=req.prompt + "\n\nYour previous answer failed validation:\n- " + "\n- ".join(errors)
                         + "\nReturn corrected JSON citing only ids present in the evidence.")
        result = await c.gateway.complete(fix, on_trace=c.traces.append)
        hypothesis = parse_hypothesis(result.text)
        errors = validate_hypothesis(hypothesis, ctx)
        attempts = 2
        tool_calls.append({"tool": "llm", "model": result.trace.model, "self_correction": True,
                           "validation_errors": errors})

    if errors or hypothesis is None:  # still invalid: surface low confidence, propose nothing
        base = rule_based_hypothesis(ctx)
        hypothesis = {"root_cause": (hypothesis or {}).get("root_cause") or base["root_cause"],
                      "confidence": min(0.2, float((hypothesis or {}).get("confidence") or 0.2)),
                      "claims": base["claims"], "remediation": None, "source": "validation-failed"}
        valid = False
    else:
        hypothesis["source"] = hypothesis.get("source", "llm")
        valid = True
    cites = [{"event_id": e} for cl in hypothesis["claims"] for e in cl.get("event_ids", [])] + \
            [{"chunk_id": x} for cl in hypothesis["claims"] for x in cl.get("chunk_ids", [])]
    return StepOutput(
        context={"hypothesis": hypothesis, "citation_valid": valid, "synthesis_attempts": attempts},
        tool_calls=tool_calls,
        reasoning=hypothesis["root_cause"] + ("" if valid else " [citation validation failed; low confidence]"),
        citations=cites,
        confidence=float(hypothesis["confidence"]),
    )


async def await_approval_step(c: StepContext) -> StepOutput:
    rem = c.data["hypothesis"].get("remediation")
    return StepOutput(
        reasoning=(f"Proposed: {rem['action']} {rem['service']} (bad sha {rem['bad_sha']}). Awaiting human approval."
                   if rem else "No remediation proposed; human review required."),
        confidence=float(c.data["hypothesis"]["confidence"]),
    )


STEPS = {
    RunState.BLAST_RADIUS: blast_radius_step,
    RunState.CORRELATE_EVENTS: correlate_events_step,
    RunState.GRAPHRAG_RETRIEVE: graphrag_retrieve_step,
    RunState.SYNTHESIZE_HYPOTHESIS: synthesize_step,
    RunState.AWAITING_APPROVAL: await_approval_step,
}
