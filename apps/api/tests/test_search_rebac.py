from app.models.enums import VisibilityScope
from app.services.search import hybrid_search
from tests.factories import make_chunk, make_service, make_team, vec


async def test_team_a_never_sees_team_b_private_chunks(session) -> None:
    a, b = await make_team(session, "a"), await make_team(session, "b")
    mine = await make_chunk(session, a, "pool exhaustion runbook", vec(1))
    secret = await make_chunk(session, b, "pool exhaustion secret runbook", vec(1))  # identical match
    shared = await make_chunk(session, b, "pool exhaustion org-wide guide", vec(1),
                              scope=VisibilityScope.ORG)

    hits = await hybrid_search(
        session, team_id=a.id, query_text="pool exhaustion", query_embedding=vec(1)
    )
    ids = {h.chunk_id for h in hits}
    assert secret.id not in ids
    assert {mine.id, shared.id} <= ids

    # And symmetrically for B: A's private chunk is invisible.
    hits_b = await hybrid_search(
        session, team_id=b.id, query_text="pool exhaustion", query_embedding=vec(1)
    )
    assert mine.id not in {h.chunk_id for h in hits_b}
    assert secret.id in {h.chunk_id for h in hits_b}


async def test_acl_applies_to_vector_only_and_text_only_matches(session) -> None:
    a, b = await make_team(session, "a"), await make_team(session, "b")
    # B's chunk matches only by vector (no shared words), and only by text (orthogonal vector).
    vec_only = await make_chunk(session, b, "zzz", vec(5))
    text_only = await make_chunk(session, b, "ECONNREFUSED on port 5432", vec(9))
    hits = await hybrid_search(
        session, team_id=a.id, query_text="ECONNREFUSED", query_embedding=vec(5)
    )
    assert {h.chunk_id for h in hits}.isdisjoint({vec_only.id, text_only.id})


async def test_rrf_ranks_chunks_matching_both_signals_first(session) -> None:
    a = await make_team(session, "a")
    both = await make_chunk(session, a, "error ORA-00060 deadlock detected", vec(1, 2))
    vec_only = await make_chunk(session, a, "connection saturation guidance", vec(1, 2, 3))
    text_only = await make_chunk(session, a, "ORA-00060 appears in alert logs", vec(40))
    hits = await hybrid_search(
        session, team_id=a.id, query_text="ORA-00060", query_embedding=vec(1, 2)
    )
    assert hits[0].chunk_id == both.id
    assert hits[0].vector_rank is not None and hits[0].text_rank is not None
    by_id = {h.chunk_id: h for h in hits}
    assert by_id[vec_only.id].text_rank is None
    assert by_id[text_only.id].vector_rank is not None  # vector leg still ranks everything in pool
    assert hits[0].score > by_id[vec_only.id].score


async def test_service_filter_and_limit(session) -> None:
    a = await make_team(session, "a")
    svc = await make_service(session, "orders", a)
    c1 = await make_chunk(session, a, "orders runbook", vec(1))
    other = await make_chunk(session, a, "orders other", vec(1))
    from sqlalchemy import text
    await session.execute(text("update knowledge_documents set service_id=:s where id=:d"),
                          {"s": svc.id, "d": c1.document_id})
    hits = await hybrid_search(session, team_id=a.id, query_text="orders",
                               query_embedding=vec(1), service_id=svc.id)
    assert [h.chunk_id for h in hits] == [c1.id] and other.id not in {h.chunk_id for h in hits}
    assert len(await hybrid_search(session, team_id=a.id, query_text="orders",
                                   query_embedding=vec(1), limit=1)) == 1
