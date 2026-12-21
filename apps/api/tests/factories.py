import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    KnowledgeChunk,
    KnowledgeDocument,
    ServiceEdge,
    ServiceNode,
    Team,
)
from app.models.enums import DocumentKind, VisibilityScope
from app.models.knowledge import EMBEDDING_DIM


def vec(*hot: int) -> list[float]:
    """Unit-ish vector with 1.0 at the given dimensions: cosine distance is easy to reason about."""
    v = [0.0] * EMBEDDING_DIM
    for i in hot:
        v[i] = 1.0
    return v


async def make_team(s: AsyncSession, name: str) -> Team:
    t = Team(name=f"{name}-{uuid.uuid4().hex[:6]}", slug=f"{name}-{uuid.uuid4().hex[:6]}")
    s.add(t)
    await s.flush()
    return t


async def make_service(s: AsyncSession, name: str, team: Team) -> ServiceNode:
    n = ServiceNode(name=f"{name}-{uuid.uuid4().hex[:6]}", team_id=team.id)
    s.add(n)
    await s.flush()
    return n


async def link(s: AsyncSession, caller: ServiceNode, callee: ServiceNode) -> None:
    s.add(ServiceEdge(source_service_id=caller.id, target_service_id=callee.id))
    await s.flush()


async def make_chunk(
    s: AsyncSession,
    team: Team,
    content: str,
    embedding: list[float],
    scope: VisibilityScope = VisibilityScope.TEAM,
    title: str = "doc",
) -> KnowledgeChunk:
    doc = KnowledgeDocument(
        team_id=team.id, visibility_scope=scope, kind=DocumentKind.RUNBOOK, title=title
    )
    s.add(doc)
    await s.flush()
    c = KnowledgeChunk(
        document_id=doc.id,
        team_id=team.id,
        visibility_scope=scope,
        chunk_index=0,
        content=content,
        embedding=embedding,
    )
    s.add(c)
    await s.flush()
    return c


async def make_user(s: AsyncSession, team: Team, role: str = "engineer"):
    from app.models import User
    from app.models.enums import Role

    u = User(email=f"{uuid.uuid4().hex[:8]}@example.com", name="u", role=Role(role), team_id=team.id)
    s.add(u)
    await s.flush()
    return u
