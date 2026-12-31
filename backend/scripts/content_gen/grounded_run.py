"""Run one grounded refresh: claim, generate, illustrate, publish and report."""

from __future__ import annotations

import base64
import hashlib
import http.client
import json
import math
import os
import random
import re
import time
import urllib.error
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from app.modules.content.budget import (
    DEFAULT_BUDGET,
    DETERMINISTIC,
    PIPELINE,
    Budget,
    BudgetLedger,
    PoolState,
    decide_pool,
    needs_generation,
    select_pools,
)
from app.modules.content.duplicates import PublishedPrompt, duplicate_reason, shared_concept
from app.modules.content.grounded_plan import DEFERRED_PREFIX
from app.modules.content.media import image_requirement, sniff_image_type
from scripts.content_gen import feed_images as fi
from scripts.content_gen import grounded as g

Api = Callable[..., dict[str, Any]]
WORKERS = 5
MAX_RECORDED_REJECTIONS = 6
MAX_RETIRED = 60
# Reasons for skipping a pool that do not signal a problem.
_BENIGN = {"inventory-healthy", "category-hidden", "category-disabled", "language-disabled", "pool-disabled",
           "requires-game-pack-images", "inventory-at-maximum", "cooldown", "trivia-disabled", "polls-disabled"}


def log(message: str) -> None:
    print(message, flush=True)


def _iso(value: datetime) -> str:
    return value.isoformat().replace("+00:00", "Z")


def _when(value: Any) -> datetime | None:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _pool(row: dict[str, Any]) -> tuple[str, str]:
    return str(row.get("categorySlug") or row.get("category") or ""), str(row.get("contentLang") or row.get("language") or "en")


def api_error(exc: Exception) -> tuple[int, str, str]:
    """(status, code, message) from a failed API call. Status 0 means no response."""
    text = str(exc)
    match = re.search(r" -> (\d{3}): (.*)", text, re.S)
    if not match:
        return 0, "unreachable", text[:200]
    try:
        body = json.loads(match.group(2))
    except ValueError:
        body = {}
    body = body if isinstance(body, dict) else {}
    return int(match.group(1)), str(body.get("code") or f"http-{match.group(1)}"), str(body.get("message") or match.group(2))[:200]


def image_available(url: str, *, timeout: float = 15.0) -> bool:
    """Fetch the stored object the way the app will and confirm it is an image."""
    if not str(url).startswith(("https://", "http://")):
        return False
    for attempt in range(2):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": "MajaFeedRefresh/2.0", "Range": "bytes=0-63"})
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - URL from our own API
                return bool(sniff_image_type(response.read(64)))
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException):
            if attempt == 0:
                time.sleep(1)
    return False


# ------------------------------------------------------------------ images


@dataclass
class Illustrated:
    card: g.Card
    images: dict[str, fi.PreparedImage] = field(default_factory=dict)
    eligible: bool = False
    required: bool = False
    reason: str = ""
    failed: bool = False


def _puzzle_image(card: g.Card, category: str) -> fi.PreparedImage:
    data = fi.design_puzzle_image(card.visual, fi.COMPACT)
    sha = hashlib.sha256(data).hexdigest()
    key = f"feed/{category}/puzzle-{sha[:16]}.jpg"
    return fi.PreparedImage(key, data, {
        "key": key, "subject": " ".join(card.visual), "subjectId": f"puzzle-{sha[:12]}", "alt": " ".join(card.visual),
        "credit": "Maja", "license": "generated-by-maja", "provider": "maja-design", "match": "designed",
        "sha256": sha, "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"),
        "width": fi.COMPACT[0], "height": fi.COMPACT[1], "fit": "cover", "focusY": 0.5,
    })


def illustrate(card: g.Card, *, category: str, language: str, registry: fi.ImageRegistry, enabled: bool,
               store: Callable[[fi.PreparedImage], None]) -> Illustrated:
    """Attach images to a card. Never raises: a failed optional image leaves a fallback."""
    requirement = image_requirement(category, card.content_format, card.content_type)
    designed = category in DETERMINISTIC and bool(card.visual)
    out = Illustrated(card, eligible=requirement != "none" or designed, required=requirement == "required")
    if not out.eligible:
        out.reason = "not-eligible"
        return out
    if not enabled:
        out.reason = "images-disabled"
        return out
    prepared: dict[str, fi.PreparedImage] = {}
    try:
        if designed:
            prepared["prompt"] = _puzzle_image(card, category)
        else:
            plan, out.reason = g.image_plan(card)
            if not plan:
                return out
            for slot, subject in plan:
                alt = (subject.pictured.get("hindi") if language == "hi" else "") or subject.pictured_name
                prepared[slot] = registry.prepare(
                    subject.pictured, subject.image or {}, language=language, category=category,
                    size=fi.HERO if slot == "prompt" else fi.TILE, alt=alt,
                    relation=f"lead of {subject.name}" if subject.related else "")
        for image in prepared.values():
            store(image)
    except Exception as exc:  # noqa: BLE001 - optional images never block content
        for image in prepared.values():
            registry.release(image.key, language)
        out.reason, out.failed = (str(exc) or type(exc).__name__)[:100], True
        return out
    out.images, out.reason = prepared, ""
    return out


