import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Incident,
    KnowledgeChunk,
    KnowledgeDocument,
    ServiceEdge,
    ServiceNode,
    Team,
    User,
)
from app.models.enums import (
    Criticality,
    DocumentKind,
    EventType,
    Role,
    Severity,
    VisibilityScope,
)
from app.services.embeddings import hash_embedding
from app.services.events import persist_events

# ---- topology -------------------------------------------------------------------------------
TEAMS = {"platform": "Platform", "commerce": "Commerce", "frontend": "Frontend"}
SERVICES: dict[str, tuple[str, Criticality]] = {
    "web-frontend": ("frontend", Criticality.HIGH),
    "checkout-gateway": ("commerce", Criticality.CRITICAL),
    "orders-api": ("commerce", Criticality.CRITICAL),
    "payments-api": ("commerce", Criticality.CRITICAL),
    "inventory-api": ("commerce", Criticality.MEDIUM),
    "auth-service": ("platform", Criticality.HIGH),
    "postgres-primary": ("platform", Criticality.CRITICAL),
    "redis-cache": ("platform", Criticality.HIGH),
}
# (caller, callee, protocol)
EDGES = [
    ("web-frontend", "checkout-gateway", "http"),
    ("checkout-gateway", "orders-api", "http"),
    ("checkout-gateway", "payments-api", "http"),
    ("checkout-gateway", "auth-service", "http"),
    ("orders-api", "postgres-primary", "postgres"),
    ("orders-api", "redis-cache", "redis"),
    ("orders-api", "inventory-api", "http"),
    ("inventory-api", "postgres-primary", "postgres"),
    ("payments-api", "auth-service", "http"),
]

DEMO_USERS = [
    ("oncall@example.com", "Sam Oncall (engineer)", Role.ENGINEER),
    ("viewer@example.com", "Vic Viewer (read-only)", Role.VIEWER),
]

# ---- knowledge ------------------------------------------------------------------------------
RUNBOOKS: list[tuple[str, DocumentKind, str, str]] = [
    ("Postgres connection pool exhaustion", DocumentKind.RUNBOOK, "postgres-primary",
     "Symptoms: too many connections, remaining connection slots are reserved, rising query "
     "latency, 504 from upstream gateways. Check pg_stat_activity for idle in transaction "
     "sessions and N+1 query patterns after a recent deploy. Mitigation: roll back the most "
     "recent orders-api deploy, then raise pool size or add pgbouncer."),
    ("Rotating secrets and bad config deploys", DocumentKind.RUNBOOK, "auth-service",
     "Symptoms: sudden burst of 401 Unauthorized across consumers right after a config or "
     "secret rotation deploy. Verify the signing key and JWT secret match across auth-service "
     "and its consumers. Mitigation: roll back the config deploy or restore the previous secret version."),
    ("Redis memory eviction storm", DocumentKind.RUNBOOK, "redis-cache",
     "Symptoms: evicted_keys climbing, cache miss rate spike, database CPU saturation as reads "
     "fall through to postgres. Check maxmemory and maxmemory-policy and any recent change that "
     "grew key size or removed TTLs. Mitigation: raise maxmemory, restore TTLs, shed load."),
    ("Postmortem: checkout outage caused by N+1 query", DocumentKind.POSTMORTEM, "orders-api",
     "A deploy to orders-api introduced an N+1 query loading order line items. Connection "
     "exhaustion on postgres-primary followed, cascading into checkout-gateway 504s. Rolling "
     "back the orders-api deploy restored service within 6 minutes."),
]


@dataclass(frozen=True)
class Step:
    offset: int  # seconds from scenario start
    service: str
    event_type: EventType
    severity: Severity
    message: str
    attributes: dict[str, Any] = field(default_factory=dict)
    count: int = 1
    spacing: int = 1


@dataclass(frozen=True)
class Scenario:
    name: str
    title: str
    root_service: str
    steps: list[Step]


