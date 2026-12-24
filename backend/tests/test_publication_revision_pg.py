"""PostgreSQL coverage for transactional publication-history revision tracking."""

from __future__ import annotations

import asyncio
import os
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.infrastructure.postgres.models import Category, ContentItem, Moment, MomentOption
from app.modules.content.duplicates import duplicate_reason
from app.modules.content.publication_history import (
    get_publication_context,
    history_load_counts,
    read_publication_revision,
    reset_publication_context,
)
from app.modules.content.topics import acquire_publication_lock, attach_moment_metadata

DB_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set"),
]

ENUMS = {
    "moment_type": "('predict', 'pulse', 'reaction')",
    "moment_status": "('draft', 'scheduled', 'ready', 'live', 'closed', 'retired')",
    "restricted_topic": "('none', 'health', 'tragedy', 'election')",
    "scoring_mode": "('none', 'correct_option')",
}
TABLES = [Category.__table__, Moment.__table__, MomentOption.__table__, ContentItem.__table__]


def _url(raw: str) -> str:
    return raw.replace("postgresql://", "postgresql+asyncpg://", 1) if raw.startswith("postgresql://") else raw


@pytest.fixture
async def db():
    engine = create_async_engine(_url(DB_URL), poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DROP TABLE IF EXISTS moment_options, moments, content_items, categories, "
                "publication_history_state, content_topics, generation_runs, content_windows, users CASCADE"
            )
        )
        await conn.execute(text("DROP FUNCTION IF EXISTS bump_publication_history_state() CASCADE"))
        for name, values in ENUMS.items():
            await conn.execute(text(f"DROP TYPE IF EXISTS {name} CASCADE"))
            await conn.execute(text(f"CREATE TYPE {name} AS ENUM {values}"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.execute(text("CREATE TABLE users (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE content_windows (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE content_topics (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE generation_runs (id uuid PRIMARY KEY)"))
        await conn.run_sync(lambda sync_conn: Category.metadata.create_all(sync_conn, tables=TABLES))
        migration = Path(__file__).resolve().parents[2] / "supabase" / "migrations" / "0024_publication_history_revision.sql"
        raw = migration.read_text(encoding="utf-8")
        sql = "\n".join(line for line in raw.splitlines() if not line.strip().startswith("--"))
        raw_conn = await conn.get_raw_connection()
        await raw_conn.driver_connection.execute(sql)
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    try:
        yield factory
    finally:
        await engine.dispose()
        reset_publication_context()


async def _seed(session: AsyncSession, prompt: str = "Which city is known as the Pink City?", **overrides) -> Moment:
    category = Category(slug=f"indian-foods-{uuid4().hex[:8]}", name="Indian foods")
    session.add(category)
    await session.flush()
    moment = Moment(
        type="pulse",
        category_id=category.id,
        status=overrides.get("status", "live"),
        prompt=prompt,
        prompt_hi=overrides.get("prompt_hi"),
        content_lang=overrides.get("content_lang", "en"),
        scoring_mode="none",
        content_format="poll",
        content_concept_id=overrides.get("content_concept_id"),
        topic_id=overrides.get("topic_id"),
    )
    session.add(moment)
    await session.flush()
    return moment


async def test_cms_prompt_edit_invalidation(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        assert first.history[0].prompt == "Which city is known as the Pink City?"
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.prompt = "Which city is famous for its palaces and lakes?"
        row.updated_at = datetime.now(UTC)
        await session.commit()
    async with db() as session:
        second = await get_publication_context(session)
        assert second.history[0].prompt == "Which city is famous for its palaces and lakes?"
        assert history_load_counts()["full"] == 2


async def test_hindi_prompt_edit_invalidation(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session, prompt_hi="गुलाबी शहर कौन-सा है?")
        moment_id = moment.id
        before = await read_publication_revision(session)
        await session.commit()
    async with db() as session:
        await get_publication_context(session)
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.prompt_hi = "गुलाबी नगर किस शहर को कहते हैं?"
        await session.commit()
        after = await read_publication_revision(session)
        assert after.revision > before.revision
        assert after.mutations > before.mutations
    async with db() as session:
        await get_publication_context(session)
        assert history_load_counts()["full"] == 2


async def test_concept_and_topic_updates_invalidate(db) -> None:
    reset_publication_context()
    topic_id = uuid4()
    async with db() as session:
        await session.execute(text("INSERT INTO content_topics (id) VALUES (:id)"), {"id": topic_id})
        moment = await _seed(session, content_concept_id="concept:pink-city")
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        await get_publication_context(session)
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.content_concept_id = "concept:jaipur"
        row.topic_id = topic_id
        await session.commit()
    async with db() as session:
        updated = await get_publication_context(session)
        assert updated.history[0].concept_id == "concept:jaipur"
        assert updated.history[0].topic_id == str(topic_id)


async def test_status_change_invalidation(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session, status="live")
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        await get_publication_context(session)
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.status = "retired"
        await session.commit()
    async with db() as session:
        updated = await get_publication_context(session)
        assert updated.history[0].status == "retired"


async def test_inserts_and_deletes_invalidate(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        assert len(first.history) == 1
        await _seed(session, prompt="What's a fair snack price at the cinema?")
        await session.commit()
    async with db() as session:
        after_insert = await get_publication_context(session)
        assert len(after_insert.history) == 2
        assert history_load_counts()["delta"] == 1
        assert history_load_counts()["full"] == 1
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        await session.delete(row)
        await session.commit()
    async with db() as session:
        after_delete = await get_publication_context(session)
        assert len(after_delete.history) == 1
        assert history_load_counts()["full"] == 2


async def test_raw_sql_updates_invalidate(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        await get_publication_context(session)
        before = await read_publication_revision(session)
    async with db() as session:
        await session.execute(
            text("UPDATE moments SET prompt = :prompt WHERE id = :id"),
            {"prompt": "Which Indian city is called the Pink City?", "id": moment_id},
        )
        await session.commit()
        after = await read_publication_revision(session)
        assert after.revision > before.revision
    async with db() as session:
        updated = await get_publication_context(session)
        assert updated.history[0].prompt == "Which Indian city is called the Pink City?"


async def test_independent_api_worker_cache_invalidation(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        worker_a = await get_publication_context(session)
        before = worker_a.revision
    async with db() as session:
        await session.execute(
            text("UPDATE moments SET prompt = :prompt WHERE id = :id"),
            {"prompt": "Which city is famous for Hawa Mahal?", "id": moment_id},
        )
        await session.commit()
    async with db() as session:
        worker_a_after = await get_publication_context(session)
        assert worker_a_after.history[0].prompt == "Which city is famous for Hawa Mahal?"
        assert worker_a_after.revision != before
    reset_publication_context()
    async with db() as session:
        worker_b = await get_publication_context(session)
        assert worker_b.history[0].prompt == "Which city is famous for Hawa Mahal?"
        assert worker_b.revision == worker_a_after.revision


async def test_concurrent_cms_edit_during_publication(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()

    started = asyncio.Event()
    release = asyncio.Event()

    async def publishing() -> None:
        async with db() as session:
            await acquire_publication_lock(session)
            await get_publication_context(session)
            started.set()
            await release.wait()
            await session.commit()

    async def cms_edit() -> str:
        await started.wait()
        async with db() as session:
            await acquire_publication_lock(session)
            row = await session.get(Moment, moment_id)
            assert row is not None
            row.prompt = "Which city is famous for its palaces and lakes?"
            await session.commit()
            return row.prompt

    publisher = asyncio.create_task(publishing())
    editor = asyncio.create_task(cms_edit())
    await started.wait()
    await asyncio.sleep(0.05)
    assert not editor.done()
    release.set()
    await publisher
    assert await editor == "Which city is famous for its palaces and lakes?"
    async with db() as session:
        context = await get_publication_context(session)
        assert context.history[0].prompt == "Which city is famous for its palaces and lakes?"


async def test_concurrent_candidate_publication(db) -> None:
    reset_publication_context()
    async with db() as session:
        category = Category(slug="indian-foods", name="Indian foods")
        session.add(category)
        await session.flush()
        category_id = category.id
        await session.commit()

    prompt = "How would you make leftover dosa a late-night snack?"

    async def publish_once() -> str:
        async with db() as session:
            await acquire_publication_lock(session)
            context = await get_publication_context(session)
            reason = duplicate_reason(prompt=prompt, language="en", concept=None, topic_id=None, history=context.history)
            if reason:
                await session.rollback()
                return reason
            session.add(
                Moment(
                    type="pulse",
                    category_id=category_id,
                    status="draft",
                    prompt=prompt,
                    content_lang="en",
                    scoring_mode="none",
                )
            )
            await session.commit()
            return "published"

    results = await asyncio.gather(publish_once(), publish_once())
    assert sorted(results) == ["exact-duplicate", "published"]
    async with db() as session:
        count = await session.scalar(text("SELECT COUNT(*) FROM moments WHERE prompt = :prompt"), {"prompt": prompt})
        assert int(count or 0) == 1


async def test_failed_transaction_does_not_advance_revision(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        before = await read_publication_revision(session)
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.prompt = "This edit will roll back and must stay invisible."
        await session.flush()
        mid = await read_publication_revision(session)
        assert mid.revision > before.revision
        await session.rollback()
    async with db() as session:
        after = await read_publication_revision(session)
        assert after == before
        cached = await get_publication_context(session)
        assert cached.history[0].prompt == first.history[0].prompt
        assert history_load_counts()["full"] == 1


async def test_successful_publication_uses_delta_for_next_candidate(db) -> None:
    reset_publication_context()
    async with db() as session:
        moment = await _seed(session)
        category_id = moment.category_id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        assert len(first.history) == 1
        published = Moment(
            type="pulse",
            category_id=category_id,
            status="draft",
            prompt="Where would you cook a street snack in a power cut?",
            content_lang="en",
            scoring_mode="none",
        )
        session.add(published)
        await session.flush()
        await attach_moment_metadata(
            session,
            published,
            topic_id=None,
            concept="concept:power-cut-snack",
            batch_id=None,
            source_reference=None,
            quality_score=0.8,
            content_class="evergreen",
        )
        await session.commit()
    async with db() as session:
        second = await get_publication_context(session)
        assert len(second.history) == 2
        assert history_load_counts()["full"] == 1
        assert history_load_counts()["delta"] == 1
        assert any(row.concept_id == "concept:power-cut-snack" for row in second.history)


async def test_missing_revision_table_fails_closed(db) -> None:
    reset_publication_context()
    async with db() as session:
        await _seed(session)
        await session.commit()
    async with db() as session:
        await session.execute(text("DROP TABLE publication_history_state"))
        await session.commit()
    async with db() as session:
        with pytest.raises(Exception, match="publication_history_state"):
            await get_publication_context(session)


async def test_no_duplicate_publication_after_revision_change(db) -> None:
    reset_publication_context()
    prompt = "Which city is known as the Pink City?"
    async with db() as session:
        moment = await _seed(session, prompt=prompt)
        category_id = moment.category_id
        await session.commit()
    async with db() as session:
        context = await get_publication_context(session)
        assert duplicate_reason(prompt=prompt, language="en", concept=None, topic_id=None, history=context.history) == "exact-duplicate"
    async with db() as session:
        session.add(
            Moment(
                type="pulse",
                category_id=category_id,
                status="draft",
                prompt="What's a fair snack price at the cinema?",
                content_lang="en",
                scoring_mode="none",
            )
        )
        await session.commit()
    async with db() as session:
        context = await get_publication_context(session)
        assert duplicate_reason(prompt=prompt, language="en", concept=None, topic_id=None, history=context.history) == "exact-duplicate"
        assert duplicate_reason(
            prompt="What's a fair snack price at the cinema?",
            language="en",
            concept=None,
            topic_id=None,
            history=context.history,
        ) == "exact-duplicate"
