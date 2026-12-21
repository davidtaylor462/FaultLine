import asyncio
import logging
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents import orchestrator as orch
from app.agents.factory import get_gateway
from app.agents.gateway import LlmGateway
from app.api.deps import SessionFactory, get_broadcaster, get_publisher, get_session_factory
from app.api.schemas import ChaosResponse
from app.core.config import get_settings
from app.db.session import get_session
from app.realtime.broadcaster import RedisBroadcaster
from app.services.chaos import SCENARIOS, SERVICES, run_scenario
from app.services.queue import Publisher

router = APIRouter(prefix="/api/v1/chaos", tags=["chaos"])
log = logging.getLogger(__name__)
BACKGROUND: set[asyncio.Task[None]] = set()


@router.get("/scenarios")
async def list_scenarios() -> list[dict[str, str]]:
    return [{"name": s.name, "title": s.title} for s in SCENARIOS.values()]


async def _investigate_inline(incident_id: uuid.UUID, factory: SessionFactory, gateway: LlmGateway,
                              broadcaster: RedisBroadcaster) -> None:
    """Demo mode: run the agent inside the API process instead of waiting for a queue worker."""
    try:
        await asyncio.sleep(get_settings().inline_investigation_delay)  # let the UI open its socket
        async with factory() as session:
            run = await orch.create_run(session, incident_id)
            await orch.advance(session, run.id, gateway, broadcaster)
    except Exception:
        log.exception("inline investigation failed")


@router.post("/scenarios/{name}", response_model=ChaosResponse)
async def trigger(
    name: str,
    inline: bool = Query(False, description="run the investigation in-process (no worker needed)"),
    session: AsyncSession = Depends(get_session),
    publisher: Publisher = Depends(get_publisher),
    factory: SessionFactory = Depends(get_session_factory),
    broadcaster: RedisBroadcaster = Depends(get_broadcaster),
) -> ChaosResponse:
    scenario = SCENARIOS.get(name)
    if scenario is None:
        raise HTTPException(404, f"unknown scenario; choose from {sorted(SCENARIOS)}")
    incident, n = await run_scenario(session, scenario)
    await session.commit()
    if inline:
        task = asyncio.create_task(_investigate_inline(incident.id, factory, get_gateway(), broadcaster))
        BACKGROUND.add(task)
        task.add_done_callback(BACKGROUND.discard)
    else:
        await publisher.publish(get_settings().sqs_agent_queue,
                                [{"type": "incident.opened", "incident_id": str(incident.id)}])
    return ChaosResponse(scenario=name, incident_id=str(incident.id), services=len(SERVICES), events_emitted=n)