SCENARIOS: dict[str, Scenario] = {
    "db_connection_exhaustion": Scenario(
        "db_connection_exhaustion",
        "Checkout 504s: orders-api exhausting postgres connections",
        "postgres-primary",
        [
            Step(0, "orders-api", EventType.DEPLOY, Severity.INFO,
                 "Deploy orders-api a91f3c: PR #482 'load line items per order'",
                 {"sha": "a91f3c", "pr": 482,
                  "diff": "-  items = db.query(Item).filter(Item.order_id.in_(ids))\n"
                          "+  for o in orders: o.items = db.query(Item).filter_by(order_id=o.id).all()"}),
            Step(30, "orders-api", EventType.LOG, Severity.WARN,
                 "slow query: SELECT * FROM items WHERE order_id=$1 took 1800ms", count=6, spacing=5),
            Step(75, "postgres-primary", EventType.METRIC_ANOMALY, Severity.ERROR,
                 "active connections 497/500 (too many connections)", {"metric": "pg_connections"}),
            Step(90, "postgres-primary", EventType.LOG, Severity.ERROR,
                 "FATAL: remaining connection slots are reserved for non-replication superuser", count=5),
            Step(110, "orders-api", EventType.LOG, Severity.ERROR,
                 "pool timeout acquiring connection after 30s", count=8, spacing=2),
            Step(130, "checkout-gateway", EventType.LOG, Severity.ERROR,
                 "upstream orders-api returned 504 Gateway Timeout", count=10, spacing=2),
            Step(150, "web-frontend", EventType.ALERT, Severity.FATAL,
                 "checkout success rate below 40% for 2m", {"alert": "checkout_slo"}),
        ],
    ),
    "bad_config_rotation": Scenario(
        "bad_config_rotation",
        "401 storm after secret rotation on auth-service",
        "auth-service",
        [
            Step(0, "auth-service", EventType.DEPLOY, Severity.INFO,
                 "Deploy auth-service 7be20d: rotate JWT signing secret",
                 {"sha": "7be20d", "pr": 511,
                  "diff": "-  JWT_SECRET: ${secrets.jwt_v1}\n+  JWT_SECRET: ${secrets.jwt_v2}"}),
            Step(10, "checkout-gateway", EventType.LOG, Severity.ERROR,
                 "401 Unauthorized: invalid token signature from auth-service", count=12, spacing=2),
            Step(25, "payments-api", EventType.LOG, Severity.ERROR,
                 "401 Unauthorized calling auth-service /introspect", count=8, spacing=2),
            Step(60, "web-frontend", EventType.ALERT, Severity.FATAL,
                 "login failure rate 92%", {"alert": "login_slo"}),
        ],
    ),
    "redis_eviction_storm": Scenario(
        "redis_eviction_storm",
        "Cache miss storm saturating postgres CPU",
        "redis-cache",
        [
            Step(0, "orders-api", EventType.DEPLOY, Severity.INFO,
                 "Deploy orders-api 31cc9e: cache full order payloads without TTL",
                 {"sha": "31cc9e", "pr": 530,
                  "diff": "-  cache.set(key, summary, ex=300)\n+  cache.set(key, full_order_payload)"}),
            Step(40, "redis-cache", EventType.METRIC_ANOMALY, Severity.WARN,
                 "used_memory at maxmemory, evicted_keys 12k/s", {"metric": "evicted_keys"}),
            Step(60, "redis-cache", EventType.LOG, Severity.ERROR,
                 "OOM command not allowed / key evicted under allkeys-lru", count=6, spacing=3),
            Step(80, "orders-api", EventType.LOG, Severity.WARN,
                 "cache miss rate 91%, falling through to postgres", count=8, spacing=3),
            Step(110, "postgres-primary", EventType.METRIC_ANOMALY, Severity.ERROR,
                 "cpu utilisation 98%", {"metric": "cpu"}),
            Step(130, "checkout-gateway", EventType.ALERT, Severity.FATAL,
                 "p99 latency 8s", {"alert": "checkout_latency"}),
        ],
    ),
}


