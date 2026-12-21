# FaultLine

Autonomous incident root-cause investigation and GraphRAG war-room platform.

```
apps/api          FastAPI, async SQLAlchemy 2.0, Alembic, OpenTelemetry
apps/web          Next.js (App Router, TypeScript), @xyflow/react
infra/terraform   AWS modules (Phase 6)
infra/localstack  Local SQS/EventBridge bootstrap
```

## Local dev

```bash
cp .env.example .env
docker compose up -d                 # Postgres (pgvector), Redis, LocalStack
cd apps/api
python3 -m venv .venv && .venv/bin/pip install -e '.[dev]'
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --reload
.venv/bin/pytest
```

## Schema highlights (migration `0001`)

- `service_events`: RANGE-partitioned by day. `create_service_events_partition(date)` adds
  partitions; retention is `DROP TABLE service_events_YYYYMMDD`.
- `knowledge_chunks`: HNSW (`m=16, ef_construction=64`, cosine) + GIN `tsvector` +
  `team_id`/`visibility_scope` for in-query ReBAC.
- `agent_checkpoints`: append-only, enforced by a trigger.

## Roadmap

1. Monorepo, OTel, schema (done)
2. Topology recursive CTE and ReBAC hybrid search
3. Idempotent ingest, Redis fan-out, chaos simulator
4. LLM gateway and checkpointed agent
5. Next.js war room
6. Terraform and CI
