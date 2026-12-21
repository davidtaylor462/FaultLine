import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAt, UUIDPk
from app.models.core import enum_col
from app.models.enums import IncidentStatus, RunState, Severity


class Incident(UUIDPk, CreatedAt, Base):
    __tablename__ = "incidents"

    title: Mapped[str] = mapped_column(String(300))
    status: Mapped[IncidentStatus] = mapped_column(
        enum_col(IncidentStatus, "incident_status"), default=IncidentStatus.OPEN, index=True
    )
    severity: Mapped[Severity] = mapped_column(enum_col(Severity, "incident_severity"))
    root_service_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("service_nodes.id"), index=True)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), index=True)
    trigger_event_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    runs: Mapped[list["InvestigationRun"]] = relationship(back_populates="incident")


class InvestigationRun(UUIDPk, CreatedAt, Base):
    __tablename__ = "investigation_runs"

    incident_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("incidents.id", ondelete="CASCADE"), index=True
    )
    state: Mapped[RunState] = mapped_column(
        enum_col(RunState, "run_state"), default=RunState.INIT, index=True
    )
    trace_id: Mapped[str | None] = mapped_column(String(32))
    context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    proposed_remediation: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    approval_idempotency_key: Mapped[str | None] = mapped_column(String(128), unique=True)
    approved_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    incident: Mapped[Incident] = relationship(back_populates="runs")
    checkpoints: Mapped[list["AgentCheckpoint"]] = relationship(
        back_populates="run", order_by="AgentCheckpoint.seq"
    )


class AgentCheckpoint(UUIDPk, CreatedAt, Base):
    """Append-only step record (immutability enforced by a DB trigger in migration 0001)."""

    __tablename__ = "agent_checkpoints"
    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_agent_checkpoints_run_seq"),)

    run_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("investigation_runs.id", ondelete="CASCADE"), index=True
    )
    seq: Mapped[int] = mapped_column(Integer)
    step_name: Mapped[RunState] = mapped_column(enum_col(RunState, "checkpoint_step"))
    input_context: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")
    tool_calls: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    reasoning_summary: Mapped[str | None] = mapped_column(Text)
    citations: Mapped[list[Any]] = mapped_column(JSONB, default=list, server_default="[]")
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(4, 3))
    otel_span_id: Mapped[str | None] = mapped_column(String(16))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[int | None] = mapped_column(Integer)

    run: Mapped[InvestigationRun] = relationship(back_populates="checkpoints")


class LlmTrace(UUIDPk, CreatedAt, Base):
    __tablename__ = "llm_traces"
    __table_args__ = (Index("ix_llm_traces_trace", "trace_id"),)

    run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("investigation_runs.id", ondelete="SET NULL"), index=True
    )
    checkpoint_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_checkpoints.id", ondelete="SET NULL")
    )
    trace_id: Mapped[str | None] = mapped_column(String(32))
    span_id: Mapped[str | None] = mapped_column(String(16))
    provider: Mapped[str] = mapped_column(String(64))
    model: Mapped[str] = mapped_column(String(120))
    prompt_tokens: Mapped[int] = mapped_column(Integer, default=0)
    completion_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=0)
    latency_ms: Mapped[int] = mapped_column(Integer, default=0)
    ttft_ms: Mapped[int | None] = mapped_column(Integer)
    cache_hit: Mapped[bool] = mapped_column(Boolean, default=False)
    fallback_used: Mapped[bool] = mapped_column(Boolean, default=False)
    error: Mapped[str | None] = mapped_column(Text)
