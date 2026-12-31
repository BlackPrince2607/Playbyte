"""Single-entry CMS library reads against a real Postgres.

Skipped unless TEST_DATABASE_URL is set. Tables live in a throwaway schema.
"""

from __future__ import annotations

import json
import os
import random
from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.api.v1 import admin_cms
from app.common.errors import AppError
from app.modules.cms import editorial as ed
from app.modules.cms import library_detail
from app.modules.content.lifecycle import normalize_text
from tests.cms_library_fixture import (
    CATEGORIES,
    NOW,
    SCALE_TARGETS,
    TOPICS,
    add_filler,
    item,
    moment,
    moment_id,
    scenario,
)

DB_URL = os.environ.get("TEST_DATABASE_URL", "")
pytestmark = [
    pytest.mark.asyncio,
    pytest.mark.skipif(not DB_URL, reason="TEST_DATABASE_URL not set"),
]

SCHEMA = """
CREATE TYPE moment_status AS ENUM ('draft', 'scheduled', 'ready', 'live', 'closed', 'retired');
CREATE TABLE categories (id uuid PRIMARY KEY, slug text NOT NULL UNIQUE, name text NOT NULL);
CREATE TABLE content_topics (id uuid PRIMARY KEY, topic_name text, topic_status text, expires_at timestamptz,
    source_reference text, source_type text);
CREATE TABLE moments (
    id uuid PRIMARY KEY, type text NOT NULL, category_id uuid NOT NULL REFERENCES categories(id),
    status moment_status NOT NULL, restricted_topic text, prompt text NOT NULL, prompt_hi text,
    content_lang text NOT NULL DEFAULT 'en', content_format text, content_type text, scoring_mode text,
    prompt_image_key text, prompt_video_url text, starts_at timestamptz, ends_at timestamptz,
    created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, topic_id uuid REFERENCES content_topics(id),
    content_concept_id text, generation_batch_id uuid, source_reference text, quality_score real,
    quality_details jsonb, last_verified_at timestamptz, content_class text);
CREATE INDEX ON moments (category_id);
CREATE INDEX ON moments (content_concept_id);
CREATE INDEX ON moments (created_at DESC);
CREATE TABLE moment_options (id uuid PRIMARY KEY, moment_id uuid NOT NULL, label text, label_hi text,
    image_key text, is_correct boolean NOT NULL DEFAULT false, sort_order integer NOT NULL,
    UNIQUE (moment_id, sort_order));
CREATE TABLE content_tags (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), slug text UNIQUE NOT NULL);
CREATE TABLE moment_tags (moment_id uuid, tag_id uuid REFERENCES content_tags(id), PRIMARY KEY (moment_id, tag_id));
CREATE TABLE moment_views (moment_id uuid, interaction_status text, impression_count integer,
    seen_at timestamptz DEFAULT now(), last_seen_at timestamptz);
CREATE INDEX ON moment_views (moment_id);
CREATE TABLE responses (moment_id uuid, created_at timestamptz DEFAULT now());
CREATE INDEX ON responses (moment_id);
CREATE TABLE moment_likes (moment_id uuid, created_at timestamptz DEFAULT now());
CREATE TABLE moment_shares (moment_id uuid, created_at timestamptz DEFAULT now());
CREATE TABLE content_items (id text PRIMARY KEY, type text NOT NULL, locale text NOT NULL,
    categories text[] NOT NULL, tags text[] NOT NULL, difficulty real NOT NULL, answer text,
    aliases text[] NOT NULL, attributes jsonb NOT NULL, media jsonb NOT NULL, facts jsonb NOT NULL,
    hints text[] NOT NULL, source jsonb, status text NOT NULL, version integer NOT NULL,
    created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL, content_concept_id text,
    expires_at timestamptz);
CREATE INDEX ON content_items (type, status);
CREATE INDEX ON content_items (content_concept_id);
CREATE TABLE editorial_audit_log (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), actor_id uuid,
    actor_label text NOT NULL DEFAULT 'Editor', actor_role text, action text NOT NULL, resource text NOT NULL,
    resource_id text, previous_value jsonb, new_value jsonb, reason text, created_at timestamptz NOT NULL);
CREATE TABLE audit_logs (id uuid PRIMARY KEY DEFAULT gen_random_uuid(), actor_id uuid, action text NOT NULL,
    resource text NOT NULL, resource_id text, created_at timestamptz NOT NULL);
"""
JSON_COLUMNS = {"quality_details", "attributes", "media", "facts", "source"}


