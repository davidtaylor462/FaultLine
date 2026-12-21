"""Checkpointed investigation state machine.

run.state is the LAST COMPLETED step. Each step's checkpoint, the context update and the state
change commit in one transaction, so a worker that dies mid-step leaves the run at the previous
step and a redelivered message resumes exactly there. Steps are serialised per run by a row lock.
"""

import logging
import time
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from opentelemetry import trace
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.gateway import LlmGateway
from app.agents.remediation import RemediationExecutor
from app.agents.steps import STEPS, StepContext
from app.models import AgentCheckpoint, Incident, InvestigationRun, LlmTrace, User
from app.models.enums import IncidentStatus, Role, RunState
from app.realtime.broadcaster import RedisBroadcaster

log = logging.getLogger(__name__)
tracer = trace.get_tracer("faultline.agent")

NEXT = {
    RunState.INIT: RunState.BLAST_RADIUS,
    RunState.BLAST_RADIUS: RunState.CORRELATE_EVENTS,
    RunState.CORRELATE_EVENTS: RunState.GRAPHRAG_RETRIEVE,
    RunState.GRAPHRAG_RETRIEVE: RunState.SYNTHESIZE_HYPOTHESIS,
    RunState.SYNTHESIZE_HYPOTHESIS: RunState.AWAITING_APPROVAL,
}


class InvestigationError(Exception):
    status = 400


class NotFound(InvestigationError):
    status = 404


class Conflict(InvestigationError):
    status = 409


class Forbidden(InvestigationError):
    status = 403


async def _next_seq(session: AsyncSession, run_id: uuid.UUID) -> int:
    return ((await session.execute(
        select(func.max(AgentCheckpoint.seq)).where(AgentCheckpoint.run_id == run_id))).scalar() or 0) + 1


def _span_ids() -> tuple[str | None, str | None]:
    ctx = trace.get_current_span().get_span_context()
    return (format(ctx.trace_id, "032x"), format(ctx.span_id, "016x")) if ctx.is_valid else (None, None)


async def _checkpoint(session: AsyncSession, run: InvestigationRun, step: RunState, *,
                      input_context: dict[str, Any] | None = None, tool_calls: list[Any] | None = None,
                      reasoning: str = "", citations: list[Any] | None = None,
                      confidence: float | None = None, started_at: datetime | None = None,
                      duration_ms: int | None = None) -> AgentCheckpoint:
    cp = AgentCheckpoint(
        run_id=run.id, seq=await _next_seq(session, run.id), step_name=step,
        input_context=input_context or {}, tool_calls=tool_calls or [], reasoning_summary=reasoning,
        citations=citations or [], otel_span_id=_span_ids()[1],
        started_at=started_at or datetime.now(UTC), duration_ms=duration_ms if duration_ms is not None else 0,
        confidence_score=Decimal(str(round(confidence, 3))) if confidence is not None else None,
    )
    session.add(cp)
    await session.flush()
    return cp


async def _publish(b: RedisBroadcaster | None, run: InvestigationRun, cp: AgentCheckpoint) -> None:
    if b is None:
        return
    try:
        await b.publish(run.incident_id, {
            "type": "checkpoint", "run_id": str(run.id), "seq": cp.seq, "step": cp.step_name.value,
            "state": run.state.value, "reasoning_summary": cp.reasoning_summary,
            "confidence": float(cp.confidence_score) if cp.confidence_score is not None else None,
            "citations": cp.citations, "tool_calls": cp.tool_calls, "otel_span_id": cp.otel_span_id,
        })
    except Exception:  # realtime is best-effort; the DB is the source of truth
        log.exception("broadcast failed")


async def create_run(session: AsyncSession, incident_id: uuid.UUID) -> InvestigationRun:
    incident = await session.get(Incident, incident_id)
    if incident is None:
        raise NotFound(f"incident {incident_id} not found")
    trace_id, _ = _span_ids()
    run = InvestigationRun(incident_id=incident_id, state=RunState.INIT, trace_id=trace_id, context={})
    session.add(run)
    await session.flush()
    await _checkpoint(session, run, RunState.INIT, reasoning=f"Investigation started for: {incident.title}")
    incident.status = IncidentStatus.INVESTIGATING
    await session.commit()
    return run


