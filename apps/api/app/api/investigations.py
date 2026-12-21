import uuid
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import orchestrator as orch
from app.api.deps import get_broadcaster, get_publisher
from app.core.config import get_settings
from app.db.session import get_session
from app.models import AgentCheckpoint, InvestigationRun
from app.realtime.broadcaster import RedisBroadcaster
from app.services.queue import Publisher

router = APIRouter(prefix="/api/v1/investigations", tags=["investigations"])


class StartRequest(BaseModel):
    incident_id: uuid.UUID


class Decision(BaseModel):
    user_id: uuid.UUID  # TODO: derive from auth once authentication exists
    reason: str = ""


def _http(e: orch.InvestigationError) -> HTTPException:
    return HTTPException(e.status, str(e))


@router.post("", status_code=201)
async def start(body: StartRequest, session: AsyncSession = Depends(get_session),
                publisher: Publisher = Depends(get_publisher)) -> dict[str, str]:
    try:
        run = await orch.create_run(session, body.incident_id)
    except orch.InvestigationError as e:
        raise _http(e) from e
    await publisher.publish(get_settings().sqs_agent_queue,
                            [{"type": "investigation.resume", "run_id": str(run.id)}])
    return {"run_id": str(run.id), "state": run.state.value}


@router.get("/{run_id}")
async def get_run(run_id: uuid.UUID, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    run = await session.get(InvestigationRun, run_id)
    if run is None:
        raise HTTPException(404, "run not found")
    cps = (await session.execute(select(AgentCheckpoint).where(AgentCheckpoint.run_id == run_id)
                                 .order_by(AgentCheckpoint.seq))).scalars().all()
    return {
        "run_id": str(run.id), "incident_id": str(run.incident_id), "state": run.state.value,
        "proposed_remediation": run.proposed_remediation, "approved_at": run.approved_at,
        "hypothesis": run.context.get("hypothesis"), "citation_valid": run.context.get("citation_valid"),
        "checkpoints": [{"seq": c.seq, "step": c.step_name.value, "reasoning_summary": c.reasoning_summary,
                         "confidence": float(c.confidence_score) if c.confidence_score is not None else None,
                         "citations": c.citations, "tool_calls": c.tool_calls, "otel_span_id": c.otel_span_id}
                        for c in cps],
    }


@router.post("/{run_id}/approve", status_code=202)
async def approve(run_id: uuid.UUID, body: Decision, response: Response,
                  idempotency_key: str = Header(min_length=8, max_length=128),
                  session: AsyncSession = Depends(get_session),
                  publisher: Publisher = Depends(get_publisher)) -> dict[str, str]:
    """Approve & Execute: records the approval, then enqueues the command that resumes the worker.
    Replaying the same Idempotency-Key returns 200 and re-enqueues nothing."""
    try:
        fresh = await orch.approve(session, run_id, body.user_id, idempotency_key)
    except orch.InvestigationError as e:
        raise _http(e) from e
    if not fresh:
        response.status_code = 200
        return {"status": "duplicate"}
    await publisher.publish(get_settings().sqs_agent_queue,
                            [{"type": "investigation.approved", "run_id": str(run_id)}])
    return {"status": "approved"}


@router.post("/{run_id}/reject")
async def reject(run_id: uuid.UUID, body: Decision, session: AsyncSession = Depends(get_session),
                 broadcaster: RedisBroadcaster = Depends(get_broadcaster)) -> dict[str, str]:
    try:
        run = await orch.reject(session, run_id, body.user_id, body.reason, broadcaster)
    except orch.InvestigationError as e:
        raise _http(e) from e
    return {"status": run.state.value}
