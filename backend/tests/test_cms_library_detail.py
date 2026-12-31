"""Single-entry CMS library reads, without a database.

An in-memory store answers the SQL issued by both the full library build and the
targeted detail lookup. The SQL itself is covered by test_cms_library_detail_pg.py.
"""

from __future__ import annotations

import copy
import re
from collections import defaultdict
from uuid import UUID

import httpx
import pytest
from sqlalchemy import text

from app.api.v1 import admin_cms
from app.common.errors import AppError
from app.infrastructure.postgres.db import get_session
from app.main import app
from app.modules.cms import editorial as ed
from app.modules.cms import library_detail
from app.modules.content import freshness
from app.modules.content.lifecycle import normalize_text
from tests.cms_library_fixture import (
    CATEGORIES,
    NOW,
    SCALE_TARGETS,
    TOPICS,
    add_filler,
    moment_id,
    scenario,
)


class Nested:
    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False


class Session:
    def begin_nested(self):
        return Nested()


class Store:
    def __init__(self, data):
        self.data = data
        self.queries = 0
        self.rows_loaded = 0
        self.criteria = None
        slugs = {value: key for key, value in CATEGORIES.items()}
        topics = {topic["id"]: topic for topic in TOPICS.values()}
        self.moments = []
        for row in sorted(data["moments"], key=lambda r: r["created_at"], reverse=True):
            topic = topics.get(row["topic_id"], {})
            slug = slugs[row["category_id"]]
            self.moments.append({
                **row, "category_slug": slug, "category_name": slug.title(),
                "topic_name": topic.get("topic_name"), "topic_status": topic.get("topic_status"),
                "topic_expires_at": topic.get("expires_at"),
                "topic_source_reference": topic.get("source_reference"), "topic_source_type": None,
            })
        self.items = sorted(data["items"], key=lambda r: r["updated_at"], reverse=True)

    def reset(self):
        self.queries = self.rows_loaded = 0

    def window(self):
        return self.items[: ed.ITEM_LIBRARY_LIMIT]

    async def rows(self, _session, sql, params=None):
        params = params or {}
        missing = set(text(sql)._bindparams) - set(params)
        assert not missing, missing
        self.queries += 1
        found = [dict(row) for row in self._answer(" ".join(sql.split()), params)]
        self.rows_loaded += len(found)
        return found

    def _answer(self, sql, p):
        data = self.data
        if "COUNT(*) AS n" in sql:
            return [{"n": len(self.moments), "updated_at": NOW}]
        if "WITH peers" in sql:
            return self._peers(self.criteria)
        if "content_concept_id = :concept_id" in sql:
            source = self.moments if "FROM moments" in sql else self.window()
            return [row for row in source if row["content_concept_id"] == p["concept_id"]]
        if "FROM moments m" in sql:
            return [row for row in self.moments if "id" not in p or row["id"] == p["id"]]
        if "FROM content_items" in sql:
            return [row for row in self.items if row["id"] == p["id"]] if "id" in p else self.window()
        if "FROM moment_options" in sql:
            ids = set(p["ids"])
            return [row for row in data["options"] if row["moment_id"] in ids]
        if "FROM moment_tags" in sql:
            ids = set(p["ids"])
            return [{"moment_id": mid, "slug": slug} for mid, slug in data["tags"] if mid in ids]
        if "GROUP BY moment_id" in sql:
            return self._engagement(sql, p.get("moment_id"))
        if "DISTINCT ON (resource_id)" in sql:
            latest = {}
            for resource, rid, action, _ in sorted(data["audits"], key=lambda a: a[3]):
                if resource == "item" and rid in p["ids"]:
                    latest[rid] = action
            return [{"resource_id": rid, "action": action} for rid, action in latest.items()]
        if "FROM editorial_audit_log" in sql:
            return [
                {"id": UUID(int=i), "actor_id": None, "actor_label": "Editor", "actor_role": "editor",
                 "action": action, "previous_value": None, "new_value": None, "reason": "r", "created_at": at}
                for i, (resource, rid, action, at) in enumerate(data["audits"])
                if (resource, rid) == (p["resource"], p["id"])
            ]
        if "FROM audit_logs" in sql:
            return [
                {"id": UUID(int=i), "actor_id": None, "action": action, "resource": resource,
                 "resource_id": rid, "created_at": at}
                for i, (resource, rid, action, at) in enumerate(data["legacy_audits"]) if rid == p["id"]
            ]
        raise AssertionError(f"Unexpected query: {sql}")

    def _engagement(self, sql, only):
        table = re.search(r"FROM (\w+)", sql).group(1)
        if table == "moment_views":
            grouped = defaultdict(lambda: {"viewers": 0, "impressions": 0, "skips": 0, "answered": 0})
            for mid, status, count in self.data["views"]:
                if only in (None, mid):
                    bucket = grouped[mid]
                    bucket["viewers"] += 1
                    bucket["impressions"] += count
                    bucket["skips"] += status == "SKIPPED"
                    bucket["answered"] += status == "ANSWERED"
            return [{"moment_id": mid, **bucket} for mid, bucket in grouped.items()]
        key = {"responses": "responses", "moment_likes": "likes", "moment_shares": "shares"}[table]
        counts = defaultdict(int)
        for mid in self.data[key]:
            if only in (None, mid):
                counts[mid] += 1
        return [{"moment_id": mid, key: count} for mid, count in counts.items()]

    def _peers(self, criteria):
        def same_concept(row):
            return bool(criteria.concept_id) and row["content_concept_id"] == criteria.concept_id

        if isinstance(criteria, library_detail.MomentCriteria):
            target = " ".join(sorted(criteria.tokens))

            def matches(row):
                other = library_detail.moment_criteria(row)
                if same_concept(row) or set(other.prompt_keys) & set(criteria.prompt_keys):
                    return True
                return (
                    len(criteria.tokens) >= 2
                    and (other.language, other.category) == (criteria.language, criteria.category)
                    and len(other.tokens & criteria.tokens) >= 2
                    and freshness.equivalent_wording(target, row["prompt"])
                )

            source = self.moments
        else:
            def matches(row):
                if same_concept(row):
                    return True
                if row["type"] != criteria.item_type:
                    return False
                body = library_detail.item_text(row)
                return row["id"] in criteria.sibling_ids or (
                    criteria.answer_key is not None and bool(body.strip())
                    and normalize_text(body) == criteria.answer_key
                )

            source = self.window()
        return [row for row in source if row["id"] != criteria.id and matches(row)]


