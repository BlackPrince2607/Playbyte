"""Independent quality evaluation for generated feed cards and game content.

The generation model's self-reported qualityScore is ignored. Scores use structural,
language, factual, format, and originality checks that run separately from generation.
"""

from __future__ import annotations

import ast
import re
from dataclasses import asdict, dataclass, field
from functools import lru_cache
from typing import Any

from app.modules.content.duplicates import PublishedPrompt, token_similarity
from app.modules.content.duplicates import cached_hash as normalized_hash
from app.modules.content.lifecycle import normalize_text

DEFAULT_WEIGHTS = {
    "factual_accuracy": 0.25,
    "relevance_freshness": 0.20,
    "engagement": 0.20,
    "language_quality": 0.20,
    "originality": 0.15,
}
DEFAULT_APPROVE = 90.0
DEFAULT_REVIEW = 75.0

QUIZ_ONLY = frozenset({"word-puzzles", "math-puzzles", "maths"})
KNOWLEDGE = frozenset({"trivia", "quiz"})
OPINION = frozenset({"poll", "this_or_that", "this-or-that"})

_DEVANAGARI = re.compile(r"[\u0900-\u097F]")
_LATIN_WORD = re.compile(r"[A-Za-z]{4,}")
_LAZY_POLL = re.compile(
    r"(?i)^\s*("
    r"who\s+is\s+your\s+favou?rite\b|"
    r"who'?s\s+your\s+favou?rite\b|"
    r"what\s+is\s+your\s+favou?rite\b|"
    r"chai\s+or\s+coffee\s*\??\s*$|"
    r"sweet\s+or\s+spicy\s*\??\s*$|"
    r"android\s+or\s+(?:iphone|ios)\s*\??\s*$|"
    r"(?:theatre|theater)\s+or\s+ott\s*\??\s*$|"
    r"which\s+story\s+are\s+you\s+following\s*\??|"
    r".{0,40}what\s+would\s+you\s+(?:choose|pick)\s*\??"
    r")"
)
_GENERIC_PREFERENCE = re.compile(
    r"(?i)^\s*(?:"
    r"which\s+(?:\w+\s+){0,3}do\s+you\s+(?:prefer|like|love)|"
    r"do\s+you\s+like\s+\w+(?:\s+\w+){0,2}"
    r")\s*\??\s*$"
)
_LAZY_POLL_HI = re.compile(
    r"(आपका\s+(?:पसंदीदा|favourite)|क्या\s+आपको\s+.+\s+पसंद\s+है|चाय\s+या\s+कॉफ़ी|आज\s+कौन\s+सी\s+खबर\s+फॉलो|"
    r"आप\s+क्या\s+चुनेंगे|किसके\s+साथ\s+खेलना\s+चाहोगे)"
)
_AI_PHRASE = re.compile(
    r"(?i)\b(as an ai|delve into|it is important to note|in today's fast-paced|unlock the|tapestry|"
    r"let's dive|certainly!|in conclusion|a testament to)\b"
)
_TRANSLATION_HI = re.compile(r"(?i)(ट्रांसलेशन|अनुवादित|translated from)")
_HINGLISH_LATIN = re.compile(r"(?i)\b(kya|kitna|bahut|nahi|yaar|scene hai|kaun|kaise|acha|accha)\b")
_TREND_CLAIM = re.compile(
    r"(?i)\b(trending|viral|blowing up|everyone'?s talking|breaking right now|currently trending)\b|"
    r"(ट्रेंडिंग|वायरल)"
)
_AMBIGUOUS = re.compile(
    r"(?i)\b(which is (?:better|best)|what do you think is (?:the )?(?:correct|right)|"
    r"maybe|probably the|some people say|could be)\b|"
    r"(सबसे अच्छा कौन|शायद)"
)
_SUBJECTIVE_KNOWLEDGE = re.compile(r"(?i)\b(you prefer|your favou?rite|which do you|would you rather)\b")
_ALL_NONE = re.compile(r"(?i)^(all|none) of the above$|^(उपरोक्त सभी|इनमें से कोई नहीं)$")
_MEANINGLESS_OPTION = re.compile(r"(?i)^(option\s*[a-d0-9]|n/?a|idk|whatever|anything|yes|no|maybe|विकल्प\s*[कखगघ])$")
_STOP = frozenset(
    "the a an you your to of in for is are do or and who what which will would with from that this more than about "
    "क्या कौन कौनसा कौन-सा है हैं का की के में से या और आप आपका".split()
)
# Transliterated Hindi words inside well-known titles are proper names.
_TITLE_PHRASES = re.compile(
    r"(?i)(kya\s+kool\s+hain?\s+hum|kuch\s+na\s+kaho|yeh\s+jawaani|dil\s+chahta\s+hai|hum\s+aapke\s+hain\s+koun|"
    r"kaun\s+banega\s+crorepati|kya\s+kehna|kaho\s+naa?\s+pyaar\s+hai|jaan\s+tu\s+ya\s+jaane\s+na|"
    r"kya\s+super\s+kool|yaarana|mere\s+yaar|yaar\s+mera|kya\s+yehi\s+pyaar\s+hai|main\s+hoon\s+na|"
    r"na\s+tum\s+jaano|kya\s+huaa?\s+tera\s+vaada|accha\s+sila|kitne\s+aadmi|kitne\s+aadmi\s+the|"
    r"yaar\s+na\s+mile|tu\s+hi\s+yaar|tere\s+jaisa\s+yaar|kya\s+hua\s+tera\s+wada|o\s+yaara|yaara|"
    r"kaun\s+tujhe|kaise\s+hua|kya\s+mujhe\s+pyaar|main\s+khiladi|achha\s+sila|kya\s+baat\s+ay|"
    r"kya\s+karoon|kaise\s+mujhe|kaise\s+kahoon|kya\s+dilli|kaun\s+hai\s+woh|kaun\?|acha\s+chalta|"
    r"accha\s+chalta|kya\s+tumhe|kya\s+yahi|nahin\s+saamne|nahi\s+saamne|tujhe\s+yaad\s+na|bahut\s+pyar|"
    r"bahut\s+pyaar|kya\s+aapse|kya\s+dil|kaise\s+bani|kya\s+se\s+kya)"
)
_QUOTED_TITLE = re.compile(r"(?:^|(?<=[\s(:]))['\"‘“]([^'\"’”]{3,60})['\"’”](?=[\s?.,!:)]|$)")
_SEASON_OR_SCORE = re.compile(r"^(?:(1[89]|20)\d{2}\s*[-/]\s*\d{2,4}|\d{1,3}/\d{1,2})$")
_EXPR = re.compile(r"(?<![\w.])(\d+(?:\.\d+)?(?:\s*[-+*/×÷xX]\s*\d+(?:\.\d+)?)+)(?![\w.])")
_SEQUENCE = re.compile(r"((?:-?\d+(?:\.\d+)?\s*,\s*){3,}-?\d+(?:\.\d+)?)\s*,?\s*(?:…|\.\.\.|_\??|\?)")
_ANAGRAM = re.compile(r"(?i)(?:anagram|unscramble|rearrange|अक्षर जोड़कर|अक्षरों को)[^:：]*[:：]\s*([A-Za-z]+)")
_NUMBER = re.compile(r"-?\d+(?:\.\d+)?")


