"""Top up feed inventory via the admin API without dropping the working feed.

Retirement is selective and happens only after a fully successful publication run.

Usage:
  python scripts/refresh_feed_content.py --dry-run
  python scripts/refresh_feed_content.py --api-url https://majaa-production.up.railway.app
  python scripts/refresh_feed_content.py --no-images
"""

from __future__ import annotations

import argparse
import base64
import http.client
import json
import os
import random
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, NoReturn
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / "backend"
sys.path.insert(0, str(BACKEND))

MEME_PACK = ROOT / "docs" / "content" / "meme-image-pack.json"

def _onboarding_slugs() -> tuple[str, ...]:
    from scripts.content_gen.catalog import ONBOARDING_SLUGS

    return ONBOARDING_SLUGS


LIVE_CATEGORIES = set(_onboarding_slugs())
UNDERFILLED_POOLS = (
    ("mythology", "en"),
    ("kpop", "hi"),
    ("math-puzzles", "en"),
    ("math-puzzles", "hi"),
    ("word-puzzles", "en"),
    ("word-puzzles", "hi"),
    ("maths", "en"),
    ("maths", "hi"),
)


def _timeout_reason(reason: object) -> bool:
    if isinstance(reason, TimeoutError):
        return True
    text = str(reason).lower()
    return "timed out" in text or text.endswith("timeout") or "timeout" == text


def _raise_timeout(method: str, url: str, *, started: float, timeout_seconds: int, cause: Exception) -> NoReturn:
    elapsed = time.monotonic() - started
    raise RuntimeError(
        f"{method.upper()} {url} timed out after {elapsed:.1f}s "
        f"(socket timeout {timeout_seconds}s; response read/connect); request was not retried"
    ) from cause


def req(method: str, url: str, *, headers: dict[str, str], body: dict | None = None) -> dict:
    data = None if body is None else json.dumps(body).encode()
    attempts = 3 if method.upper() == "GET" else 1
    last_error: Exception | None = None
    timeout_seconds = 120 if method.upper() == "GET" else 60
    endpoint = urllib.parse.urlsplit(url)
    endpoint_label = f"{endpoint.path}" + (f"?{endpoint.query}" if endpoint.query else "")
    for attempt in range(attempts):
        request = urllib.request.Request(url, data=data, headers=headers, method=method)
        started = time.monotonic()
        print(f"API {method.upper()} {endpoint_label} (attempt {attempt + 1}/{attempts})", flush=True)
        try:
            with urllib.request.urlopen(request, timeout=timeout_seconds) as res:
                raw = res.read().decode()
                elapsed = time.monotonic() - started
                print(f"API {method.upper()} {endpoint_label} completed in {elapsed:.1f}s ({res.status})", flush=True)
                return json.loads(raw) if raw else {}
        except TimeoutError as exc:
            _raise_timeout(method, url, started=started, timeout_seconds=timeout_seconds, cause=exc)
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode(errors="replace")
            last_error = RuntimeError(f"{method} {url} -> {exc.code}: {detail}")
            if method.upper() != "GET" or exc.code not in {502, 503, 504} or attempt == attempts - 1:
                raise last_error from exc
        except urllib.error.URLError as exc:
            # urllib often wraps socket timeouts as URLError instead of TimeoutError.
            if _timeout_reason(exc.reason):
                _raise_timeout(method, url, started=started, timeout_seconds=timeout_seconds, cause=exc)
            last_error = RuntimeError(f"{method} {url} -> {exc.reason}")
            if method.upper() != "GET" or attempt == attempts - 1:
                raise last_error from exc
        time.sleep(0.4 * (attempt + 1))
    raise last_error or RuntimeError(f"{method} {url} failed")


def download_bytes(url: str) -> tuple[bytes, str]:
    from app.infrastructure.storage.validation import MAX_BYTES

    request = urllib.request.Request(url, headers={"User-Agent": "maja-refresh/1.0"})
    timeout_seconds = 45
    started = time.monotonic()
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as res:
            limit = MAX_BYTES["moment-media"]
            data = res.read(limit + 1)
            if not data or len(data) > limit:
                raise ValueError(f"Image exceeds the upload size limit ({limit} bytes) or is empty")
            content_type = (res.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            return data, content_type
    except TimeoutError as exc:
        _raise_timeout("GET", url, started=started, timeout_seconds=timeout_seconds, cause=exc)
    except urllib.error.URLError as exc:
        if _timeout_reason(exc.reason):
            _raise_timeout("GET", url, started=started, timeout_seconds=timeout_seconds, cause=exc)
        raise


def memegen_url(template: str, lines: list[str]) -> str:
    """Build a memegen.link image URL from template + caption lines."""
    parts = [urllib.parse.quote(str(line).replace(" ", "_") or "_", safe="_-") for line in (lines or ["_"])]
    while len(parts) < 1:
        parts.append("_")
    path = "/".join(parts)
    return f"https://api.memegen.link/images/{urllib.parse.quote(template, safe='')}/{path}.png"


def normalize_options_for_api(options: list[Any]) -> list[Any]:
    """Admin create accepts strings or {label,labelHi,imageKey,isCorrect} objects."""
    out: list[Any] = []
    for opt in options:
        if isinstance(opt, str):
            out.append(opt)
        else:
            row: dict[str, Any] = {"label": opt.get("label") or opt.get("text") or ""}
            if opt.get("labelHi") or opt.get("label_hi"):
                row["labelHi"] = opt.get("labelHi") or opt.get("label_hi")
            if opt.get("imageKey"):
                row["imageKey"] = opt["imageKey"]
            if opt.get("isCorrect"):
                row["isCorrect"] = True
            out.append(row)
    return out


def resolve_image_ref(ref: dict[str, Any] | None) -> tuple[bytes, str] | None:
    if not ref or ref.get("source") != "memegen":
        return None
    template = str(ref.get("template") or "").strip()
    if not template:
        return None
    lines = list(ref.get("lines") or ["_"])
    url = memegen_url(template, lines)
    try:
        data, content_type = download_bytes(url)
        from io import BytesIO

        from PIL import Image

        with Image.open(BytesIO(data)) as image:
            detected = Image.MIME.get(image.format)
            if detected != content_type or detected not in {"image/png", "image/jpeg", "image/webp"}:
                raise ValueError(f"Unsupported image or MIME mismatch: {content_type!r} / {detected!r}")
            image.verify()
    except Exception as exc:  # noqa: BLE001 — skip broken meme templates
        print(f"WARN memegen fetch failed ({template}): {exc}")
        return None
    return data, content_type


def upload_media(
    *,
    api_url: str,
    headers: dict[str, str],
    data: bytes,
    content_type: str,
    key_hint: str,
    dry_run: bool,
) -> str | None:
    if dry_run:
        return f"dry-run/{key_hint}"
    body = {
        "contentType": content_type,
        "base64": base64.b64encode(data).decode(),
        "key": key_hint,
    }
    try:
        res = req("POST", f"{api_url}/v1/admin/media", headers=headers, body=body)
        if res.get("key") != key_hint or not res.get("url"):
            raise RuntimeError("Media endpoint did not acknowledge the uploaded object")
        return key_hint
    except Exception as exc:  # noqa: BLE001
        print(f"WARN media upload failed ({key_hint}): {exc}")
        return None


def hydrate_images(
    moment: dict[str, Any],
    *,
    api_url: str,
    headers: dict[str, str],
    dry_run: bool,
    stamp: str,
) -> dict[str, Any] | None:
    """Resolve memegen refs → upload → rewrite keys. Returns None if required images fail."""
    out = dict(moment)
    slug = moment.get("categorySlug", "misc")
    extensions = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}
    prompt_ref = moment.get("promptImage")
    if prompt_ref:
        resolved = resolve_image_ref(prompt_ref)
        if not resolved:
            return None
        data, ctype = resolved
        key = upload_media(
            api_url=api_url,
            headers=headers,
            data=data,
            content_type=ctype,
            key_hint=f"prompts/{stamp}/{slug}-prompt-{uuid4().hex}.{extensions[ctype]}",
            dry_run=dry_run,
        )
        if not key:
            return None
        out["promptImageKey"] = key

    new_opts: list[Any] = []
    for i, opt in enumerate(moment.get("options") or []):
        if isinstance(opt, str):
            new_opts.append(opt)
            continue
        row = dict(opt)
        img_ref = row.pop("image", None)
        if img_ref:
            resolved = resolve_image_ref(img_ref)
            if not resolved:
                return None
            data, ctype = resolved
            key = upload_media(
                api_url=api_url,
                headers=headers,
                data=data,
                content_type=ctype,
                key_hint=f"prompts/{stamp}/{slug}-opt{i}-{uuid4().hex}.{extensions[ctype]}",
                dry_run=dry_run,
            )
            if not key:
                return None
            row["imageKey"] = key
            if not (row.get("label") or "").strip():
                row["label"] = f"Option {i + 1}"
        new_opts.append(row)
    out["options"] = new_opts
    out.pop("promptImage", None)
    return out


def fetch_insights(*, api_url: str, headers: dict[str, str]) -> dict[str, Any]:
    """Pull engagement rollups so the agent can lean into hits and drop duds."""
    try:
        return req("GET", f"{api_url}/v1/admin/moments/insights?limit=300", headers=headers)
    except Exception as exc:  # noqa: BLE001 — refresh still works without learning signals
        print(f"WARN insights unavailable: {exc}")
        return {}