@pytest.fixture
def install(monkeypatch):
    monkeypatch.setattr(ed, "utcnow", lambda: NOW)
    ed.reset_moment_cache()
    originals = {name: getattr(library_detail, name) for name in ("moment_peers", "item_peers")}

    def make(data=None):
        store = Store(data or scenario())
        ed.reset_moment_cache()
        monkeypatch.setattr(ed, "rows", store.rows)
        for name, original in originals.items():
            def wrap(original):
                async def run(session, criteria):
                    store.criteria = criteria
                    return await original(session, criteria)
                return run
            monkeypatch.setattr(library_detail, name, wrap(original))
        return store

    yield make
    ed.reset_moment_cache()


async def test_detail_matches_full_library_build(install):
    install()
    full = await admin_cms._library_entries(Session())
    assert {entry["kind"] for entry in full} == {"moment", "item"}
    for expected in full:
        assert await admin_cms._library_entry(Session(), expected["kind"], expected["id"]) == expected
    by_id = {entry["id"]: entry for entry in full}
    # The fixture really exercises the cross-record fields.
    assert by_id[str(moment_id(2))]["lifecycle"]["earlierRecordId"] == str(moment_id(1))
    assert by_id[str(moment_id(19))]["lifecycle"]["conceptCopies"] == 3
    assert by_id["myth.arjuna"]["lifecycle"]["conceptCopies"] == 4
    assert by_id["emoji.arjuna"]["libraryStatus"] == "invalidated"
    assert "low-engagement" in by_id[str(moment_id(34))]["lifecycle"]["flags"]


