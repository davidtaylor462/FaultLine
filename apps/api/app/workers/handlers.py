import logging
import uuid
from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import orchestrator as orch
from app.agents.gateway import LlmGateway
from app.agents.remediation import RemediationExecutor
from app.models import InvestigationRun
from app.models.enums import RunState
from app.realtime.broadcaster import RedisBroadcaster
from app.services.events import persist_events

log = logging.getLogger(__name__)
TERMINAL = {RunState.EXECUTED, RunState.REJECTED, RunState.FAILED}


@dataclass
class WorkerDeps:
    session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]]
    gateway: LlmGateway
    executor: RemediationExecutor
    broadcaster: RedisBroadcaster | None = None


def _decode_event(e: dict[str, Any]) -> dict[str, Any]:
    return {**e, "id": uuid.UUID(e["id"]), "service_id": uuid.UUID(e["service_id"]),
            "occurred_at": datetime.fromisoformat(e["occurred_at"])}


async def handle_message(body: dict[str, Any], deps: WorkerDeps) -> None:
    """Dispatch one SQS message. Raising leaves it on the queue for redelivery (then the DLQ)."""
    kind = body.get("type")
    async with deps.session_factory() as session:
        try:
            if "events" in body and kind is None:
                await persist_events(session, [_decode_event(e) for e in body["events"]])
                await session.commit()
            elif kind == "incident.opened":
                incident_id = uuid.UUID(body["incident_id"])
                live = (await session.execute(select(InvestigationRun).where(
                    InvestigationRun.incident_id == incident_id,
                    InvestigationRun.state.notin_(TERMINAL)))).scalars().first()
                run = live or await orch.create_run(session, incident_id)
                await orch.advance(session, run.id, deps.gateway, deps.broadcaster)
            elif kind == "investigation.resume":
                await orch.advance(session, uuid.UUID(body["run_id"]), deps.gateway, deps.broadcaster)
            elif kind == "investigation.approved":
                await orch.execute_approved(session, uuid.UUID(body["run_id"]), deps.executor, deps.broadcaster)
            else:
                log.warning("unknown message", extra={"body_keys": sorted(body)})
        except Exception:
            await session.rollback()
            raise
