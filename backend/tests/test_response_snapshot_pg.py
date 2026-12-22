"""Concurrent crowd updates against the disposable PostgreSQL instance used by CI."""

import asyncio
import os
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.infrastructure.postgres.models import CrowdSnapshot
from app.modules.responses.service import _optimistic_snapshot

DB_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set"),
]


async def test_concurrent_first_votes_do_not_drop_crowd_counts() -> None:
    schema = f"crowd_snapshot_{uuid4().hex}"
    url = DB_URL.replace("postgresql://", "postgresql+asyncpg://", 1)
    engine = create_async_engine(
        url,
        connect_args={"server_settings": {"search_path": schema, "lock_timeout": "10s"}},
    )
    moment_id, first, second = uuid4(), uuid4(), uuid4()
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(
                text("CREATE TYPE volume_state AS ENUM ('nascent', 'building', 'mature')")
            )
            await conn.execute(text("CREATE TABLE moments (id uuid PRIMARY KEY)"))
            await conn.execute(text("INSERT INTO moments (id) VALUES (:id)"), {"id": moment_id})
            await conn.run_sync(CrowdSnapshot.__table__.create)
        sessions = async_sessionmaker(engine, expire_on_commit=False)

        async def vote(option_id):
            async with sessions.begin() as session:
                await _optimistic_snapshot(session, moment_id, option_id)

        await asyncio.gather(*(vote(option) for option in [first, second] * 4))

        async with sessions() as session:
            snapshot = await session.get(CrowdSnapshot, moment_id)
            assert snapshot is not None
            assert snapshot.total_responses == snapshot.version == 8
            assert snapshot.option_counts == {str(first): 4, str(second): 4}
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()