@dataclass
class QualityWeights:
    factual_accuracy: float = 0.25
    relevance_freshness: float = 0.20
    engagement: float = 0.20
    language_quality: float = 0.20
    originality: float = 0.15

    def as_dict(self) -> dict[str, float]:
        return asdict(self)


@dataclass
class QualityThresholds:
    approve: float = DEFAULT_APPROVE
    review: float = DEFAULT_REVIEW


@dataclass
class DimensionScore:
    score: float
    explanation: str


@dataclass
class QualityResult:
    overall_score: float
    dimensions: dict[str, DimensionScore]
    rejection_reasons: list[str]
    suggested_improvements: list[str]
    verification_status: str
    outcome: str
    format: str
    language: str
    self_reported_score: float | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "overallScore": self.overall_score,
            "dimensions": {
                name: {"score": item.score, "explanation": item.explanation}
                for name, item in self.dimensions.items()
            },
            "rejectionReasons": list(self.rejection_reasons),
            "suggestedImprovements": list(self.suggested_improvements),
            "verificationStatus": self.verification_status,
            "outcome": self.outcome,
            "format": self.format,
            "language": self.language,
            "selfReportedScoreIgnored": self.self_reported_score,
        }


@dataclass
class Candidate:
    prompt: str
    options: list[dict[str, Any]]
    category: str = ""
    language: str = "en"
    content_format: str | None = None
    content_type: str | None = None
    scoring_mode: str = "none"
    tags: list[str] = field(default_factory=list)
    content_class: str | None = None
    source_reference: str | None = None
    brief_id: str | None = None
    concept_id: str | None = None
    concept_key: str | None = None
    explanation: str | None = None
    verification_status: str | None = None
    evidence: list[dict[str, Any]] | None = None
    self_reported_score: float | None = None
    topic_expired: bool = False
    allow_multiple_correct: bool = False
    history: list[PublishedPrompt] = field(default_factory=list)
    game_prompts: list[str] = field(default_factory=list)
    extra: dict[str, Any] = field(default_factory=dict)