@pytest.fixture
async def db(monkeypatch):
    monkeypatch.setattr(ed, "utcnow", lambda: NOW)
    ed.reset_moment_cache()
    schema = f"cms_detail_{uuid4().hex}"
    engine = create_async_engine(
        DB_URL.replace("postgresql://", "postgresql+asyncpg://", 1),
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        async with engine.begin() as conn:
            raw = (await conn.get_raw_connection()).driver_connection
            await raw.execute(f"CREATE SCHEMA {schema}; SET search_path = {schema}; {SCHEMA}")
            await raw.executemany(
                "INSERT INTO categories VALUES ($1, $2, $3)", [(cid, s, s.title()) for s, cid in CATEGORIES.items()]
            )
            await _insert(raw, "content_topics", list(TOPICS.values()))
        yield async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()
        ed.reset_moment_cache()


async def _insert(raw, table, rows):
    if not rows:
        return
    columns = list(rows[0])
    records = [
        tuple(json.dumps(row[c]) if c in JSON_COLUMNS and row[c] is not None else row[c] for c in columns)
        for row in rows
    ]
    await raw.copy_records_to_table(table, records=records, columns=columns)


async def _raw(session):
    conn = await session.connection()
    return (await conn.get_raw_connection()).driver_connection


async def _seed(factory, data):
    async with factory() as session:
        raw = await _raw(session)
        await raw.execute(
            "TRUNCATE moments, moment_options, moment_tags, moment_views, responses, moment_likes, "
            "moment_shares, content_items, editorial_audit_log, audit_logs"
        )
        await _insert(raw, "moments", data["moments"])
        await _insert(raw, "moment_options", data["options"])
        await _insert(raw, "content_items", data["items"])
        await raw.executemany(
            "INSERT INTO content_tags (slug) VALUES ($1) ON CONFLICT DO NOTHING",
            [(slug,) for slug in {slug for _, slug in data["tags"]}],
        )
        tag_ids = {r["slug"]: r["id"] for r in await raw.fetch("SELECT id, slug FROM content_tags")}
        await raw.copy_records_to_table("moment_tags", records=[(m, tag_ids[s]) for m, s in data["tags"]])
        await raw.copy_records_to_table(
            "moment_views", records=data["views"], columns=["moment_id", "interaction_status", "impression_count"]
        )
        for table, key in (("responses", "responses"), ("moment_likes", "likes"), ("moment_shares", "shares")):
            await raw.copy_records_to_table(table, records=[(m,) for m in data[key]], columns=["moment_id"])
        for table, key in (("editorial_audit_log", "audits"), ("audit_logs", "legacy_audits")):
            await raw.copy_records_to_table(
                table, records=data[key], columns=["resource", "resource_id", "action", "created_at"]
            )
        await raw.execute("ANALYZE moments; ANALYZE content_items")
        await session.commit()
    ed.reset_moment_cache()


async def _assert_equivalent(factory):
    async with factory() as session:
        full = await admin_cms._library_entries(session)
        for expected in full:
            actual = await admin_cms._library_entry(session, expected["kind"], expected["id"])
            assert actual == expected, (expected["kind"], expected["id"], expected["prompt"])
    return {(entry["kind"], entry["id"]): entry for entry in full}


async def test_detail_matches_full_library_build(db):
    await _seed(db, scenario())
    full = await _assert_equivalent(db)
    assert full[("moment", str(moment_id(4)))]["lifecycle"]["earlierRecordId"] == str(moment_id(3))
    assert full[("moment", str(moment_id(9)))]["lifecycle"]["conceptCopies"] == 2
    assert full[("moment", str(moment_id(28)))]["lifecycle"]["conceptCopies"] == 2
    assert full[("item", "choice.a")]["lifecycle"]["conceptCopies"] == 4
    assert full[("item", "emoji.arjuna")]["libraryStatus"] == "invalidated"
    async with db() as session:
        detail = await admin_cms.library_detail("moment", str(moment_id(1)), session, None)
    assert detail["qualityScore100"] == 75
    assert [row["source"] for row in detail["history"]] == ["editorial", "audit_logs"]


async def test_detail_matches_on_overlapping_random_content(db):
    rng = random.Random(11)
    words = ["india", "Final", "movie", "films", "cinema", "theatre", "OTT", "streaming", "the", "you",
             "rain", "delay", "chai", "coffee", "match", "crowd", "ticket", "बिरयानी", "आलू", "क्या", "में"]
    numbers = ["7", "12", "१२"]

    def phrase():
        chosen = rng.sample(words, rng.randint(1, 7))
        if rng.random() < 0.3:
            chosen.append(rng.choice(numbers))
        return rng.choice([" ", ", ", " - "]).join(chosen) + rng.choice(["?", "!", "…", ""])

    data = scenario()
    slugs = list(CATEGORIES)
    for i in range(250):
        data["moments"].append(moment(
            100 + i, phrase(), rng.choice(slugs[:2]), content_lang=rng.choice(["en", "en", "hi"]),
            prompt_hi=phrase() if rng.random() < 0.2 else None,
            content_concept_id=rng.choice([None] * 8 + ["c1", "c2"]),
        ))
    for i in range(80):
        body = rng.choice(["India", "india!", "भारत", "Chai or coffee", "??", " "])
        data["items"].append(item(
            100 + i, f"r.{i // 2}" + (".hi" if i % 2 else ""), rng.choice(["flag", "fact"]),
            answer=body if rng.random() < 0.5 else None,
            attributes={rng.choice(["prompt", "question", "text", "title", "other"]): body},
            content_concept_id=rng.choice([None] * 6 + ["c1"]),
        ))
    await _seed(db, data)
    full = await _assert_equivalent(db)
    assert sum(entry["lifecycle"]["conceptCopies"] > 1 for entry in full.values()) > 100


async def test_sql_normalization_matches_python(db):
    samples = ["", "  Hello, World!  ", "क्या आप? १२३", "\u0130STANBUL \u212aelvin", "Café—crème_brûlée 😀", "a:b\\c%d"]
    samples.append(" ".join(chr(code) for code in range(1, 0x3000)))
    async with db() as session:
        for sample in samples:
            for collation in ('"C"', '"default"'):
                expr = library_detail._normalize(f"(CAST(:v AS text) COLLATE {collation})")
                assert await session.scalar(text(f"SELECT {expr}"), {"v": sample}) == normalize_text(sample)


async def test_detail_cost_is_independent_of_library_size(db, monkeypatch):
    stats = {"queries": 0, "rows": 0}
    original = ed.rows

    async def counting(session, sql, params=None):
        found = await original(session, sql, params)
        stats["queries"] += 1
        stats["rows"] += len(found)
        return found

    monkeypatch.setattr(ed, "rows", counting)

    async def measure(size):
        await _seed(db, add_filler(scenario(), size))
        costs = []
        async with db() as session:
            for kind, content_id in SCALE_TARGETS:
                stats.update(queries=0, rows=0)
                entry = await admin_cms.library_detail(kind, content_id, session, None)
                costs.append((stats["queries"], stats["rows"], entry["lifecycle"]))
        return costs

    small = await measure(100)
    large = await measure(5000)
    assert small == large
    assert ed.MOMENT_HISTORY_LOADS == 0
    assert all(queries <= 12 and rows <= 20 for queries, rows, _ in large)


async def test_peers_respect_the_item_window(db, monkeypatch):
    monkeypatch.setattr(ed, "ITEM_LIBRARY_LIMIT", 12)
    data = scenario()
    data["items"][0]["updated_at"] = NOW - timedelta(hours=1)
    await _seed(db, data)
    full = await _assert_equivalent(db)
    assert ("item", "flag.in.hi") not in full
    async with db() as session:
        # An item older than the listing window can still be opened directly.
        assert (await admin_cms._library_entry(session, "item", "flag.in.hi"))["id"] == "flag.in.hi"


async def test_unknown_content_and_missing_audit_table(db):
    await _seed(db, scenario())
    async with db() as session:
        for kind, content_id in (("moment", str(moment_id(999))), ("moment", "nope"), ("item", "nope")):
            with pytest.raises(AppError):
                await admin_cms._library_entry(session, kind, content_id)
    async with db() as session:
        await session.execute(text("DROP TABLE editorial_audit_log"))
        await session.commit()
    await _assert_equivalent(db)