def count_images(counters: Counter[str], item: Illustrated, *, attached: bool) -> None:
    if not item.eligible:
        counters["notEligible"] += 1
        return
    counters["eligible"] += 1
    counters["required"] += item.required
    if item.images or item.failed:
        counters["attempted"] += 1
    if attached:
        counters["attached"] += 1
    else:
        counters["fallback"] += 1
        counters["failed"] += item.failed or bool(item.images)


# ------------------------------------------------------------------ publication


def moment_body(item: Illustrated, *, job: dict[str, Any], category_id: str, now: datetime, lifetime_days: int) -> dict[str, Any]:
    from scripts.content_gen.taxonomy import format_to_tags

    card, category, language = item.card, job["category"], job["language"]
    evidence = card.evidence(language)
    options = [{**option, "sortOrder": i} for i, option in enumerate(card.options)]
    media: dict[str, Any] = {"eligible": item.eligible}
    body: dict[str, Any] = {
        "type": "pulse", "categoryId": category_id, "categorySlug": category, "prompt": card.prompt, "options": options,
        "restrictedTopic": "none", "startsAt": _iso(now), "endsAt": _iso(now + timedelta(days=lifetime_days)),
        "scoringMode": "correct_option" if card.is_quiz else "none", "tags": format_to_tags(card.content_format, category),
        "contentLang": language, "contentFormat": card.content_format, "contentType": card.content_type,
        "contentClass": g.content_class(category, card), "generationBatchId": job.get("runId"),
        "contentConceptId": shared_concept(card.concept or None, card.prompt), "pipeline": PIPELINE,
        "subject": card.subject_key[:160] or None, "imageMeta": media,
    }
    if card.concept:
        body["conceptKey"] = card.concept
    if evidence:
        body["evidence"], body["sourceReference"] = evidence, evidence[0]["source"]
    if card.explanation:
        body["explanation"] = card.explanation
    for slot, image in item.images.items():
        if slot == "prompt":
            body["promptImageKey"] = image.key
            media["prompt"] = image.meta
        else:
            options[int(slot)]["imageKey"] = image.key
            media.setdefault("options", {})[slot] = image.meta
    if item.eligible and not item.images:
        media["reason"] = item.reason or "no-image"
    return body


@dataclass
class PoolRun:
    job: dict[str, Any]
    result: g.PoolResult
    images: Counter[str] = field(default_factory=fi.image_counters)
    image_reasons: Counter[str] = field(default_factory=Counter)
    published: list[dict[str, Any]] = field(default_factory=list)
    status: str = ""

    @property
    def key(self) -> str:
        return self.result.key


