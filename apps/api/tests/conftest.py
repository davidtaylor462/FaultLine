import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import get_settings


@pytest.fixture
async def session():
    """Per-test transaction that is always rolled back. Skips if the DB isn't migrated."""
    engine = create_async_engine(get_settings().database_url)
    try:
        async with engine.connect() as probe:
            await probe.execute(text("select 1 from teams limit 1"))
    except Exception:
        await engine.dispose()
        pytest.skip("database not migrated/reachable")
    async with AsyncSession(engine) as s:
        yield s
        await s.rollback()
    await engine.dispose()
