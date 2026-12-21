from app.services.topology import get_blast_radius
from tests.factories import link, make_service, make_team


async def test_blast_radius_walks_callers_with_hops_and_owners(session) -> None:
    platform, payments = await make_team(session, "platform"), await make_team(session, "payments")
    db = await make_service(session, "postgres", platform)
    orders = await make_service(session, "orders-api", platform)
    checkout = await make_service(session, "checkout", payments)
    web = await make_service(session, "web", payments)
    unrelated = await make_service(session, "billing", payments)
    await link(session, orders, db)
    await link(session, checkout, orders)
    await link(session, web, checkout)
    await link(session, unrelated, web)  # depends on web, so 4 hops from db

    result = await get_blast_radius(session, db.id)
    assert [(r.service_id, r.hops) for r in result] == [
        (orders.id, 1), (checkout.id, 2), (web.id, 3), (unrelated.id, 4),
    ]
    assert result[0].team_id == platform.id and result[1].team_id == payments.id
    assert result[1].team_name == payments.name


async def test_blast_radius_respects_max_depth(session) -> None:
    t = await make_team(session, "t")
    nodes = [await make_service(session, f"s{i}", t) for i in range(4)]
    for caller, callee in zip(nodes[1:], nodes[:-1], strict=True):
        await link(session, caller, callee)
    result = await get_blast_radius(session, nodes[0].id, max_depth=2)
    assert [r.service_id for r in result] == [nodes[1].id, nodes[2].id]


async def test_blast_radius_handles_cycles_and_diamonds(session) -> None:
    t = await make_team(session, "t")
    db, a, b, top = [await make_service(session, n, t) for n in ("db", "a", "b", "top")]
    await link(session, a, db)
    await link(session, b, db)
    await link(session, top, a)
    await link(session, top, b)  # diamond: top reachable two ways
    await link(session, db, top)  # cycle back to the degraded service
    result = await get_blast_radius(session, db.id)
    hops = {r.service_id: r.hops for r in result}
    assert hops == {a.id: 1, b.id: 1, top.id: 2}  # each once, shortest path, db itself excluded


async def test_blast_radius_empty_for_leaf_caller(session) -> None:
    t = await make_team(session, "t")
    lone = await make_service(session, "lone", t)
    assert await get_blast_radius(session, lone.id) == []