def configured_weights() -> QualityWeights:
    from app.modules.runtime_config.store import current_config

    weights = dict(current_config()["quality"]["weights"])
    total = sum(weights.values())
    if total <= 0:
        weights = dict(DEFAULT_WEIGHTS)
        total = sum(weights.values())
    return QualityWeights(**{key: value / total for key, value in weights.items()})


def configured_thresholds() -> QualityThresholds:
    from app.modules.runtime_config.store import current_config

    quality = current_config()["quality"]
    approve = float(quality["approveThreshold"])
    review = float(quality["reviewThreshold"])
    if review > approve:
        review = approve
    return QualityThresholds(approve=approve, review=review)


def infer_format(candidate: Candidate) -> str:
    fmt = (candidate.content_format or "").strip().lower().replace("-", "_")
    if fmt:
        return fmt
    tags = {tag.lower() for tag in candidate.tags}
    if candidate.category in QUIZ_ONLY or "quiz" in tags:
        return "quiz"
    if "trivia" in tags or candidate.scoring_mode == "correct_option":
        return "trivia"
    if "this_or_that" in tags:
        return "this_or_that"
    if candidate.category == "memory-games" and "game" in tags:
        return "memory"
    return "poll"


def _labels(options: list[dict[str, Any]]) -> list[str]:
    return [str(opt.get("label") or "").strip() for opt in options]


def _content_tokens(text: str) -> set[str]:
    return set(_cached_content_tokens(text))


@lru_cache(maxsize=65536)
def _cached_content_tokens(text: str) -> frozenset[str]:
    return frozenset(tok for tok in re.findall(r"[a-z0-9\u0900-\u097f]{2,}", normalize_text(text)) if tok not in _STOP)


def hinglish_in_english(text: str) -> bool:
    """Hinglish wording in English copy. Quoted or well-known titles are exempt."""
    cleaned = _TITLE_PHRASES.sub(" ", text or "")
    cleaned = _QUOTED_TITLE.sub(lambda m: " " if len(m.group(1).split()) >= 2 and m.group(1)[:1].isupper() else m.group(0), cleaned)
    return bool(_HINGLISH_LATIN.search(cleaned))


def concept_signature(prompt: str, options: list[str] | None = None) -> str:
    tokens = sorted(_content_tokens(prompt))
    option_tokens = sorted({tok for label in options or [] for tok in _content_tokens(label)})
    return " ".join(tokens + ["|"] + option_tokens)


