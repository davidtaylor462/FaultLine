"""Integration tests for Postgres-specific schema features. Requires `alembic upgrade head`
against DATABASE_URL (docker compose Postgres); skipped when the DB is unreachable."""

import uuid
from datetime import UTC, datetime

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession


async def test_events_route_to_daily_partition(session: AsyncSession) -> None:
    now = datetime.now(UTC)
    row = await session.execute(
        text(
            "insert into service_events (occurred_at, service_id, event_type, severity, message)"
            " values (:t, :s, 'log', 'error', 'boom') returning tableoid::regclass::text"
        ),
        {"t": now, "s": uuid.uuid4()},
    )
    assert row.scalar_one() == f"service_events_{now:%Y%m%d}"


async def test_indexes_present(session: AsyncSession) -> None:
    rows = await session.execute(
        text("select indexdef from pg_indexes where tablename = 'knowledge_chunks'")
    )
    defs = " ".join(r[0] for r in rows)
    assert "USING hnsw" in defs and "vector_cosine_ops" in defs and "m='16'" in defs
    assert "ef_construction='64'" in defs
    assert "USING gin (search_vector)" in defs


async def test_checkpoints_are_append_only(session: AsyncSession) -> None:
    team = (await session.execute(text(
        "insert into teams (name, slug) values ('t', 't-' || gen_random_uuid()) returning id"
    ))).scalar_one()
    svc = (await session.execute(text(
        "insert into service_nodes (name, team_id, tier, attributes)"
        " values ('s-' || gen_random_uuid(), :t, 'medium', '{}') returning id"
    ), {"t": team})).scalar_one()
    inc = (await session.execute(text(
        "insert into incidents (title, status, severity, root_service_id, team_id)"
        " values ('i','open','error',:s,:t) returning id"
    ), {"s": svc, "t": team})).scalar_one()
    run = (await session.execute(text(
        "insert into investigation_runs (incident_id, state, context) values (:i,'INIT','{}') returning id"
    ), {"i": inc})).scalar_one()
    await session.execute(text(
        "insert into agent_checkpoints (run_id, seq, step_name) values (:r, 1, 'INIT')"
    ), {"r": run})
    with pytest.raises(DBAPIError, match="append-only"):
        await session.execute(text("update agent_checkpoints set seq = 2"))
    await session.rollback()