async def advance(session: AsyncSession, run_id: uuid.UUID, gateway: LlmGateway,
                  broadcaster: RedisBroadcaster | None = None) -> InvestigationRun:
    """Run steps until the machine pauses (AWAITING_APPROVAL) or is terminal. Safe to call again."""
    while True:
        run = await session.get(InvestigationRun, run_id, with_for_update=True, populate_existing=True)
        if run is None:
            raise NotFound(f"run {run_id} not found")
        step = NEXT.get(run.state)
        if step is None:
            await session.commit()  # nothing pending; releases the row lock
            return run
        incident = await session.get(Incident, run.incident_id)
        assert incident is not None
        with tracer.start_as_current_span(f"agent.{step.value}") as span:
            sc = StepContext(session=session, run=run, incident=incident, data=dict(run.context), gateway=gateway)
            started, t0 = datetime.now(UTC), time.perf_counter()
            out = await STEPS[step](sc)
            elapsed_ms = int((time.perf_counter() - t0) * 1000)
            span.set_attribute("agent.run_id", str(run.id))
            run.context = {**run.context, **out.context}
            run.state = step
            cp = await _checkpoint(session, run, step, input_context={"keys": sorted(sc.data)},
                                   tool_calls=out.tool_calls, reasoning=out.reasoning,
                                   citations=out.citations, confidence=out.confidence,
                                   started_at=started, duration_ms=elapsed_ms)
            for t in sc.traces:
                session.add(LlmTrace(run_id=run.id, checkpoint_id=cp.id, trace_id=t.trace_id, span_id=t.span_id,
                                     provider=t.provider, model=t.model, prompt_tokens=t.prompt_tokens,
                                     completion_tokens=t.completion_tokens, cost_usd=Decimal(str(t.cost_usd)),
                                     latency_ms=t.latency_ms, ttft_ms=t.ttft_ms, cache_hit=t.cache_hit,
                                     fallback_used=t.fallback_used, error=t.error))
            if step == RunState.AWAITING_APPROVAL:
                run.proposed_remediation = run.context["hypothesis"].get("remediation")
            await session.commit()
        await _publish(broadcaster, run, cp)


async def _lock_run(session: AsyncSession, run_id: uuid.UUID) -> InvestigationRun:
    run = await session.get(InvestigationRun, run_id, with_for_update=True, populate_existing=True)
    if run is None:
        raise NotFound(f"run {run_id} not found")
    return run


async def _authorize(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None or user.role not in (Role.ENGINEER, Role.ADMIN):
        raise Forbidden("only engineers and admins can decide on remediations")
    return user


async def approve(session: AsyncSession, run_id: uuid.UUID, user_id: uuid.UUID, key: str) -> bool:
    """Record approval. Returns True if newly recorded, False for an idempotent replay."""
    user = await _authorize(session, user_id)
    run = await _lock_run(session, run_id)
    if run.approval_idempotency_key == key:
        await session.commit()  # nothing pending; releases the row lock
        return False
    if run.state != RunState.AWAITING_APPROVAL or run.approved_at is not None:
        raise Conflict(f"run is {run.state.value}; cannot approve")
    if not run.proposed_remediation:
        raise Conflict("no remediation was proposed")
    run.approval_idempotency_key, run.approved_by, run.approved_at = key, user.id, datetime.now(UTC)
    await session.commit()
    return True


async def reject(session: AsyncSession, run_id: uuid.UUID, user_id: uuid.UUID, reason: str,
                 broadcaster: RedisBroadcaster | None = None) -> InvestigationRun:
    await _authorize(session, user_id)
    run = await _lock_run(session, run_id)
    if run.state != RunState.AWAITING_APPROVAL or run.approved_at is not None:
        raise Conflict(f"run is {run.state.value}; cannot reject")
    run.state, run.finished_at = RunState.REJECTED, datetime.now(UTC)
    cp = await _checkpoint(session, run, RunState.REJECTED, reasoning=f"Remediation rejected: {reason}")
    await session.commit()
    await _publish(broadcaster, run, cp)
    return run


async def execute_approved(session: AsyncSession, run_id: uuid.UUID, executor: RemediationExecutor,
                           broadcaster: RedisBroadcaster | None = None) -> InvestigationRun:
    """Worker side of the approval command. Idempotent: an already-executed run is a no-op."""
    run = await _lock_run(session, run_id)
    if run.state == RunState.EXECUTED:
        await session.commit()  # nothing pending; releases the row lock
        return run
    if run.state != RunState.AWAITING_APPROVAL or run.approved_at is None or not run.proposed_remediation:
        raise Conflict(f"run {run.id} is not approved for execution (state {run.state.value})")
    with tracer.start_as_current_span("agent.EXECUTED"):
        # The run id is the executor's idempotency key: a crash after the call but before the commit
        # redelivers the message and the downstream rollback is not repeated.
        outcome = await executor.execute(run.proposed_remediation, idempotency_key=str(run.id))
        run.state, run.finished_at = RunState.EXECUTED, datetime.now(UTC)
        cp = await _checkpoint(session, run, RunState.EXECUTED, tool_calls=[{"tool": "remediation", "outcome": outcome}],
                               reasoning=f"Executed approved remediation: {run.proposed_remediation}")
        incident = await session.get(Incident, run.incident_id)
        if incident:
            incident.status = IncidentStatus.MITIGATED
        await session.commit()
    await _publish(broadcaster, run, cp)
    return run