def _safe_eval(expr: str) -> float | None:
    cleaned = expr.replace("×", "*").replace("÷", "/").replace("x", "*").replace("X", "*")
    try:
        tree = ast.parse(cleaned, mode="eval")
    except SyntaxError:
        return None

    def walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = walk(node.operand)
            return value if isinstance(node.op, ast.UAdd) else -value
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div)):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if right == 0:
                raise ZeroDivisionError
            return left / right
        raise ValueError("unsupported")

    try:
        return walk(tree)
    except (ValueError, ZeroDivisionError, TypeError):
        return None


def _number(text: str) -> float | None:
    match = _NUMBER.search((text or "").replace(",", ""))
    if not match:
        return None
    try:
        return float(match.group(0))
    except ValueError:
        return None


def _close(a: float, b: float) -> bool:
    return abs(a - b) < 1e-6


def arithmetic_issue(prompt: str, options: list[dict[str, Any]], *, factual: bool = False) -> tuple[str | None, bool]:
    """Return (issue, checked). Checks explicit arithmetic and simple number sequences.

    `factual` marks source-grounded trivia, where '2022-23' or '264/4' is a season or score.
    """
    correct = [opt for opt in options if opt.get("isCorrect")]
    if len(correct) != 1 or factual:
        return None, False
    from app.modules.content.verification import REJECTED, VERIFIED, deterministic_math

    math = deterministic_math(prompt, options)
    if math is not None:
        if math.status == REJECTED:
            return math.reason or "incorrect-answer", True
        if math.status == VERIFIED:
            return None, True
    marked = _number(str(correct[0].get("label") or ""))
    expected: float | None = None
    expr = _EXPR.search(prompt or "")
    if expr and _SEASON_OR_SCORE.match(expr.group(1)) and not re.search(r"(?i)(=|calculate|solve|what is\s+\d)", prompt or ""):
        expr = None
    if expr and re.search(r"(?i)(=|\?|कितना|what is|calculate|solve)", prompt or ""):
        expected = _safe_eval(expr.group(1))
    sequence = _SEQUENCE.search(prompt or "")
    if expected is None and sequence:
        nums = [float(n) for n in _NUMBER.findall(sequence.group(1))]
        if len(nums) >= 3:
            diffs = [b - a for a, b in zip(nums, nums[1:])]
            if all(_close(d, diffs[0]) for d in diffs):
                expected = nums[-1] + diffs[0]
            elif all(a != 0 for a in nums[:-1]):
                ratios = [b / a for a, b in zip(nums, nums[1:])]
                if all(_close(r, ratios[0]) for r in ratios):
                    expected = nums[-1] * ratios[0]
    half = re.search(r"(?i)(\d+(?:\.\d+)?)\s*(?:का\s+आधा|/\s*2\b)", prompt or "")
    if expected is None and half and "आधा" in (prompt or ""):
        expected = float(half.group(1)) / 2
    if expected is None:
        return None, False
    if marked is None:
        return "invalid-quiz-answer", True
    if not _close(marked, expected):
        return "incorrect-answer", True
    for opt in options:
        if opt.get("isCorrect"):
            continue
        value = _number(str(opt.get("label") or ""))
        if value is not None and _close(value, expected):
            return "multiple-correct-answers", True
    return None, True


def word_puzzle_issue(prompt: str, options: list[dict[str, Any]]) -> str | None:
    match = _ANAGRAM.search(prompt or "")
    if not match:
        return None
    letters = sorted(match.group(1).lower())
    correct = [str(opt.get("label") or "") for opt in options if opt.get("isCorrect")]
    if len(correct) != 1:
        return "invalid-quiz-answer"
    solution = re.sub(r"[^A-Za-z]", "", correct[0]).lower()
    if sorted(solution) != letters:
        return "broken-puzzle"
    unintended = 0
    for opt in options:
        label = re.sub(r"[^A-Za-z]", "", str(opt.get("label") or "")).lower()
        if label and sorted(label) == letters:
            unintended += 1
    if unintended > 1:
        return "multiple-solutions"
    return None