async def test_detail_endpoint_keeps_response_shape(install, monkeypatch):
    install()
    kind, content_id = SCALE_TARGETS[0]
    optimized = await admin_cms.library_detail(kind, content_id, Session(), None)

    async def legacy(session, kind, content_id):
        entries = await admin_cms._library_entries(session)
        return copy.deepcopy(next(e for e in entries if (e["kind"], e["id"]) == (kind, content_id)))

    monkeypatch.setattr(admin_cms, "_library_entry", legacy)
    assert optimized == await admin_cms.library_detail(kind, content_id, Session(), None)
    assert [row["source"] for row in optimized["history"]] == ["editorial", "audit_logs"]


async def test_detail_cost_is_independent_of_library_size(install, monkeypatch):
    built = []
    for name in ("serialize_moment", "serialize_item"):
        original = getattr(ed, name)

        def counting(*args, _original=original, **kwargs):
            built.append(1)
            return _original(*args, **kwargs)

        monkeypatch.setattr(ed, name, counting)

    async def forbidden(*_args, **_kwargs):
        raise AssertionError("detail lookup must not load the whole library")

    for name in ("load_moments", "load_items"):
        monkeypatch.setattr(ed, name, forbidden)
    monkeypatch.setattr(admin_cms, "_library_entries", forbidden)

    async def measure(size):
        store = install(add_filler(scenario(), size))
        costs = []
        for kind, content_id in SCALE_TARGETS:
            store.reset()
            built.clear()
            entry = await admin_cms.library_detail(kind, content_id, Session(), None)
            assert len(built) == 1
            costs.append((store.queries, store.rows_loaded, entry))
        return costs

    small, large = await measure(50), await measure(5000)
    assert small == large
    assert all(queries <= 12 and loaded <= 20 for queries, loaded, _ in large)


@pytest.mark.parametrize(
    ("kind", "content_id"),
    [
        ("moment", str(moment_id(999))),
        ("moment", "not-a-uuid"),
        ("moment", str(moment_id(1)).upper()),
        ("moment", moment_id(1).hex),
        ("moment", "flag.in"),
        ("item", "missing"),
        ("item", "bad\x00id"),
        ("other", "flag.in"),
    ],
)
async def test_unknown_content_is_not_found(install, kind, content_id):
    store = install()
    with pytest.raises(AppError) as error:
        await admin_cms._library_entry(Session(), kind, content_id)
    assert error.value.status_code == 404
    assert store.queries <= 1


async def test_detail_requires_admin(install):
    store = install()
    app.dependency_overrides[get_session] = lambda: Session()
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for kind, content_id in SCALE_TARGETS:
                path = f"/v1/admin/cms/library/{kind}/{content_id}"
                assert (await client.get(path)).status_code in {401, 403}
                guest = await client.get(path, headers={"Authorization": "Bearer gst_guest"})
                assert guest.status_code == 403
    finally:
        app.dependency_overrides.clear()
    assert store.queries == 0


async def test_peers_respect_the_item_window(install, monkeypatch):
    monkeypatch.setattr(ed, "ITEM_LIBRARY_LIMIT", 20)
    install()
    for expected in await admin_cms._library_entries(Session()):
        assert await admin_cms._library_entry(Session(), expected["kind"], expected["id"]) == expected


def test_whitespace_matches_python_strip():
    assert set(library_detail._WHITESPACE) == {chr(c) for c in range(0x110000) if chr(c).isspace()}


def test_annotate_only_leaves_peers_untouched():
    entries = [
        {"kind": "moment", "id": str(i), "prompt": "same prompt here", "createdAt": f"2026-01-0{i + 1}T00:00:00+00:00"}
        for i in range(3)
    ]
    full = freshness.annotate_library(copy.deepcopy(entries), now=NOW)
    freshness.annotate_library(entries, now=NOW, only=("moment", "2"))
    assert entries[2] == full[2]
    assert "lifecycle" not in entries[0]
