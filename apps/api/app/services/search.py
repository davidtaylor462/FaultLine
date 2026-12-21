import uuid
from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

# One statement: ACL filter + vector ranking + full-text ranking + RRF fusion.
# The ReBAC predicate (`acl`) is applied inside *both* retrieval legs, so unauthorised chunks
# are never candidates and nothing is post-filtered in Python.
#
# Visibility rule: a chunk is readable if it belongs to the caller's team, or is org-wide.
_HYBRID_SQL = text(
    """
    WITH vec AS (
        SELECT c.id, row_number() OVER (ORDER BY c.embedding <=> CAST(:emb AS vector)) AS rnk
        FROM knowledge_chunks c
        WHERE (c.team_id = :team_id OR c.visibility_scope = 'org')
          AND (CAST(:service_id AS uuid) IS NULL OR c.document_id IN (
                SELECT id FROM knowledge_documents WHERE service_id = CAST(:service_id AS uuid)))
        ORDER BY c.embedding <=> CAST(:emb AS vector)
        LIMIT :pool
    ),
    fts AS (
        SELECT c.id,
               row_number() OVER (ORDER BY ts_rank_cd(c.search_vector, q.query) DESC) AS rnk
        FROM knowledge_chunks c, websearch_to_tsquery('english', :q) AS q(query)
        WHERE c.search_vector @@ q.query
          AND (c.team_id = :team_id OR c.visibility_scope = 'org')
          AND (CAST(:service_id AS uuid) IS NULL OR c.document_id IN (
                SELECT id FROM knowledge_documents WHERE service_id = CAST(:service_id AS uuid)))
        ORDER BY ts_rank_cd(c.search_vector, q.query) DESC
        LIMIT :pool
    ),
    fused AS (
        SELECT COALESCE(v.id, f.id) AS id,
               COALESCE(1.0 / (:rrf_k + v.rnk), 0) + COALESCE(1.0 / (:rrf_k + f.rnk), 0) AS score,
               v.rnk AS vector_rank, f.rnk AS text_rank
        FROM vec v FULL OUTER JOIN fts f ON v.id = f.id
    )
    SELECT c.id, c.document_id, d.title, c.content, fused.score,
           fused.vector_rank, fused.text_rank
    FROM fused
    JOIN knowledge_chunks c ON c.id = fused.id
    JOIN knowledge_documents d ON d.id = c.document_id
    ORDER BY fused.score DESC, c.id
    LIMIT :limit
    """
)


@dataclass(frozen=True)
class SearchHit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    content: str
    score: float
    vector_rank: int | None
    text_rank: int | None


def to_pgvector(embedding: Sequence[float]) -> str:
    return "[" + ",".join(f"{x:.8g}" for x in embedding) + "]"


async def hybrid_search(
    session: AsyncSession,
    *,
    team_id: uuid.UUID,
    query_text: str,
    query_embedding: Sequence[float],
    limit: int = 10,
    pool: int = 50,
    rrf_k: int = 60,
    service_id: uuid.UUID | None = None,
) -> list[SearchHit]:
    """Reciprocal Rank Fusion of pgvector cosine ranking and tsvector ranking, ACL-filtered in SQL."""
    rows = await session.execute(
        _HYBRID_SQL,
        {
            "emb": to_pgvector(query_embedding),
            "q": query_text,
            "team_id": team_id,
            "service_id": service_id,
            "pool": pool,
            "rrf_k": rrf_k,
            "limit": limit,
        },
    )
    return [SearchHit(r[0], r[1], r[2], r[3], float(r[4]), r[5], r[6]) for r in rows]