def semantic_duplicate(
    candidate: Candidate,
) -> str | None:
    labels = _labels(candidate.options)
    signature = concept_signature(candidate.prompt, labels)
    digest = normalized_hash(candidate.prompt)
    language = candidate.language or "en"
    left = set(signature.split()) - {"|"}
    prompt_left = _cached_content_tokens(candidate.prompt)
    for row in candidate.history:
        if row.language != language:
            continue
        if normalized_hash(row.prompt) == digest:
            return "exact-duplicate"
        if candidate.concept_id and row.concept_id and candidate.concept_id == row.concept_id:
            return "concept-duplicate"
        if token_similarity(candidate.prompt, row.prompt) >= 0.55:
            return "near-duplicate"
        right = _cached_content_tokens(row.prompt)
        if left and right:
            shared = len(left & right)
            if shared and shared / (len(left) + len(right) - shared) >= 0.6:
                return "semantic-duplicate"
        if len(prompt_left) >= 2 and len(right) >= 2:
            shared = len(prompt_left & right)
            if not shared:
                continue
            smaller, larger = sorted((len(prompt_left), len(right)))
            # Containment catches rephrasings of similar length. A two-word fragment
            # inside a much longer, more specific question is not the same concept.
            if shared / smaller >= 0.8 and (smaller >= 3 or smaller / larger >= 0.5) and shared / larger >= 0.4:
                return "semantic-duplicate"
    for game_prompt in candidate.game_prompts:
        if normalized_hash(game_prompt) == digest or token_similarity(candidate.prompt, game_prompt) >= 0.7:
            return "game-duplicate"
    return None


def _clamp(value: float) -> float:
    return max(0.0, min(100.0, round(value, 1)))


