from typing import Any, cast

from sqlalchemy import CursorResult
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ServiceEvent


async def persist_events(session: AsyncSession, events: list[dict[str, Any]]) -> int:
    """Bulk insert. Event ids are minted at ingest, so SQS redelivery is a no-op
    (ON CONFLICT DO NOTHING on the partitioned PK). Returns rows actually inserted."""
    if not events:
        return 0
    stmt = (
        insert(ServiceEvent)
        .values(events)
        .on_conflict_do_nothing(index_elements=["id", "occurred_at"])
    )
    result = await session.execute(stmt)
    return cast(CursorResult[Any], result).rowcount or 0
