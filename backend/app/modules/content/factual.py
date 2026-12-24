"""Deterministic checks for factual quiz cards before they can reach the feed.

These checks do not depend on a language model. A model verifier previously
accepted the Thums Up tagline as a Kumkum Bhagya dialogue, so publication,
going live, direct seeding, and feed loading all apply these checks.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from typing import Any

_ANAGRAM = re.compile(
    r"(?i)(?:anagram|unscramble|rearrange|अक्षर जोड़कर|अक्षरों को)[^:：]*[:：]\s*([A-Za-z\u0900-\u097F][A-Za-z\u0900-\u097F\s]*?)\s*[?？।.]*\s*$"
)
_BLANK = re.compile(
    r"(?i)(?:fill in the blanks?|complete the word|खाली जगह भर(?:ो|ें)?)\s*[:：]\s*((?:[A-Za-z\u0900-\u097F_]\s*)*[A-Za-z\u0900-\u097F_])"
)
_ANAGRAM_INLINE = re.compile(
    r"(?i)(?:anagram|unscramble|rearrange)\s+(?:these\s+letters\s+)?(?:to\s+make\s+[^:]{0,40}?\s+)?([A-Za-z]{3,})\b"
)
_DIVIDE_HALF = re.compile(r"(?i)divide\s+(\d+(?:\.\d+)?)\s+by\s+half(?:\s+and\s+add\s+(\d+(?:\.\d+)?))?")
_DOZEN_EAT = re.compile(
    r"(?i)(?:a|one)\s+dozen\s+\w+.*?\b(?:eat|ate|eaten|remove|lose)\s+(\d+).*?\b(?:left|remain)"
)
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")

# Lines whose source is known and is not the work named by a wrong answer.
_KNOWN_SOURCES: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(r"(?i)aaj\s+kuch\s+to+fa+ni\s+karte\s+hai|आज\s+कुछ\s+तूफ़?ानी\s+करते\s+हैं"),
        "thums up",
        "incorrect-factual-claim",
    ),
    (
        re.compile(r"(?i)don'?t\s+mess\s+with\s+my\s+love"),
        "m2m",
        "incorrect-factual-claim",
    ),
)

_EQUIVALENT_OPTIONS = (
    frozenset({"व्यास", "वेदव्यास"}),
    frozenset({"vyasa", "vedavyasa", "vyas", "ved vyas"}),
)

_RIDDLE_MULTI = (
    (
        re.compile(r"(?i)what has teeth but (?:cannot|can't|can not) bite"),
        frozenset({"comb", "saw"}),
    ),
)

_CONTEXTLESS = (
    re.compile(r"(?i)^\s*bookings opened on which day\?"),
    re.compile(r"^\s*भारत ने किस देश को हराया\?\s*$"),
    re.compile(r"किस फिल्म ने बेस्ट डेब्यू अवार्ड जीता था"),
)


def _norm(text: str) -> str:
    return " ".join((text or "").strip().lower().split())


def _label(option: Any) -> str:
    if isinstance(option, dict):
        return str(option.get("label") or "").strip()
    return str(getattr(option, "label", "") or "").strip()


def _correct(option: Any) -> bool:
    if isinstance(option, dict):
        if "isCorrect" in option:
            return bool(option.get("isCorrect"))
        return bool(option.get("correct"))
    return bool(getattr(option, "is_correct", False))


def _marked(options: list[Any]) -> list[str]:
    return [_label(opt) for opt in options if _correct(opt)]


def _number(text: str) -> float | None:
    match = _NUMBER.search((text or "").replace(",", ""))
    if not match:
        return None
    return float(match.group(0))


def _letters(text: str) -> Counter[str]:
    normalized = unicodedata.normalize("NFC", text.lower())
    return Counter(ch for ch in normalized if ch.isalpha() or unicodedata.category(ch).startswith("M"))


def factual_issue(prompt: str, options: list[Any], *, knowledge: bool = True) -> str | None:
    """Return a rejection reason when a scored card has a detectable factual problem."""
    if not knowledge:
        return None
    prompt = prompt or ""
    labels = [_label(opt) for opt in options]
    marked = _marked(options)
    lowered_prompt = _norm(prompt)

    for pattern, source, reason in _KNOWN_SOURCES:
        if not pattern.search(prompt):
            continue
        if len(marked) == 1 and source in _norm(marked[0]):
            continue
        # The line belongs to a known source. Asking which serial, film, or song
        # contains it, with that source absent from the correct option, is wrong.
        return reason

    if "most goals in a single premier league season" in lowered_prompt and marked:
        if _norm(marked[0]) != "erling haaland":
            return "incorrect-factual-claim"

    if "दिलवाले दुल्हनिया ले जाएंगे" in prompt and "गाना" in prompt and marked:
        ddlj_songs = {
            "तुझे देखा तो",
            "रुक जा ओ दिल दीवाने",
            "मेहंदी लगा के रखना",
            "मेरे ख्वाबों में जो आएं",
            "मेरे ख्वाबों में",
            "ज़रा सा झूम लूँ मैं",
            "घर आजा परदेसी",
            "हो गया है तुझको तो प्यार सजना",
        }
        if marked[0] not in ddlj_songs:
            return "incorrect-factual-claim"

    if "मोहं बट्टे" in prompt or ("मोहब्बतें" in prompt and "गायक" in prompt):
        if any("कुमार सानू" in label or "अल्का याग्निक" in label for label in marked):
            return "incorrect-factual-claim"

    if "तुम्हारी आंखों में क्या है" in prompt or "तुम्हारी आँखों में क्या है" in prompt:
        return "incorrect-factual-claim"

    if "विश्व कप में सबसे ज्यादा गोल" in prompt and any("मीरा भीडिया" in label for label in marked):
        return "incorrect-factual-claim"

    anagram = _ANAGRAM.search(prompt) or _ANAGRAM_INLINE.search(prompt)
    if anagram and len(marked) == 1 and anagram.group(1).strip().lower() not in {"these", "letters"}:
        if _letters(anagram.group(1)) != _letters(marked[0]):
            return "broken-puzzle"
        matches = sum(1 for label in labels if label and _letters(label) == _letters(anagram.group(1)))
        if matches > 1:
            return "multiple-solutions"

    blank = _BLANK.search(prompt)
    if blank and "_" in blank.group(1):
        pattern = re.sub(r"\s+", "", blank.group(1))
        regex = re.compile("^" + "".join("[A-Za-z\\u0900-\\u097F]" if ch == "_" else re.escape(ch) for ch in pattern) + "$", re.I)
        fitting = [label for label in labels if regex.fullmatch(label.strip())]
        if len(fitting) > 1:
            return "multiple-solutions"
        if len(marked) == 1 and not regex.fullmatch(marked[0]):
            return "broken-puzzle"

    half = _DIVIDE_HALF.search(prompt)
    if half and len(marked) == 1:
        expected = float(half.group(1)) / 0.5
        if half.group(2):
            expected += float(half.group(2))
        marked_value = _number(marked[0])
        if marked_value is None or abs(marked_value - expected) > 1e-6:
            return "incorrect-answer"

    dozen = _DOZEN_EAT.search(prompt)
    if dozen and len(marked) == 1:
        expected = 12 - float(dozen.group(1))
        marked_value = _number(marked[0])
        if marked_value is None or abs(marked_value - expected) > 1e-6:
            return "incorrect-answer"

    normalized = {_norm(label) for label in labels if label}
    for group in _EQUIVALENT_OPTIONS:
        if len(normalized & group) > 1:
            return "multiple-correct-answers"

    for pattern, answers in _RIDDLE_MULTI:
        if pattern.search(prompt) and len(normalized & answers) > 1:
            return "multiple-correct-answers"

    if any(pattern.search(prompt) for pattern in _CONTEXTLESS):
        return "ambiguous-question"

    if re.search(r"(?i)traditional way to serve lassi", prompt):
        return "ambiguous-question"
    if re.search(r"(?i)which dish is traditionally served at weddings in india", prompt):
        return "ambiguous-question"
    if re.search(r"(?i)which member of exo is known for his powerful vocals", prompt):
        return "ambiguous-question"
    if re.search(r"(?i)which k-pop group is known for their 'concepts'", prompt):
        return "ambiguous-question"

    return None