async def seed_world(session: AsyncSession) -> dict[str, ServiceNode]:
    """Idempotently create the demo teams, 8-service topology, edges and runbooks."""
    teams: dict[str, Team] = {}
    for slug, name in TEAMS.items():
        t = (await session.execute(select(Team).where(Team.slug == slug))).scalar_one_or_none()
        if t is None:
            t = Team(slug=slug, name=name)
            session.add(t)
        teams[slug] = t
    await session.flush()

    nodes: dict[str, ServiceNode] = {}
    for name, (team_slug, tier) in SERVICES.items():
        n = (await session.execute(select(ServiceNode).where(ServiceNode.name == name))).scalar_one_or_none()
        if n is None:
            n = ServiceNode(name=name, team_id=teams[team_slug].id, tier=tier,
                            repo_url=f"https://git.example.com/acme/{name}")
            session.add(n)
        nodes[name] = n
    await session.flush()

    for email, name, role in DEMO_USERS:
        if not (await session.execute(select(User.id).where(User.email == email))).first():
            session.add(User(email=email, name=name, role=role, team_id=teams["platform"].id))

    for caller, callee, proto in EDGES:
        exists = (await session.execute(select(ServiceEdge.id).where(
            ServiceEdge.source_service_id == nodes[caller].id,
            ServiceEdge.target_service_id == nodes[callee].id))).first()
        if not exists:
            session.add(ServiceEdge(source_service_id=nodes[caller].id,
                                    target_service_id=nodes[callee].id, protocol=proto,
                                    criticality=nodes[callee].tier))

    for title, kind, svc, body in RUNBOOKS:
        if (await session.execute(select(KnowledgeDocument.id).where(KnowledgeDocument.title == title))).first():
            continue
        team = teams[SERVICES[svc][0]]
        doc = KnowledgeDocument(team_id=team.id, visibility_scope=VisibilityScope.ORG, kind=kind,
                                title=title, service_id=nodes[svc].id)
        session.add(doc)
        await session.flush()
        session.add(KnowledgeChunk(document_id=doc.id, team_id=team.id,
                                   visibility_scope=VisibilityScope.ORG, chunk_index=0,
                                   content=f"{title}. {body}", embedding=hash_embedding(f"{title}. {body}")))
    await session.flush()
    return nodes


async def run_scenario(
    session: AsyncSession, scenario: Scenario, now: datetime | None = None
) -> tuple[Incident, int]:
    """Seed the world, back-fill the scenario's event cascade so it ends at `now`, and open an
    incident on the root service. Events are written directly (same persist path as the queue
    worker) so the demo doesn't depend on a worker being up."""
    now = now or datetime.now(UTC)
    nodes = await seed_world(session)
    horizon = max(s.offset + (s.count - 1) * s.spacing for s in scenario.steps)
    start = now - timedelta(seconds=horizon)
    rows: list[dict[str, Any]] = []
    for step in scenario.steps:
        for i in range(step.count):
            rows.append({
                "id": uuid.uuid4(),
                "occurred_at": start + timedelta(seconds=step.offset + i * step.spacing),
                "service_id": nodes[step.service].id,
                "event_type": step.event_type,
                "severity": step.severity,
                "message": step.message,
                "attributes": {**step.attributes, "chaos_scenario": scenario.name},
            })
    await persist_events(session, rows)
    last = max(rows, key=lambda r: r["occurred_at"])
    root = nodes[scenario.root_service]
    incident = Incident(title=scenario.title, severity=Severity.FATAL, root_service_id=root.id,
                        team_id=root.team_id, trigger_event_id=last["id"])
    session.add(incident)
    await session.flush()
    return incident, len(rows)
