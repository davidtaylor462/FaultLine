from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, Field

from app.models.enums import EventType, Severity


class EventIn(BaseModel):
    service: str
    event_type: EventType
    severity: Severity = Severity.INFO
    message: str = Field(max_length=8000)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    attributes: dict[str, Any] = Field(default_factory=dict)
    trace_id: str | None = Field(default=None, max_length=32)


class IngestBatch(BaseModel):
    events: list[EventIn] = Field(min_length=1, max_length=500)


class IngestResponse(BaseModel):
    status: str  # "accepted" | "duplicate"
    accepted: int = 0


class ChaosResponse(BaseModel):
    scenario: str
    incident_id: str
    services: int
    events_emitted: int
