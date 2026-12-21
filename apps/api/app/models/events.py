import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import DateTime, Index, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base
from app.models.core import enum_col
from app.models.enums import EventType, Severity


class ServiceEvent(Base):
    """Time-series logs / deploys / anomalies. RANGE-partitioned by day on `occurred_at`.

    The partition key must be part of the primary key, hence the composite PK. The
    partitions themselves are created by migration DDL (see 0001), not by the ORM.
    """

    __tablename__ = "service_events"
    __table_args__ = (
        Index("ix_service_events_service_time", "service_id", "occurred_at"),
        Index("ix_service_events_type_time", "event_type", "occurred_at"),
        {"postgresql_partition_by": "RANGE (occurred_at)"},
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4, server_default=func.gen_random_uuid()
    )
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    # No FK enforcement from a partitioned table is needed for ingest speed; service_id is validated at the API.
    service_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    event_type: Mapped[EventType] = mapped_column(enum_col(EventType, "event_type"))
    severity: Mapped[Severity] = mapped_column(enum_col(Severity, "event_severity"), default=Severity.INFO)
    message: Mapped[str] = mapped_column(Text)
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    trace_id: Mapped[str | None] = mapped_column(String(32))
    idempotency_key: Mapped[str | None] = mapped_column(String(128))


