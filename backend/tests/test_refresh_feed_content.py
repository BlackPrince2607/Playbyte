import importlib.util
import io
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import pytest
from PIL import Image

from scripts.content_gen import agent, game_reserve, game_trends, news_trends
from scripts.content_gen.catalog import Card

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "refresh_feed_content.py"
SPEC = importlib.util.spec_from_file_location("refresh_feed_content_script", SCRIPT)
assert SPEC is not None and SPEC.loader is not None
refresh = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(refresh)


def poll(prompt: str, *, lang: str = "en", concept: str | None = None) -> dict:
    return {
        "categorySlug": "indian-foods",
        "contentLang": lang,
        "contentFormat": "poll",
        "contentType": "opinion",
        "type": "predict",
        "tags": ["poll"],
        "prompt": prompt,
        "options": ["Make it crunchy", "Keep it soft"] if lang == "en" else ["तीखा", "मीठा"],
        "contentConceptId": concept,
    }


EN = "How would you make leftover dosa a late-night snack?"
ALT = "A sandwich cart adds chutney. What should the bread be like?"


def job(lang: str = "en", count: int = 1) -> dict:
    return {"category": "indian-foods", "language": lang, "count": count, "runId": f"job-{lang}"}


class API:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict | None]] = []
        self.jobs = [job()]
        self.requests = [{"id": "request", "kind": "refresh", "details": {"maxCalls": 3}}]
        self.history = [
            {"id": "working", "status": "live", **poll("What's a fair snack price at the cinema?")},
            {"id": "expired", "status": "live", "endsAt": "2000-01-01T00:00:00Z", **poll(ALT)},
        ]
        self.fail_live: str | None = None
        self.fail_finish = False
        self.fail_finish_run: str | None = None
        self.fail_plan = False
        self.fail_retire = False
        self.fail_create_once = False
        self.hold_prompt: str | None = None
        self.create_attempts = 0
        self.ack_game_count: int | None = None
        self.created: list[dict] = []

    def __call__(self, method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        self.calls.append((method, path, body))
        if path == "/v1/categories":
            hidden = {"maths", "math-puzzles", "word-puzzles"}
            return {
                "categories": [
                    {"slug": slug, "id": slug}
                    for slug in refresh.LIVE_CATEGORIES
                    if slug not in hidden
                ]
            }
        if path == "/v1/admin/content/generation-categories":
            return {
                "pipeline": "legacy",
                "categories": [
                    {"slug": slug, "id": slug, "publiclyHidden": slug in {"maths", "math-puzzles", "word-puzzles"}}
                    for slug in refresh.LIVE_CATEGORIES
                ]
            }
        if method == "GET" and path in {"/v1/admin/moments", "/v1/admin/moments/history"}:
            return {"moments": self.history}
        if method == "GET" and path.endswith("/content/rejections"):
            return {"rejections": [], "count": 0}
        if method == "POST" and path.endswith("/content/rejections"):
            return {"ok": True}
        if path.endswith("/moments/insights"):
            return {}
        if path.endswith("/requests/claim"):
            return {"requests": self.requests, "available": True}
        if path == "/openapi.json":
            return {
                "components": {
                    "schemas": {"GenerationPlanIn": {"properties": {"maxCalls": {}, "pools": {}}}}
                }
            }
        if method == "GET" and path.endswith("/admin/runtime-config"):
            return {
                "config": {
                    "generationBudget": {"pipeline": "legacy"},
                    "generation": {
                        "scheduleEnabled": False,
                        "scheduleCron": "0 */4 * * *",
                        "maxBatchPerCall": 4,
                    }
                }
            }
        if method == "GET" and path.endswith("/content/inventory"):
            return {
                "categories": [
                    {
                        "category": job["category"],
                        "language": job["language"],
                        "inventory": 0,
                        "minimumInventory": 6,
                        "targetInventory": 12,
                        "maximumInventory": 24,
                    }
                    for job in self.jobs
                ]
            }
        if path.endswith("/generation-plan"):
            if self.fail_plan:
                raise RuntimeError("planner temporarily unavailable")
            requested = (body or {}).get("pools")
            jobs = self.jobs
            if requested:
                allowed = {(row["category"], row["language"]) for row in requested}
                jobs = [row for row in self.jobs if (row["category"], row["language"]) in allowed]
                return {"jobs": jobs, "allowlistApplied": True, "requestedPools": requested}
            return {"jobs": jobs}
        if path.endswith("/finish"):
            assert body
            if (
                "/generation-runs/" in path
                and (self.fail_finish or (self.fail_finish_run and self.fail_finish_run in path))
            ):
                raise RuntimeError("finish unavailable")
            return {"status": body["status"]}
        if method == "GET" and path.endswith("/content/game-inventory"):
            shortage = {"needsReplenishment": True, "missingReferenceIds": [], "health": "below_minimum"}
            packs = {
                pack: {"locales": {"en-IN": dict(shortage), "hi-IN": dict(shortage)}}
                for pack in ("choice_pair", "emoji_cricket", "emoji_football", "emoji_mythology")
            }
            return {"packs": packs, "deliveryGaps": [], "shortages": []}
        if method == "POST" and path.endswith("/content/game-replenishment-plan"):
            return {"jobs": []}
        if path.endswith("/content/items"):
            assert body
            if self.ack_game_count is not None:
                return {"upserted": self.ack_game_count, "rejected": ["invalid game item"]}
            return {"upserted": len(body["items"]), "rejected": []}
        if method == "POST" and path == "/v1/admin/moments":
            assert body
            self.create_attempts += 1
            if self.hold_prompt and body.get("prompt") == self.hold_prompt:
                raise RuntimeError(
                    'POST /v1/admin/moments -> 422: {"code":"quality_review","message":"Candidate is held for human review and was not published."}'
                )
            if self.fail_create_once:
                self.fail_create_once = False
                raise RuntimeError("publication timed out")
            self.created.append(body)
            return {"id": f"new-{self.create_attempts}", "status": "draft"}
        if path.endswith("/transition"):
            assert body
            mid = path.split("/")[-2]
            if mid == self.fail_live and body["status"] == "live":
                return {"id": mid, "status": "ready"}  # HTTP 200 without publication
            if self.fail_retire and mid == "expired" and body["status"] == "retired":
                raise RuntimeError("retire unavailable")
            return {"id": mid, "status": body["status"]}
        raise AssertionError(f"Unexpected {method} {path}")

    def payload(self, path_suffix: str) -> dict:
        return next(body for _, path, body in self.calls if path.endswith(path_suffix) and body is not None)

    def transitioned(self, mid: str) -> list[str]:
        return [
            body["status"] for _, path, body in self.calls
            if path.endswith(f"/{mid}/transition") and body
        ]


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> API:
    fake = API()
    monkeypatch.setattr(refresh, "req", fake)
    monkeypatch.setattr(refresh, "ingest_topics", lambda **kwargs: None)
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    monkeypatch.setattr(news_trends, "refresh_live_trends", lambda: {})
    monkeypatch.setattr(news_trends, "trailer_polls", lambda **kwargs: [])
    monkeypatch.setattr(game_trends, "live_choice_items", lambda: [])
    monkeypatch.setattr(game_reserve, "prepared_reserve_items", lambda: ([], []))
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    # These tests cover the legacy pipeline, which must be requested explicitly.
    monkeypatch.setenv("REFRESH_PIPELINE", "legacy")
    monkeypatch.setattr(sys, "argv", [str(SCRIPT), "--api-url", "https://local-test.invalid"])
    return fake


def test_full_success_uses_claimed_job_id_and_retires_only_expired(api: API) -> None:
    assert refresh.main() == 0
    assert api.payload("/generation-plan") == {"maxCalls": 3}
    assert "pools" not in api.payload("/generation-plan")
    assert api.created[0]["generationBatchId"] == "job-en"
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.payload("/request/finish")["status"] == "completed"
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("working") == []
    assert api.transitioned("expired") == ["closed", "retired"]


def test_candidate_rejection_does_not_fail_a_fully_filled_pool(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from app.modules.content import quality

    rejected_prompt = "A street vendor adds lemon to poha. What would you add next?"
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [
        poll(EN), poll(rejected_prompt)
    ])
    original_evaluate = quality.evaluate_candidate

    def evaluate_with_one_rejection(candidate):
        if candidate.prompt == rejected_prompt:
            return SimpleNamespace(
                outcome="rejected",
                overall_score=20,
                rejection_reasons=["test-quality-rejection"],
                to_dict=lambda: {"outcome": "rejected"},
            )
        return original_evaluate(candidate)

    monkeypatch.setattr(quality, "evaluate_candidate", evaluate_with_one_rejection)

    # The requested pool receives its full one-card target. A rejected extra
    # candidate is recorded, but must not prevent safe retirement of expired cards.
    assert refresh.main() == 0
    assert len(api.created) == 1
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("expired") == ["closed", "retired"]


def test_candidate_rejections_do_not_fail_a_filled_generation_pool(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    from types import SimpleNamespace

    from app.modules.content import quality

    rejected_prompt = "A street vendor adds lemon to poha. What would you add next?"
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [
        poll(EN), poll(rejected_prompt)
    ])
    original_evaluate = quality.evaluate_candidate

    def evaluate_with_one_rejection(candidate):
        if candidate.prompt == rejected_prompt:
            return SimpleNamespace(
                outcome="rejected",
                overall_score=20,
                rejection_reasons=["test-quality-rejection"],
                to_dict=lambda: {"outcome": "rejected"},
            )
        return original_evaluate(candidate)

    monkeypatch.setattr(quality, "evaluate_candidate", evaluate_with_one_rejection)
    assert refresh.main() == 0
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("expired") == ["closed", "retired"]


def test_failed_language_pool_does_not_block_healthy_pool_or_retire_its_feed(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [job("en"), job("hi")]
    api.history.append({
        "id": "hindi-working", "status": "live", **poll("पुराने समोसे को कैसे परोसोगे?", lang="hi")
    })

    def generate(*args, errors=None, **kwargs):
        if errors is not None:
            errors[("indian-foods", "hi")] = "TimeoutError: Hindi model unavailable"
        return [poll(EN)]

    monkeypatch.setattr(refresh, "plan_agent_batch", generate)

    # The workflow remains visibly partial (non-zero) for alerting, but the
    # healthy English pool publishes and retires only its own expired content.
    assert refresh.main() == 1
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.payload("/job-hi/finish")["status"] == "failed"
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("expired") == ["closed", "retired"]
    assert api.transitioned("hindi-working") == []


def test_partial_transition_fails_job_and_keeps_prior_feed(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.jobs = [job(count=2)]
    api.fail_live = "new-2"
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [
        poll(EN), poll("Where would you cook a street snack in a power cut?")
    ])
    assert refresh.main() == 1
    result = api.payload("/job-en/finish")
    assert (result["status"], result["published"]) == ("failed", 0)
    assert result["rejected"] >= 1
    assert api.payload("/request/finish")["status"] == "failed"
    assert api.transitioned("new-1") == ["ready", "live", "closed"]
    assert api.transitioned("new-2") == ["ready", "live", "draft"]
    assert api.transitioned("expired") == api.transitioned("working") == []
    assert "live" not in {
        body["status"]
        for method, path, body in api.calls
        if method == "POST" and path.endswith("/transition") and body and path.split("/")[-2] in {"working", "expired"}
    }


@pytest.mark.parametrize("count,rows,status", [(2, [poll(EN)], "failed"), (1, [], "failed")])
def test_generation_shortfalls_cannot_be_green(
    api: API, monkeypatch: pytest.MonkeyPatch, count: int, rows: list[dict], status: str
) -> None:
    api.jobs = [job(count=count)]
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: rows)
    assert refresh.main() == 1
    assert api.payload("/job-en/finish")["status"] == status
    assert api.transitioned("expired") == []
    assert api.transitioned("working") == []
    if rows:
        assert api.created
        assert api.transitioned("new-1") == []


def test_plan_failure_has_no_full_catalog_fallback(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.fail_plan = True
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: pytest.fail("Model called"))
    assert refresh.main() == 1
    assert api.payload("/request/finish")["status"] == "failed"
    assert api.created == []


def test_generation_finish_failure_keeps_prior_feed(api: API) -> None:
    api.fail_finish = True
    assert refresh.main() == 1
    assert api.payload("/request/finish")["status"] == "failed"
    assert api.transitioned("expired") == []


def test_finish_ack_failure_preserves_only_that_pool(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [job("en"), job("hi")]
    api.fail_finish_run = "job-hi"
    api.history.append({
        "id": "hindi-working",
        "status": "live",
        **poll("पुराने समोसे को कैसे परोसोगे?", lang="hi"),
    })
    monkeypatch.setattr(
        refresh,
        "plan_agent_batch",
        lambda *args, **kwargs: [
            poll(EN),
            poll("बारिश में समोसे के साथ कौन सी चटनी चुनोगे?", lang="hi"),
        ],
    )
    assert refresh.main() == 1
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.transitioned("expired") == ["closed", "retired"]
    assert api.transitioned("hindi-working") == []
    assert api.transitioned("working") == []


def test_game_upsert_runs_and_reports_partial_when_no_generation_jobs(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = []
    api.ack_game_count = 1
    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setattr(game_trends, "live_choice_items", lambda: [{"id": "1"}, {"id": "2"}])
    assert refresh.main() == 1
    assert api.payload("/content/items")["items"] == [{"id": "1"}, {"id": "2"}]
    assert api.created == []
    assert api.transitioned("expired") == []


def test_healthy_noop_does_not_mark_targeted_cms_review_regenerated(api: API) -> None:
    api.jobs = []
    assert refresh.main() == 0
    api.calls.clear()
    api.requests = [{"id": "request", "kind": "regeneration"}]
    assert refresh.main() == 1
    result = api.payload("/request/finish")
    assert result["status"] == "failed"
    assert "specific rejected candidate" in result["result"]["detail"]


def test_retirement_retry_finishes_expired_closed_row_without_reclosing(api: API) -> None:
    api.fail_retire = True
    assert refresh.main() == 1
    assert api.transitioned("expired") == ["closed", "retired"]
    api.calls.clear()
    api.history[1]["status"] = "closed"
    api.fail_retire = False
    assert refresh.main() == 0
    assert api.transitioned("expired") == ["retired"]


def test_refresh_retry_does_not_create_duplicates(api: API) -> None:
    assert refresh.main() == 0
    published = api.created[0]
    api.history.append({"id": "new-1", "status": "live", **published})
    api.calls.clear()
    api.created.clear()
    assert refresh.main() == 1
    assert api.created == []
    assert sum(1 for method, path, _ in api.calls if method == "GET" and path.endswith("/admin/moments/history")) == 1


def test_failed_plan_loads_history_once_and_does_not_publish(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.fail_plan = True
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: pytest.fail("Model called"))
    assert refresh.main() == 1
    assert api.created == []
    assert sum(1 for method, path, _ in api.calls if method == "GET" and path.endswith("/admin/moments/history")) == 1


def test_draft_and_retired_duplicates_are_filtered_even_with_skip_retire(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.history.extend([
        {"id": "retired", "status": "retired", **poll("HOW WOULD YOU MAKE LEFTOVER DOSA A LATE-NIGHT SNACK!")},
        {"id": "draft", "status": "draft", **poll("Which food truck deserve the evening spot?", concept="old-1")},
    ])
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [
        poll(EN), poll("Where would you cook a street snack in a power cut?", concept="old-1")
    ])
    monkeypatch.setattr(sys, "argv", [*sys.argv, "--skip-retire"])
    assert refresh.main() == 1
    assert api.created == []
    assert sum(1 for method, path, _ in api.calls if method == "GET" and path.endswith("/admin/moments/history")) == 1


def test_similar_or_cross_category_cards_do_not_retire_working_feed() -> None:
    old = {"id": "old", **poll(EN, concept="same")}
    similar = poll("How would you make leftover dosa a late-night treat?")
    other_category = {**old, "categorySlug": "general-knowledge"}
    assert refresh.retirement_candidates([old], [similar, other_category]) == []


def test_expired_source_caps_card_but_stable_card_has_no_blanket_expiry() -> None:
    now = datetime.now(UTC)
    card = Card(
        type="predict", category_slug="indian-foods", format="poll", question_type="opinion",
        prompt=EN, options=[{"label": "Make it crunchy"}, {"label": "Keep it soft"}],
        scoring_mode="none", tags=["poll"],
    )
    assert "endsAt" not in refresh._card_row(card, content_lang="en", window_ends=now + timedelta(hours=36))
    card.source_reference = "https://example.test/food"
    card.ends_at = now + timedelta(hours=1)
    row = refresh._card_row(card, content_lang="en", window_ends=now + timedelta(hours=36))
    assert refresh.parse_timestamp(row["endsAt"]) == card.ends_at
    assert "verificationStatus" not in row  # a URL does not verify a factual answer


def test_false_image_response_is_not_relabelled_or_uploaded(monkeypatch: pytest.MonkeyPatch) -> None:
    ref = {"source": "memegen", "template": "test"}
    monkeypatch.setattr(refresh, "download_bytes", lambda url: (b"<html>not an image</html>", "text/html"))
    assert refresh.resolve_image_ref(ref) is None
    buffer = io.BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, "JPEG")
    monkeypatch.setattr(refresh, "download_bytes", lambda url: (buffer.getvalue(), "image/png"))
    assert refresh.resolve_image_ref(ref) is None
    monkeypatch.setattr(refresh, "download_bytes", lambda url: (buffer.getvalue(), "image/jpeg"))
    moment = refresh.hydrate_images(
        {**poll(EN), "promptImage": ref},
        api_url="", headers={}, dry_run=True, stamp="test",
    )
    assert moment is not None
    assert moment["promptImageKey"].endswith(".jpg")


def test_incomplete_verifier_response_fails_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    quiz = Card(
        type="pulse", category_slug="indian-foods", format="quiz", question_type="which",
        prompt="Which ingredient gives idli batter its structure?",
        options=[{"label": "Rice", "isCorrect": True}, {"label": "Grapes", "isCorrect": False}],
        scoring_mode="correct_option", tags=["quiz"],
    )
    monkeypatch.setattr(agent, "call_openai", lambda messages: {"candidates": [], "results": []})
    monkeypatch.setattr(agent, "validate_candidates", lambda *args, **kwargs: ([quiz], []))
    with pytest.raises(RuntimeError, match="Quiz verification was incomplete"):
        agent.agent_candidates("indian-foods", 1, [])


def test_agent_uses_trusted_source_metadata_not_model_topic() -> None:
    now = datetime(2026, 12, 21, tzinfo=UTC)
    expiry = now + timedelta(hours=2)
    verified = [{
        "trendId": "dosa-news",
        "topic": "Dosa cart debate",
        "sourceReference": "https://example.test/food",
        "expiresAt": expiry.isoformat(),
    }]
    candidate = {
        "format": "poll", "category": "indian-foods", "questionType": "hot", "type": "predict",
        "prompt": EN, "options": [{"label": "Make it crunchy"}, {"label": "Keep it soft"}],
        "sourceReference": "invented-id", "topic": "Invented topic",
    }
    cards, dropped = agent.validate_candidates(
        {"candidates": [candidate]}, "indian-foods", [], now=now, verified_trends=verified,
    )
    assert not cards and dropped == ["0:unknown-source-reference"]
    candidate["sourceReference"] = "dosa-news"
    cards, dropped = agent.validate_candidates(
        {"candidates": [candidate]}, "indian-foods", [], now=now, verified_trends=verified,
    )
    assert not dropped and len(cards) == 1
    assert cards[0].source_reference == "https://example.test/food"
    assert cards[0].topic_name == "Dosa cart debate"
    assert cards[0].ends_at == expiry


def test_failure_in_one_language_does_not_discard_success_in_another(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def offline(*args, **kwargs):
        raise TimeoutError("English request timed out")

    hindi = Card(
        type="predict", category_slug="indian-foods", format="poll", question_type="hot",
        prompt="बारिश में गरम समोसे के साथ कौन सी चटनी चुनोगे?",
        options=[{"label": "तीखी हरी चटनी"}, {"label": "मीठी इमली की चटनी"}],
        scoring_mode="none", tags=["poll"], concept_key="samosa chutney",
    )
    monkeypatch.setattr(agent, "agent_candidates", offline)
    monkeypatch.setattr(agent, "agent_candidates_hi", lambda *args, **kwargs: [hindi])
    errors = {}
    rows = refresh.plan_agent_batch(
        [], per_category=1, window_ends=datetime.now(UTC) + timedelta(hours=2), window_hours=1,
        jobs=[job(), job("hi")], errors=errors,
    )
    assert set(errors) == {("indian-foods", "en")}
    assert rows
    assert all(refresh.pool(row) == ("indian-foods", "hi") for row in rows)
    assert any(row["prompt"] == hindi.prompt for row in rows)


def test_healthy_game_inventory_does_not_call_the_model(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    def healthy(method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        if method == "GET" and path.endswith("/content/game-inventory"):
            return {"packs": {}, "deliveryGaps": [], "shortages": []}
        return api(method, url, headers=headers, body=body)

    monkeypatch.setattr(refresh, "req", healthy)
    monkeypatch.setattr(
        "scripts.content_gen.game_generate.generate_game_candidates",
        lambda *args, **kwargs: pytest.fail("Model called for healthy inventory"),
    )
    assert refresh.main() == 0
    assert any(path.endswith("/content/game-replenishment-plan") for _, path, _ in api.calls)
    assert api.created


def test_low_game_inventory_generates_only_the_requested_shortfall(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    generated: list[int] = []

    def planned(method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        if method == "POST" and path.endswith("/content/game-replenishment-plan"):
            api.calls.append((method, path, body))
            return {
                "jobs": [
                    {
                        "runId": "game-run",
                        "packId": "emoji_movie",
                        "locale": "en-IN",
                        "needed": 3,
                        "available": 7,
                        "batches": [3],
                    }
                ]
            }
        if method == "GET" and path.startswith("/v1/content/packs/"):
            return {"items": [{"id": "emoji_movie.gen.ok", "locale": "en-IN", "answer": "New Film"}]}
        if method == "POST" and path.endswith("/content/rejections"):
            return {"ok": True}
        return api(method, url, headers=headers, body=body)

    def fake_generate(pack_id: str, locale: str, count: int, existing: list[str]) -> list[dict]:
        generated.append(count)
        return [
            {
                "id": "emoji_movie.gen.ok",
                "type": pack_id,
                "locale": locale,
                "answer": "New Film",
                "hints": ["A new release", "Shown in cinemas"],
                "categories": ["movies"],
                "media": [{"kind": "emoji", "value": "🎬✨"}],
                "status": "approved",
            }
        ]

    monkeypatch.setattr(refresh, "req", planned)
    monkeypatch.setattr("scripts.content_gen.game_generate.generate_game_candidates", fake_generate)
    monkeypatch.setattr(
        "app.modules.content.game_replenish.gate_game_candidate",
        lambda raw, peers, fetch=None: (raw, []),
    )
    refresh.main()
    assert generated == [3]
    assert api.payload("/game-run/finish")["published"] == 1


def test_one_game_failure_does_not_stop_another_game(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    finished: list[str] = []

    def planned(method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        if method == "POST" and path.endswith("/content/game-replenishment-plan"):
            api.calls.append((method, path, body))
            return {
                "jobs": [
                    {"runId": "bad", "packId": "emoji_movie", "locale": "en-IN", "needed": 1, "batches": [1]},
                    {"runId": "good", "packId": "emoji_song", "locale": "en-IN", "needed": 1, "batches": [1]},
                ]
            }
        if method == "GET" and path.startswith("/v1/content/packs/emoji_song"):
            return {"items": [{"id": "emoji_song.gen.ok", "locale": "en-IN"}]}
        if method == "GET" and path.startswith("/v1/content/packs/"):
            return {"items": []}
        if path.endswith("/finish") and body:
            finished.append(path)
            return {"status": body["status"]}
        if method == "POST" and path.endswith("/content/rejections"):
            return {"ok": True}
        return api(method, url, headers=headers, body=body)

    def fake_generate(pack_id: str, locale: str, count: int, existing: list[str]) -> list[dict]:
        if pack_id == "emoji_movie":
            raise TimeoutError("movie model failed")
        return [
            {
                "id": "emoji_song.gen.ok",
                "type": pack_id,
                "locale": locale,
                "answer": "New Song",
                "hints": ["A chart hit", "Sung on stage"],
                "media": [{"kind": "emoji", "value": "🎵🎵"}],
                "status": "approved",
            }
        ]

    monkeypatch.setattr(refresh, "req", planned)
    monkeypatch.setattr("scripts.content_gen.game_generate.generate_game_candidates", fake_generate)
    monkeypatch.setattr(
        "app.modules.content.game_replenish.gate_game_candidate",
        lambda raw, peers, fetch=None: (raw, []),
    )
    assert refresh.main() == 1
    assert any(path.endswith("/good/finish") for path in finished)
    assert any(path.endswith("/bad/finish") for path in finished)


def test_failed_publication_can_retry(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.fail_create_once = True
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    assert refresh.main() == 1
    assert api.create_attempts == 1
    assert api.created == []
    api.calls.clear()
    assert refresh.main() == 0
    assert api.create_attempts == 2
    assert len(api.created) == 1
    assert api.created[0]["prompt"] == EN


def test_successful_publication_is_not_submitted_twice(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.jobs = [job(count=2)]
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN), poll(EN)])
    assert refresh.main() == 1
    assert api.create_attempts == 1
    assert len(api.created) == 1


def test_same_run_retry_after_failed_post(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.jobs = [job(count=2)]
    api.fail_create_once = True
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN), poll(EN)])
    refresh.main()
    assert api.create_attempts == 2
    assert len(api.created) == 1


def test_targeted_dispatch_claims_only_allowlisted_pools(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [
        {"category": "maths", "language": "en", "count": 4, "runId": "job-maths"},
        {"category": "cricket", "language": "en", "count": 1, "runId": "job-cricket"},
        {"category": "kpop", "language": "hi", "count": 3, "runId": "job-kpop"},
    ]
    seen: list[tuple[str, str]] = []

    def capture(history, **kwargs):
        seen.extend((job["category"], job["language"]) for job in kwargs.get("jobs") or [])
        return []

    monkeypatch.setattr(refresh, "plan_agent_batch", capture)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", "maths:en,kpop:hi"],
    )
    refresh.main()
    payload = api.payload("/generation-plan")
    assert payload["pools"] == [
        {"category": "kpop", "language": "hi"},
        {"category": "maths", "language": "en"},
    ]
    assert payload["maxCalls"] == 4
    assert seen == [("maths", "en"), ("kpop", "hi")]
    assert not any(path.endswith("/content/game-replenishment-plan") for _, path, _ in api.calls)
    assert ("cricket", "en") not in seen


def test_targeted_dispatch_caps_large_allowlist_to_model_budget(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = []
    pools = ",".join(f"{slug}:en" for slug in sorted(refresh.LIVE_CATEGORIES))
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", pools],
    )
    assert refresh.main() == 0
    payload = api.payload("/generation-plan")
    assert len(payload["pools"]) == 13
    assert payload["maxCalls"] == 12


def test_targeted_dispatch_rejects_unselected_planner_jobs(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [
        {"category": "maths", "language": "en", "count": 8, "runId": "job-maths"},
        {"category": "cricket", "language": "en", "count": 1, "runId": "job-cricket"},
    ]

    def leak(method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        if path.endswith("/generation-plan"):
            api.calls.append((method, path, body))
            return {"jobs": api.jobs, "allowlistApplied": True}
        return api(method, url, headers=headers, body=body)

    monkeypatch.setattr(refresh, "req", leak)
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: pytest.fail("Model called"))
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", "maths:en"],
    )
    assert refresh.main() == 1
    assert api.created == []


def test_targeted_dispatch_rejects_counts_above_policy(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [{"category": "maths", "language": "en", "count": 9, "runId": "job-maths"}]
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: pytest.fail("Model called"))
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", "maths:en"],
    )
    assert refresh.main() == 1
    assert api.created == []


def test_targeted_dispatch_requires_allowlist_capable_api(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    def old_api(method: str, url: str, *, headers: dict, body: dict | None = None) -> dict:
        path = urlsplit(url).path
        if path == "/openapi.json":
            return {"components": {"schemas": {"GenerationPlanIn": {"properties": {"maxCalls": {}}}}}}
        if path.endswith("/generation-plan"):
            pytest.fail("Planner claimed jobs before allowlist support was confirmed")
        return api(method, url, headers=headers, body=body)

    monkeypatch.setattr(refresh, "req", old_api)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", "maths:en"],
    )
    assert refresh.main() == 1
    assert not any(path.endswith("/generation-plan") for _, path, _ in api.calls)


def test_unfiltered_dispatch_still_claims_planner_jobs_without_an_allowlist(api: API) -> None:
    assert refresh.main() == 0
    assert api.payload("/generation-plan") == {"maxCalls": 3}


def test_incomplete_targeted_run_stages_and_publishes_nothing(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.jobs = [job(count=2), job("hi", count=1)]
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--pools", "indian-foods:en,indian-foods:hi"],
    )
    assert refresh.main() == 1
    assert len(api.created) == 1
    assert api.transitioned("new-1") == []
    assert api.transitioned("working") == []
    assert api.transitioned("expired") == []
    assert api.payload("/job-en/finish")["published"] == 0
    assert api.payload("/job-hi/finish")["published"] == 0


def test_retry_reuses_staged_drafts_without_duplicating_them(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    second = "Where would you cook a street snack in a power cut?"
    api.jobs = [job(count=2)]
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    assert refresh.main() == 1
    assert len(api.created) == 1
    assert api.transitioned("new-1") == []
    api.history.append({
        "id": "new-1",
        "status": "draft",
        "generationBatchId": "job-en",
        **api.created[0],
    })
    api.calls.clear()
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN), poll(second)])
    assert refresh.main() == 0
    assert [row["prompt"] for row in api.created] == [EN, second]
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("new-2") == ["ready", "live"]
    assert api.transitioned("working") == []


def test_failed_promotion_rolls_back_and_retry_republishes_closed_cards(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.fail_live = "new-1"
    assert refresh.main() == 1
    assert api.transitioned("new-1") == ["ready", "live", "draft"]
    assert api.transitioned("working") == []
    api.history.append({
        "id": "new-1",
        "status": "closed",
        "generationBatchId": "job-en",
        **api.created[0],
    })
    api.fail_live = None
    api.calls.clear()
    assert refresh.main() == 0
    assert len(api.created) == 1
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("expired") == ["closed", "retired"]


def test_recovered_drafts_must_pass_current_validation(api: API, monkeypatch: pytest.MonkeyPatch) -> None:
    api.jobs = [job(count=1)]
    api.history.append({
        "id": "bad-draft",
        "status": "draft",
        "generationBatchId": "job-en",
        **poll(EN),
        "options": ["Only one"],
    })
    replacement = "Which topping belongs on a midnight dosa plate?"
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(replacement)])
    assert refresh.main() == 0
    assert api.transitioned("bad-draft") == []
    assert [row["prompt"] for row in api.created] == [replacement]
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.transitioned("working") == []


def test_cms_drafts_without_a_generation_batch_are_not_promoted(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    api.history.append({"id": "cms-draft", "status": "draft", **poll(EN)})
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    assert refresh.main() == 1
    assert api.created == []
    assert api.transitioned("cms-draft") == []
    assert api.transitioned("working") == []


def test_quality_review_hold_tries_the_next_candidate(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    spare = "Which chutney belongs with a rainy-evening pakora plate?"
    api.hold_prompt = EN
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN), poll(spare)])
    assert refresh.main() == 0
    assert [row["prompt"] for row in api.created] == [spare]
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.payload("/job-en/finish")["rejected"] == 0
    assert "held=1" in str(api.payload("/job-en/finish").get("notes") or "")
    assert api.transitioned("working") == []


def test_puzzle_cards_publish_only_registered_tags() -> None:
    body = refresh.moment_create_body(
        {
            "type": "single_select",
            "prompt": "Unscramble TAC",
            "options": [{"label": "CAT", "isCorrect": True}, {"label": "ACT", "isCorrect": False}],
            "scoringMode": "correct_option",
            "tags": ["quiz", "word-puzzle", "difficulty:easy", "theme:football"],
            "contentLang": "en",
            "contentFormat": "quiz",
            "contentType": "anagrams",
            "categorySlug": "word-puzzles",
            "conceptKey": "word-puzzle:word-puzzles:en:anagrams:football:cat",
        },
        category_id="cat-1",
        starts=datetime.now(UTC),
    )
    assert body["tags"] == ["quiz"]
    assert body["contentType"] == "anagrams"
    assert body["conceptKey"] == "word-puzzle:word-puzzles:en:anagrams:football:cat"


def test_hidden_public_categories_still_use_the_generation_catalogue(api: API) -> None:
    assert refresh.main() == 0
    assert any(path == "/v1/admin/content/generation-categories" for _, path, _ in api.calls)
    assert not any(path == "/v1/categories" for _, path, _ in api.calls)


def test_complete_pool_publishes_when_another_pool_is_short(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    hindi = {
        **poll("देर रात डोसा कैसे खाओगे?", lang="hi"),
        "options": ["कुरकुरा रखो", "नरम रखो"],
    }
    api.jobs = [job(count=1), job("hi", count=1)]
    api.history.append({
        "id": "hindi-working",
        "status": "live",
        **poll("पुराने समोसे को कैसे परोसोगे?", lang="hi"),
    })
    monkeypatch.setattr(refresh, "plan_agent_batch", lambda *args, **kwargs: [poll(EN)])
    assert refresh.main() == 1
    assert api.transitioned("new-1") == ["ready", "live"]
    assert api.payload("/job-en/finish")["status"] == "published"
    assert api.payload("/job-hi/finish")["status"] == "failed"
    assert "retry=pending" in api.payload("/job-hi/finish")["notes"]
    assert api.transitioned("working") == []
    assert api.transitioned("expired") == ["closed", "retired"]
    assert api.transitioned("hindi-working") == []
    assert hindi["contentLang"] == "hi"


def test_generation_retries_a_short_pool_with_a_changed_focus(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[dict] = []
    first = Card(
        type="predict", category_slug="boys-girls", format="poll", question_type="opinion",
        prompt=EN, options=[{"label": "Make it crunchy"}, {"label": "Keep it soft"}],
        scoring_mode="none", tags=["poll"],
    )
    second = Card(
        type="predict", category_slug="boys-girls", format="poll", question_type="hypothetical",
        prompt="A midnight dosa stall runs out of ghee. What should they do?",
        options=[{"label": "Switch to oil"}, {"label": "Close the stall"}],
        scoring_mode="none", tags=["poll"],
    )

    def generate(slug, need, **kwargs):
        calls.append(kwargs.get("memory") or {})
        return [first] if len(calls) == 1 else [second]

    monkeypatch.setattr(agent, "agent_candidates", generate)
    rows = refresh.plan_agent_batch(
        [],
        per_category=2,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=[{"category": "boys-girls", "language": "en", "count": 2, "runId": "job-en"}],
    )
    assert [row["prompt"] for row in rows] == [EN, second.prompt]
    assert len(calls) == 2
    assert "Retry 2" in str(calls[1].get("retryFocus") or "")


def test_generation_retries_cannot_starve_later_claimed_pools(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[list[dict[str, str]]] = []

    def fake_call(messages):
        calls.append(messages)
        return {"candidates": []}

    attempted_pools: list[str] = []

    def generate(slug, need, **kwargs):
        attempted_pools.append(slug)
        kwargs["call_model"]([])
        return []

    monkeypatch.setattr(agent, "call_openai", fake_call)
    monkeypatch.setattr(agent, "agent_candidates", generate)
    monkeypatch.setattr(agent, "agent_candidates_hi", generate)
    jobs = [
        {"category": slug, "language": "en", "count": 1, "runId": f"job-{slug}"}
        for slug in (
            "bollywood", "mythology", "tv-serials", "cricket", "indian-foods", "football",
        )
    ]
    errors: dict[tuple[str, str], str] = {}
    refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=jobs,
        errors=errors,
    )

    # Every claimed pool receives its first generation pass. Local puzzle
    # fallbacks may still contribute valid rows without consuming model calls.
    assert attempted_pools == [job["category"] for job in jobs]
    assert len(calls) <= 12
    assert errors == {}


def _budget_jobs(count: int) -> list[dict[str, str | int]]:
    pools = (
        ("bollywood", "en"), ("mythology", "en"), ("tv-serials", "en"), ("cricket", "en"),
        ("indian-foods", "en"), ("football", "en"), ("general-knowledge", "en"),
        ("kpop", "en"), ("boys-girls", "en"), ("memory-games", "en"),
        ("bollywood", "hi"), ("mythology", "hi"),
    )
    return [
        {"category": slug, "language": lang, "count": 1, "runId": f"job-{lang}-{slug}"}
        for slug, lang in pools[:count]
    ]


def test_claimed_pools_can_generate_and_verify_on_separate_budgets(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    generation_calls: list[str] = []
    verification_calls: list[str] = []

    def fake_call(messages):
        return {"candidates": [], "results": []}

    attempted_pools: list[tuple[str, str]] = []

    def generate(slug, need, **kwargs):
        attempted_pools.append((slug, "en"))
        kwargs["call_model"]([])
        generation_calls.append(slug)
        kwargs["verify_model"]([])
        verification_calls.append(slug)
        return []

    monkeypatch.setattr(agent, "call_openai", fake_call)
    monkeypatch.setattr(agent, "agent_candidates", generate)
    jobs = _budget_jobs(6)
    errors: dict[tuple[str, str], str] = {}
    refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=jobs,
        errors=errors,
    )

    assert [slug for slug, _lang in attempted_pools] == [job["category"] for job in jobs]
    assert generation_calls == [job["category"] for job in jobs]
    assert verification_calls == [job["category"] for job in jobs]
    assert errors == {}


def test_extra_claimed_pools_do_not_consume_later_generation_slots(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempted: list[str] = []

    def generate(slug, need, **kwargs):
        attempted.append(slug)
        kwargs["call_model"]([])
        kwargs["verify_model"]([])
        return []

    monkeypatch.setattr(agent, "call_openai", lambda messages: {"candidates": [], "results": []})
    monkeypatch.setattr(agent, "agent_candidates", generate)
    monkeypatch.setattr(agent, "agent_candidates_hi", generate)
    jobs = _budget_jobs(12)
    errors: dict[tuple[str, str], str] = {}
    refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=jobs,
        errors=errors,
    )

    assert attempted == [job["category"] for job in jobs[:6]]
    assert errors[("general-knowledge", "en")].startswith("Generation budget exhausted")
    assert ("bollywood", "en") not in errors


def test_verification_budget_exhaustion_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def generate(slug, need, **kwargs):
        kwargs["call_model"]([])
        kwargs["verify_model"]([])
        if slug == "football":
            kwargs["verify_model"]([])
        return []

    monkeypatch.setattr(agent, "call_openai", lambda messages: {"candidates": [], "results": []})
    monkeypatch.setattr(agent, "agent_candidates", generate)
    jobs = _budget_jobs(6)
    errors: dict[tuple[str, str], str] = {}
    refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=jobs,
        errors=errors,
    )

    assert "verification budget exhausted" in errors[("football", "en")]
    assert ("bollywood", "en") not in errors
    assert ("cricket", "en") not in errors


def test_generation_retry_cannot_starve_later_claimed_pools(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempted: list[str] = []

    def generate(slug, need, **kwargs):
        attempted.append(slug)
        kwargs["call_model"]([])
        if slug == "bollywood":
            kwargs["call_model"]([])
        kwargs["verify_model"]([])
        return []

    monkeypatch.setattr(agent, "call_openai", lambda messages: {"candidates": [], "results": []})
    monkeypatch.setattr(agent, "agent_candidates", generate)
    jobs = _budget_jobs(6)
    errors: dict[tuple[str, str], str] = {}
    refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=jobs,
        errors=errors,
    )

    assert attempted == [job["category"] for job in jobs]
    assert "generation budget exhausted" in errors[("bollywood", "en")]
    assert ("football", "en") not in errors


def test_publication_split_counts_recovered_live_cards_separately() -> None:
    rows = [
        {"prompt": "new quiz", "_originStatus": "draft"},
        {"prompt": "old live", "_originStatus": "live"},
        {"prompt": "ready draft", "_originStatus": "ready"},
    ]
    assert refresh.publication_split(rows) == (2, 1)


def test_feed_generation_enforces_one_shared_model_call_budget(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[list[dict[str, str]]] = []

    def fake_call(messages):
        calls.append(messages)
        return {"candidates": []}

    def exhaust_budget(slug, need, **kwargs):
        call_model = kwargs["call_model"]
        for _ in range(20):
            call_model([])
        return []

    monkeypatch.setattr(agent, "call_openai", fake_call)
    monkeypatch.setattr(agent, "agent_candidates", exhaust_budget)
    errors: dict[tuple[str, str], str] = {}
    rows = refresh.plan_agent_batch(
        [],
        per_category=1,
        window_ends=datetime.now(UTC) + timedelta(hours=2),
        window_hours=1,
        jobs=[job(), job("hi")],
        errors=errors,
    )
    assert len(calls) == 6
    assert errors[("indian-foods", "en")].startswith("RuntimeError: Refresh generation budget exhausted")
    # The later pool still receives the first-pass generation call reserved for it.
    assert ("indian-foods", "hi") not in errors
    assert any(row.get("contentLang") == "hi" for row in rows)


def test_scheduled_refresh_stops_when_runtime_schedule_is_disabled(
    api: API, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        [str(SCRIPT), "--api-url", "https://local-test.invalid", "--scheduled"],
    )
    assert refresh.main() == 1
    assert not any(path.endswith("/generation-plan") for _, path, _ in api.calls)


def test_bad_trailer_host_or_id_is_not_playable() -> None:
    video_id = "dQw4w9WgXcQ"
    assert news_trends.youtube_id(f"https://youtube.com/watch?t=3&v={video_id}") == video_id
    assert news_trends.youtube_id(f"https://youtu.be/{video_id}?t=3") == video_id
    assert news_trends.youtube_id(f"https://notyoutube.com/watch?v={video_id}") is None
    assert news_trends.youtube_id(f"https://youtu.be/{video_id}extra") is None


def test_read_timeout_identifies_endpoint_and_is_not_retried(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = 0

    def timeout(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(refresh.urllib.request, "urlopen", timeout)
    with pytest.raises(
        RuntimeError,
        match=r"GET https://api\.example/v1/admin/moments/history timed out after \d+\.\ds "
        r"\(socket timeout 120s; response read/connect\); request was not retried",
    ):
        refresh.req(
            "GET",
            "https://api.example/v1/admin/moments/history",
            headers={},
        )
    assert calls == 1
    assert "API GET /v1/admin/moments/history (attempt 1/3)" in capsys.readouterr().out


def test_urlerror_timeout_is_not_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def timeout(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise refresh.urllib.error.URLError(TimeoutError("The read operation timed out"))

    monkeypatch.setattr(refresh.urllib.request, "urlopen", timeout)
    with pytest.raises(RuntimeError, match=r"GET https://api\.example/v1/admin/moments/history.*not retried"):
        refresh.req(
            "GET",
            "https://api.example/v1/admin/moments/history",
            headers={},
        )
    assert calls == 1


def test_post_timeout_is_single_attempt(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    calls = 0

    def timeout(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(refresh.urllib.request, "urlopen", timeout)
    with pytest.raises(
        RuntimeError,
        match=r"POST https://api\.example/v1/admin/content/generation-plan timed out after .* "
        r"\(socket timeout 60s; response read/connect\); request was not retried",
    ):
        refresh.req(
            "POST",
            "https://api.example/v1/admin/content/generation-plan",
            headers={"Content-Type": "application/json"},
            body={"maxCalls": 1},
        )
    assert calls == 1
    assert "attempt 1/1" in capsys.readouterr().out


def test_get_http_502_is_retried(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = 0

    def flaky(*args, **kwargs):
        nonlocal calls
        calls += 1
        raise refresh.urllib.error.HTTPError(
            "https://api.example/v1/admin/moments/history",
            502,
            "Bad Gateway",
            hdrs=None,
            fp=io.BytesIO(b"unavailable"),
        )

    monkeypatch.setattr(refresh.urllib.request, "urlopen", flaky)
    monkeypatch.setattr(refresh.time, "sleep", lambda *_args, **_kwargs: None)
    with pytest.raises(RuntimeError, match=r"GET https://api\.example/v1/admin/moments/history -> 502"):
        refresh.req(
            "GET",
            "https://api.example/v1/admin/moments/history",
            headers={},
        )
    assert calls == 3


def test_image_download_timeout_identifies_url(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args, **kwargs):
        raise TimeoutError("The read operation timed out")

    monkeypatch.setattr(refresh.urllib.request, "urlopen", timeout)
    with pytest.raises(RuntimeError, match=r"GET https://cdn\.example/card\.png timed out after .*not retried"):
        refresh.download_bytes("https://cdn.example/card.png")
