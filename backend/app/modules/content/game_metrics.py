"""Accounting and diagnosis for mini-game generation.

Every generated candidate is tracked once and ends in exactly one outcome, so
counts derived from the ledger stay consistent across retries and partial failures:

    generated = published + rejected + held + surplus + failed

`validated` overlaps those outcomes: it counts candidates that passed every
local check applied to them. `surplus` candidates passed the generator's checks
but exceeded the requested count. `failed` candidates were left undecided by an
infrastructure error.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from dataclasses import dataclass, field
from typing import Any

METRICS_VERSION = 1
OUTCOMES = ("published", "rejected", "held", "surplus", "failed")
COUNT_NAMES = ("generated", "validated", *OUTCOMES)
# Stored run notes are cut at 8000 characters, which would corrupt the JSON.
MAX_STORED_CHARS = 6500

SOURCE_UNAVAILABLE = "source-unavailable"
OUTDATED_RULE = "outdated-verification-rule"
DUPLICATE = "duplicate"
QUALITY = "quality"
VERIFICATION = "verification"
FORMAT = "format"
BUDGET = "budget"
MODEL = "model"
SUPPLY = "supply"
PUBLICATION = "publication"
CATEGORIES = (SOURCE_UNAVAILABLE, OUTDATED_RULE, DUPLICATE, QUALITY, VERIFICATION, FORMAT, BUDGET, MODEL, SUPPLY, PUBLICATION)

_STATUS_PREFIX = re.compile(r"^(review_required|rejected|pending_verification|verified):")
_BUDGET = re.compile(r"(budget-exhausted|^(runtime|cost|retry)-limit)")
_QUALITY = {
    "weak-hint", "unsuitable-hint", "hint-reveals-answer", "hint-language", "hint-length", "implausible-hindi-name",
    "weak-choice-prompt", "meaningless-poll", "unrelated-comparison", "category-format-restriction",
    "poor-language-quality", "ambiguous-alias", "unplayable", "verifier-distinctive", "verifier-fair",
    "verifier-translationOk",
}
_VERIFICATION = re.compile(
    r"evidence|verif|unknown-fact|unreliable-source|reference|truth-label|flag-answer-mismatch|answer-alias"
)


def classify_reason(reason: str) -> str:
    """Group one exact rejection or failure reason into a reporting category."""
    text = str(reason or "").strip()
    code = _STATUS_PREFIX.sub("", text)
    if code in {"source-unavailable", "sources-unavailable"} or code.startswith("reference-pack-unavailable"):
        return SOURCE_UNAVAILABLE
    if code.startswith(OUTDATED_RULE):
        return OUTDATED_RULE
    if "duplicate" in code:
        return DUPLICATE
    if _BUDGET.search(code):
        return BUDGET
    if code.startswith(("model-failed", "provider-")):
        return MODEL
    if code == "no-new-subjects":
        return SUPPLY
    if code.startswith(("not-delivered", "delivery-", "publish-", "aborted", "interrupted")):
        return PUBLICATION
    if code in _QUALITY:
        return QUALITY
    if _VERIFICATION.search(code) or code != text:
        return VERIFICATION
    return FORMAT


def primary_reason(reasons: list[str]) -> str:
    """The reason that best explains a candidate with several problems."""
    for category in (DUPLICATE, SOURCE_UNAVAILABLE, OUTDATED_RULE):
        for reason in reasons:
            if classify_reason(reason) == category:
                return reason
    return reasons[0] if reasons else "unspecified"


def language_of(locale: str) -> str:
    return "hi" if str(locale).lower().startswith("hi") else "en"


@dataclass
class Candidate:
    key: str
    label: str = ""
    item_id: str | None = None
    validated: bool = False
    outcome: str = ""
    stage: str = ""
    reasons: list[str] = field(default_factory=list)


class GameMetrics:
    """Per-job ledger. Each candidate is counted once however often it is touched."""

    def __init__(self, *, run_id: str, pack_id: str, locale: str, needed: int = 0, refresh_id: str | None = None,
                 generator: str = "") -> None:
        self.run_id, self.pack_id, self.locale = run_id, pack_id, locale
        self.needed, self.refresh_id, self.generator = needed, refresh_id, generator
        self.candidates: dict[str, Candidate] = {}
        self.errors: list[dict[str, str]] = []
        self.batches = 0
        self.retries = 0
        self._batch = 0

    def start_batch(self) -> None:
        self.batches += 1
        self._batch = 0

    def add(self, label: str = "", item_id: str | None = None) -> Candidate:
        key = f"{self.batches}.{self._batch}"
        self._batch += 1
        candidate = Candidate(key, str(label or "")[:120], item_id)
        self.candidates[key] = candidate
        return candidate

    def settle(self, candidate: Candidate, outcome: str, *, stage: str = "", reasons: list[str] | None = None) -> None:
        if outcome not in OUTCOMES:
            raise ValueError(f"Unknown outcome {outcome}")
        if candidate.outcome:
            return  # The first final outcome stands.
        candidate.outcome, candidate.stage = outcome, stage
        candidate.reasons = [str(r)[:300] for r in reasons or []]

    def reject(self, candidate: Candidate, stage: str, *reasons: str) -> None:
        self.settle(candidate, "rejected", stage=stage, reasons=list(reasons) or ["unspecified"])

    def error(self, reason: str) -> None:
        """A job-level problem that is not itself a candidate."""
        self.errors.append({"reason": str(reason)[:300], "category": classify_reason(reason)})

    def open_candidates(self) -> list[Candidate]:
        return [c for c in self.candidates.values() if not c.outcome]

    def abandon(self, reason: str, *, stage: str = "aborted") -> None:
        for candidate in self.open_candidates():
            self.settle(candidate, "failed", stage=stage, reasons=[reason])

    def counts(self) -> dict[str, int]:
        tally = Counter(c.outcome or "failed" for c in self.candidates.values())
        return {"generated": len(self.candidates), "validated": sum(c.validated for c in self.candidates.values()),
                **{name: tally[name] for name in OUTCOMES}}

    def _rows(self, *outcomes: str) -> list[dict[str, Any]]:
        return [
            {"candidate": c.key, "itemId": c.item_id, "label": c.label, "outcome": c.outcome, "stage": c.stage,
             "category": classify_reason(primary_reason(c.reasons)), "reasons": list(c.reasons)}
            for c in self.candidates.values() if c.outcome in outcomes
        ]

    def to_dict(self) -> dict[str, Any]:
        reasons: Counter[str] = Counter()
        categories: Counter[str] = Counter()
        for c in self.candidates.values():
            if c.outcome == "rejected":
                reasons.update(c.reasons)
                categories[classify_reason(primary_reason(c.reasons))] += 1
        return {
            "version": METRICS_VERSION, "runId": self.run_id, "refreshId": self.refresh_id, "packId": self.pack_id,
            "locale": self.locale, "language": language_of(self.locale), "generator": self.generator,
            "needed": self.needed, "batches": self.batches, "retries": self.retries, "counts": self.counts(),
            "rejectionReasons": dict(reasons.most_common()), "rejectionCategories": dict(categories.most_common()),
            "rejections": self._rows("rejected"), "holds": self._rows("held"), "failures": self._rows("failed"),
            "errors": list(self.errors),
            "publishedIds": [c.item_id for c in self.candidates.values() if c.outcome == "published"],
        }

    def stored(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        """A bounded copy for the run record. Totals are always kept in full."""
        data = {**(extra or {}), **self.to_dict()}
        for name in ("rejections", "failures", "holds", "publishedIds"):
            while data[name] and len(json.dumps(data, separators=(",", ":"))) > MAX_STORED_CHARS:
                data[name] = data[name][: len(data[name]) // 2]
                data["detailsTruncated"] = True
        if len(json.dumps(data, separators=(",", ":"))) > MAX_STORED_CHARS:
            data["rejectionReasons"] = {k[:80]: v for k, v in list(data["rejectionReasons"].items())[:20]}
            data["errors"] = data["errors"][:3]
            data["detailsTruncated"] = True
        return data


def summarize(jobs: list[dict[str, Any]]) -> dict[str, Any]:
    """Totals over several job ledgers. A job reported twice is counted once."""
    unique = {str(job.get("runId")): job for job in jobs}
    counts: Counter[str] = Counter({name: 0 for name in COUNT_NAMES})
    reasons: Counter[str] = Counter()
    categories: Counter[str] = Counter()
    by_language: dict[str, Counter[str]] = {}
    for job in unique.values():
        values = {k: int(v) for k, v in (job.get("counts") or {}).items() if k in COUNT_NAMES}
        counts.update(values)
        by_language.setdefault(str(job.get("language") or language_of(job.get("locale") or "")), Counter()).update(values)
        reasons.update(job.get("rejectionReasons") or {})
        categories.update(job.get("rejectionCategories") or {})
    return {"jobs": len(unique), "counts": dict(counts), "byLanguage": {k: dict(v) for k, v in sorted(by_language.items())},
            "rejectionReasons": dict(reasons.most_common()), "rejectionCategories": dict(categories.most_common())}


def diagnose_hidden_item(item: dict[str, Any], peers: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Explain why an approved stored item is not delivered. Reads only; never fetches sources."""
    from app.modules.content.quality import evaluate_game_item
    from app.modules.content.verification import (
        PENDING,
        REJECTED,
        RULE_VERSION,
        VERIFIED,
        verify_game_item,
    )

    source = item.get("source") if isinstance(item.get("source"), dict) else {}
    stored = source.get("verification") if isinstance(source.get("verification"), dict) else {}
    stored_status, stored_reason = stored.get("status"), str(stored.get("reason") or "")
    stored_rule = stored.get("ruleVersion")
    decision = verify_game_item(item, peers=peers, fetch=lambda url: None)
    quality = evaluate_game_item(item)
    status = decision.status

    if quality:
        reason = ",".join(quality)
    elif decision.status == REJECTED:
        reason = decision.reason or decision.status
    elif stored_status == REJECTED:
        status, reason = REJECTED, stored_reason or REJECTED
    elif decision.reason == "source-unavailable":
        # The offline check never contacts sources, so this only means the
        # stored verification decides. Report what that record says.
        status = str(stored_status or PENDING)
        if stored_status == VERIFIED and stored.get("method") == "retrieved-source-evidence":
            if stored_rule != RULE_VERSION:
                reason = OUTDATED_RULE
            else:
                reason = "stored-verification-missing-evidence"
        elif stored_status == VERIFIED:
            reason = f"stored-verification-method-unsupported:{stored.get('method') or 'unknown'}"
        elif stored:
            reason = stored_reason or "unverified"
        else:
            reason = "missing-stored-verification"
    elif decision.publishable and stored:
        status, reason = str(stored_status or decision.status), stored_reason or "unverified"
    else:
        reason = decision.reason or decision.status

    category = QUALITY if quality else classify_reason(reason)
    if category == FORMAT and status != REJECTED:
        category = VERIFICATION
    return {"status": status, "reason": reason, "category": category,
            "storedRuleVersion": stored_rule, "currentRuleVersion": RULE_VERSION}
