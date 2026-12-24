"""Publication and rejection memory used to steer generation away from used concepts.

The refresh planner checks duplicates against the full moment history. Generation
prompts previously saw only a short recent window, so models kept rewriting
retired classics. This module compresses that history into avoid lists, occupied
templates, unused topic clusters, and rejection lessons.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Any

from scripts.content_gen.catalog import QUIZZES, bank_text
from scripts.content_gen.category_profiles import PROFILES
from scripts.content_gen.taxonomy import QUIZ_ONLY_SLUGS, normalize_slug

AVOID_PROMPT_LIMIT = 120
REJECTION_PROMPT_LIMIT = 80
SATURATED_TEMPLATE_MIN = 3
MODEL_MEMORY_OMIT = ("poolHistory",)

_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_CURRENCY_RE = re.compile(r"[₹$€£]")
_SPACE_RE = re.compile(r"\s+")

# Keyword hints for the category profile clusters. A cluster is occupied when
# historical prompts already cover it; unused clusters are the next topics.
CLUSTER_HINTS: dict[str, dict[str, tuple[str, ...]]] = {
    "mythology": {
        "Ramayana episodes": ("ramayana", "lanka", "sita", "hanuman", "vibhishan", "रामायण", "लंका", "सीता"),
        "Mahabharata characters": ("mahabharata", "draupadi", "arjuna", "karna", "pandava", "महाभारत", "द्रौपदी"),
        "deities and symbols": ("shiva", "vishnu", "trishul", "sudarshan", "शिव", "विष्णु"),
        "regional traditions": ("onam", "pongal", "yakshagana", "theyyam", "ओणम"),
        "festivals linked to myths": ("diwali", "holi", "navratri", "dussehra", "दिवाली", "होली"),
        "ethical dilemmas from the epics": ("duty", "dharma", "loyalty", "धर्म", "कर्तव्य"),
    },
    "kpop": {
        "discographies": ("album", "title track", "b-side", "discograph", "एल्बम"),
        "fandom names": ("fandom", "army", "blink", "once", "फैंडम"),
        "debuts": ("debut", "데뷔", "डेब्यू"),
        "comebacks": ("comeback", "कमबैक"),
        "fan culture": ("lightstick", "fan chant", "concert", "लाइटस्टिक"),
        "award shows": ("mama", "melon", "award", "अवॉर्ड"),
    },
    "math-puzzles": {
        "sequences": ("sequence", "pattern", "comes next", "missing number", "श्रृंखला", "अगला"),
        "odd one out": ("odd one", "does not belong", "फिट नहीं"),
        "logic riddles": ("all a are b", "logic", "riddle", "तर्क"),
        "number tricks": ("square", "cube", "prime", "वर्ग"),
        "quick calculations": ("×", "multipl", "calculate", "%", "गुणा"),
    },
    "word-puzzles": {
        "anagrams": ("unscramble", "rearrange", "anagram", "अक्षर जोड़"),
        "missing letters": ("fill in", "complete the word", "_", "खाली"),
        "riddles": ("what am i", "what has", "क्या हूँ"),
        "synonyms": ("almost the same", "synonym", "means", "समान अर्थ"),
        "word groups": ("odd word", "does not belong", "group"),
    },
    "maths": {
        "percentages": ("%", "percent", "प्रतिशत"),
        "ratios": ("ratio", "mix of", "अनुपात"),
        "arithmetic": ("+", "−", "-", "×", "divided", "multipl", "equals"),
        "fractions": ("half", "quarter", "fraction", "आधा", "भिन्न"),
        "money problems": ("₹", "rupee", "costs", "रुपये"),
        "averages": ("average", "mean", "औसत"),
    },
}

STYLE_EXAMPLES: dict[str, dict[str, list[str]]] = {
    "math-puzzles": {
        "en": [
            "A prime sits between 20 and 25. Which number is it?",
            "Three consecutive even numbers add to 36. What is the largest?",
            "Which value is a cube: 27, 28, 30, or 32?",
        ],
        "hi": [
            "२० और २५ के बीच कौन-सी अभाज्य संख्या है?",
            "तीन लगातार सम संख्याओं का योग ३६ है। सबसे बड़ी कौन-सी है?",
            "इनमें घन कौन-सा है: २७, २८, ३० या ३२?",
        ],
    },
    "word-puzzles": {
        "en": [
            "Style only: a four-option anagram with one exact-letter answer.",
            "Style only: a missing-letter puzzle with one fitting word.",
            "Which word means almost the same as 'silent'?",
        ],
        "hi": [
            "शैली मात्र: चार विकल्प वाली अक्षर-पहेली, एक सही शब्द।",
            "अधूरा शब्द पूरा करो: आम में पहला अक्षर हटाओ तो?",
            "'खुश' का लगभग समान अर्थ क्या है?",
        ],
    },
    "maths": {
        "en": [
            "What is three-quarters of 80?",
            "The average of 6, 10 and 14 is…",
            "A recipe uses flour and sugar in a 5:2 ratio. If sugar is 4 cups, flour is…",
        ],
        "hi": [
            "८० का तीन-चौथाई कितना है?",
            "६, १० और १४ का औसत कितना है?",
            "आटे और चीनी का अनुपात ५:२ है। चीनी ४ कप हो तो आटा कितना?",
        ],
    },
    "mythology": {
        "en": [
            "Which festival is linked to Rama's return to Ayodhya?",
            "Whose vehicle is Nandi in Shaiva tradition?",
            "In many South Indian tellings, who is Ravana's brother who stayed in Lanka?",
        ],
        "hi": [
            "राम के अयोध्या लौटने से कौन-सा पर्व जुड़ा है?",
            "शैव परंपरा में नंदी किसका वाहन है?",
            "कई कथाओं में रावण का वह भाई कौन था जो लंका में रहा?",
        ],
    },
    "kpop": {
        "en": [
            "Which fandom name belongs to SEVENTEEN?",
            "What does a lightstick usually signal at a K-pop concert?",
            "A debut showcase is mainly meant to introduce…",
        ],
        "hi": [
            "सेवनटीन का फैंडम नाम क्या है?",
            "के-पॉप कॉन्सर्ट में लाइटस्टिक आम तौर पर क्या दिखाती है?",
            "डेब्यू शोकेस मुख्य रूप से किसे पेश करता है?",
        ],
    },
}


def puzzle_template(prompt: str) -> str:
    """Normalize a prompt so number-only or currency-only rewrites share a skeleton."""
    text = (prompt or "").translate(str.maketrans("०१२३४५६७८९", "0123456789"))
    text = _CURRENCY_RE.sub("¤", text.strip().lower())
    text = _NUMBER_RE.sub("#", text)
    return _SPACE_RE.sub(" ", text).strip()


def superficial_variation(prompt: str, history_prompts: list[str]) -> bool:
    """True when a quiz prompt only swaps numbers/currency on an existing skeleton."""
    template = puzzle_template(prompt)
    if "#" not in template and "¤" not in template:
        return False
    return any(puzzle_template(previous) == template for previous in history_prompts if previous)


def _unique(items: list[str] | Any) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        text = str(item or "").strip()
        key = text.lower()
        if not text or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


def select_avoid_prompts(
    history_prompts: list[str],
    rejection_prompts: list[str] | None = None,
    *,
    limit: int = AVOID_PROMPT_LIMIT,
) -> list[str]:
    """Cover recent cards, rejected cards, and a spread of older history."""
    history = _unique(history_prompts)
    rejected = _unique(rejection_prompts or [])
    recent = history[:40]
    older = history[40:]
    sampled: list[str] = []
    if older:
        step = max(1, len(older) // 40)
        sampled = older[::step][:40]
    return _unique([*recent, *rejected[:REJECTION_PROMPT_LIMIT], *sampled, *history, *rejected])[:limit]


def _cluster_counts(slug: str, prompts: list[str]) -> dict[str, int]:
    hints = CLUSTER_HINTS.get(slug) or {
        cluster: tuple(cluster.lower().split())
        for cluster in (PROFILES.get(slug) or {}).get("clusters") or []
    }
    counts = {cluster: 0 for cluster in hints}
    for prompt in prompts:
        blob = (prompt or "").lower()
        for cluster, needles in hints.items():
            if any(needle.lower() in blob for needle in needles):
                counts[cluster] += 1
    return counts


def _saturated_bank_examples(slug: str, history_prompts: list[str]) -> list[str]:
    history_templates = {puzzle_template(prompt) for prompt in history_prompts}
    history_lower = {prompt.strip().lower() for prompt in history_prompts}
    hits: list[str] = []
    for _qtype, prompt, _options, _correct in QUIZZES.get(slug, ()):
        if prompt.strip().lower() in history_lower or puzzle_template(prompt) in history_templates:
            hits.append(prompt)
    profile = PROFILES.get(slug) or {}
    for prompt in profile.get("strong") or []:
        if prompt.strip().lower() in history_lower or puzzle_template(prompt) in history_templates:
            hits.append(prompt)
    return _unique(hits)


def memory_from_prompts(
    slug: str,
    language: str,
    history_prompts: list[str] | None = None,
    rejections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    key = normalize_slug(slug)
    lang = "hi" if language == "hi" else "en"
    prompts = _unique(history_prompts or [])
    pool_rejections = [
        row
        for row in (rejections or [])
        if str(row.get("category") or "") == key and str(row.get("language") or lang) == lang
    ]
    rejection_prompts = _unique(str(row.get("prompt") or "") for row in pool_rejections)
    rejection_reasons = Counter(
        str(row.get("reason") or row.get("stage") or "rejected") for row in pool_rejections
    )
    templates = Counter(puzzle_template(prompt) for prompt in prompts if puzzle_template(prompt))
    saturated_templates = [
        template for template, count in templates.most_common(24) if count >= SATURATED_TEMPLATE_MIN
    ]
    cluster_counts = _cluster_counts(key, prompts)
    unused_clusters = [cluster for cluster, count in cluster_counts.items() if count == 0]
    rare_clusters = [
        cluster
        for cluster, count in sorted(cluster_counts.items(), key=lambda item: item[1])
        if count > 0
    ][:3]
    preferred = unused_clusters or rare_clusters
    examples = style_examples(key, lang)
    strong = list((PROFILES.get(key) or {}).get("strong") or [])
    avoid = select_avoid_prompts(
        [*prompts, *examples, *strong],
        rejection_prompts,
    )
    return {
        "category": key,
        "language": lang,
        "historyCount": len(prompts),
        "poolHistory": prompts,
        "avoidPrompts": avoid,
        "rejectedPrompts": rejection_prompts,
        "rejectionReasons": [
            {"reason": reason, "count": count} for reason, count in rejection_reasons.most_common(8)
        ],
        "saturatedTemplates": saturated_templates,
        "saturatedBankExamples": _saturated_bank_examples(key, prompts),
        "clusterCounts": cluster_counts,
        "preferredClusters": preferred,
        "doNotCopyExamples": _unique([*examples, *strong]),
        "quizOnly": key in QUIZ_ONLY_SLUGS,
        "bankIsReferenceOnly": True,
        "evergreenBankExcerpt": bank_text(key)[:400],
    }


def memory_rules(memory: dict[str, Any]) -> list[str]:
    preferred = ", ".join(memory.get("preferredClusters") or []) or "the least-used category clusters"
    rules = [
        "Use generationMemory. Publication duplicate checks compare against the FULL pool history, including retired cards.",
        "Never rewrite, translate, or lightly rephrase generationMemory.avoidPrompts or rejectedPrompts.",
        "Changing only numbers, currency amounts, or a few letters of a historical puzzle is a superficial variation and is forbidden.",
        "Do not copy evergreenBank, saturatedBankExamples, voiceExamples, strongExamples, or classic textbook items that already appear in history.",
        "voiceExamples and strongExamples are style references only. Never copy their prompts or answers.",
        f"Prefer unused or rare topic clusters: {preferred}.",
        "Each candidate must introduce a different underlying concept, not a new coat of paint on the same question.",
        "Learn from rejectionReasons: if near-duplicate, hindi-script, option-count, semantic-duplicate, or exact-duplicate dominate, change the topic or repair the schema rather than the wording.",
    ]
    if memory.get("quizOnly"):
        rules.append(
            "Quiz-only pools need a new solvable problem with one correct answer and exactly 4 options. "
            "Do not recycle percentage drills, doubling sequences, PLEAP/COFFEE/TIGER/NUCIM anagrams, or keyboard/map riddles."
        )
    if memory.get("retryFocus"):
        rules.append(str(memory["retryFocus"]))
    if memory.get("language") == "hi":
        rules.append(
            "Every Hindi option label must contain Devanagari. Write numeric answers with Devanagari digits "
            "or a Hindi unit/word (for example '९०', '९० डिग्री', '१२० किमी'), never bare Latin digits alone. "
            "Write names and group titles in Devanagari, not Latin-only labels."
        )
    return rules


def style_examples(slug: str, language: str) -> list[str]:
    key = normalize_slug(slug)
    lang = "hi" if language == "hi" else "en"
    return list((STYLE_EXAMPLES.get(key) or {}).get(lang) or [])


def memory_for_model(memory: dict[str, Any]) -> dict[str, Any]:
    """Keep the model payload compact; full pool history stays in local duplicate checks."""
    return {key: value for key, value in memory.items() if key not in MODEL_MEMORY_OMIT}


def copied_style_example(prompt: str, slug: str, language: str) -> bool:
    needle = (prompt or "").strip().lower()
    if not needle:
        return False
    blocked = {
        item.strip().lower()
        for item in [
            *style_examples(slug, language),
            *((PROFILES.get(normalize_slug(slug)) or {}).get("strong") or []),
            "Unscramble these letters to make a spice: NUCIM",
        ]
        if str(item).strip()
    }
    return needle in blocked
