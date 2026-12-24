"""Postgres integration coverage for egress API compatibility and cache invalidation.

Uses TEST_DATABASE_URL when set. Otherwise these tests are skipped so the default
suite never talks to a developer's application database.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from app.common.admin import require_admin
from app.common.auth import Actor
from app.infrastructure.postgres.db import get_session
from app.infrastructure.postgres.models import Category, ContentItem, Moment, MomentOption
from app.main import create_app
from app.modules.content.publication_history import (
    get_publication_context,
    history_load_counts,
    read_publication_revision,
    reset_publication_context,
)
from app.modules.content.topics import attach_moment_metadata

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

TABLES = [
    Category.__table__,
    Moment.__table__,
    MomentOption.__table__,
    ContentItem.__table__,
]


def _url(raw: str) -> str:
    return raw.replace("postgresql://", "postgresql+asyncpg://", 1) if raw.startswith("postgresql://") else raw


@pytest.fixture
async def db():
    engine = create_async_engine(_url(DB_URL), poolclass=NullPool)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DROP TABLE IF EXISTS editorial_audit_log, moment_tags, moment_options, moments, content_items, "
                "content_tags, categories, generation_runs, content_topics, content_windows, users, "
                "publication_history_state CASCADE"
            )
        )
        for name, values in ENUMS.items():
            await conn.execute(text(f"DROP TYPE IF EXISTS {name} CASCADE"))
            await conn.execute(text(f"CREATE TYPE {name} AS ENUM {values}"))
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS pgcrypto"))
        await conn.execute(text("CREATE TABLE users (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE content_windows (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE content_topics (id uuid PRIMARY KEY)"))
        await conn.execute(text("CREATE TABLE generation_runs (id uuid PRIMARY KEY)"))
        await conn.execute(
            text(
                """
                CREATE TABLE content_tags (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                    slug text UNIQUE NOT NULL,
                    name text NOT NULL,
                    sort_order integer DEFAULT 0
                )
                """
            )
        )
        await conn.run_sync(lambda sync_conn: Category.metadata.create_all(sync_conn, tables=TABLES))
        await conn.execute(
            text(
                """
                CREATE TABLE moment_tags (
                    moment_id uuid NOT NULL REFERENCES moments(id),
                    tag_id uuid NOT NULL REFERENCES content_tags(id),
                    PRIMARY KEY (moment_id, tag_id)
                )
                """
            )
        )
        await conn.execute(
            text(
                """
                CREATE TABLE editorial_audit_log (
                    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
                    actor_id uuid,
                    actor_label text NOT NULL,
                    actor_role text,
                    action text,
                    resource text,
                    resource_id text,
                    previous_value jsonb,
                    new_value jsonb,
                    reason text,
                    created_at timestamptz DEFAULT now()
                )
                """
            )
        )
        await conn.execute(text("DROP FUNCTION IF EXISTS bump_publication_history_state() CASCADE"))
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


async def _category(session: AsyncSession) -> Category:
    category = Category(slug="indian-foods", name="Indian foods", sort_order=1)
    session.add(category)
    await session.flush()
    return category


async def _moment(session: AsyncSession, category: Category, prompt: str, **overrides) -> Moment:
    moment = Moment(
        type=overrides.get("type", "pulse"),
        category_id=category.id,
        status=overrides.get("status", "live"),
        prompt=prompt,
        content_lang=overrides.get("content_lang", "en"),
        scoring_mode="none",
        content_format="poll",
        content_concept_id=overrides.get("content_concept_id"),
        topic_id=overrides.get("topic_id"),
    )
    session.add(moment)
    await session.flush()
    session.add(MomentOption(moment_id=moment.id, label="A", is_correct=False, sort_order=0))
    session.add(MomentOption(moment_id=moment.id, label="B", is_correct=False, sort_order=1))
    await session.flush()
    return moment


def _app(factory):
    app = create_app()

    async def override_session():
        async with factory() as session:
            try:
                yield session
                await session.commit()
            except Exception:
                await session.rollback()
                raise

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[require_admin] = lambda: Actor(kind="user", is_admin=True)
    return app


async def _request(factory, method: str, path: str, **kwargs):
    app = _app(factory)
    try:
        transport = ASGITransport(app=app)
        async with AsyncClient(transport=transport, base_url="http://test") as client:
            return await client.request(method, path, **kwargs)
    finally:
        app.dependency_overrides.clear()


async def test_legacy_get_returns_complete_archive(db) -> None:
    async with db() as session:
        category = await _category(session)
        for index in range(51):
            await _moment(session, category, f"Legacy archive card number {index} with enough text?")
        await session.commit()
    response = await _request(db, "GET", "/v1/admin/moments")
    assert response.status_code == 200
    payload = response.json()
    assert "limit" not in payload
    assert len(payload["moments"]) == 51


async def test_paginated_get_returns_a_bounded_page(db) -> None:
    async with db() as session:
        category = await _category(session)
        for index in range(3):
            await _moment(session, category, f"Paged archive card number {index} with enough text?")
        await session.commit()
    response = await _request(db, "GET", "/v1/admin/moments?limit=1&offset=0")
    assert response.status_code == 200
    payload = response.json()
    assert payload["limit"] == 1
    assert payload["offset"] == 0
    assert payload["total"] == 3
    assert payload["nextOffset"] == 1
    assert len(payload["moments"]) == 1


async def test_history_endpoint_returns_complete_slim_rows(db) -> None:
    async with db() as session:
        category = await _category(session)
        await _moment(session, category, "Which city is known as the Pink City?", status="retired")
        await _moment(session, category, "What's a fair snack price at the cinema?", status="live")
        await session.commit()
    response = await _request(db, "GET", "/v1/admin/moments/history")
    assert response.status_code == 200
    payload = response.json()
    assert payload["count"] == 2
    assert {row["status"] for row in payload["moments"]} == {"retired", "live"}
    assert all("options" not in row and "tags" not in row for row in payload["moments"])


async def test_old_refresh_client_reads_legacy_moments(db) -> None:
    async with db() as session:
        category = await _category(session)
        await _moment(session, category, "What's a fair snack price at the cinema?", status="live")
        await _moment(session, category, "A sandwich cart adds chutney. What should the bread be like?", status="retired")
        await session.commit()
    payload = (await _request(db, "GET", "/v1/admin/moments")).json()
    history = payload["moments"]
    previous = [row for row in history if row.get("status") == "live" or (row.get("status") == "closed" and row.get("endsAt"))]
    assert len(history) == 2
    assert len(previous) == 1
    assert previous[0]["prompt"].startswith("What's a fair snack")


async def test_new_refresh_client_reads_history_endpoint(db) -> None:
    async with db() as session:
        category = await _category(session)
        await _moment(session, category, "What's a fair snack price at the cinema?", status="live")
        await _moment(session, category, "Which city is known as the Pink City?", status="retired")
        await session.commit()
    payload = (await _request(db, "GET", "/v1/admin/moments/history")).json()
    history = payload["moments"]
    live = [row for row in history if row.get("status") == "live"]
    assert payload["count"] == 2
    assert len(live) == 1
    assert live[0]["categorySlug"] == "indian-foods"


async def test_cms_prompt_edit_invalidates_publication_history(db) -> None:
    reset_publication_context()
    async with db() as session:
        category = await _category(session)
        moment = await _moment(session, category, "Which city is known as the Pink City?")
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        before = first.revision
        assert first.history[0].prompt == "Which city is known as the Pink City?"
        revision = await read_publication_revision(session)
        assert first.revision == revision
    edited = await _request(
        db,
        "PATCH",
        f"/v1/admin/cms/library/moment/{moment_id}",
        json={
            "prompt": "Which city is famous for its palaces and lakes?",
            "reason": "Clarify the published prompt",
        },
    )
    assert edited.status_code == 200, edited.text
    async with db() as session:
        second = await get_publication_context(session)
        assert second.history[0].prompt == "Which city is famous for its palaces and lakes?"
        assert second.revision != before
        cached = await get_publication_context(session)
        assert cached.history[0].prompt == second.history[0].prompt
        assert history_load_counts()["full"] == 2


async def test_language_and_concept_edits_invalidate_history(db) -> None:
    reset_publication_context()
    async with db() as session:
        category = await _category(session)
        moment = await _moment(
            session,
            category,
            "Which city is known as the Pink City?",
            content_lang="en",
            content_concept_id="concept:pink-city",
        )
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        await get_publication_context(session)
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.content_lang = "hi"
        row.updated_at = datetime.now(UTC)
        await session.commit()
    async with db() as session:
        after_language = await get_publication_context(session)
        assert after_language.history[0].language == "hi"
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.content_concept_id = "concept:jaipur"
        row.updated_at = datetime.now(UTC)
        await session.commit()
    async with db() as session:
        after_concept = await get_publication_context(session)
        assert after_concept.history[0].concept_id == "concept:jaipur"
        assert history_load_counts()["full"] == 3


async def test_count_stable_mutation_invalidates_cache(db) -> None:
    reset_publication_context()
    async with db() as session:
        category = await _category(session)
        moment = await _moment(session, category, "Which city is known as the Pink City?", status="live")
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        first = await get_publication_context(session)
        before = first.revision
        assert first.revision is not None
        assert first.moment_count == 1
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.status = "retired"
        row.updated_at = datetime.now(UTC)
        await session.commit()
    async with db() as session:
        second = await get_publication_context(session)
        assert second.revision is not None
        assert second.moment_count == 1
        assert second.history[0].status == "retired"
        assert second.revision != before


async def test_multiple_workers_detect_stale_fingerprints(db) -> None:
    reset_publication_context()
    async with db() as session:
        category = await _category(session)
        moment = await _moment(session, category, "Which city is known as the Pink City?")
        moment_id = moment.id
        await session.commit()
    async with db() as session:
        worker_a = await get_publication_context(session)
        before = worker_a.revision
    async with db() as session:
        row = await session.get(Moment, moment_id)
        assert row is not None
        row.prompt = "Which Indian city is called the Pink City?"
        row.updated_at = datetime.now(UTC)
        await session.commit()
    async with db() as session:
        worker_a_after = await get_publication_context(session)
        assert worker_a_after.history[0].prompt == "Which Indian city is called the Pink City?"
        assert worker_a_after.revision != before
    reset_publication_context()
    async with db() as session:
        worker_b = await get_publication_context(session)
        assert worker_b.history[0].prompt == "Which Indian city is called the Pink City?"
        assert worker_b.revision == worker_a_after.revision


async def test_attach_metadata_bumps_updated_at(db) -> None:
    async with db() as session:
        category = await _category(session)
        moment = await _moment(session, category, "Which city is known as the Pink City?")
        before = moment.updated_at
        await attach_moment_metadata(
            session,
            moment,
            topic_id=None,
            concept="concept:pink-city",
            batch_id=None,
            source_reference=None,
            quality_score=0.8,
            content_class="evergreen",
        )
        await session.commit()
        await session.refresh(moment)
        assert moment.content_concept_id == "concept:pink-city"
        assert moment.updated_at is not None
        if before is not None:
            assert moment.updated_at >= before