class Runner:
    def __init__(self, api: Api, categories: dict[str, str], *, allowlist: list[dict[str, str]] | None = None,
                 ignore_cooldown: bool = False, scheduled: bool = False, dry_run: bool = False, images: bool = True,
                 retire: bool = True, max_calls: int | None = None, per_pool: int = 4,
                 call: Callable[..., Any] = g.chat_json, finder: Callable[..., list[g.Subject]] = g.discover,
                 headlines: Callable[[str], list[dict[str, Any]]] = g.fetch_headlines,
                 available: Callable[[str], bool] = image_available, sleep: Callable[[float], None] = time.sleep,
                 rng: random.Random | None = None):
        self.api, self.categories, self.allowlist = api, categories, allowlist
        self.ignore_cooldown, self.scheduled, self.dry_run = ignore_cooldown, scheduled, dry_run
        self.images, self.retire, self.max_calls, self.per_pool = images, retire, max_calls, per_pool
        self.call, self.finder, self.headlines, self.available, self.sleep = call, finder, headlines, available, sleep
        self.rng = rng or random.Random()
        self.now = datetime.now(UTC)
        self.runs: list[PoolRun] = []
        self.errors: list[str] = []
        self.warnings: list[str] = []
        self.history: dict[str, list[PublishedPrompt]] = {"en": [], "hi": []}
        self.rows: list[dict[str, Any]] = []
        self.context: dict[str, Any] = {}
        self.settings: dict[str, Any] = {}
        self.cfg: dict[str, Any] = dict(DEFAULT_BUDGET)
        self.ledger = BudgetLedger(Budget())
        self.registry = fi.ImageRegistry()
        self.stored: set[str] = set()
        self.news: dict[str, list[dict[str, Any]]] = {}
        self.retired = 0
        self.plan_pipeline: str | None = None
        self.plan_refused: str | None = None

    # -------------------------------------------------------------- planning

    def _plan(self) -> dict[str, Any]:
        if self.dry_run:
            return self._preview_plan()
        body: dict[str, Any] = {"pipeline": PIPELINE, "trigger": "scheduled" if self.scheduled else "manual"}
        if self.max_calls is not None:
            body["maxCalls"] = self.max_calls
        if self.allowlist is not None:
            body["pools"] = self.allowlist
        if self.ignore_cooldown:
            body["ignoreCooldown"] = True
        if not self.retire:
            body["rotate"] = False
        plan = self.api("POST", "/v1/admin/content/generation-plan", body)
        if not isinstance(plan, dict) or plan.get("pipeline") != PIPELINE or not isinstance(plan.get("jobs"), list):
            raise RuntimeError("The API did not return a grounded generation plan")
        self.plan_pipeline = plan["pipeline"]
        return plan

    def _preview_plan(self) -> dict[str, Any]:
        """Plan locally from the inventory report without claiming anything."""
        runtime = self.api("GET", "/v1/admin/runtime-config").get("config") or {}
        cfg = {**DEFAULT_BUDGET, **(runtime.get("generationBudget") or {})}
        hidden = set((runtime.get("visibility") or {}).get("disabledCategories") or [])
        wanted = {(p["category"], p["language"]) for p in self.allowlist} if self.allowlist is not None else None
        plans = []
        for row in self.api("GET", "/v1/admin/content/inventory").get("categories") or []:
            key = _pool(row)
            if wanted is not None and key not in wanted:
                continue
            state = PoolState(key[0], key[1], available=int(row.get("inventory") or 0),
                              unseen=int(row.get("unseen") or row.get("unseenInventory") or 0),
                              minimum=int(row.get("minimumInventory") or 6), target=int(row.get("targetInventory") or 12),
                              maximum=int(row.get("maximumInventory") or 24),
                              blocked="category-hidden" if wanted is None and key[0] in hidden else None)
            plans.append(decide_pool(state, cfg, now=self.now, batch=self.per_pool, forced=wanted is not None))
        budget = Budget.from_config(cfg, max_calls=self.max_calls)
        chosen, unclaimed = select_pools(plans, budget, cfg, now=self.now)
        return {"pipeline": PIPELINE, "settings": cfg, "budget": budget.to_dict(), "unclaimedPools": unclaimed,
                "quality": runtime.get("quality") or {}, "duplicates": runtime.get("duplicates") or {},
                "jobs": [{"runId": None, "category": p.state.category, "language": p.state.language, "count": p.count,
                          "reason": p.reason, "quizTarget": p.quiz_target, "pollTarget": p.poll_target} for p in chosen]}

    # -------------------------------------------------------------- generation

    def _generate(self, run: PoolRun, *, retry: bool = False) -> None:
        job, result = run.job, run.result
        category, language = job["category"], job["language"]
        history = list(self.history.get(language, []))
        rng = random.Random(f"{self.seed}:{run.key}:{retry}")
        try:
            if category in DETERMINISTIC:
                from scripts.content_gen.puzzles import generate_puzzles

                generate_puzzles(job, history=history, settings=self.settings, rng=rng, result=result)
                return
            recent = [row["prompt"] for row in self.rows if _pool(row) == (category, language) and row.get("prompt")][:25]
            subjects = [s["subject"] for s in self.context.get("subjects") or [] if _pool(s) == (category, language)]
            g.generate_pool(job, ledger=self.ledger, history=history, recent_prompts=recent, recent_subjects=subjects,
                            registry=self.registry, settings=self.settings, headlines=self._headlines(category, language),
                            call=self.call, finder=self.finder, rng=rng, sleep=self.sleep, result=result, retry_only=retry)
        except Exception as exc:  # noqa: BLE001 - one pool must not stop the others
            result.error = f"pipeline-error: {type(exc).__name__}: {exc}"[:200]
        finally:
            self.ledger.release(run.key)

    def _headlines(self, category: str, language: str) -> list[dict[str, Any]]:
        """Share trending topics out so both languages of a category do not ask the same things."""
        rows = self.news.get(category) or []
        languages = sorted({r.job["language"] for r in self.runs if r.job["category"] == category})
        return rows[languages.index(language)::len(languages)] if language in languages else rows

    @staticmethod
    def _shortfall(run: PoolRun) -> int:
        quizzes = sum(c.is_quiz for c in run.result.cards)
        return (run.result.target - len(run.result.cards)) * 2 + max(0, int(run.job.get("quizTarget") or 0) - quizzes)

    def _generate_all(self) -> None:
        categories = sorted({run.job["category"] for run in self.runs if needs_generation(run.job["category"])})
        with ThreadPoolExecutor(max_workers=WORKERS) as pool:
            def news(category: str) -> list[dict[str, Any]]:
                try:
                    return self.headlines(category)
                except Exception:  # noqa: BLE001 - trends are optional
                    return []

            self.news = dict(zip(categories, pool.map(news, categories), strict=True))
            list(pool.map(self._generate, self.runs))
            for _ in range(self.ledger.budget.max_retries_per_pool):
                short = sorted((r for r in self.runs if self._shortfall(r) and needs_generation(r.job["category"])
                                and not r.result.deferred), key=lambda r: -self._shortfall(r))
                batch = []
                spare = self.ledger.cap("generation") - self.ledger.used["generation"]
                for run in short:
                    if len(batch) < spare and not self.ledger.blocked("generation", run.key, retry=True):
                        batch.append(run)
                if not batch:
                    break
                log(f"Retrying {len(batch)} pool(s) with spare budget: {', '.join(r.key for r in batch)}")
                list(pool.map(lambda r: self._generate(r, retry=True), batch))

    # -------------------------------------------------------------- images

    def _store(self, image: fi.PreparedImage) -> None:
        if self.dry_run or image.key in self.stored or image.data is None:
            return
        body = {"contentType": "image/jpeg", "base64": base64.b64encode(image.data).decode(), "key": image.key}
        last: Exception | None = None
        for attempt in range(2):
            try:
                # Keys are content hashes, so repeating an upload is safe.
                reply = self.api("POST", "/v1/admin/media", body)
                if reply.get("key") != image.key or not reply.get("url"):
                    raise RuntimeError("upload-not-acknowledged")
                if not self.available(reply["url"]):
                    raise RuntimeError("stored-image-unavailable")
                self.stored.add(image.key)
                return
            except Exception as exc:  # noqa: BLE001
                last = exc
                if api_error(exc)[0] in {400, 401, 403, 413, 422}:
                    break
                if attempt == 0:
                    self.sleep(1)
        status, code, _ = api_error(last or RuntimeError())
        if str(last) in {"upload-not-acknowledged", "stored-image-unavailable"}:
            raise RuntimeError(str(last))
        raise RuntimeError(f"upload-failed:{code}" if status else "upload-failed")

    def _illustrate(self, run: PoolRun, card: g.Card) -> Illustrated:
        return illustrate(card, category=run.job["category"], language=run.job["language"], registry=self.registry,
                          enabled=self.images and bool(self.cfg.get("imagesEnabled", True)), store=self._store)

    # -------------------------------------------------------------- publishing

    def _transition(self, mid: str, status: str) -> None:
        reply = self.api("POST", f"/v1/admin/moments/{mid}/transition", {"status": status})
        if reply.get("id") != mid or reply.get("status") != status:
            raise RuntimeError(f"transition to {status} not acknowledged")

    def _go_live(self, mid: str, status: str = "draft") -> None:
        if status == "draft":
            self._transition(mid, "ready")
        self._transition(mid, "live")

    def _recover(self, run: PoolRun) -> None:
        if self.dry_run:
            return
        for row in self.context.get("recoverable") or []:
            if _pool(row) != _pool(run.job) or run.result.counts["recovered"] >= run.result.target:
                continue
            try:
                self._go_live(row["id"], row.get("status") or "draft")
            except Exception as exc:  # noqa: BLE001
                self.warnings.append(f"{run.key}: could not recover {row['id']}: {api_error(exc)[2]}")
                continue
            run.result.counts["recovered"] += 1
            log(f"RECOVERED {run.key} {row['id']}: {str(row.get('prompt'))[:60]}")

    def _publish(self, run: PoolRun, items: list[Illustrated]) -> None:
        result, language = run.result, run.job["language"]
        history = self.history.setdefault(language, [])
        queue = list(items)
        spares = list(result.spares)
        while queue and result.counts["newlyPublished"] < result.target:
            item = queue.pop(0)
            card = item.card
            accepted = self._publish_one(run, item, history)
            if accepted is None:
                return  # The API is unreachable; stop sending this pool.
            if not accepted:
                for image in item.images.values():
                    self.registry.release(image.key, language)
                taken = [i.card for i in queue] + [i.card for i in items if i.card is not card]
                spare = next((c for c in spares if c.is_quiz == card.is_quiz and not g._similar_in_batch(c, taken, strict=False)), None)
                if spare:
                    spares.remove(spare)
                    replacement = self._illustrate(run, spare)
                    items.append(replacement)
                    queue.append(replacement)

    def _publish_one(self, run: PoolRun, item: Illustrated, history: list[PublishedPrompt]) -> bool | None:
        result, card, language = run.result, item.card, run.job["language"]
        if item.required and not item.images:
            count_images(run.images, item, attached=False)
            run.image_reasons[item.reason] += 1
            result.reject(card.prompt, "image", f"image-required:{item.reason}")
            return False
        if card.is_quiz and card.subject and card.verdict.get("model") != "passed":
            result.reject(card.prompt, "verification", "verification-missing")
            return False
        concept = shared_concept(card.concept or None, card.prompt)
        issue = duplicate_reason(prompt=card.prompt, language=language, concept=concept, topic_id=None, history=history,
                                 similarity_threshold=(self.settings.get("duplicates") or {}).get("nearSimilarity"))
        if issue:
            result.reject(card.prompt, "duplicate", issue)
            return False
        body = moment_body(item, job=run.job, category_id=self.categories[run.job["category"]], now=datetime.now(UTC),
                           lifetime_days=int(self.cfg["cardLifetimeDays"]))
        record = {"pool": run.key, "format": card.content_format, "prompt": card.prompt, "options": card.labels,
                  "answer": card.labels[card.correct] if card.is_quiz else None, "source": body.get("sourceReference"),
                  "excerpt": card.excerpt or None, "images": {s: {k: i.meta.get(k) for k in ("key", "subject", "license", "credit", "match")}
                                                              for s, i in item.images.items()},
                  "imageIssue": item.reason or None}
        if self.dry_run:
            attached = bool(item.images)
            record["id"] = "dry-run"
        else:
            try:
                created = self.api("POST", "/v1/admin/moments", body)
            except Exception as exc:  # noqa: BLE001
                status, code, message = api_error(exc)
                if code == "quality_review":
                    result.counts["held"] += 1
                    result.rejections.append({"prompt": card.prompt, "stage": "api", "reason": "held-for-review"})
                    return False
                if status in {400, 409, 422}:
                    result.reject(card.prompt, "api", f"{code}: {message}")
                    return False
                result.counts["failed"] += 1
                result.error = f"publish-failed: {code}: {message}"[:200]
                return None
            mid = created.get("id")
            verification = created.get("verification") or {}
            if not mid or created.get("status") != "draft":
                result.counts["failed"] += 1
                result.error = "publish-failed: draft not acknowledged"
                return None
            if card.is_quiz and (verification.get("status") != "verified" or not verification.get("evidence")):
                result.reject(card.prompt, "api", "api-verification-missing")
                return False
            try:
                self._go_live(mid)
            except Exception as exc:  # noqa: BLE001 - the draft stays recoverable
                result.counts["failed"] += 1
                result.error = f"publish-failed: {api_error(exc)[2]}"[:200]
                return None
            attached = (created.get("media") or {}).get("status") == "attached"
            record.update(id=mid, verification=verification.get("method"), quality=created.get("qualityScore"))
            if item.images and not attached:
                record["imageIssue"] = ",".join(created.get("mediaProblems") or ["metadata-dropped"])
        history.append(PublishedPrompt(card.prompt, language, concept, None, "live"))
        result.counts["newlyPublished"] += 1
        count_images(run.images, item, attached=attached)
        if record["imageIssue"] and item.eligible:
            run.image_reasons[record["imageIssue"]] += 1
        run.published.append(record)
        log(f"{'[dry-run] ' if self.dry_run else ''}LIVE {run.key} [{card.content_format}] {card.prompt[:70]}"
            f" | image: {', '.join(i.meta['subject'] for i in item.images.values()) if attached else record['imageIssue']}")
        return True

    # -------------------------------------------------------------- reporting

    def _finish(self, run: PoolRun) -> None:
        result, counts = run.result, run.result.counts
        calls = [c for c in self.ledger.records if c.pool == run.key]
        new = counts["newlyPublished"]
        if result.deferred and not counts["attempted"]:
            run.status = "deferred"
            notes = f"{DEFERRED_PREFIX}{result.deferred} reason={run.job.get('reason')}"
        else:
            run.status = "published" if new >= result.target else "partial" if new else "failed"
            notes = (f"pipeline={PIPELINE} requested={result.target} published={new} recovered={counts['recovered']} "
                     f"held={counts['held']} reason={run.job.get('reason')}")
            if result.error:
                notes += f" error={result.error}"
        if self.dry_run:
            return
        for row in [r for r in result.rejections if r["stage"] in {"verification", "validation"} and r["prompt"]][:MAX_RECORDED_REJECTIONS]:
            try:
                self.api("POST", "/v1/admin/content/rejections", {
                    "category": result.category, "language": result.language, "prompt": row["prompt"][:300],
                    "stage": "generation", "reason": f"{row['stage']}:{row['reason']}"[:300],
                    "payload": {"prompt": row["prompt"]}, "generationBatchId": run.job["runId"]})
            except Exception:  # noqa: BLE001 - rejection memory is best effort
                break
        status = "failed" if run.status == "deferred" else run.status
        body = {"status": status, "published": new, "rejected": counts["rejected"], "candidates": result.target,
                "modelCalls": len(calls), "estimatedCostUsd": round(sum(c.cost_usd for c in calls), 6), "notes": notes[:500],
                "metrics": {"counts": dict(counts), "images": dict(run.images), "imageReasons": dict(run.image_reasons),
                            "tokens": sum(c.input_tokens + c.output_tokens for c in calls),
                            "generationCalls": sum(c.kind == "generation" for c in calls),
                            "verificationCalls": sum(c.kind == "verification" for c in calls),
                            "failedCalls": sum(not c.ok for c in calls), "retriedCalls": sum(c.retry for c in calls)}}
        for attempt in range(2):
            try:
                reply = self.api("POST", f"/v1/admin/content/generation-runs/{run.job['runId']}/finish", body)
                if reply.get("status") != status:
                    raise RuntimeError("status not acknowledged")
                return
            except Exception as exc:  # noqa: BLE001
                if attempt:
                    self.errors.append(f"{run.key}: could not finish run record: {api_error(exc)[2]}")
                else:
                    self.sleep(1)

    def _rotate(self) -> None:
        """Close one stale seen card for each replacement that went live beyond the pool's free room."""
        for run in self.runs:
            stale = list(run.job.get("rotate") or [])
            free = run.result.target - len(stale)
            for mid in stale[: max(0, run.result.counts["newlyPublished"] - free)]:
                try:
                    self._transition(mid, "closed")
                    self._transition(mid, "retired")
                    self.retired += 1
                except Exception as exc:  # noqa: BLE001
                    self.warnings.append(f"could not rotate {mid}: {api_error(exc)[2]}")

    def _retire_expired(self) -> None:
        """Retire expired cards this pipeline made, only in pools that just published."""
        healthy = {_pool(r.job) for r in self.runs if r.result.counts["newlyPublished"]}
        ours = set(self.context.get("expired") or [])
        for row in self.rows:
            if self.retired >= MAX_RETIRED:
                break
            ends = _when(row.get("endsAt")) if row.get("endsAt") else None
            if row.get("id") not in ours or _pool(row) not in healthy or not ends or ends > self.now:
                continue
            try:
                if row.get("status") == "live":
                    self._transition(row["id"], "closed")
                elif row.get("status") != "closed":
                    continue
                self._transition(row["id"], "retired")
                self.retired += 1
            except Exception as exc:  # noqa: BLE001
                self.warnings.append(f"could not retire {row['id']}: {api_error(exc)[2]}")

    def verdict(self, unclaimed: list[dict[str, Any]]) -> list[str]:
        problems = list(self.errors)
        if not self.runs:
            stuck = [u for u in unclaimed if u.get("reason") not in _BENIGN]
            if self.allowlist is not None:
                problems.append("none of the requested pools could be claimed")
            elif stuck:
                problems.append("no pools claimed: " + ", ".join(sorted({str(u.get("reason")) for u in stuck})))
            return problems
        requested = sum(r.result.target for r in self.runs)
        new = sum(r.result.counts["newlyPublished"] for r in self.runs)
        needed = max(1, math.ceil(requested * float(self.cfg["successRatio"])))
        if new < needed:
            problems.append(f"published {new}/{requested} new cards; at least {needed} required")
        for language in sorted({r.job["language"] for r in self.runs}):
            group = [r for r in self.runs if r.job["language"] == language]
            if len(group) >= 2 and not any(r.result.counts["newlyPublished"] for r in group):
                problems.append(f"no new {language} cards were published")
        broken = [r.key for r in self.runs if r.result.error.startswith(("publish-failed", "pipeline-error"))]
        if broken:
            problems.append(f"publication errors in {', '.join(broken)}")
        return problems

    def run(self) -> dict[str, Any]:
        self.seed = self.rng.random()
        rows = self.api("GET", "/v1/admin/moments/history").get("moments")
        if not isinstance(rows, list):
            raise RuntimeError("Invalid moment history response")
        self.rows = rows
        for row in rows:
            if row.get("prompt"):
                self.history.setdefault(_pool(row)[1], []).append(PublishedPrompt(
                    row["prompt"], _pool(row)[1], row.get("contentConceptId"), row.get("topicId"), str(row.get("status") or "live")))
        self.context = self.api("GET", "/v1/admin/content/pipeline-context")
        if not isinstance(self.context, dict):
            raise RuntimeError("Invalid pipeline context response")
        plan = self._plan()
        self.plan_pipeline = plan.get("pipeline")
        self.cfg = {**DEFAULT_BUDGET, **(plan.get("settings") or {})}
        self.settings = {k: plan.get(k) or {} for k in ("quality", "duplicates", "promptOverrides")}
        self.settings["promptSuffix"] = plan.get("promptSuffix") or ""
        unclaimed = plan.get("unclaimedPools") or []
        if plan.get("generationDisabled"):
            self.errors.append("generation is disabled by runtime config")
        if plan.get("scheduleDisabled"):
            self.plan_refused = "scheduled generation is disabled by runtime config"
            self.errors.append(self.plan_refused)
        if self.cfg.get("pipeline") != PIPELINE:
            self.plan_refused = f"Generation plan settings name pipeline {self.cfg.get('pipeline')!r}, expected {PIPELINE}"
        self.ledger = BudgetLedger(Budget.from_config(plan.get("budget") or self.cfg))
        self.registry = fi.ImageRegistry(used=list(self.context.get("images") or []), limit=int(self.cfg["maxImagesPerRun"]),
                                         timeout=float(self.cfg["imageTimeoutSeconds"]))
        wanted = {(p["category"], p["language"]) for p in self.allowlist} if self.allowlist is not None else None
        for job in plan["jobs"]:
            self.runs.append(PoolRun(job, g.PoolResult(job["category"], job["language"], int(job["count"]))))
        log(f"Grounded plan: jobs={len(self.runs)} generationBudget={self.ledger.cap('generation')} "
            f"verificationBudget={self.ledger.cap('verification')} model={self.ledger.budget.generation_model or 'default'} "
            f"unclaimed={len(unclaimed)}")
        for row in unclaimed:
            log(f"UNCLAIMED {row.get('category')}:{row.get('language')} {row.get('reason')}"
                + (f" (need: {row['need']})" if row.get("need") else ""))
        finished: set[str] = set()
        try:
            if self.cfg.get("pipeline") != PIPELINE:
                raise RuntimeError(self.plan_refused)
            for run in self.runs:
                if run.job["category"] not in self.categories or (wanted is not None and _pool(run.job) not in wanted):
                    raise RuntimeError(f"Planner claimed unexpected pool {run.key}")
                self.ledger.reserve(run.key, run.job["category"])
                if not run.job.get("quizTarget"):
                    self.ledger.release(run.key, "verification")
                log(f"CLAIMED {run.key} count={run.job['count']} quizzes={run.job.get('quizTarget')} "
                    f"polls={run.job.get('pollTarget')} reason={run.job.get('reason')}")
            if any(needs_generation(r.job["category"]) for r in self.runs) and self.call is g.chat_json \
                    and not os.environ.get("OPENAI_API_KEY", "").strip():
                raise RuntimeError("OPENAI_API_KEY is not set")
            if self.runs:
                self._generate_all()
                with ThreadPoolExecutor(max_workers=4) as pool:
                    illustrated = list(pool.map(lambda r: [self._illustrate(r, c) for c in r.result.cards], self.runs))
                for run, items in zip(self.runs, illustrated, strict=True):
                    self._recover(run)
                    self._publish(run, items)
                    self._finish(run)
                    finished.add(run.key)
        except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 - claimed runs must be closed
            self.errors.append(f"{type(exc).__name__}: {exc}")
            for run in self.runs:
                if run.key not in finished:
                    run.result.error = run.result.error or f"aborted: {exc}"[:200]
                    self._finish(run)
        if self.retire and not self.dry_run and self.cfg.get("pipeline") == PIPELINE:
            self._rotate()
            self._retire_expired()
        return self._report(unclaimed)

    def _report(self, unclaimed: list[dict[str, Any]]) -> dict[str, Any]:
        counts: Counter[str] = Counter({n: 0 for n in g.COUNT_NAMES})
        images = fi.image_counters()
        by_category: dict[str, Counter[str]] = {}
        by_language: dict[str, Counter[str]] = {}
        reasons: Counter[str] = Counter()
        for run in self.runs:
            counts.update(run.result.counts)
            images.update(run.images)
            by_category.setdefault(run.job["category"], fi.image_counters()).update(run.images)
            by_language.setdefault(run.job["language"], fi.image_counters()).update(run.images)
            reasons.update(r["reason"].split(":")[0] if r["stage"] != "api" else r["reason"][:80] for r in run.result.rejections)
        coverage = round(images["attached"] / images["eligible"], 3) if images["eligible"] else None
        if coverage is not None and coverage < float(self.cfg["minImageCoverage"]) and self.images \
                and self.cfg.get("imagesEnabled", True):
            self.warnings.append(f"image coverage {coverage:.0%} is below the {float(self.cfg['minImageCoverage']):.0%} target")
        for model in sorted(g._UNAVAILABLE_MODELS):
            self.warnings.append(f"model {model} is unavailable; fell back to OPENAI_MODEL")
        problems = self.verdict(unclaimed)
        budget = self.ledger.summary()
        report = {
            "pipeline": PIPELINE, "planPipeline": self.plan_pipeline,
            **({"planRefused": self.plan_refused} if self.plan_refused else {}), "ok": not problems, "dryRun": self.dry_run, "problems": problems, "warnings": self.warnings,
            "requested": sum(r.result.target for r in self.runs), "counts": dict(counts), "retired": self.retired,
            "budget": budget,
            "costPerPublishedCard": round(budget["costUsd"] / counts["newlyPublished"], 6) if counts["newlyPublished"] else None,
            "images": {**images, "coverage": coverage, "byCategory": {k: dict(v) for k, v in by_category.items()},
                       "byLanguage": {k: dict(v) for k, v in by_language.items()}},
            "rejectionReasons": dict(reasons.most_common(25)),
            "unclaimedPools": unclaimed,
            "pools": [{"pool": r.key, "runId": r.job.get("runId"), "status": r.status, "reason": r.job.get("reason"),
                       "requested": r.result.target, "counts": dict(r.result.counts), "images": dict(r.images),
                       "imageReasons": dict(r.image_reasons), "error": r.result.error or r.result.deferred or None,
                       "rejections": r.result.rejections, "cards": r.published} for r in self.runs],
        }
        for r in self.runs:
            c = r.result.counts
            log(f"POOL {r.key} {r.status}: new={c['newlyPublished']}/{r.result.target} recovered={c['recovered']} "
                f"generated={c['generated']} validated={c['validated']} verified={c['verified']} rejected={c['rejected']} "
                f"held={c['held']} failed={c['failed']} images={r.images['attached']}/{r.images['eligible']}"
                + (f" error={r.result.error or r.result.deferred}" if r.result.error or r.result.deferred else ""))
        log("Content: " + " ".join(f"{k}={v}" for k, v in counts.items()))
        log(f"Budget: generation={budget['generationUsed']}/{budget['generationCap']} "
            f"verification={budget['verificationUsed']}/{budget['verificationCap']} failed={budget['failedCalls']} "
            f"retried={budget['retriedCalls']} timeouts={budget['timeouts']} tokens={budget['inputTokens']}/{budget['outputTokens']} "
            f"cost=${budget['costUsd']:.4f} runtime={budget['runtimeSeconds']}s")
        log("Images: " + " ".join(f"{k}={v}" for k, v in images.items()) + f" coverage={coverage}")
        for warning in self.warnings:
            log(f"WARN {warning}")
        for problem in problems:
            log(f"FAIL refresh: {problem}")
        return report


