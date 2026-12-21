import logging
import uuid

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import client_identity, get_bucket, get_idempotency, get_publisher
from app.api.schemas import IngestBatch, IngestResponse
from app.core.config import get_settings
from app.db.session import get_session
from app.models import ServiceNode
from app.services.idempotency import IdempotencyStore
from app.services.queue import Publisher
from app.services.ratelimit import TokenBucket

router = APIRouter(prefix="/api/v1/ingest", tags=["ingest"])
log = logging.getLogger(__name__)
EVENTS_PER_MESSAGE = 100  # keeps each SQS body well under the 256 KB limit


@router.post("/events", status_code=202, response_model=IngestResponse)
async def ingest_events(
    batch: IngestBatch,
    request: Request,
    response: Response,
    idempotency_key: str = Header(min_length=8, max_length=128),
    session: AsyncSession = Depends(get_session),
    bucket: TokenBucket = Depends(get_bucket),
    idem: IdempotencyStore = Depends(get_idempotency),
    publisher: Publisher = Depends(get_publisher),
) -> IngestResponse:
    allowed, retry_after = await bucket.acquire(client_identity(request))
    if not allowed:
        raise HTTPException(429, "rate limited", headers={"Retry-After": str(max(1, round(retry_after)))})

    names = {e.service for e in batch.events}
    rows = await session.execute(select(ServiceNode.name, ServiceNode.id).where(ServiceNode.name.in_(names)))
    ids = {name: sid for name, sid in rows}
    unknown = sorted(names - ids.keys())
    if unknown:
        raise HTTPException(422, f"unknown services: {unknown}")

    if not await idem.claim("ingest", idempotency_key):
        response.status_code = 200
        return IngestResponse(status="duplicate")

    events = [
        {
            "id": str(uuid.uuid4()),
            "service_id": str(ids[e.service]),
            "occurred_at": e.occurred_at.isoformat(),
            "event_type": e.event_type.value,
            "severity": e.severity.value,
            "message": e.message,
            "attributes": e.attributes,
            "trace_id": e.trace_id,
            "idempotency_key": idempotency_key,
        }
        for e in batch.events
    ]
    bodies = [{"events": events[i : i + EVENTS_PER_MESSAGE]} for i in range(0, len(events), EVENTS_PER_MESSAGE)]
    try:
        await publisher.publish(get_settings().sqs_events_queue, bodies)
    except Exception:
        await idem.release("ingest", idempotency_key)  # let the client's retry through
        log.exception("failed to enqueue events")
        raise HTTPException(503, "queue unavailable") from None
    return IngestResponse(status="accepted", accepted=len(events))