def evaluate_candidate(
    candidate: Candidate,
    *,
    weights: QualityWeights | None = None,
    thresholds: QualityThresholds | None = None,
) -> QualityResult:
    weights = weights or configured_weights()
    thresholds = thresholds or configured_thresholds()
    fmt = infer_format(candidate)
    language = "hi" if (candidate.language or "en").lower().startswith("hi") else "en"
    prompt = (candidate.prompt or "").strip()
    labels = _labels(candidate.options)
    reasons: list[str] = []
    improvements: list[str] = []
    knowledge = fmt in KNOWLEDGE or candidate.scoring_mode == "correct_option"
    opinion = fmt in OPINION or (not knowledge and fmt != "memory")

    factual = 92.0
    factual_notes = ["Answer structure and source checks passed."]
    relevance = 90.0
    relevance_notes = ["Content fits the category and freshness rules."]
    engagement = 90.0
    engagement_notes = ["The question gives the reader a specific reason to respond."]
    language_score = 94.0
    language_notes = ["Language checks passed."]
    originality = 92.0
    originality_notes = ["No duplicate concept was found in published history."]
    verification = candidate.verification_status or "not-required"

    if len(prompt) < 8:
        reasons.append("poor-language-quality")
        language_score -= 50
        language_notes.append("The prompt is too short to be clear.")
        improvements.append("Write a complete, specific question.")
    if len([label for label in labels if label]) < 2 and fmt != "memory":
        reasons.append("invalid-options")
        factual -= 50
        factual_notes.append("Fewer than two options are present.")

    normalized_labels = [normalize_text(label) for label in labels if label]
    if len(normalized_labels) != len(set(normalized_labels)):
        reasons.append("duplicate-options")
        factual -= 40
        factual_notes.append("Two options repeat the same label.")

    correct_count = sum(1 for opt in candidate.options if opt.get("isCorrect"))
    if knowledge:
        if candidate.allow_multiple_correct:
            if correct_count < 1:
                reasons.append("invalid-quiz-answer")
        elif correct_count == 0:
            reasons.append("invalid-quiz-answer")
            factual -= 60
            factual_notes.append("No option is marked correct.")
        elif correct_count > 1:
            reasons.append("multiple-correct-answers")
            factual -= 60
            factual_notes.append("More than one option is marked correct.")
        if any(_ALL_NONE.search(label) for label in labels):
            reasons.append("weak-distractors")
            engagement -= 25
            engagement_notes.append("An option uses all or none of the above.")
        if _SUBJECTIVE_KNOWLEDGE.search(prompt):
            reasons.append("ambiguous-question")
            factual -= 40
            factual_notes.append("A knowledge question asks for an opinion.")
        if _AMBIGUOUS.search(prompt):
            reasons.append("ambiguous-question")
            factual -= 35
            factual_notes.append("The wording does not identify one defensible answer.")
            improvements.append("Rewrite the question so exactly one option is correct.")
        grounded = any(isinstance(e, dict) and e.get("grounding") == "strict" for e in candidate.evidence or [])
        issue, checked = arithmetic_issue(prompt, candidate.options, factual=grounded and candidate.category not in QUIZ_ONLY)
        if issue:
            reasons.append(issue)
            factual -= 70
            factual_notes.append("Independent calculation does not match the marked answer.")
        elif checked:
            verification = "verified"
            factual_notes.append("The calculation was checked independently.")
        from app.modules.content.factual import factual_issue

        factual_problem = factual_issue(prompt, candidate.options, knowledge=True)
        if factual_problem:
            reasons.append(factual_problem)
            factual -= 70
            factual_notes.append("An independent factual check found a wrong, ambiguous, or non-unique answer.")
            improvements.append("Correct the answer key or remove the question before publication.")
        puzzle = word_puzzle_issue(prompt, candidate.options) if candidate.category == "word-puzzles" or fmt == "quiz" else None
        if puzzle:
            reasons.append(puzzle)
            factual -= 70
            factual_notes.append("The word-puzzle solution does not match the clue.")
        elif _ANAGRAM.search(prompt):
            verification = "verified"
        else:
            from app.modules.content.verification import REJECTED, VERIFIED, verify_moment

            puzzle_decision = verify_moment(
                prompt,
                candidate.options,
                scoring_mode=candidate.scoring_mode,
                content_format=fmt,
                content_type=candidate.content_type,
                tags=list(candidate.tags or []),
                evidence=candidate.evidence,
                explanation=candidate.explanation,
                fetch=candidate.extra.get("fetch"),
            )
            if puzzle_decision.status == REJECTED and puzzle_decision.method == "deterministic-puzzle":
                reasons.append(puzzle_decision.reason or "broken-puzzle")
                factual -= 70
                factual_notes.append("The invented puzzle does not have one valid solution.")
            elif puzzle_decision.status == VERIFIED:
                verification = "verified"
                factual_notes.append("Independent verification supported the marked answer.")
        if candidate.explanation is not None and len(candidate.explanation.strip()) < 8:
            engagement -= 10
            engagement_notes.append("The explanation adds little educational value.")
            improvements.append("Add an explanation that teaches why the answer is correct.")
        if verification == "failed":
            reasons.append("incorrect-factual-claim")
            factual -= 80
            factual_notes.append("Fact verification failed.")
        elif verification not in {"verified", "source-verified"} and not checked:
            if candidate.verification_status == "verified" and candidate.extra.get("evidenceVerified"):
                verification = "verified"
            else:
                verification = "unverified"
                factual -= 8
                factual_notes.append("No independent fact verification was recorded.")
                improvements.append("Verify the marked answer before publication.")
    if opinion and correct_count:
        reasons.append("invalid-poll-answer")
        factual -= 30
        factual_notes.append("An opinion card marks an option as correct.")

    if candidate.content_class in {"trending", "current_event"} and knowledge and not (
        candidate.source_reference or candidate.brief_id
    ):
        reasons.append("unsupported-current-event")
        factual -= 40
        relevance -= 30
        factual_notes.append("A current-event claim has no source reference.")
    if _TREND_CLAIM.search(prompt) and not (candidate.source_reference or candidate.brief_id):
        reasons.append("unsupported-current-event")
        relevance -= 35
        relevance_notes.append("The card claims a trend without a verified source.")
    if candidate.topic_expired:
        reasons.append("stale-topic")
        relevance -= 50
        relevance_notes.append("The linked topic is expired.")
    if candidate.content_class in {"evergreen", "educational"} and _TREND_CLAIM.search(prompt):
        relevance -= 20
        relevance_notes.append("Evergreen content is labelled as trending.")
    if candidate.source_reference and candidate.content_class in {"trending", "current_event"}:
        relevance = min(100.0, relevance + 5)
        relevance_notes.append("The card cites a current source.")

    if candidate.category in QUIZ_ONLY and not knowledge:
        reasons.append("category-format-restriction")
        relevance -= 50
        relevance_notes.append("This category accepts quiz content only.")

    if opinion:
        if _LAZY_POLL.search(prompt) or _LAZY_POLL_HI.search(prompt) or _GENERIC_PREFERENCE.search(prompt):
            reasons.append("meaningless-poll")
            engagement -= 45
            engagement_notes.append("The poll is a generic preference question.")
            improvements.append("Ask about a specific situation with a meaningful choice.")
        if any(_MEANINGLESS_OPTION.search(label) for label in labels):
            reasons.append("meaningless-poll")
            engagement -= 30
            engagement_notes.append("An option does not offer a meaningful choice.")
        if fmt == "this_or_that" and len(labels) == 2 and normalize_text(labels[0]) == normalize_text(labels[1]):
            reasons.append("meaningless-poll")
        if len(prompt.split()) <= 2 and language == "en":
            engagement -= 20
            engagement_notes.append("The poll is too vague to start a discussion.")

    blob = " ".join([prompt, *labels])
    if language == "en":
        if _DEVANAGARI.search(blob):
            reasons.append("poor-language-quality")
            language_score -= 50
            language_notes.append("English copy contains Devanagari.")
        if hinglish_in_english(blob):
            reasons.append("poor-language-quality")
            language_score -= 35
            language_notes.append("English copy uses Hindi transliteration.")
        if _AI_PHRASE.search(blob):
            reasons.append("poor-language-quality")
            language_score -= 30
            language_notes.append("The wording sounds mechanically generated.")
            improvements.append("Use natural conversational English.")
    else:
        if not _DEVANAGARI.search(prompt) or any(label and not _DEVANAGARI.search(label) and not re.fullmatch(r"[\d\W]+", label) for label in labels):
            reasons.append("poor-language-quality")
            language_score -= 50
            language_notes.append("Hindi copy is missing natural Devanagari.")
        latin_words = [word for word in _LATIN_WORD.findall(prompt) if word.upper() != word]
        if len(latin_words) >= 3 or _HINGLISH_LATIN.search(prompt):
            reasons.append("poor-language-quality")
            language_score -= 35
            language_notes.append("Hindi copy relies on English transliteration or leftover English.")
            improvements.append("Write the Hindi card in natural Devanagari.")
        if _TRANSLATION_HI.search(blob):
            reasons.append("poor-language-quality")
            language_score -= 25
            language_notes.append("The Hindi card reads as a mechanical translation.")
    words = re.findall(r"[\w\u0900-\u097f]+", prompt.lower())
    if len(words) >= 6 and len(set(words)) / len(words) < 0.5:
        language_score -= 20
        language_notes.append("The sentence repeats the same words.")
    if re.search(r"(.)\1{4,}", prompt):
        language_score -= 15
        language_notes.append("The prompt contains repeated characters.")

    duplicate = semantic_duplicate(candidate)
    if duplicate:
        reasons.append(duplicate if duplicate != "semantic-duplicate" else "semantic-duplicate")
        originality -= 70
        originality_notes.append(f"Duplicate detected: {duplicate}.")
        improvements.append("Choose a different concept instead of rephrasing an earlier card.")

    if fmt == "memory":
        structure = candidate.extra
        pairs = structure.get("pairs")
        if isinstance(pairs, list) and len(pairs) < 2:
            reasons.append("broken-puzzle")
            factual -= 50
        if structure.get("answerKeyValid") is False:
            reasons.append("invalid-quiz-answer")
            factual -= 50

    dimensions = {
        "factual_accuracy": DimensionScore(_clamp(factual), " ".join(factual_notes)),
        "relevance_freshness": DimensionScore(_clamp(relevance), " ".join(relevance_notes)),
        "engagement": DimensionScore(_clamp(engagement), " ".join(engagement_notes)),
        "language_quality": DimensionScore(_clamp(language_score), " ".join(language_notes)),
        "originality": DimensionScore(_clamp(originality), " ".join(originality_notes)),
    }
    weight_map = weights.as_dict()
    overall = _clamp(sum(dimensions[name].score * weight_map[name] for name in dimensions))
    unique_reasons = list(dict.fromkeys(reasons))
    if unique_reasons:
        outcome = "rejected"
    elif overall >= thresholds.approve:
        if knowledge and verification == "unverified":
            outcome = "review"
            unique_reasons.append("verification-required")
        else:
            outcome = "approved"
    elif overall >= thresholds.review:
        outcome = "review"
    else:
        outcome = "rejected"
        unique_reasons.append("quality-below-threshold")
    if outcome == "review" and "human-review" not in improvements:
        improvements.append("Send this candidate for secondary evaluation or human review.")
    return QualityResult(
        overall_score=overall,
        dimensions=dimensions,
        rejection_reasons=unique_reasons,
        suggested_improvements=list(dict.fromkeys(improvements)),
        verification_status=verification,
        outcome=outcome,
        format=fmt,
        language=language,
        self_reported_score=candidate.self_reported_score,
    )


