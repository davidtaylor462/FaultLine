from sqlalchemy import func, select

from app.models import Incident, ServiceEdge, ServiceEvent, ServiceNode
from app.services.chaos import SCENARIOS, seed_world
from app.services.embeddings import hash_embedding
from app.services.search import hybrid_search
from app.services.topology import get_blast_radius
from tests.factories import make_team


async def test_trigger_creates_incident_events_and_enqueues_investigation(client, session, publisher) -> None:
    r = await client.post("/api/v1/chaos/scenarios/db_connection_exhaustion")
    assert r.status_code == 200
    data = r.json()
    assert data["services"] == 8 and data["events_emitted"] > 30
    incident = await session.get(Incident, data["incident_id"])
    assert incident is not None and incident.trigger_event_id is not None
    count = (await session.execute(select(func.count()).select_from(ServiceEvent))).scalar_one()
    assert count >= data["events_emitted"]
    assert publisher.sent[-1][1] == {"type": "incident.opened", "incident_id": data["incident_id"]}


async def test_unknown_scenario_404(client) -> None:
    assert (await client.post("/api/v1/chaos/scenarios/nope")).status_code == 404
    names = {s["name"] for s in (await client.get("/api/v1/chaos/scenarios")).json()}
    assert names == set(SCENARIOS) and len(names) == 3


async def test_seed_is_idempotent_and_topology_is_walkable(session) -> None:
    await seed_world(session)
    await seed_world(session)
    nodes = (await session.execute(select(func.count()).select_from(ServiceNode)
                                   .where(ServiceNode.name.in_(["web-frontend", "orders-api", "postgres-primary"])))).scalar_one()
    assert nodes == 3
    n_edges = (await session.execute(select(func.count()).select_from(ServiceEdge))).scalar_one()
    assert n_edges >= 9
    world = await seed_world(session)
    radius = {r.name: r.hops for r in await get_blast_radius(session, world["postgres-primary"].id)}
    assert radius["orders-api"] == 1 and radius["inventory-api"] == 1
    assert radius["checkout-gateway"] == 2 and radius["web-frontend"] == 3


async def test_every_scenario_runs_and_runbooks_are_retrievable(client, session) -> None:
    for name in SCENARIOS:
        assert (await client.post(f"/api/v1/chaos/scenarios/{name}")).status_code == 200
    other = await make_team(session, "other")  # a team with no docs still sees org-wide runbooks
    q = "too many connections postgres pool exhaustion 504"
    hits = await hybrid_search(session, team_id=other.id, query_text=q, query_embedding=hash_embedding(q))
    assert hits[0].title == "Postgres connection pool exhaustion"
    q2 = "401 unauthorized after secret rotation"
    hits = await hybrid_search(session, team_id=other.id, query_text=q2, query_embedding=hash_embedding(q2))
    assert hits[0].title == "Rotating secrets and bad config deploys"
