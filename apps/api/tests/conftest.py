import fakeredis
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.api.deps import get_publisher
from app.core.config import get_settings
from app.core.redis import get_redis
from app.db.session import get_session
from app.main import app
from app.services.queue import InMemoryPublisher


@pytest.fixture
async def session():
    """Each test runs inside an outer transaction that is always rolled back; the session
    uses SAVEPOINTs so code under test may call commit(). Skips if the DB isn't migrated."""
    engine = create_async_engine(get_settings().database_url)
    try:
        conn = await engine.connect()
        await conn.execute(text("select 1 from teams limit 1"))
        await conn.rollback()
    except Exception:
        await engine.dispose()
        pytest.skip("database not migrated/reachable")
    trans = await conn.begin()
    async with AsyncSession(bind=conn, join_transaction_mode="create_savepoint", expire_on_commit=False) as s:
        yield s
    await trans.rollback()
    await conn.close()
    await engine.dispose()


@pytest.fixture
def redis_server() -> fakeredis.FakeServer:
    return fakeredis.FakeServer()


@pytest.fixture
def fake_redis(redis_server):
    return fakeredis.FakeAsyncRedis(server=redis_server)


@pytest.fixture
def publisher() -> InMemoryPublisher:
    return InMemoryPublisher()


@pytest.fixture
async def client(session, redis_server, publisher):
    async def _session():
        yield session

    app.dependency_overrides[get_session] = _session
    app.dependency_overrides[get_redis] = lambda: fakeredis.FakeAsyncRedis(server=redis_server)
    app.dependency_overrides[get_publisher] = lambda: publisher
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()