def retirement_candidates(
    live: list[dict[str, Any]],
    published: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Retire earlier cards only when expired or superseded by an equivalent replacement."""
    from app.modules.content.lifecycle import normalize_text

    now = now or datetime.now(UTC)
    chosen: list[dict[str, Any]] = []
    for moment in live:
        ends = parse_timestamp(moment.get("endsAt"))
        expired = ends is not None and ends <= now
        lang = str(moment.get("contentLang") or "en")
        concept = moment.get("contentConceptId")
        prompt = str(moment.get("prompt") or "")
        superseded = False
        for replacement in published:
            if str(replacement.get("contentLang") or "en") != lang:
                continue
            if replacement.get("categorySlug") != moment.get("categorySlug"):
                continue
            if concept and replacement.get("contentConceptId") == concept:
                superseded = True
                break
            other = str(replacement.get("prompt") or "")
            if prompt and other and normalize_text(prompt) == normalize_text(other):
                superseded = True
                break
        if expired or superseded:
            chosen.append(moment)
    return chosen


def retire_moments(live: list[dict[str, Any]], *, api_url: str, headers: dict[str, str], dry_run: bool) -> int:
    retired = 0
    for m in live:
        mid = m["id"]
        if dry_run:
            print(f"[dry-run] retire {mid}: {(m.get('prompt') or '')[:50]}")
            retired += 1
            continue
        try:
            # A prior run may have closed this expired row before the final
            # transition failed; retry only the transition still outstanding.
            if m.get("status") != "closed":
                transition_moment(api_url=api_url, headers=headers, mid=mid, status="closed")
            transition_moment(api_url=api_url, headers=headers, mid=mid, status="retired")
            retired += 1
            print(f"RETIRED {mid}: {(m.get('prompt') or '')[:50]}")
        except Exception as exc:  # noqa: BLE001
            print(f"WARN retire failed {mid}: {exc}")
    return retired


def transition_moment(*, api_url: str, headers: dict[str, str], mid: str, status: str) -> None:
    result = req(
        "POST",
        f"{api_url}/v1/admin/moments/{mid}/transition",
        headers=headers,
        body={"status": status},
    )
    if result.get("id") != mid or result.get("status") != status:
        raise RuntimeError(f"Moment {mid} did not acknowledge transition to {status}: {result}")


def publish_moment(
    *,
    api_url: str,
    headers: dict[str, str],
    category_id: str,
    moment: dict[str, Any],
    starts: datetime,
    dry_run: bool,
) -> bool:
    prompt = str(moment["prompt"]).strip()
    body: dict[str, Any] = {
        "type": moment["type"],
        "categoryId": category_id,
        "prompt": prompt,
        "options": normalize_options_for_api(moment.get("options") or []),
        "restrictedTopic": "none",
        "startsAt": starts.isoformat().replace("+00:00", "Z"),
        "scoringMode": moment.get("scoringMode") or "none",
        "tags": publishable_tags(moment),
    }
    prompt_hi = moment.get("promptHi") or moment.get("prompt_hi")
    if prompt_hi:
        body["promptHi"] = str(prompt_hi).strip()
    content_lang = str(moment.get("contentLang") or moment.get("content_lang") or "en").strip().lower()
    body["contentLang"] = "hi" if content_lang == "hi" else "en"
    content_format = moment.get("contentFormat") or moment.get("content_format")
    if content_format:
        body["contentFormat"] = str(content_format).strip()
    content_type = moment.get("contentType") or moment.get("content_type")
    if content_type:
        body["contentType"] = str(content_type).strip()
    if moment.get("endsAt"):
        body["endsAt"] = moment["endsAt"]
    if moment.get("promptImageKey"):
        body["promptImageKey"] = moment["promptImageKey"]
    if moment.get("promptVideoUrl"):
        body["promptVideoUrl"] = moment["promptVideoUrl"]
    for key in (
        "topicId",
        "topicKey",
        "topicName",
        "conceptKey",
        "contentConceptId",
        "generationBatchId",
        "sourceReference",
        "qualityScore",
        "contentClass",
        "briefId",
        "verificationStatus",
        "explanation",
        "evidence",
    ):
        if moment.get(key) is not None:
            body[key] = moment[key]
    body["categorySlug"] = moment.get("categorySlug")

    if dry_run:
        print(f"[dry-run] {moment['categorySlug']}: {prompt[:70]}")
        return True

    try:
        created = req("POST", f"{api_url}/v1/admin/moments", headers=headers, body=body)
        mid = created["id"]
        if not mid or created.get("status") != "draft":
            raise RuntimeError(f"Moment create did not acknowledge a draft: {created}")
        transition_moment(api_url=api_url, headers=headers, mid=mid, status="ready")
        transition_moment(api_url=api_url, headers=headers, mid=mid, status="live")
        print(f"OK [live] {moment['categorySlug']}: {prompt[:60]}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL {moment['categorySlug']}: {prompt[:50]} -> {exc}")
        return False


KNOWN_CONTENT_TAGS = frozenset({"game", "poll", "quiz", "trivia"})


def publishable_tags(moment: dict[str, Any]) -> list[str]:
    """Keep only tags the publication API accepts. Puzzle metadata stays on the card."""
    tags = [str(tag) for tag in (moment.get("tags") or []) if str(tag) in KNOWN_CONTENT_TAGS]
    if tags:
        return tags
    if moment.get("scoringMode") == "correct_option":
        return ["quiz"]
    return ["poll"]


def moment_create_body(moment: dict[str, Any], *, category_id: str, starts: datetime) -> dict[str, Any]:
    prompt = str(moment["prompt"]).strip()
    body: dict[str, Any] = {
        "type": moment["type"],
        "categoryId": category_id,
        "prompt": prompt,
        "options": normalize_options_for_api(moment.get("options") or []),
        "restrictedTopic": "none",
        "startsAt": starts.isoformat().replace("+00:00", "Z"),
        "scoringMode": moment.get("scoringMode") or "none",
        "tags": publishable_tags(moment),
        "categorySlug": moment.get("categorySlug"),
    }
    prompt_hi = moment.get("promptHi") or moment.get("prompt_hi")
    if prompt_hi:
        body["promptHi"] = str(prompt_hi).strip()
    content_lang = str(moment.get("contentLang") or moment.get("content_lang") or "en").strip().lower()
    body["contentLang"] = "hi" if content_lang == "hi" else "en"
    content_format = moment.get("contentFormat") or moment.get("content_format")
    if content_format:
        body["contentFormat"] = str(content_format).strip()
    content_type = moment.get("contentType") or moment.get("content_type")
    if content_type:
        body["contentType"] = str(content_type).strip()
    if moment.get("endsAt"):
        body["endsAt"] = moment["endsAt"]
    if moment.get("promptImageKey"):
        body["promptImageKey"] = moment["promptImageKey"]
    if moment.get("promptVideoUrl"):
        body["promptVideoUrl"] = moment["promptVideoUrl"]
    for key in (
        "topicId",
        "topicKey",
        "topicName",
        "conceptKey",
        "contentConceptId",
        "generationBatchId",
        "sourceReference",
        "qualityScore",
        "contentClass",
        "briefId",
        "verificationStatus",
        "explanation",
        "evidence",
    ):
        if moment.get(key) is not None:
            body[key] = moment[key]
    return body


def stage_moment(
    *,
    api_url: str,
    headers: dict[str, str],
    category_id: str,
    moment: dict[str, Any],
    starts: datetime,
    dry_run: bool,
) -> str | None:
    """Create a draft candidate. Each completed pool is promoted independently."""
    prompt = str(moment["prompt"]).strip()
    if dry_run:
        print(f"[dry-run] stage {moment['categorySlug']}: {prompt[:70]}")
        return "dry-run"
    try:
        created = req(
            "POST",
            f"{api_url}/v1/admin/moments",
            headers=headers,
            body=moment_create_body(moment, category_id=category_id, starts=starts),
        )
        mid = created.get("id")
        if not mid or created.get("status") != "draft":
            raise RuntimeError(f"Moment create did not acknowledge a draft: {created}")
        print(f"STAGED {moment['categorySlug']}: {prompt[:60]}")
        return str(mid)
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)
        if "quality_review" in detail or "held for human review" in detail or "held for verification review" in detail:
            print(f"HOLD review {moment['categorySlug']}: {prompt[:50]} -> {exc}")
            return "review"
        print(f"FAIL stage {moment['categorySlug']}: {prompt[:50]} -> {exc}")
        return None


def rollback_promoted(
    staged: list[dict[str, Any]],
    *,
    api_url: str,
    headers: dict[str, str],
) -> None:
    """Undo this run's promotion without touching previously live cards."""
    for row in staged:
        mid = str(row.get("_stagedId") or "")
        status = str(row.get("_stagedStatus") or "")
        if not mid or status not in {"live", "ready"}:
            continue
        target = "closed" if status == "live" else "draft"
        try:
            transition_moment(api_url=api_url, headers=headers, mid=mid, status=target)
            row["_stagedStatus"] = target
            print(f"ROLLBACK {mid} -> {target}", flush=True)
        except Exception as exc:  # noqa: BLE001
            print(f"WARN rollback failed {mid}: {exc}", flush=True)


def promote_staged(
    staged: list[dict[str, Any]],
    *,
    api_url: str,
    headers: dict[str, str],
    dry_run: bool,
) -> list[dict[str, Any]]:
    """Publish staged cards for one completed pool. A failed pool rolls back only its own cards."""
    if dry_run:
        for row in staged:
            print(f"[dry-run] {row['categorySlug']}: {str(row.get('prompt') or '')[:70]}")
        return list(staged)
    promoted: list[dict[str, Any]] = []
    try:
        for row in staged:
            mid = str(row.get("_stagedId") or "")
            if not mid:
                raise RuntimeError("Staged card is missing an id")
            status = str(row.get("_stagedStatus") or "draft")
            if status == "live":
                promoted.append(row)
                continue
            if status == "closed":
                transition_moment(api_url=api_url, headers=headers, mid=mid, status="ready")
                row["_stagedStatus"] = "ready"
                status = "ready"
            if status == "draft":
                transition_moment(api_url=api_url, headers=headers, mid=mid, status="ready")
                row["_stagedStatus"] = "ready"
                status = "ready"
            if status != "ready":
                raise RuntimeError(f"Moment {mid} cannot be promoted from {status}")
            transition_moment(api_url=api_url, headers=headers, mid=mid, status="live")
            row["_stagedStatus"] = "live"
            promoted.append(row)
            print(f"OK [live] {row['categorySlug']}: {str(row.get('prompt') or '')[:60]}")
        return promoted
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL promote: {exc}", flush=True)
        rollback_promoted(staged, api_url=api_url, headers=headers)
        return []


def recoverable_staged_rows(
    history: list[dict[str, Any]],
    targets: dict[tuple[str, str], int],
    *,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    """Draft/ready generation cards, plus closed cards from a failed promotion rollback."""
    now = now or datetime.now(UTC)
    found: list[dict[str, Any]] = []
    counts: Counter[tuple[str, str]] = Counter()
    for row in history:
        key = pool(row)
        if key not in targets or counts[key] >= targets[key]:
            continue
        status = str(row.get("status") or "")
        ends = parse_timestamp(row.get("endsAt"))
        expired = ends is not None and ends <= now
        generated = bool(row.get("generationBatchId"))
        if status in {"draft", "ready"} and generated:
            found.append(row)
            counts[key] += 1
            continue
        if status == "closed" and generated and not expired:
            found.append(row)
            counts[key] += 1
    return found


def recovered_draft_issue(
    moment: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    moment_id: str,
) -> str | None:
    """Re-check a recovered draft against current schema, quality, and duplicate rules."""
    from app.modules.content.duplicates import duplicate_reason
    from app.modules.content.lifecycle import policy_for
    from app.modules.content.quality import Candidate, evaluate_candidate
    from scripts.content_gen.catalog import has_devanagari

    prompt = str(moment.get("prompt") or "").strip()
    if len(prompt) < 8:
        return "schema"
    labels = _option_labels(moment)
    if len(labels) < 2 or len(labels) > 4:
        return "schema"
    scoring = str(moment.get("scoringMode") or "none")
    if scoring == "correct_option":
        correct = 0
        for opt in moment.get("options") or []:
            if isinstance(opt, dict) and opt.get("isCorrect"):
                correct += 1
        if correct != 1:
            return "schema"
    language = pool(moment)[1]
    if language == "hi" and not has_devanagari(prompt):
        return "schema"
    if language == "en" and has_devanagari(prompt):
        return "schema"
    others = [
        published_prompt(row)
        for row in history
        if row.get("prompt") and str(row.get("id") or "") != moment_id
    ]
    reason = duplicate_reason(
        prompt=prompt,
        language=language,
        concept=moment.get("contentConceptId"),
        topic_id=moment.get("topicId"),
        history=others,
    )
    if reason:
        return reason
    if pool(moment)[0] in {"maths", "math-puzzles"}:
        from app.modules.content.math_duplicates import math_repeat_reason

        math_reason = math_repeat_reason(
            prompt,
            [
                str(row.get("prompt") or "")
                for row in history
                if row.get("prompt") and str(row.get("id") or "") != moment_id and pool(row) == pool(moment)
            ],
        )
        if math_reason:
            return math_reason
    option_rows = [
        opt if isinstance(opt, dict) else {"label": str(opt), "isCorrect": False}
        for opt in (moment.get("options") or [])
    ]
    evaluation = evaluate_candidate(
        Candidate(
            prompt=prompt,
            options=option_rows,
            category=pool(moment)[0],
            language=language,
            content_format=moment.get("contentFormat"),
            content_type=moment.get("contentType"),
            scoring_mode=scoring,
            tags=list(moment.get("tags") or []),
            content_class=moment.get("contentClass"),
            source_reference=moment.get("sourceReference"),
            brief_id=moment.get("briefId"),
            concept_id=moment.get("contentConceptId"),
            concept_key=moment.get("conceptKey"),
            explanation=moment.get("explanation"),
            verification_status=moment.get("verificationStatus"),
            evidence=moment.get("evidence") if isinstance(moment.get("evidence"), list) else None,
            history=others,
        )
    )
    if evaluation.outcome != "approved":
        return "quality"
    minimum = policy_for(pool(moment)[0]).min_quality
    if evaluation.overall_score / 100 < minimum:
        return "quality"
    return None


def staged_match(row: dict[str, Any], moment: dict[str, Any]) -> bool:
    return (
        pool(row) == pool(moment)
        and str(row.get("prompt") or "").strip().lower() == str(moment.get("prompt") or "").strip().lower()
    )


def _option_labels(moment: dict[str, Any]) -> list[str]:
    labels: list[str] = []
    for opt in moment.get("options") or []:
        if isinstance(opt, str):
            labels.append(opt)
        elif isinstance(opt, dict):
            label = opt.get("label") or opt.get("text")
            if label:
                labels.append(str(label))
    return labels


def build_batch(count: int, *, include_images: bool) -> list[dict[str, Any]]:
    from scripts.content_gen.agent import off_category_topic_issue
    from scripts.content_gen.taxonomy import normalize_slug

    pack: list[dict[str, Any]] = []
    if include_images and MEME_PACK.exists():
        meme = json.loads(MEME_PACK.read_text(encoding="utf-8"))
        for m in meme.get("moments") or []:
            if not isinstance(m, dict):
                continue
            row = dict(m)
            row["categorySlug"] = normalize_slug(str(row.get("categorySlug") or ""))
            if row["categorySlug"] not in LIVE_CATEGORIES:
                continue
            prompt = str(row.get("prompt") or "")
            topic_issue = off_category_topic_issue(
                row["categorySlug"], prompt, _option_labels(row)
            )
            if topic_issue:
                print(
                    f"[skip-meme] {row['categorySlug']}: {topic_issue} — {prompt[:70]}"
                )
                continue
            pack.append(row)
    random.shuffle(pack)
    combined = pack
    # Prefer unique prompts; keep order after shuffle.
    seen: set[str] = set()
    unique: list[dict[str, Any]] = []
    for m in combined:
        prompt = str(m.get("prompt") or "").strip()
        if not prompt or prompt in seen:
            continue
        seen.add(prompt)
        unique.append(m)
        if len(unique) >= count:
            break
    return unique


def _card_row(card: Any, *, content_lang: str, window_ends: datetime) -> dict[str, Any]:
    """Publish payload for one language pool — no cross-language fields."""
    row: dict[str, Any] = {
        "categorySlug": card.category_slug,
        "type": card.type,
        "tags": list(card.tags),
        "scoringMode": card.scoring_mode,
        "contentFormat": getattr(card, "format", None) or None,
        "contentType": getattr(card, "question_type", None) or None,
        "prompt": card.prompt,
        "options": [
            {
                "label": str(opt.get("label") or ""),
                "isCorrect": bool(opt.get("isCorrect")),
                **(
                    {"imageKey": opt["imageKey"]}
                    if isinstance(opt, dict) and opt.get("imageKey")
                    else {}
                ),
            }
            for opt in card.options
        ],
        "contentLang": content_lang,
    }
    from app.modules.content.duplicates import quality_score, shared_concept
    from app.modules.content.lifecycle import (
        cap_card_expiry,
        classify_content,
        topic_expiry,
        topic_key,
    )

    concept_key = getattr(card, "concept_key", None)
    row["conceptKey"] = concept_key
    row["contentConceptId"] = shared_concept(concept_key, card.prompt)
    row["sourceReference"] = getattr(card, "source_reference", None) or getattr(card, "brief_id", None)
    row["briefId"] = getattr(card, "brief_id", None)
    verification = getattr(card, "verification_status", None)
    if verification:
        row["verificationStatus"] = verification
    evidence = getattr(card, "evidence", None)
    if evidence:
        row["evidence"] = evidence
    topic_name = getattr(card, "topic_name", None)
    if topic_name or getattr(card, "brief_id", None):
        row["topicName"] = topic_name or card.prompt
        row["topicKey"] = topic_key(card.category_slug, topic_name or str(card.brief_id))
    labels = [str(opt.get("label") or "") for opt in card.options]
    row["qualityScore"] = quality_score(card.prompt, labels, model_score=getattr(card, "quality_score", None))
    has_trend = bool(row.get("sourceReference"))
    row["contentClass"] = getattr(card, "content_class", None) or classify_content(
        category=card.category_slug,
        has_live_trend=has_trend,
        source_type="brief" if getattr(card, "brief_id", None) else ("rss" if has_trend else "agent"),
        is_knowledge=card.scoring_mode == "correct_option",
    )
    ends = card.ends_at
    if row["contentClass"] in {"trending", "current_event"}:
        category_end = topic_expiry(card.category_slug, discovered_at=datetime.now(UTC))
        ends = cap_card_expiry(ends or window_ends, category_end)
    if ends is not None:
        row["endsAt"] = ends.isoformat().replace("+00:00", "Z")
    row["categorySlugForPolicy"] = card.category_slug
    return row


def _en_pure(card: Any) -> bool:
    from scripts.content_gen.catalog import has_devanagari, has_hinglish_latin

    blob = card.prompt + "\n" + "\n".join(str(opt.get("label") or "") for opt in card.options)
    return (
        not has_devanagari(blob)
        and not has_hinglish_latin(blob)
        and all(str(opt.get("label") or "").strip() for opt in card.options)
    )


def _hi_pure(card: Any) -> bool:
    from scripts.content_gen.catalog import has_devanagari

    if not has_devanagari(card.prompt or ""):
        return False
    return all(
        has_devanagari(str(opt.get("label") or "")) and str(opt.get("label") or "").strip()
        for opt in card.options
    )


def pool(row: dict[str, Any]) -> tuple[str, str]:
    return (
        str(row.get("categorySlug") or row.get("category") or ""),
        str(row.get("contentLang") or row.get("content_lang") or row.get("language") or "en").lower(),
    )


def published_prompt(row: dict[str, Any]) -> Any:
    from app.modules.content.duplicates import PublishedPrompt

    return PublishedPrompt(
        prompt=str(row.get("prompt") or ""),
        language=pool(row)[1],
        concept_id=row.get("contentConceptId"),
        topic_id=row.get("topicId"),
        status=str(row.get("status") or "live"),
    )


def plan_agent_batch(
    previous: list[dict[str, Any]],
    *,
    per_category: int,
    window_ends: datetime,
    window_hours: float,
    insights: dict[str, Any] | None = None,
    jobs: list[dict[str, Any]] | None = None,
    errors: dict[tuple[str, str], str] | None = None,
    rejections: list[dict[str, Any]] | None = None,
    drop_sink: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Fresh EN + HI agent cards per category. Separate pools — never localize EN into HI."""
    from app.modules.content.demand import MAX_MODEL_CALLS_PER_RUN, split_model_call_budget
    from app.modules.content.duplicates import duplicate_reason
    from scripts.content_gen.agent import agent_candidates, agent_candidates_hi, call_openai
    from scripts.content_gen.catalog import ONBOARDING_SLUGS, event_cards
    from scripts.content_gen.generation_memory import memory_from_prompts, superficial_variation
    from scripts.content_gen.taxonomy import QUIZ_ONLY_SLUGS

    requested = jobs if jobs is not None else [
        {"category": slug, "language": lang, "count": per_category}
        for slug in ONBOARDING_SLUGS
        for lang in ("en", "hi")
    ]
    freshness_hours = max(1, int(round(window_hours)))
    by_category = (insights or {}).get("byCategory") or {}
    history = [published_prompt(row) for row in previous if row.get("prompt")]
    now = datetime.now(UTC)
    planned: list[dict[str, Any]] = []
    generation_budget, verification_budget = split_model_call_budget(MAX_MODEL_CALLS_PER_RUN)
    generation_calls = 0
    verification_calls = 0
    job_generation_calls = 0
    job_verification_calls = 0
    remaining_jobs = 0
    print(
        f"Model budget: generation={generation_budget} verification={verification_budget} "
        f"total={MAX_MODEL_CALLS_PER_RUN}",
        flush=True,
    )

    def generation_call(messages: list[dict[str, str]]) -> dict[str, Any]:
        nonlocal generation_calls, job_generation_calls
        if generation_calls >= generation_budget:
            raise RuntimeError(f"Refresh generation budget exhausted ({generation_budget})")
        # Retries cannot consume the first-pass generation call reserved for a later pool.
        if job_generation_calls >= 1 and generation_budget - generation_calls <= remaining_jobs:
            raise RuntimeError(f"Refresh generation budget exhausted ({generation_budget})")
        generation_calls += 1
        job_generation_calls += 1
        print(f"GENERATION CALL {generation_calls}/{generation_budget}", flush=True)
        return call_openai(messages)

    def verification_call(messages: list[dict[str, str]]) -> dict[str, Any]:
        nonlocal verification_calls, job_verification_calls
        if verification_calls >= verification_budget:
            raise RuntimeError(f"Refresh verification budget exhausted ({verification_budget})")
        # A retry fact-check cannot consume the verification call reserved for a later pool.
        if job_verification_calls >= 1 and verification_budget - verification_calls <= remaining_jobs:
            raise RuntimeError(f"Refresh verification budget exhausted ({verification_budget})")
        verification_calls += 1
        job_verification_calls += 1
        print(f"VERIFICATION CALL {verification_calls}/{verification_budget}", flush=True)
        return call_openai(messages)

    for job_index, job in enumerate(requested):
        slug, lang = pool(job)
        remaining_jobs = len(requested) - job_index - 1
        job_generation_calls = 0
        job_verification_calls = 0
        need = int(job["count"])
        if generation_calls >= generation_budget and slug != "word-puzzles":
            if errors is not None:
                errors[(slug, lang)] = f"Generation budget exhausted ({generation_budget})"
            print(f"DEFER {lang}/{slug}: refresh generation budget exhausted", flush=True)
            continue
        cat_insights = by_category.get(slug) or {}
        pool_prompts = [
            str(row["prompt"]) for row in previous
            if row.get("prompt") and pool(row) == (slug, lang)
        ]
        memory = memory_from_prompts(slug, lang, pool_prompts, rejections)
        avoid = list(memory["avoidPrompts"])
        generate = agent_candidates_hi if lang == "hi" else agent_candidates
        pure = _hi_pure if lang == "hi" else _en_pure
        print(f"AGENT {lang}/{slug}: requesting {need} cards…", flush=True)
        from scripts.content_gen.word_puzzles import TOPIC_PUZZLE_CATEGORIES, category_word_puzzles

        spare = max(2, need // 2)
        puzzle_pool = slug == "word-puzzles" or slug in TOPIC_PUZZLE_CATEGORIES
        added = 0
        keep_limit = need + spare
        kept_prompts: list[str] = []
        # Bounded retries: a short pool gets another pass with a new topic/format focus.
        for attempt in range(1, 3):
            # Reserve one first-pass model call for every remaining claimed pool.
            # A retry must never consume the budget needed to give another pool
            # its initial generation attempt.
            if attempt > 1 and generation_calls >= generation_budget - remaining_jobs:
                print(
                    f"DEFER retry {lang}/{slug}: preserving generation budget for "
                    f"{remaining_jobs} remaining pool(s)",
                    flush=True,
                )
                break
            pass_memory = dict(memory)
            pass_avoid = [*avoid, *kept_prompts]
            if attempt > 1:
                pass_memory["retryFocus"] = (
                    f"Retry {attempt}: change the topic cluster, question format, and prompt. "
                    "Do not recycle rejected, kept, or saturated concepts."
                )
                print(f"RETRY {lang}/{slug}: attempt {attempt} for {need - added} missing cards", flush=True)
            try:
                proposed = generate(
                    slug,
                    max(need - added, 1) if attempt > 1 else need,
                    avoid_prompts=pass_avoid,
                    insights=cat_insights,
                    freshness_hours=freshness_hours,
                    memory=pass_memory,
                    drop_sink=drop_sink,
                    call_model=generation_call,
                    verify_model=verification_call,
                )
                if lang == "en":
                    proposed = [*proposed, *event_cards(slug, now=now)]
            except Exception as exc:  # noqa: BLE001 — isolate one model/job failure
                if slug == "word-puzzles":
                    proposed = []
                    print(f"WARN generation {lang}/{slug}: {exc}; using local category puzzles", flush=True)
                else:
                    if errors is None:
                        raise
                    errors[(slug, lang)] = f"{type(exc).__name__}: {exc}"
                    print(f"FAIL generation {lang}/{slug}: {exc}", flush=True)
                    break
            if puzzle_pool:
                puzzle_need = need + spare if slug == "word-puzzles" else max(2, need // 3)
                local_puzzles = category_word_puzzles(
                    slug,
                    lang,
                    puzzle_need,
                    avoid_prompts=[*pass_avoid, *pool_prompts],
                )
                # Topic pools keep model cards first so puzzles add variety instead of replacing the batch.
                proposed = [*local_puzzles, *proposed] if slug == "word-puzzles" else [*proposed, *local_puzzles]
            for card in proposed:
                if card.category_slug != slug:
                    print(f"SKIP category-mismatch {lang}/{slug}: {card.prompt[:60]}", flush=True)
                    continue
                if not pure(card):
                    print(f"SKIP language-purity {lang}/{slug}: {card.prompt[:60]}", flush=True)
                    continue
                if slug in QUIZ_ONLY_SLUGS and card.scoring_mode != "correct_option":
                    print(f"SKIP quiz-only {lang}/{slug}: {card.prompt[:60]}", flush=True)
                    continue
                row = _card_row(card, content_lang=lang, window_ends=window_ends)
                reason = duplicate_reason(
                    prompt=row["prompt"], language=lang, concept=row["contentConceptId"],
                    topic_id=None, history=history,
                )
                if reason:
                    print(f"SKIP {reason} {lang}/{slug}: {row['prompt'][:60]}", flush=True)
                    continue
                if slug in {"maths", "math-puzzles"}:
                    from app.modules.content.math_duplicates import math_repeat_reason

                    math_reason = math_repeat_reason(row["prompt"], [*pool_prompts, *kept_prompts])
                    if math_reason:
                        print(f"SKIP {math_reason} {lang}/{slug}: {row['prompt'][:60]}", flush=True)
                        continue
                if (slug in QUIZ_ONLY_SLUGS or "word-puzzle" in set(row.get("tags") or [])) and superficial_variation(
                    row["prompt"], [*pool_prompts, *kept_prompts]
                ):
                    print(f"SKIP superficial-variation {lang}/{slug}: {row['prompt'][:60]}", flush=True)
                    continue
                planned.append(row)
                history.append(published_prompt(row))
                kept_prompts.append(row["prompt"])
                added += 1
                if added >= keep_limit:
                    break
            if added >= need:
                break
        print(f"AGENT {lang}/{slug}: kept {added}/{need}", flush=True)
    print(
        f"Model budget used: generation={generation_calls}/{generation_budget} "
        f"verification={verification_calls}/{verification_budget}",
        flush=True,
    )
    return planned


def parse_pool_allowlist(raw: str | None) -> list[dict[str, str]] | None:
    """Parse a comma-separated category:language allowlist for targeted dispatch."""
    if raw is None or not str(raw).strip():
        return None
    from app.modules.content.demand import normalize_pool_allowlist

    try:
        allowlist = normalize_pool_allowlist(raw)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    assert allowlist is not None
    return [{"category": category, "language": language} for category, language in sorted(allowlist)]


def api_supports_pool_allowlist(*, api_url: str) -> bool:
    """True when the deployed generation-plan contract accepts an explicit pool allowlist."""
    try:
        spec = req("GET", f"{api_url}/openapi.json", headers={"Accept": "application/json"})
    except RuntimeError:
        return False
    schemas = ((spec.get("components") or {}).get("schemas") or {}) if isinstance(spec, dict) else {}
    plan = schemas.get("GenerationPlanIn") or {}
    properties = plan.get("properties") or {}
    return "pools" in properties


def api_supports_ignore_cooldown(*, api_url: str) -> bool:
    """True when the deployed generation-plan contract accepts a one-run cooldown override."""
    try:
        spec = req("GET", f"{api_url}/openapi.json", headers={"Accept": "application/json"})
    except RuntimeError:
        return False
    schemas = ((spec.get("components") or {}).get("schemas") or {}) if isinstance(spec, dict) else {}
    plan = schemas.get("GenerationPlanIn") or {}
    properties = plan.get("properties") or {}
    return "ignoreCooldown" in properties


def validate_planned_job_counts(
    jobs: list[dict[str, Any]],
    inventory: dict[str, Any],
    *,
    max_batch_per_call: int | None = None,
) -> None:
    """Check claimed counts against live inventory and the existing min/target/max policies."""
    from app.modules.content.demand import InventoryPolicy, validate_generation_count

    rows = {
        (str(row.get("category") or ""), str(row.get("language") or "")): row
        for row in inventory.get("categories") or []
        if isinstance(row, dict)
    }
    for job in jobs:
        key = (str(job.get("category") or ""), str(job.get("language") or ""))
        row = rows.get(key)
        if row is None:
            raise RuntimeError(f"Inventory report missing claimed pool {key[1]}/{key[0]}")
        policy = InventoryPolicy(
            min_inventory=int(row.get("minimumInventory") or 6),
            target_inventory=int(row.get("targetInventory") or 12),
            max_inventory=int(row.get("maximumInventory") or 24),
        )
        try:
            validate_generation_count(
                available=int(row.get("inventory") or 0),
                count=int(job.get("count") or 0),
                policy=policy,
                max_batch_per_call=max_batch_per_call,
            )
        except ValueError as exc:
            raise RuntimeError(f"Invalid generation count for {key[1]}/{key[0]}: {exc}") from exc


GROUNDED_PIPELINE = "grounded-v2"
LEGACY_PIPELINE = "legacy"
PIPELINES = (GROUNDED_PIPELINE, LEGACY_PIPELINE)
CATALOGUE_ATTEMPTS = 2
CATALOGUE_RETRY_SECONDS = 5.0


class PipelineError(RuntimeError):
    """The required generation pipeline cannot be selected or executed."""


class CatalogueError(PipelineError):
    """The catalogue response is incomplete or malformed."""


def fetch_generation_catalogue(*, api_url: str, headers: dict[str, str]) -> tuple[dict[str, str], str]:
    """Load the internal generation catalogue and the pipeline the API advertises.

    The catalogue includes publicly hidden categories. Any incomplete response is
    an error; nothing is inferred from a missing field.
    """
    payload = req("GET", f"{api_url}/v1/admin/content/generation-categories", headers=headers)
    if not isinstance(payload, dict):
        raise CatalogueError("Generation catalogue response was not an object")
    rows = payload.get("categories")
    if not isinstance(rows, list):
        raise CatalogueError("Generation catalogue did not return categories")
    if not rows:
        raise CatalogueError("Generation catalogue was empty")
    by_slug: dict[str, str] = {}
    for index, row in enumerate(rows):
        slug = row.get("slug") if isinstance(row, dict) else None
        cid = row.get("id") if isinstance(row, dict) else None
        if not isinstance(slug, str) or not slug.strip() or not isinstance(cid, str) or not cid.strip():
            raise CatalogueError(f"Generation catalogue row {index} is incomplete (needs slug and id)")
        if slug in by_slug:
            raise CatalogueError(f"Generation catalogue lists {slug} twice")
        by_slug[slug] = cid
    expected = payload.get("categoryCount")
    if expected is not None and expected != len(by_slug):
        raise CatalogueError(f"Generation catalogue returned {len(by_slug)} of {expected} categories")
    pipeline = payload.get("pipeline")
    if not isinstance(pipeline, str) or not pipeline.strip():
        raise CatalogueError("Generation catalogue did not name the active pipeline")
    return by_slug, pipeline.strip()


def _catalogue_retryable(exc: Exception) -> bool:
    """Whether repeating the idempotent catalogue read is safe and may help."""
    if isinstance(exc, (CatalogueError, ValueError, OSError, http.client.HTTPException)):
        return True
    text = str(exc)
    if re.search(r" -> \d{3}: ", text):
        return False  # req() already retried transient HTTP statuses.
    return "timed out" in text


def select_pipeline(
    required: str, *, api_url: str, headers: dict[str, str], selection: dict[str, Any],
    runtime: dict[str, Any] | None = None, wanted: set[str] | None = None,
) -> dict[str, str]:
    """Confirm that the API runs exactly the required pipeline. Never substitutes another."""
    if required not in PIPELINES:
        raise PipelineError(f"Unknown generation pipeline {required!r}; expected one of {', '.join(PIPELINES)}")
    for attempt in range(1, CATALOGUE_ATTEMPTS + 1):
        selection["catalogueAttempts"] = attempt
        try:
            by_slug, advertised = fetch_generation_catalogue(api_url=api_url, headers=headers)
            selection["advertised"] = advertised
            if advertised not in PIPELINES:
                raise PipelineError(f"The API advertises unknown generation pipeline {advertised!r}")
            if advertised != required:
                raise PipelineError(f"Required generation pipeline {required} is unavailable: the API advertises {advertised}")
            missing = sorted((LIVE_CATEGORIES if required == LEGACY_PIPELINE else set(wanted or ())) - set(by_slug))
            if missing:
                raise CatalogueError(f"Missing generation categories on API: {', '.join(missing)}")
            break
        except Exception as exc:  # noqa: BLE001 - every failure here stops the run
            detail = f"{type(exc).__name__}: {exc}"
            selection["catalogueErrors"].append(detail[:300])
            if attempt < CATALOGUE_ATTEMPTS and _catalogue_retryable(exc):
                print(f"WARN generation catalogue attempt {attempt}/{CATALOGUE_ATTEMPTS} failed, retrying: {detail}", flush=True)
                time.sleep(CATALOGUE_RETRY_SECONDS)
                continue
            if isinstance(exc, PipelineError) and not isinstance(exc, CatalogueError):
                raise
            raise PipelineError(
                f"Could not load the generation catalogue for pipeline {required} after {attempt} attempt(s): {detail}"
            ) from exc

    if runtime is None:
        try:
            runtime = req("GET", f"{api_url}/v1/admin/runtime-config", headers=headers)
        except Exception as exc:  # noqa: BLE001
            raise PipelineError(f"Could not verify pipeline {required} against runtime config: {exc}") from exc
    config = runtime.get("config") if isinstance(runtime, dict) else None
    budget = config.get("generationBudget") if isinstance(config, dict) else None
    configured = budget.get("pipeline") if isinstance(budget, dict) else None
    selection["configured"] = configured
    if configured != required:
        raise PipelineError(f"Required generation pipeline {required} does not match runtime config ({configured or 'missing'})")

    if required == GROUNDED_PIPELINE:
        try:
            from scripts.content_gen import game_grounded, grounded_run  # noqa: F401
        except Exception as exc:  # noqa: BLE001
            raise PipelineError(f"Generation pipeline {required} cannot be loaded: {type(exc).__name__}: {exc}") from exc
        if grounded_run.PIPELINE != required:
            raise PipelineError(f"Loaded generation code is {grounded_run.PIPELINE}, expected {required}")
    selection["selected"] = required
    selection["verified"] = True
    print(f"Generation pipeline selected and verified: {required}", flush=True)
    return by_slug


def refresh_grounded(
    args: argparse.Namespace, *, api_url: str, headers: dict[str, str], by_slug: dict[str, str], execution: Any = None
) -> int:
    from scripts.content_gen.grounded_run import Runner
    from scripts.content_gen.refresh_report import ExecutionReport

    execution = execution or ExecutionReport(args.report, required=GROUNDED_PIPELINE, scheduled=args.scheduled,
                                             dry_run=args.dry_run)
    outcome = RefreshOutcome()
    outcome.pipeline = GROUNDED_PIPELINE
    outcome.refresh_id = execution.refresh_id
    allowlist = parse_pool_allowlist(args.pools)
    max_calls = args.max_calls
    report: dict[str, Any] = {"ok": False, "requested": 0, "retired": 0, "pools": [],
                              "counts": {"newlyPublished": 0, "recovered": 0, "rejected": 0, "held": 0}}
    started = False
    try:
        if not args.dry_run and allowlist is None:
            outcome.requests = claim_cms_requests(api_url=api_url, headers=headers)
        limits = [r["details"]["maxCalls"] for r in outcome.requests
                  if r.get("kind") in {"plan", "refresh"} and (r.get("details") or {}).get("maxCalls") is not None]
        if limits:
            max_calls = min([*limits, *([max_calls] if max_calls is not None else [])])
        runner = Runner(
            lambda method, path, body=None: req(method, f"{api_url}{path}", headers=headers, body=body),
            by_slug, allowlist=allowlist, ignore_cooldown=args.ignore_cooldown, scheduled=args.scheduled,
            dry_run=args.dry_run, images=args.include_images, retire=not args.skip_retire, max_calls=max_calls,
            per_pool=args.per_category,
        )
        started = True
        execution.executed(GROUNDED_PIPELINE)
        execution.save()
        report = runner.run()
        execution.merge(report)
        execution.save()
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001
        outcome.errors.append(f"{type(exc).__name__}: {exc}")
    if not started or "budget" not in report:
        # The pipeline could not start, so nothing else in this run may generate either.
        execution.data["generationOutcome"] = "failed"
        execution.games([], skipped=f"{GROUNDED_PIPELINE} could not start")
        print(f"FAIL pipeline {GROUNDED_PIPELINE} could not execute; skipping mini-game replenishment.", flush=True)
    elif report.get("planRefused"):
        # The game planner does not check the schedule, so this refusal covers games too.
        print(f"FAIL {report['planRefused']}; skipping mini-game replenishment.", flush=True)
        execution.games([], skipped=report["planRefused"])
    elif allowlist is not None or args.skip_games:
        print("Skipping mini-game replenishment.", flush=True)
        execution.games([], skipped="targeted refresh" if allowlist is not None else "--skip-games")
    else:
        try:
            refresh_games(args, api_url=api_url, headers=headers, outcome=outcome)
        except Exception as exc:  # noqa: BLE001
            outcome.errors.append(f"Game replenishment: {exc}")
        execution.games(outcome.games)
    for error in outcome.errors:
        print(f"FAIL refresh: {error}", flush=True)
    counts = report["counts"]
    ok = bool(report["ok"]) and not outcome.errors
    if not args.dry_run:
        outcome.jobs = list(report["pools"])
        outcome.published = [{}] * counts["newlyPublished"]
        ok = finish_cms_requests(outcome, api_url=api_url, headers=headers, ok=ok)
    execution.finish(ok, outcome.errors)
    print(
        f"Publication: published={counts['newlyPublished']} recovered={counts['recovered']} rejected={counts['rejected']} "
        f"held={counts['held']} requested={report['requested']} retired={report['retired']} "
        f"result={'success' if ok else 'incomplete'} dry_run={args.dry_run} pipeline={GROUNDED_PIPELINE}",
        flush=True,
    )
    return 0 if ok else 1


def fetch_rejection_history(
    *,
    api_url: str,
    headers: dict[str, str],
    jobs: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """Load prior generation rejections when the admin API exposes them."""
    queries = [f"{api_url}/v1/admin/content/rejections?limit=800"]
    if jobs:
        queries = [
            (
                f"{api_url}/v1/admin/content/rejections?limit=400"
                f"&category={urllib.parse.quote(str(job.get('category') or ''))}"
                f"&language={urllib.parse.quote(str(job.get('language') or ''))}"
            )
            for job in jobs
        ]
    rows: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    try:
        for url in queries:
            payload = req("GET", url, headers=headers)
            batch = payload.get("rejections")
            if not isinstance(batch, list):
                print("WARN rejection history was invalid; using publication history only", flush=True)
                return []
            for row in batch:
                if not isinstance(row, dict):
                    continue
                key = (
                    str(row.get("category") or ""),
                    str(row.get("language") or ""),
                    str(row.get("prompt") or ""),
                )
                if key in seen:
                    continue
                seen.add(key)
                rows.append(row)
    except RuntimeError as exc:
        detail = str(exc)
        if " -> 404:" in detail or " -> 405:" in detail:
            print("WARN rejection history unavailable; using publication history only", flush=True)
            return []
        raise
    return rows


def record_feed_rejection(
    *,
    api_url: str,
    headers: dict[str, str],
    category: str,
    language: str,
    prompt: str,
    stage: str,
    reason: str,
    run_id: str | None = None,
    dry_run: bool = False,
    payload: dict[str, Any] | None = None,
    details: dict[str, Any] | None = None,
    quality_score: float | None = None,
) -> None:
    """Persist a generation or publication drop so the next run can avoid it."""
    if dry_run or not str(prompt or "").strip():
        return
    body = {
        "category": category,
        "language": language,
        "prompt": str(prompt)[:300],
        "stage": stage,
        "reason": str(reason)[:500],
        "payload": payload if payload is not None else {"prompt": prompt},
    }
    if details is not None:
        body["details"] = details
    if quality_score is not None:
        body["qualityScore"] = quality_score
    if run_id:
        body["generationBatchId"] = run_id
    try:
        req("POST", f"{api_url}/v1/admin/content/rejections", headers=headers, body=body)
    except Exception as exc:  # noqa: BLE001 — rejection memory must not block publication
        print(f"WARN rejection record: {exc}", flush=True)


def claim_cms_requests(*, api_url: str, headers: dict[str, str]) -> list[dict[str, Any]]:
    response = req("POST", f"{api_url}/v1/admin/cms/generation/requests/claim", headers=headers, body={})
    requests = response.get("requests")
    if response.get("available") is not True or not isinstance(requests, list):
        raise RuntimeError("CMS generation queue is unavailable")
    if requests:
        print(f"CMS requests claimed: {len(requests)}", flush=True)
    return requests


def publication_split(rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Count newly published cards separately from cards that were already live."""
    recovered = sum(1 for row in rows if str(row.get("_originStatus") or "") == "live")
    return len(rows) - recovered, recovered


class RefreshOutcome:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.jobs: list[dict[str, Any]] = []
        self.targets: dict[tuple[str, str], int] = {}
        self.published: list[dict[str, Any]] = []
        self.staged: list[dict[str, Any]] = []
        self.rejected: Counter[tuple[str, str]] = Counter()
        self.held: Counter[tuple[str, str]] = Counter()
        self.generation_errors: dict[tuple[str, str], str] = {}
        self.errors: list[str] = []
        self.previous: list[dict[str, Any]] = []
        self.catalogue: dict[str, str] = {}
        self.pipeline = ""
        self.refresh_id: str | None = None
        self.games: list[dict[str, Any]] = []
        self.refused: str | None = None


def finish_records(
    outcome: RefreshOutcome, *, api_url: str, headers: dict[str, str]
) -> tuple[set[tuple[str, str]], bool]:
    """Finish every claimed job and return acknowledged pools plus overall finish status."""
    published = Counter(pool(row) for row in outcome.published)
    acknowledged: set[tuple[str, str]] = set()
    failed: set[tuple[str, str]] = set()
    all_ok = True
    for job in outcome.jobs:
        key = pool(job)
        actual = published[key]
        requested = int(job["count"])
        rejected = outcome.rejected[key]
        held = outcome.held[key]
        error = outcome.generation_errors.get(key)
        # Candidate-level rejections are acceptable when the pool still fills its target.
        status = "published" if actual >= requested and not error else (
            "partial" if actual else "failed"
        )
        pool_rows = [row for row in outcome.published if pool(row) == key]
        new_count, recovered_count = publication_split(pool_rows)
        notes = (
            f"requested={requested} shortfall={max(0, requested - actual)} reason={job.get('reason')} "
            f"published={new_count} recovered={recovered_count}"
        )
        if error:
            notes += f" generation_error={error}"
        if status != "published":
            notes += " retry=pending"
        if rejected:
            notes += f" rejected={rejected}"
        if held:
            notes += f" held={held}"
        try:
            result = req(
                "POST",
                f"{api_url}/v1/admin/content/generation-runs/{job['runId']}/finish",
                headers=headers,
                body={"status": status, "published": actual, "rejected": rejected, "notes": notes[:500]},
            )
            if result.get("status") != status:
                raise RuntimeError(f"Unacknowledged status {status}: {result}")
            if status == "published":
                acknowledged.add(key)
            else:
                failed.add(key)
                all_ok = False
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL generation job finish {job['runId']}: {exc}", flush=True)
            failed.add(key)
            all_ok = False
    return acknowledged - failed, all_ok


def finish_cms_requests(
    outcome: RefreshOutcome, *, api_url: str, headers: dict[str, str], ok: bool
) -> bool:
    finished = ok
    for request in outcome.requests:
        kind = request.get("kind")
        # A category top-up is not a regeneration of an editor's specific
        # rejected candidate. Claiming it must not mark that review regenerated.
        detail = None
        if kind == "regeneration":
            detail = "The demand refresh cannot target a specific rejected candidate."
        elif kind not in {"plan", "refresh"}:
            detail = f"Unsupported CMS request kind: {kind}"
        status = "completed" if ok and detail is None else "failed"
        finished &= status == "completed"
        try:
            result = req(
                "POST",
                f"{api_url}/v1/admin/cms/generation/requests/{request['id']}/finish",
                headers=headers,
                body={
                    "status": status,
                    "result": {
                        "kind": kind,
                        "handledBy": "refresh_feed_content",
                        "pipeline": outcome.pipeline or None,
                        "detail": detail or ("Refresh did not complete" if not ok else None),
                        "published": len(outcome.published),
                        "jobs": len(outcome.jobs),
                    },
                },
            )
            if result.get("status") != status:
                raise RuntimeError(f"Unacknowledged CMS status {status}: {result}")
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL CMS request finish {request.get('id')}: {exc}", flush=True)
            finished = False
    return finished


def main() -> int:
    parser = argparse.ArgumentParser(description="Top up feed inventory, preserving the previous working feed")
    parser.add_argument("--api-url", default="https://majaa-production.up.railway.app")
    parser.add_argument("--admin-key", default="dev-admin-key")
    parser.add_argument("--count", type=int, help=argparse.SUPPRESS)  # legacy options in internal runbooks
    parser.add_argument("--per-category", type=int, default=4, help="Dry-run target per category and language (maximum 4)")
    parser.add_argument(
        "--window-hours",
        type=float,
        default=4.0,
        help="Agent freshness horizon and fallback expiry for briefs without an explicit window",
    )
    parser.add_argument("--include-images", dest="include_images", action="store_true", default=True)
    parser.add_argument("--no-images", dest="include_images", action="store_false")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--skip-retire", action="store_true")
    parser.add_argument(
        "--pools",
        default="",
        help="Comma-separated category:language allowlist. Empty claims every eligible pool.",
    )
    parser.add_argument(
        "--ignore-cooldown",
        action="store_true",
        help="Temporarily claim underfilled allowlisted pools even when cooldown would skip them.",
    )
    parser.add_argument(
        "--scheduled",
        action="store_true",
        help="Mark this run as scheduled. Scheduled runs stop unless runtime scheduleEnabled is true.",
    )
    parser.add_argument("--max-calls", type=int, help="Lower the total model-call cap for this run")
    parser.add_argument("--report", help="Write a JSON report of this run to the given path")
    parser.add_argument("--skip-games", action="store_true", help="Skip mini-game replenishment")
    parser.add_argument(
        "--pipeline",
        default=os.environ.get("REFRESH_PIPELINE", "").strip() or GROUNDED_PIPELINE,
        help=f"Generation pipeline this run requires ({' or '.join(PIPELINES)}). The run fails if the API uses another.",
    )
    args = parser.parse_args()
    from app.modules.content.demand import MAX_BATCH_PER_CALL
    from scripts.content_gen.refresh_report import ExecutionReport

    if not 1 <= args.per_category <= MAX_BATCH_PER_CALL:
        parser.error(f"--per-category must be between 1 and {MAX_BATCH_PER_CALL}")
    allowlist = parse_pool_allowlist(args.pools) if args.pools else None

    api_url = args.api_url.rstrip("/")
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-Admin-Key": args.admin_key,
    }
    execution = ExecutionReport(args.report, required=args.pipeline, scheduled=args.scheduled, dry_run=args.dry_run)
    execution.save()

    def stop(message: str, *, kind: str = "not-started") -> int:
        print(f"FAIL refresh: {message}", flush=True)
        execution.data["generationOutcome"] = kind
        execution.finish(False, [message])
        print(f"Publication: published=0 recovered=0 rejected=0 requested=0 retired=0 result=incomplete "
              f"dry_run={args.dry_run} pipeline=none", flush=True)
        return 1

    runtime = None
    if args.scheduled:
        try:
            runtime = req("GET", f"{api_url}/v1/admin/runtime-config", headers=headers)
        except Exception as exc:  # noqa: BLE001
            return stop(f"Could not read runtime config: {type(exc).__name__}: {exc}")
        # Only an explicit false is "disabled": monitoring ignores disabled runs.
        meta = runtime.get("meta") if isinstance(runtime, dict) else None
        if isinstance(meta, dict) and meta.get("tablesAvailable") is False:
            return stop("Runtime config is unavailable: the API answered with default settings")
        config = runtime.get("config") if isinstance(runtime, dict) else None
        generation = config.get("generation") if isinstance(config, dict) else None
        if not isinstance(generation, dict) or not isinstance(generation.get("scheduleEnabled"), bool):
            return stop("Runtime config did not say whether scheduled generation is enabled")
        if not generation["scheduleEnabled"]:
            print("Scheduled generation is disabled by runtime config.", flush=True)
            return stop("Scheduled generation is disabled by runtime config.", kind="disabled")
        print(
            f"Scheduled generation enabled; runtime cron {generation.get('scheduleCron') or 'unset'}.",
            flush=True,
        )
        workflow_cron = os.environ.get("REFRESH_WORKFLOW_CRON", "").strip()
        if workflow_cron and generation.get("scheduleCron") != workflow_cron:
            print(f"WARN runtime scheduleCron {generation.get('scheduleCron')!r} differs from the workflow cron "
                  f"{workflow_cron!r}; the workflow cron is authoritative.", flush=True)
    try:
        catalogue = select_pipeline(
            args.pipeline, api_url=api_url, headers=headers, selection=execution.selection, runtime=runtime,
            wanted={row["category"] for row in allowlist or []},
        )
    except PipelineError as exc:
        execution.selection["error"] = str(exc)
        return stop(f"Generation pipeline selection failed: {exc}")
    if execution.selection["selected"] == GROUNDED_PIPELINE:
        return refresh_grounded(args, api_url=api_url, headers=headers, by_slug=catalogue, execution=execution)
    if execution.selection["selected"] != LEGACY_PIPELINE:
        return stop(f"No generation pipeline was selected for {args.pipeline}")
    outcome = RefreshOutcome()
    outcome.catalogue = catalogue
    outcome.pipeline = LEGACY_PIPELINE
    outcome.refresh_id = execution.refresh_id
    execution.executed(LEGACY_PIPELINE)
    execution.save()
    try:
        refresh(args, api_url=api_url, headers=headers, outcome=outcome)
    except (Exception, KeyboardInterrupt) as exc:  # noqa: BLE001 — finalize already-claimed jobs
        outcome.errors.append(f"{type(exc).__name__}: {exc}")
    published = Counter(pool(row) for row in outcome.published)
    for key, target in outcome.targets.items():
        if published[key] < target:
            outcome.errors.append(f"{key[1]}/{key[0]}: published {published[key]}/{target}")
    feed_ok = not (outcome.errors or outcome.generation_errors)

    if outcome.refused:
        print(f"FAIL {outcome.refused}; skipping mini-game replenishment.", flush=True)
    elif args.pools:
        print("Targeted pool refresh; skipping mini-game replenishment.", flush=True)
    else:
        try:
            refresh_games(args, api_url=api_url, headers=headers, outcome=outcome)
        except Exception as exc:  # noqa: BLE001 — game replenishment must not hide feed results
            outcome.errors.append(f"Game replenishment: {exc}")
    for error in outcome.errors:
        print(f"FAIL refresh: {error}", flush=True)

    # Candidate-level rejections are an expected quality-control outcome. They
    # must remain visible in run metrics, but should not fail an otherwise complete
    # refresh when every claimed pool reached its publication target. Pool
    # shortfalls are recorded above as errors and still keep the previous feed.
    ok = not (outcome.errors or outcome.generation_errors)
    if args.dry_run:
        acknowledged_pools = {
            key for key, target in outcome.targets.items()
            if published[key] >= target and key not in outcome.generation_errors
        }
    else:
        acknowledged_pools, records_ok = finish_records(
            outcome, api_url=api_url, headers=headers
        )
        ok = records_ok and ok
        feed_ok = records_ok and feed_ok

    retired = 0
    created = len(outcome.published)
    new_published, recovered_published = publication_split(outcome.published)
    published_by_pool = Counter(pool(row) for row in outcome.published)
    # Complete pools can move forward independently. A failed category/language
    # pool keeps its previous feed, while healthy pools may retire only their own
    # expired or superseded cards.
    complete_pools = {
        key
        for key, target in outcome.targets.items()
        if published_by_pool[key] >= target
        and key not in outcome.generation_errors
        and key in acknowledged_pools
    }
    if created and not args.skip_retire and complete_pools:
        healthy_previous = [row for row in outcome.previous if pool(row) in complete_pools]
        healthy_published = [row for row in outcome.published if pool(row) in complete_pools]
        eligible = retirement_candidates(healthy_previous, healthy_published)
        retired = retire_moments(eligible, api_url=api_url, headers=headers, dry_run=args.dry_run)
        if retired != len(eligible):
            outcome.errors.append(f"Retirement incomplete: retired {retired}/{len(eligible)}")
            ok = False
    if len(complete_pools) < len(outcome.targets):
        failed = sorted(outcome.targets.keys() - complete_pools)
        detail = ", ".join(f"{lang}/{slug}" for slug, lang in failed)
        print(f"Partial refresh; healthy pools updated, preserving previous content for: {detail}.", flush=True)
    elif not created and outcome.previous:
        print(f"Nothing published; keeping the {len(outcome.previous)} prior moments.")
    if not args.dry_run:
        ok = finish_cms_requests(outcome, api_url=api_url, headers=headers, ok=ok)
    execution.merge({
        "ok": feed_ok, "planPipeline": LEGACY_PIPELINE if outcome.jobs else None,
        "requested": sum(outcome.targets.values()), "retired": retired,
        "counts": {"newlyPublished": new_published, "recovered": recovered_published,
                   "rejected": sum(outcome.rejected.values()), "held": sum(outcome.held.values())},
        "pools": [{"pool": f"{pool(job)[0]}:{pool(job)[1]}", "runId": job.get("runId"), "requested": job.get("count"),
                   "error": outcome.generation_errors.get(pool(job))} for job in outcome.jobs],
    })
    execution.games(outcome.games, skipped=outcome.refused or ("targeted refresh" if args.pools else None))
    execution.finish(ok, outcome.errors)
    print(
        f"Publication: published={new_published} recovered={recovered_published} rejected={sum(outcome.rejected.values())} "
        f"held={sum(outcome.held.values())} requested={sum(outcome.targets.values())} retired={retired} "
        f"result={'success' if ok else 'incomplete'} dry_run={args.dry_run} pipeline={LEGACY_PIPELINE}",
        flush=True,
    )
    return 0 if ok else 1


def refresh(
    args: argparse.Namespace, *, api_url: str, headers: dict[str, str], outcome: RefreshOutcome
) -> None:
    if outcome.pipeline != LEGACY_PIPELINE or not outcome.catalogue:
        raise PipelineError("The legacy pipeline runs only after it was explicitly selected and verified")
    by_slug = outcome.catalogue
    missing = LIVE_CATEGORIES - set(by_slug)
    if missing:
        raise RuntimeError(f"Missing generation categories on API: {', '.join(sorted(missing))}")

    # One authoritative history snapshot (all statuses/languages), including when
    # retirement is disabled. Never run blind if the history API is unavailable.
    history = req("GET", f"{api_url}/v1/admin/moments/history", headers=headers)["moments"]
    if not isinstance(history, list):
        raise RuntimeError("Invalid moment history response")
    outcome.previous = [
        row for row in history
        if row.get("status") == "live"
        or (row.get("status") == "closed" and row.get("endsAt"))
    ]
    if not args.dry_run:
        outcome.requests = claim_cms_requests(api_url=api_url, headers=headers)
        try:
            from scripts.content_gen.news_trends import refresh_live_trends

            trend_counts = refresh_live_trends()
            filled = ", ".join(f"{slug}={n}" for slug, n in sorted(trend_counts.items()) if n)
            print(f"Live trends: {filled or 'none fetched'}", flush=True)
        except Exception as exc:  # noqa: BLE001 — news fetch must not block a refresh
            print(f"WARN live trends: {exc}", flush=True)
    insights = fetch_insights(api_url=api_url, headers=headers)
    print(
        f"Insights: {insights.get('count', 0)} recent moments, "
        f"{len(insights.get('byCategory') or {})} categories with signal"
    )

    starts = datetime.now(UTC)
    # Only time-sensitive cards use this fallback expiration.
    ends = starts + timedelta(hours=36)
    stamp = starts.strftime("%Y%m%d%H%M")

    if args.dry_run:
        outcome.targets = {(slug, lang): args.per_category for slug in LIVE_CATEGORIES for lang in ("en", "hi")}
    else:
        from app.modules.content.demand import MAX_MODEL_CALLS_PER_RUN

        ingest_topics(api_url=api_url, headers=headers, now=starts)
        limits = [
            request["details"]["maxCalls"] for request in outcome.requests
            if request.get("kind") in {"plan", "refresh"}
            and (request.get("details") or {}).get("maxCalls") is not None
        ]
        plan_body: dict[str, Any] = {"maxCalls": min(min(limits), MAX_MODEL_CALLS_PER_RUN)} if limits else {}
        allowlist = parse_pool_allowlist(getattr(args, "pools", None))
        if allowlist is not None:
            if not api_supports_pool_allowlist(api_url=api_url):
                raise RuntimeError("Deployed API cannot target an explicit pool allowlist")
            plan_body["pools"] = allowlist
            # Each claimed pool may need one generation call and one verification call.
            plan_body["maxCalls"] = min(MAX_MODEL_CALLS_PER_RUN, max(1, len(allowlist) * 2))
        if getattr(args, "ignore_cooldown", False):
            if not api_supports_ignore_cooldown(api_url=api_url):
                raise RuntimeError("Deployed API cannot ignore generation cooldown for this refresh")
            plan_body["ignoreCooldown"] = True
        if getattr(args, "scheduled", False):
            plan_body["trigger"] = "scheduled"
        plan = req(
            "POST",
            f"{api_url}/v1/admin/content/generation-plan",
            headers=headers,
            body=plan_body,
        )
        if plan.get("pipeline") not in (None, LEGACY_PIPELINE):
            raise PipelineError(f"Generation planner returned a {plan.get('pipeline')} plan to the legacy pipeline")
        if plan.get("generationDisabled"):
            raise RuntimeError("generation is disabled by runtime config")
        if plan.get("scheduleDisabled"):
            outcome.refused = "scheduled generation is disabled by runtime config"
            raise RuntimeError(outcome.refused)
        jobs = plan.get("jobs")
        if not isinstance(jobs, list):
            raise RuntimeError("Generation planner did not return jobs")
        print(
            "Generation plan: "
            f"jobs={len(jobs)} "
            f"generationBudget={plan.get('generationCallBudget')} "
            f"verificationBudget={plan.get('verificationCallBudget')} "
            f"unclaimed={len(plan.get('unclaimedPools') or [])}",
            flush=True,
        )
        allowed = {(row["category"], row["language"]) for row in allowlist} if allowlist is not None else None
        if allowlist is not None and not plan.get("allowlistApplied"):
            raise RuntimeError("Generation planner did not apply the requested pool allowlist")
        if getattr(args, "ignore_cooldown", False) and not plan.get("ignoreCooldownApplied"):
            raise RuntimeError("Generation planner did not apply the requested cooldown override")
        for job in jobs:
            slug, lang = pool(job)
            count = job.get("count")
            run_id = job.get("runId")
            if not isinstance(run_id, str) or not run_id or type(count) is not int or count < 1:
                raise RuntimeError(f"Invalid generation job: {job}")
            outcome.jobs.append(job)
            if slug not in LIVE_CATEGORIES or job.get("language") not in {"en", "hi"} or (slug, lang) in outcome.targets:
                raise RuntimeError(f"Invalid or duplicate generation pool: {job}")
            if allowed is not None and (slug, lang) not in allowed:
                raise RuntimeError(f"Planner claimed unselected pool {lang}/{slug}")
            outcome.targets[(slug, lang)] = count
        if allowlist is not None and jobs:
            inventory = req("GET", f"{api_url}/v1/admin/content/inventory", headers=headers)
            runtime = req("GET", f"{api_url}/v1/admin/runtime-config", headers=headers)
            generation = ((runtime.get("config") or {}).get("generation") or {}) if isinstance(runtime, dict) else {}
            max_batch = generation.get("maxBatchPerCall")
            validate_planned_job_counts(
                jobs,
                inventory,
                max_batch_per_call=int(max_batch) if type(max_batch) is int else None,
            )
        print(
            f"Demand plan: {len(jobs)} category/language jobs, "
            f"estimated cost ${plan.get('estimatedCostUsd', 0)}",
            flush=True,
        )
    if not outcome.targets:
        print("No generation jobs claimed; skipping AI generation.", flush=True)

    if not outcome.targets:
        return
    if not os.environ.get("OPENAI_API_KEY", "").strip():
        raise RuntimeError("OPENAI_API_KEY is not set")
    rejections = fetch_rejection_history(
        api_url=api_url,
        headers=headers,
        jobs=None if args.dry_run else outcome.jobs,
    )
    generation_drops: list[dict[str, Any]] = []
    agent_batch = plan_agent_batch(
        history,
        per_category=args.per_category,
        window_ends=ends,
        window_hours=args.window_hours,
        insights=insights,
        jobs=None if args.dry_run else outcome.jobs,
        errors=outcome.generation_errors,
        rejections=rejections,
        drop_sink=generation_drops,
    )
    if not args.dry_run:
        job_ids = {pool(job): job["runId"] for job in outcome.jobs}
        for drop in generation_drops:
            record_feed_rejection(
                api_url=api_url,
                headers=headers,
                category=str(drop.get("category") or ""),
                language=str(drop.get("language") or ""),
                prompt=str(drop.get("prompt") or ""),
                stage="generation",
                reason=str(drop.get("reason") or "dropped"),
                run_id=job_ids.get((str(drop.get("category") or ""), str(drop.get("language") or ""))),
                dry_run=args.dry_run,
                payload=drop.get("payload") if isinstance(drop.get("payload"), dict) else {
                    "prompt": drop.get("prompt"),
                    "briefId": drop.get("briefId"),
                    "reason": drop.get("reason"),
                },
            )

    from app.modules.content.duplicates import duplicate_reason, shared_concept
    from app.modules.content.lifecycle import policy_for
    from app.modules.content.quality import Candidate, evaluate_candidate
    from scripts.content_gen.agent import off_category_topic_issue, volatile_fact_issue
    from scripts.content_gen.news_trends import trailer_polls, youtube_id

    trailers = []
    try:
        for item in trailer_polls(now=starts):
            item["contentConceptId"] = shared_concept(item["conceptKey"], item["prompt"])
            trailers.append(item)
    except Exception as exc:  # noqa: BLE001 — text generation can still publish
        outcome.errors.append(f"Trailer preparation: {exc}")

    history_prompts = [published_prompt(row) for row in history if row.get("prompt")]
    job_ids = {pool(job): job["runId"] for job in outcome.jobs}
    published: Counter[tuple[str, str]] = Counter()
    submitted: set[tuple[str, str]] = set()
    claimed_stage_ids: set[str] = set()
    recoverable = recoverable_staged_rows(history, outcome.targets)
    moment_details: dict[str, dict[str, Any]] = {}
    if recoverable:
        detail_payload = req("GET", f"{api_url}/v1/admin/moments", headers=headers)
        detail_rows = detail_payload.get("moments")
        if not isinstance(detail_rows, list):
            raise RuntimeError("Invalid moment detail response")
        moment_details = {
            str(item.get("id")): item
            for item in detail_rows
            if isinstance(item, dict) and item.get("id")
        }
    for row in recoverable:
        key = pool(row)
        if published[key] >= outcome.targets.get(key, 0):
            continue
        staged_id = str(row.get("id") or "")
        if not staged_id:
            continue
        detail = {**row, **moment_details.get(staged_id, {})}
        issue = recovered_draft_issue(detail, history, moment_id=staged_id)
        claimed_stage_ids.add(staged_id)
        if issue:
            print(
                f"SKIP recover {issue} {key[1]}/{key[0]}: {str(row.get('prompt') or '')[:60]}",
                flush=True,
            )
            continue
        staged_row = {
            **detail,
            "prompt": detail.get("prompt") or row.get("prompt"),
            "categorySlug": key[0],
            "contentLang": key[1],
            "_stagedId": staged_id,
            "_stagedStatus": str(row.get("status") or detail.get("status") or "draft"),
            "_originStatus": str(row.get("status") or detail.get("status") or "draft"),
        }
        published[key] += 1
        submitted.add((key[1], str(staged_row.get("prompt") or "").strip().lower()))
        outcome.staged.append(staged_row)
        print(f"RECOVER staged {key[1]}/{key[0]}: {str(row.get('prompt') or '')[:60]}", flush=True)
    # Allow fresh media inside the requested count, rather than counting a
    # previously published trailer or adding extra cards to a full pool.
    for raw in [*trailers, *agent_batch]:
        key = pool(raw)
        if published[key] >= outcome.targets.get(key, 0):
            continue
        moment = raw
        reuse = next(
            (
                row
                for row in history
                if row.get("id")
                and str(row.get("id")) not in claimed_stage_ids
                and staged_match(row, raw)
                and row.get("generationBatchId")
                and (
                    str(row.get("status") or "") in {"draft", "ready"}
                    or (
                        str(row.get("status") or "") == "closed"
                        and (
                            parse_timestamp(row.get("endsAt")) is None
                            or parse_timestamp(row.get("endsAt")) > datetime.now(UTC)
                        )
                    )
                )
            ),
            None,
        )
        if reuse:
            reuse_id = str(reuse["id"])
            detail = {**reuse, **moment_details.get(reuse_id, {}), **raw}
            issue = recovered_draft_issue(detail, history, moment_id=reuse_id)
            claimed_stage_ids.add(reuse_id)
            if issue:
                print(
                    f"SKIP recover {issue} {key[1]}/{key[0]}: {str(raw.get('prompt') or '')[:60]}",
                    flush=True,
                )
                continue
            staged_row = {
                **raw,
                "_stagedId": reuse_id,
                "_stagedStatus": str(reuse.get("status") or "draft"),
                "_originStatus": str(reuse.get("status") or "draft"),
            }
            published[key] += 1
            submitted.add((key[1], str(raw.get("prompt") or "").strip().lower()))
            outcome.staged.append(staged_row)
            print(f"REUSE staged {key[1]}/{key[0]}: {str(raw.get('prompt') or '')[:60]}", flush=True)
            continue
        reason = duplicate_reason(
            prompt=raw["prompt"], language=key[1], concept=raw.get("contentConceptId"),
            topic_id=raw.get("topicId"), history=history_prompts,
        )
        if reason:
            print(f"SKIP {reason} {key[1]}/{key[0]}: {raw['prompt'][:60]}", flush=True)
            record_feed_rejection(
                api_url=api_url,
                headers=headers,
                category=key[0],
                language=key[1],
                prompt=str(raw.get("prompt") or ""),
                stage="duplicate",
                reason=reason,
                run_id=job_ids.get(key),
                dry_run=args.dry_run,
                payload=raw,
            )
            continue
        if key[0] in {"maths", "math-puzzles"}:
            from app.modules.content.math_duplicates import math_repeat_reason

            pool_history = [
                str(row.get("prompt") or "")
                for row in history
                if pool(row) == key and row.get("prompt")
            ]
            math_reason = math_repeat_reason(str(raw.get("prompt") or ""), pool_history)
            if math_reason:
                print(f"SKIP {math_reason} {key[1]}/{key[0]}: {str(raw.get('prompt') or '')[:60]}", flush=True)
                record_feed_rejection(
                    api_url=api_url,
                    headers=headers,
                    category=key[0],
                    language=key[1],
                    prompt=str(raw.get("prompt") or ""),
                    stage="duplicate",
                    reason=math_reason,
                    run_id=job_ids.get(key),
                    dry_run=args.dry_run,
                    payload=raw,
                )
                continue
        if key[0] in {"word-puzzles", "math-puzzles", "maths"}:
            from scripts.content_gen.generation_memory import superficial_variation

            pool_history = [
                str(row.get("prompt") or "")
                for row in history
                if pool(row) == key and row.get("prompt")
            ]
            if superficial_variation(str(raw.get("prompt") or ""), pool_history):
                print(
                    f"SKIP superficial-variation {key[1]}/{key[0]}: {str(raw.get('prompt') or '')[:60]}",
                    flush=True,
                )
                continue
        ends_at = parse_timestamp(raw.get("endsAt"))
        if raw.get("endsAt") and (ends_at is None or ends_at <= datetime.now(UTC)):
            outcome.rejected[key] += 1
            print(f"SKIP expired or invalid window: {raw['prompt'][:60]}", flush=True)
            continue
        if raw.get("promptVideoUrl") and not youtube_id(raw["promptVideoUrl"]):
            outcome.rejected[key] += 1
            print(f"SKIP unplayable video URL: {raw['prompt'][:60]}", flush=True)
            continue
        needs_images = bool(raw.get("promptImage")) or any(
            isinstance(o, dict) and o.get("image") for o in (raw.get("options") or [])
        )
        if needs_images:
            if not args.include_images:
                continue
            hydrated = hydrate_images(
                raw,
                api_url=api_url,
                headers=headers,
                dry_run=args.dry_run,
                stamp=stamp,
            )
            if not hydrated:
                outcome.rejected[key] += 1
                print(f"SKIP image moment (hydrate failed): {raw.get('prompt', '')[:50]}")
                continue
            moment = hydrated

        tags = set(moment.get("tags") or [])
        is_quiz = bool(tags & {"quiz", "trivia"}) or moment.get("scoringMode") == "correct_option"
        if is_quiz and not moment.get("briefId"):
            blocked = volatile_fact_issue(str(moment.get("prompt") or ""))
            if blocked:
                outcome.rejected[key] += 1
                print(f"SKIP unvalidated quiz ({blocked}): {moment.get('prompt', '')[:60]}")
                continue

        topic_issue = off_category_topic_issue(
            str(moment.get("categorySlug") or ""),
            str(moment.get("prompt") or ""),
            _option_labels(moment),
        )
        if topic_issue:
            outcome.rejected[key] += 1
            print(
                f"SKIP off-topic ({topic_issue}): {moment.get('categorySlug')} — "
                f"{str(moment.get('prompt') or '')[:60]}"
            )
            continue

        option_rows = [
            opt if isinstance(opt, dict) else {"label": str(opt), "isCorrect": False}
            for opt in (moment.get("options") or [])
        ]
        evaluation = evaluate_candidate(
            Candidate(
                prompt=str(moment.get("prompt") or ""),
                options=option_rows,
                category=str(moment.get("categorySlug") or ""),
                language=str(moment.get("contentLang") or "en"),
                content_format=moment.get("contentFormat"),
                scoring_mode=str(moment.get("scoringMode") or "none"),
                tags=list(moment.get("tags") or []),
                content_class=moment.get("contentClass"),
                source_reference=moment.get("sourceReference"),
                brief_id=moment.get("briefId"),
                concept_id=moment.get("contentConceptId"),
                concept_key=moment.get("conceptKey"),
                explanation=moment.get("explanation"),
                verification_status=moment.get("verificationStatus"),
                evidence=moment.get("evidence") if isinstance(moment.get("evidence"), list) else None,
                self_reported_score=moment.get("qualityScore"),
            )
        )
        if evaluation.outcome == "rejected":
            outcome.rejected[key] += 1
            print(
                f"SKIP quality {evaluation.outcome} ({evaluation.overall_score}: "
                f"{', '.join(evaluation.rejection_reasons) or 'review'}): "
                f"{str(moment.get('prompt') or '')[:60]}"
            )
            record_feed_rejection(
                api_url=api_url,
                headers=headers,
                category=key[0],
                language=key[1],
                prompt=str(moment.get("prompt") or ""),
                stage="quality",
                reason=(evaluation.rejection_reasons[0] if evaluation.rejection_reasons else "quality-below-threshold"),
                run_id=job_ids.get(key),
                dry_run=args.dry_run,
                payload=moment,
                details=evaluation.to_dict(),
                quality_score=evaluation.overall_score / 100,
            )
            continue
        minimum = policy_for(str(moment.get("categorySlug") or "")).min_quality
        if evaluation.overall_score / 100 < minimum:
            outcome.rejected[key] += 1
            print(f"SKIP low quality ({evaluation.overall_score}): {str(moment.get('prompt') or '')[:60]}")
            record_feed_rejection(
                api_url=api_url,
                headers=headers,
                category=key[0],
                language=key[1],
                prompt=str(moment.get("prompt") or ""),
                stage="quality",
                reason="quality-below-minimum",
                run_id=job_ids.get(key),
                dry_run=args.dry_run,
                payload=moment,
                details=evaluation.to_dict(),
                quality_score=evaluation.overall_score / 100,
            )
            continue

        submit_key = (key[1], str(moment.get("prompt") or "").strip().lower())
        if submit_key in submitted:
            print(f"SKIP already submitted {key[1]}/{key[0]}: {str(moment.get('prompt') or '')[:60]}", flush=True)
            continue
        if key in job_ids:
            moment["generationBatchId"] = job_ids[key]
        cat_id = by_slug[moment["categorySlug"]]
        staged_id = stage_moment(
            api_url=api_url,
            headers=headers,
            category_id=cat_id,
            moment=moment,
            starts=starts,
            dry_run=args.dry_run,
        )
        if staged_id == "review":
            outcome.held[key] += 1
            print(
                f"HOLD quality_review {key[1]}/{key[0]}: {str(moment.get('prompt') or '')[:60]}",
                flush=True,
            )
            continue
        if staged_id:
            submitted.add(submit_key)
            published[key] += 1
            outcome.staged.append({
                **moment,
                "_stagedId": staged_id,
                "_stagedStatus": "draft",
                "_originStatus": "draft",
            })
            history_prompts.append(published_prompt(moment))
        else:
            outcome.rejected[key] += 1

    complete_pools = {
        key
        for key, target in outcome.targets.items()
        if published[key] >= target and key not in outcome.generation_errors
    }
    incomplete = [key for key in outcome.targets if key not in complete_pools]
    if incomplete:
        detail = ", ".join(f"{lang}/{slug}" for slug, lang in incomplete)
        print(
            f"Staged {len(outcome.staged)} candidates; leaving incomplete pools unpublished: {detail}.",
            flush=True,
        )
    published_rows: list[dict[str, Any]] = []
    for key in outcome.targets:
        pool_rows = [row for row in outcome.staged if pool(row) == key]
        if key not in complete_pools:
            continue
        if not pool_rows:
            continue
        promoted = promote_staged(
            pool_rows,
            api_url=api_url,
            headers=headers,
            dry_run=args.dry_run,
        )
        if len(promoted) != len(pool_rows):
            outcome.rejected[key] += 1
            print(
                f"Promotion did not publish every staged card for {key[1]}/{key[0]}; that pool was rolled back.",
                flush=True,
            )
            continue
        published_rows.extend(promoted)
    outcome.published = published_rows


def parse_timestamp(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def ingest_topics(*, api_url: str, headers: dict[str, str], now: datetime) -> None:
    from scripts.content_gen.catalog import load_trends, trends_for

    all_trends = load_trends()
    topic_rows = [
        {
            "category": slug,
            "name": row["topic"],
            "sourceType": row.get("source") or "manual",
            "sourceReference": row.get("sourceReference"),
            "sourcePublishedAt": row.get("sourcePublishedAt"),
            "eventEndsAt": row.get("expiresAt"),
            "contentClass": row.get("contentClass") or ("trending" if row.get("source") == "rss" else None),
            "topicKey": row.get("topicKey"),
        }
        for slug in sorted(LIVE_CATEGORIES)
        for row in trends_for(slug, now=now, rows=all_trends.get(slug, []))
    ]
    for offset in range(0, len(topic_rows), 500):
        batch = topic_rows[offset:offset + 500]
        result = req("POST", f"{api_url}/v1/admin/content/topics", headers=headers, body={"topics": batch})
        if len(result.get("topics") or []) != len(batch):
            raise RuntimeError("Only part of the topic ingestion batch was acknowledged")
    print(f"Topics persisted: {len(topic_rows)}", flush=True)


def _pack_peers(api_url: str, headers: dict[str, str], pack_id: str, locale: str) -> list[dict[str, Any]]:
    items = _delivered_items(api_url, pack_id, locale)
    return items if items is not None else []


def _delivered_items(api_url: str, pack_id: str, locale: str) -> list[dict[str, Any]] | None:
    """Items the public pack serves, or None when that could not be read."""
    try:
        payload = req(
            "GET",
            f"{api_url}/v1/content/packs/{pack_id}?locale={locale}",
            headers={"Accept": "application/json"},
        )
    except Exception as exc:  # noqa: BLE001 — duplicate checks still run against items accepted in this job
        # An empty pack is served as 404.
        return [] if " -> 404: " in str(exc) else None
    items = payload.get("items") if isinstance(payload, dict) else None
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else None


MAX_GAME_GENERATION_REJECTIONS = 6


def _record_game_rejection(metrics: Any, candidate: Any, *, api_url: str, headers: dict[str, str], stage: str) -> bool:
    from app.modules.content.game_metrics import classify_reason, primary_reason

    try:
        req(
            "POST",
            f"{api_url}/v1/admin/content/rejections",
            headers=headers,
            body={
                "generationBatchId": metrics.run_id,
                "category": f"game:{metrics.pack_id}",
                "language": metrics.locale,
                "prompt": (candidate.label or candidate.item_id or "")[:300],
                "stage": stage,
                "reason": ", ".join(candidate.reasons)[:500],
                "details": {
                    "category": classify_reason(primary_reason(candidate.reasons)),
                    "reasons": candidate.reasons,
                    "packId": metrics.pack_id,
                    "locale": metrics.locale,
                    "itemId": candidate.item_id,
                    "candidate": candidate.key,
                    "refreshId": metrics.refresh_id,
                },
            },
        )
    except Exception as exc:  # noqa: BLE001 — the run record keeps the same reasons
        print(f"WARN game rejection record {metrics.run_id}: {exc}", flush=True)
        return False
    return True


def _server_reasons(item_id: str, errors: list[Any]) -> list[str]:
    """Validation errors the API reported for one item."""
    prefix = f"{item_id}: "
    return [part.strip() for e in errors if str(e).startswith(prefix) for part in str(e)[len(prefix):].split(", ")]


def _settle_delivery(metrics: Any, sent: list[tuple[Any, dict[str, Any]]], delivered: set[str] | None,
                     errors: list[Any], outcomes: dict[str, dict[str, Any]]) -> list[tuple[Any, dict[str, Any]]]:
    """Give every submitted candidate its final outcome and return the published ones."""
    published = []
    for candidate, item in sent:
        item_id = str(item["id"])
        stored = outcomes.get(item_id) or {}
        refused = _server_reasons(item_id, errors)
        if delivered is not None and item_id in delivered:
            metrics.settle(candidate, "published", stage="publication")
            published.append((candidate, item))
        elif refused:
            metrics.reject(candidate, "publication", *refused)
        elif stored.get("status") == "draft":
            metrics.settle(candidate, "held", stage="publication", reasons=[stored.get("reason") or "held-as-draft"])
        elif stored.get("reason"):
            metrics.reject(candidate, "publication", stored["reason"])
        elif delivered is None:
            metrics.settle(candidate, "failed", stage="publication", reasons=["delivery-check-failed"])
        else:
            unattributed = [str(e) for e in errors if str(e).startswith("item: ")]
            metrics.reject(candidate, "publication", *(unattributed or ["not-delivered"]))
    return published


def _finish_game_run(metrics: Any, status: str, notes: str, *, api_url: str, headers: dict[str, str],
                     model_calls: int, spent: list[Any]) -> None:
    counts = metrics.counts()
    extra: dict[str, Any] = {}
    body: dict[str, Any] = {
        "status": status,
        "published": counts["published"],
        "rejected": counts["rejected"],
        "candidates": counts["generated"],
        "modelCalls": model_calls,
        "notes": notes.replace(" metrics=", " metrics:")[:500],
    }
    if spent:
        body["estimatedCostUsd"] = round(sum(c.cost_usd for c in spent), 6)
        extra["tokens"] = sum(c.input_tokens + c.output_tokens for c in spent)
    body["metrics"] = metrics.stored(extra)
    for attempt in range(2):
        try:
            # Finishing overwrites the same record, so repeating it is safe.
            req("POST", f"{api_url}/v1/admin/content/generation-runs/{metrics.run_id}/finish", headers=headers, body=body)
            return
        except Exception as exc:  # noqa: BLE001
            if attempt or re.search(r" -> 4\d\d: ", str(exc)):
                raise
            time.sleep(1)


def replenish_game_jobs(
    args: argparse.Namespace, *, api_url: str, headers: dict[str, str], outcome: RefreshOutcome
) -> None:
    from app.modules.content.game_metrics import GameMetrics
    from app.modules.content.game_replenish import gate_game_candidate
    from scripts.content_gen.game_generate import generate_game_candidates

    if args.dry_run:
        print("Game replenishment skipped in dry run.", flush=True)
        return
    if outcome.pipeline not in PIPELINES:
        raise PipelineError("Mini-game replenishment requires a selected generation pipeline")
    try:
        plan = req("POST", f"{api_url}/v1/admin/content/game-replenishment-plan", headers=headers, body={})
    except Exception as exc:  # noqa: BLE001
        outcome.errors.append(f"Game replenishment plan: {exc}")
        return
    jobs = plan.get("jobs") if isinstance(plan, dict) else None
    if not isinstance(jobs, list):
        outcome.errors.append("Game replenishment plan did not return jobs")
        return
    if not jobs:
        print("Game inventory healthy or cooling down; no mini-game model calls.", flush=True)
        return

    def ledger_for(job: dict[str, Any]) -> GameMetrics:
        return GameMetrics(run_id=str(job.get("runId") or ""), pack_id=str(job.get("packId") or ""),
                           locale=str(job.get("locale") or ""), needed=int(job.get("needed") or 0),
                           refresh_id=outcome.refresh_id)

    planned_pipeline = (plan.get("budget") or {}).get("pipeline") if isinstance(plan.get("budget"), dict) else None
    blocked = None
    if planned_pipeline and planned_pipeline != outcome.pipeline:
        blocked = f"Game plan uses pipeline {planned_pipeline}, expected {outcome.pipeline}"
    elif not os.environ.get("OPENAI_API_KEY", "").strip():
        blocked = "OPENAI_API_KEY is not set"
    if blocked:
        for job in jobs:
            metrics = ledger_for(job)
            metrics.error(f"aborted: {blocked}")
            outcome.games.append({**metrics.to_dict(), "status": "failed"})
            if isinstance(job.get("runId"), str):
                try:
                    _finish_game_run(metrics, "failed", blocked, api_url=api_url, headers=headers, model_calls=0, spent=[])
                except Exception as exc:  # noqa: BLE001
                    outcome.errors.append(f"Game replenishment finish {metrics.locale}/{metrics.pack_id}: {exc}")
        outcome.errors.append(f"Game replenishment: {blocked}")
        return

    grounded_games = ledger = None
    empty_jobs: list[str] = []
    if outcome.pipeline == GROUNDED_PIPELINE:
        from scripts.content_gen import game_grounded as grounded_games

        ledger = grounded_games.game_ledger(plan.get("budget"))
    for job in jobs:
        metrics = ledger_for(job)
        pack_id, locale, run_id, needed = metrics.pack_id, metrics.locale, metrics.run_id, metrics.needed
        batches = job.get("batches") if isinstance(job.get("batches"), list) else []
        use_sources = grounded_games is not None and pack_id in grounded_games.PACKS
        metrics.generator = "grounded" if use_sources else "open"
        pool_key = f"game:{pack_id}:{locale}"
        model_calls = 0
        cause = ""
        sent: list[tuple[Any, dict[str, Any]]] = []
        server_rejected: list[Any] = []
        stored: dict[str, dict[str, Any]] = {}

        def spent_calls() -> list[Any]:
            return [c for c in ledger.records if c.pool == pool_key] if use_sources else []

        def delivered_ids() -> set[str] | None:
            items = _delivered_items(api_url, pack_id, locale)
            return None if items is None else {str(item.get("id")) for item in items}

        try:
            peers = _pack_peers(api_url, headers, pack_id, locale)
            other_locale = "hi-IN" if locale == "en-IN" else "en-IN"
            peers.extend(_pack_peers(api_url, headers, pack_id, other_locale))
            answers = [str(item.get("answer") or "") for item in peers if item.get("locale") == locale]
            for batch in batches[:1] if ledger is not None else batches:
                published = metrics.counts()["published"]
                if published >= needed:
                    break
                want = min(int(batch), needed - published)
                metrics.start_batch()
                sent, server_rejected, stored = [], [], {}
                if use_sources:
                    candidates, dropped = grounded_games.generate(pack_id, locale, want, peers, ledger, metrics=metrics)
                    model_calls = len(spent_calls())
                    cause = next((d for d in dropped if d.startswith(("model-failed", "sources-unavailable", "no-new-subjects"))
                                  or d.endswith(("-limit", "-exhausted"))), cause)
                    if dropped:
                        print(f"Game replenishment {locale}/{pack_id} dropped: {', '.join(dropped)}", flush=True)
                    # The run record keeps every reason; a sample also goes to the rejection log.
                    for candidate in [c for c in metrics.candidates.values() if c.outcome == "rejected"][:MAX_GAME_GENERATION_REJECTIONS]:
                        if not _record_game_rejection(metrics, candidate, api_url=api_url, headers=headers, stage="game-generation"):
                            break
                    tracked = metrics.open_candidates()
                else:
                    model_calls += 1
                    try:
                        candidates = generate_game_candidates(pack_id, locale, want, answers)
                    except Exception as exc:
                        metrics.error(f"model-failed: {type(exc).__name__}: {exc}")
                        raise
                    tracked = [metrics.add(str(raw.get("answer") or raw.get("id") or ""), raw.get("id")) for raw in candidates]
                    for _ in range(getattr(candidates, "malformed", 0)):
                        candidate = metrics.add()
                        metrics.reject(candidate, "build", "malformed-candidate")
                        _record_game_rejection(metrics, candidate, api_url=api_url, headers=headers, stage="game-generation")
                    for _ in range(getattr(candidates, "surplus", 0)):
                        metrics.settle(metrics.add(), "surplus", stage="selection")
                accepted: list[tuple[Any, dict[str, Any]]] = []
                for candidate, raw in zip(tracked, candidates, strict=True):
                    item, reasons = gate_game_candidate(raw, [*peers, *(row for _, row in accepted)])
                    if item is None:
                        metrics.reject(candidate, "game-gate", *reasons)
                        _record_game_rejection(metrics, candidate, api_url=api_url, headers=headers, stage="game-gate")
                        continue
                    candidate.validated, candidate.item_id = True, item.get("id")
                    accepted.append((candidate, item))
                if not accepted:
                    continue
                # The API re-reads every cited source, so send sourced items a few at a time.
                step = 3 if use_sources else len(accepted)
                for start in range(0, len(accepted), step):
                    chunk = accepted[start:start + step]
                    sent.extend(chunk)  # A timed-out write may still have been stored.
                    result = req(
                        "POST",
                        f"{api_url}/v1/admin/content/items",
                        headers=headers,
                        body={"items": [row for _, row in chunk], "partial": True, "reportOutcomes": True},
                    )
                    server_rejected += result.get("rejected") or []
                    stored.update({str(o.get("id")): o for o in result.get("outcomes") or [] if isinstance(o, dict)})
                delivered = delivered_ids()
                for _, item in _settle_delivery(metrics, sent, delivered, server_rejected, stored):
                    peers.append(item)
                    answers.append(str(item.get("answer") or ""))
                for candidate, _ in sent:
                    if candidate.outcome == "rejected":
                        _record_game_rejection(metrics, candidate, api_url=api_url, headers=headers, stage="publication")
                sent = []
                if delivered is None:
                    raise RuntimeError("delivery-check-failed: could not read the pack after publishing")
            counts = metrics.counts()
            published = counts["published"]
            status = "published" if published else "failed"
            if published and published < needed:
                status = "partial"
            notes = (f"available_before={job.get('available')} " + " ".join(f"{k}={v}" for k, v in counts.items())
                     + (f" error={cause}" if cause else ""))
        except Exception as exc:  # noqa: BLE001 — one game must not stop the others
            failure = f"{type(exc).__name__}: {exc}"
            outcome.errors.append(f"Game replenishment {locale}/{pack_id}: {failure}")
            if str(exc).startswith("delivery-check-failed"):
                metrics.error(str(exc))
            elif not (metrics.errors and metrics.errors[-1]["reason"].startswith("model-failed") and not metrics.candidates):
                metrics.error(f"aborted: {failure}")
            if sent:
                # Count whatever an interrupted write actually published.
                delivered = delivered_ids() or set()
                _settle_delivery(metrics, [pair for pair in sent if str(pair[1]["id"]) in delivered
                                           or _server_reasons(str(pair[1]["id"]), server_rejected)
                                           or (stored.get(str(pair[1]["id"])) or {}).get("status") == "draft"],
                                 delivered, server_rejected, stored)
                metrics.abandon(f"publish-failed: {failure}", stage="publication")
            metrics.abandon(f"aborted: {failure}")
            if use_sources:
                model_calls = len(spent_calls())
            status, notes, published = "failed", failure, metrics.counts()["published"]
            counts = metrics.counts()
            try:
                _finish_game_run(metrics, status, notes, api_url=api_url, headers=headers,
                                 model_calls=model_calls, spent=spent_calls())
            except Exception as finish_exc:  # noqa: BLE001
                outcome.errors.append(f"Game replenishment finish {locale}/{pack_id}: {finish_exc}")
            outcome.games.append({**metrics.to_dict(), "status": status, "modelCalls": model_calls})
            print(f"Game metrics run={run_id} {locale}/{pack_id} status=failed "
                  + " ".join(f"{k}={v}" for k, v in counts.items()) + f" error={failure}", flush=True)
            continue
        try:
            _finish_game_run(metrics, status, notes, api_url=api_url, headers=headers,
                             model_calls=model_calls, spent=spent_calls())
        except Exception as exc:  # noqa: BLE001
            outcome.errors.append(f"Game replenishment finish {locale}/{pack_id}: {type(exc).__name__}: {exc}")
            metrics.error(f"finish-failed: {exc}")
        outcome.games.append({**metrics.to_dict(), "status": status, "modelCalls": model_calls})
        print(f"Game replenishment {locale}/{pack_id}: published {published}/{needed}", flush=True)
        print(f"Game metrics run={run_id} {locale}/{pack_id} status={status} "
              + " ".join(f"{k}={v}" for k, v in counts.items()), flush=True)
        if published == 0:
            message = f"Game replenishment {locale}/{pack_id}: no approved questions published" + (f" ({cause})" if cause else "")
            if ledger is not None and job.get("reason") == "below-target":
                # The pack is still playable; the failed run record keeps this visible.
                print(f"WARN {message}", flush=True)
                empty_jobs.append(message)
            else:
                outcome.errors.append(message)
    if len(empty_jobs) > 1 and len(empty_jobs) == len(jobs):
        # Every pack failing at once points at the provider or the sources.
        outcome.errors.append(f"Game replenishment: none of {len(jobs)} jobs published")


def refresh_games(
    args: argparse.Namespace, *, api_url: str, headers: dict[str, str], outcome: RefreshOutcome
) -> None:
    from app.modules.content.game_inventory import items_to_add, replenishment_needed
    from app.modules.content.reference_packs import ensure_reference_packs
    from scripts.content_gen.game_reserve import prepared_reserve_items
    from scripts.content_gen.game_trends import live_choice_items

    try:
        report = req("GET", f"{api_url}/v1/admin/content/game-inventory", headers=headers)
    except Exception as exc:  # noqa: BLE001 — inventory must be visible before any pack write
        outcome.errors.append(f"Game inventory: {exc}")
        report = {"packs": {}}

    try:
        catalog = ensure_reference_packs()
        missing = items_to_add(report, catalog)
        if missing and not args.dry_run:
            result = req(
                "POST",
                f"{api_url}/v1/admin/content/items",
                headers=headers,
                body={"items": missing, "partial": True},
            )
            if result.get("upserted") != len(missing) or result.get("rejected"):
                outcome.errors.append(
                    f"Reference packs published {result.get('upserted')}/{len(missing)}: {result.get('rejected')}"
                )
            else:
                print(f"Reference packs added: {len(missing)} items", flush=True)
        else:
            print(f"Reference packs missing from inventory: {len(missing)}", flush=True)
    except Exception as exc:  # noqa: BLE001
        outcome.errors.append(f"Reference packs: {exc}")

    publishers = []
    live_needed = any(
        replenishment_needed(report, "choice_pair", locale) for locale in ("en-IN", "hi-IN")
    )
    reserve_needed = any(
        replenishment_needed(report, pack, locale)
        for pack in ("emoji_cricket", "emoji_football", "emoji_mythology")
        for locale in ("en-IN", "hi-IN")
    )
    if live_needed:
        publishers.append(("Live game pairs", lambda: (live_choice_items(), [])))
    else:
        print("Live game pairs skipped: choice inventory is sufficient", flush=True)
    if reserve_needed:
        publishers.append(("Game reserve", prepared_reserve_items))
    else:
        print("Game reserve skipped: emoji inventory is sufficient", flush=True)

    for name, prepare in publishers:
        try:
            items, rejected = prepare()
            if rejected:
                outcome.errors.extend(f"{name}: {reason}" for reason in rejected)
            if not items or args.dry_run:
                print(f"{name} prepared: {len(items)} items", flush=True)
                continue
            result = req(
                "POST",
                f"{api_url}/v1/admin/content/items",
                headers=headers,
                body={"items": items, "partial": True},
            )
            server_rejected = result["rejected"]
            if result.get("upserted") != len(items) or server_rejected != []:
                outcome.errors.append(
                    f"{name} published {result.get('upserted')}/{len(items)}: {server_rejected}"
                )
            else:
                print(f"{name} published: {len(items)} items", flush=True)
        except Exception as exc:  # noqa: BLE001 — attempted independently of the feed
            outcome.errors.append(f"{name}: {exc}")

    gaps = report.get("deliveryGaps") if isinstance(report, dict) else None
    if gaps:
        outcome.errors.append(f"Game delivery gaps: {gaps}")

    replenish_game_jobs(args, api_url=api_url, headers=headers, outcome=outcome)
    try:
        verified = req("GET", f"{api_url}/v1/admin/content/game-inventory", headers=headers)
        low = [
            f"{row.get('locale')}/{row.get('packId')}"
            for row in verified.get("shortages") or []
            if isinstance(row, dict) and row.get("health") in {"below_minimum", "undeliverable"}
        ]
        print(f"Game inventory verification: {len(low)} pools still below minimum", flush=True)
    except Exception as exc:  # noqa: BLE001
        outcome.errors.append(f"Game inventory verification: {exc}")


if __name__ == "__main__":
    raise SystemExit(main())