def evaluate_game_item(item: dict[str, Any]) -> list[str]:
    """Format checks for approved game content. Returns rejection reasons."""
    reasons: list[str] = []
    item_type = str(item.get("type") or "")
    attributes = item.get("attributes") if isinstance(item.get("attributes"), dict) else {}
    categories = {str(c) for c in item.get("categories") or []}
    if item_type == "choice_pair":
        prompt = str(attributes.get("prompt") or "")
        left = attributes.get("a") if isinstance(attributes.get("a"), dict) else {}
        right = attributes.get("b") if isinstance(attributes.get("b"), dict) else {}
        left_label = str(left.get("label") or "").strip()
        right_label = str(right.get("label") or "").strip()
        if _LAZY_POLL.search(prompt) or _LAZY_POLL_HI.search(prompt):
            reasons.append("meaningless-poll")
        if not left_label or not right_label or normalize_text(left_label) == normalize_text(right_label):
            reasons.append("meaningless-poll")
        source = item.get("source") if isinstance(item.get("source"), dict) else {}
        content_categories = categories - {"india", "food"}
        if source.get("ref") == "live-trends" and len(content_categories) > 1:
            reasons.append("unrelated-comparison")
    if categories & QUIZ_ONLY and item_type in {"choice_pair", "poll"}:
        reasons.append("category-format-restriction")
    if item_type in {"memory_pair", "memory", "spot_difference", "find_the_difference"}:
        if item_type.startswith("memory"):
            pairs = attributes.get("pairs")
            if not isinstance(pairs, list) or len(pairs) < 2:
                reasons.append("broken-puzzle")
        differences = attributes.get("differences")
        if item_type in {"spot_difference", "find_the_difference"} and isinstance(differences, list) and not differences:
            reasons.append("invalid-quiz-answer")
    answer = item.get("answer")
    distractors = attributes.get("distractors")
    if isinstance(answer, str) and isinstance(distractors, list):
        if any(normalize_text(str(d)) == normalize_text(answer) for d in distractors):
            reasons.append("multiple-correct-answers")
    locale = str(item.get("locale") or "en-IN")
    texts = [str(answer or ""), str(attributes.get("prompt") or "")]
    if locale.lower().startswith("hi"):
        joined = " ".join(t for t in texts if t)
        if joined and not _DEVANAGARI.search(joined) and item_type not in {"spot_difference", "find_the_difference"}:
            if _LATIN_WORD.search(joined):
                reasons.append("poor-language-quality")
    return list(dict.fromkeys(reasons))
