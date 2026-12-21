import asyncio
import json
import uuid

from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect

from app.api.deps import get_broadcaster
from app.realtime.broadcaster import RedisBroadcaster

router = APIRouter()


@router.websocket("/ws/incidents/{incident_id}")
async def incident_stream(
    websocket: WebSocket, incident_id: uuid.UUID, broadcaster: RedisBroadcaster = Depends(get_broadcaster)
) -> None:
    await websocket.accept()
    async with broadcaster.subscribe(incident_id) as messages:
        await websocket.send_text(json.dumps({"type": "subscribed", "incident_id": str(incident_id)}))

        async def pump() -> None:
            async for m in messages:
                await websocket.send_text(m)

        pump_task = asyncio.create_task(pump())
        closed_task = asyncio.create_task(_wait_closed(websocket))
        try:
            await asyncio.wait({pump_task, closed_task}, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for t in (pump_task, closed_task):
                t.cancel()


async def _wait_closed(websocket: WebSocket) -> None:
    try:
        while True:
            await websocket.receive_text()  # we ignore client frames; this surfaces disconnects
    except WebSocketDisconnect:
        return
