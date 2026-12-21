import uuid
from dataclasses import dataclass

from sqlalchemy import all_, func, literal, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ServiceEdge, ServiceNode, Team


@dataclass(frozen=True)
class ImpactedService:
    service_id: uuid.UUID
    name: str
    hops: int
    team_id: uuid.UUID
    team_name: str


async def get_blast_radius(
    session: AsyncSession, service_id: uuid.UUID, max_depth: int = 5
) -> list[ImpactedService]:
    """Every service that transitively depends on `service_id` (its callers), nearest first.

    Edges point caller -> callee, so we walk *backwards*: from a degraded target to the sources
    that call it. `path` guards against dependency cycles; if a service is reachable by several
    routes the shortest hop count wins.
    """
    walk = (
        select(
            ServiceEdge.source_service_id.label("service_id"),
            literal(1).label("depth"),
            array([ServiceEdge.target_service_id, ServiceEdge.source_service_id]).label("path"),
        )
        .where(ServiceEdge.target_service_id == service_id)
        .cte("walk", recursive=True)
    )
    step = select(
        ServiceEdge.source_service_id,
        walk.c.depth + 1,
        func.array_append(walk.c.path, ServiceEdge.source_service_id),
    ).where(
        ServiceEdge.target_service_id == walk.c.service_id,
        walk.c.depth < max_depth,
        ServiceEdge.source_service_id != all_(walk.c.path),
    )
    walk = walk.union_all(step)

    nearest = (
        select(walk.c.service_id, func.min(walk.c.depth).label("hops"))
        .group_by(walk.c.service_id)
        .subquery()
    )
    stmt = (
        select(ServiceNode.id, ServiceNode.name, nearest.c.hops, Team.id, Team.name)
        .join(nearest, nearest.c.service_id == ServiceNode.id)
        .join(Team, Team.id == ServiceNode.team_id)
        .order_by(nearest.c.hops, ServiceNode.name)
    )
    rows = (await session.execute(stmt)).all()
    return [ImpactedService(r[0], r[1], r[2], r[3], r[4]) for r in rows]
