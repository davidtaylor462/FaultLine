import uuid
from typing import Any

from sqlalchemy import Enum, ForeignKey, Index, String, UniqueConstraint
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAt, UUIDPk
from app.models.enums import Criticality, Role


def enum_col(enum_cls: type, name: str) -> Enum:
    # VARCHAR + CHECK keeps migrations simple (no CREATE TYPE / ALTER TYPE churn).
    return Enum(
        enum_cls,
        name=name,
        native_enum=False,
        create_constraint=True,
        values_callable=lambda e: [m.value for m in e],
        length=32,
    )


class Team(UUIDPk, CreatedAt, Base):
    __tablename__ = "teams"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    slug: Mapped[str] = mapped_column(String(120), unique=True)

    users: Mapped[list["User"]] = relationship(back_populates="team")
    services: Mapped[list["ServiceNode"]] = relationship(back_populates="team")


class User(UUIDPk, CreatedAt, Base):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True)
    name: Mapped[str] = mapped_column(String(120))
    role: Mapped[Role] = mapped_column(enum_col(Role, "user_role"), default=Role.ENGINEER)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), index=True)

    team: Mapped[Team] = relationship(back_populates="users")


class ServiceNode(UUIDPk, CreatedAt, Base):
    __tablename__ = "service_nodes"

    name: Mapped[str] = mapped_column(String(120), unique=True)
    team_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("teams.id"), index=True)
    tier: Mapped[Criticality] = mapped_column(
        enum_col(Criticality, "service_tier"), default=Criticality.MEDIUM
    )
    repo_url: Mapped[str | None] = mapped_column(String(500))
    attributes: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, server_default="{}")

    team: Mapped[Team] = relationship(back_populates="services")


class ServiceEdge(UUIDPk, CreatedAt, Base):
    """Directed dependency: `source` calls / depends on `target`.

    Blast radius of a degraded service T = everything that transitively depends on T,
    i.e. a recursive walk over edges where target_service_id = T (upstream callers).
    """

    __tablename__ = "service_edges"
    __table_args__ = (
        UniqueConstraint("source_service_id", "target_service_id", name="uq_service_edges_pair"),
        Index("ix_service_edges_target", "target_service_id", "source_service_id"),
    )

    source_service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_nodes.id", ondelete="CASCADE")
    )
    target_service_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("service_nodes.id", ondelete="CASCADE")
    )
    protocol: Mapped[str] = mapped_column(String(32), default="http")
    criticality: Mapped[Criticality] = mapped_column(
        enum_col(Criticality, "edge_criticality"), default=Criticality.MEDIUM
    )