def summary_markdown(report: dict[str, Any]) -> str:
    c, b, i = report["counts"], report["budget"], report["images"]
    lines = [f"## Feed refresh: {'success' if report['ok'] else 'incomplete'}", "",
             f"New cards **{c['newlyPublished']}** of {report['requested']} requested, recovered {c['recovered']}, "
             f"held {c['held']}, rejected {c['rejected']}, failed {c['failed']}.", "",
             f"Model calls: generation {b['generationUsed']}/{b['generationCap']}, verification "
             f"{b['verificationUsed']}/{b['verificationCap']}, cost ${b['costUsd']:.4f}, {b['runtimeSeconds']}s.", "",
             f"Images: {i['attached']}/{i['eligible']} eligible cards, {i['fallback']} fallbacks, {i['failed']} failures.", "",
             "| Pool | Status | New | Recovered | Verified | Images | Note |", "|---|---|---|---|---|---|---|"]
    for p in report["pools"]:
        lines.append(f"| {p['pool']} | {p['status']} | {p['counts']['newlyPublished']}/{p['requested']} | "
                     f"{p['counts']['recovered']} | {p['counts']['verified']} | {p['images']['attached']}/{p['images']['eligible']} | "
                     f"{(p['error'] or '').replace('|', ' ')[:80]} |")
    lines += ["", *(f"- Problem: {p}" for p in report["problems"]), *(f"- Warning: {w}" for w in report["warnings"])]
    waiting = [u for u in report["unclaimedPools"] if u.get("reason") not in _BENIGN]
    if waiting:
        lines += ["", "Unclaimed: " + ", ".join(f"{u['category']}:{u['language']} ({u['reason']})" for u in waiting)]
    return "\n".join(lines) + "\n"


def write_report(report: dict[str, Any], path: str | None) -> None:
    if path:
        with open(path, "w", encoding="utf-8") as handle:
            json.dump(report, handle, ensure_ascii=False, indent=1)
    target = os.environ.get("GITHUB_STEP_SUMMARY")
    if target:
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(summary_markdown(report))
