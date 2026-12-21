from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_publisher
from app.api.schemas import ChaosResponse
from app.core.config import get_settings
from app.db.session import get_session
from app.services.chaos import SCENARIOS, SERVICES, run_scenario
from app.services.queue import Publisher

router = APIRouter(prefix="/api/v1/chaos", tags=["chaos"])


@router.get("/scenarios")
async def list_scenarios() -> list[dict[str, str]]:
    return [{"name": s.name, "title": s.title} for s in SCENARIOS.values()]


@router.post("/scenarios/{name}", response_model=ChaosResponse)
async def trigger(
    name: str,
    session: AsyncSession = Depends(get_session),
    publisher: Publisher = Depends(get_publisher),
) -> ChaosResponse:
    scenario = SCENARIOS.get(name)
    if scenario is None:
        raise HTTPException(404, f"unknown scenario; choose from {sorted(SCENARIOS)}")
    incident, n = await run_scenario(session, scenario)
    await session.commit()
    # Kick off the investigation (consumed by the agent worker in Phase 4).
    await publisher.publish(
        get_settings().sqs_agent_queue,
        [{"type": "incident.opened", "incident_id": str(incident.id)}],
    )
    return ChaosResponse(scenario=name, incident_id=str(incident.id), services=len(SERVICES), events_emitted=n)
