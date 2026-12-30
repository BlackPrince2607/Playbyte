"""Source-grounded generation and verification for one category/language pool.

Facts are read from retrieved Wikipedia articles and offered to the model as
numbered sentences. The model cites a sentence id, and the stored excerpt is
copied from the article, so evidence text never comes from the model.
"""

from __future__ import annotations

import http.client
import json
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
from datetime import UTC, datetime
from typing import Any

from app.modules.content.budget import BudgetExhausted, BudgetLedger
from app.modules.content.duplicates import (
    PublishedPrompt,
    duplicate_reason,
    gambling_word,
    shared_concept,
)
from app.modules.content.grounding import (
    _HEDGE,
    GROUNDING_MODE,
    alias_confirmed,
    contains_phrase,
    context_terms,
    distractor_in_evidence,
    fold,
    mentions_loosely,
    strict_evidence_issue,
)
from app.modules.content.sources import get_json, wiki_api, wiki_extract, wiki_url
from scripts.content_gen import feed_images as fi
from scripts.content_gen.grounded_subjects import CATEGORY_CUES, POLL_THEMES, SUBJECTS

DEVANAGARI = re.compile(r"[\u0900-\u0963]")
LATIN = re.compile(r"[A-Za-z\u00C0-\u00D6\u00D8-\u00F6\u00F8-\u024F]")
NUMERIC = re.compile(r"^[\d\s.,:%+\-−×/=₹$€£()°]+$")

# ------------------------------------------------------------------ model client


class ModelError(RuntimeError):
    def __init__(self, message: str, input_tokens: int = 0, output_tokens: int = 0):
        super().__init__(message)
        self.input_tokens, self.output_tokens = input_tokens, output_tokens


def chat_body(model: str, messages: list[dict[str, str]], *, temperature: float, max_tokens: int, routed: bool) -> dict[str, Any]:
    body: dict[str, Any] = {"model": model, "messages": messages, "response_format": {"type": "json_object"}}
    name = model.split("/")[-1]
    if re.match(r"(gpt-[5-9]|o\d)", name):
        # Reasoning models reject sampling settings and the older token limit.
        if routed:
            body["max_tokens"] = max_tokens
            body["reasoning"] = {"effort": "low"}
        else:
            body["max_completion_tokens"] = max_tokens
            body["reasoning_effort"] = "low"
    else:
        body["temperature"] = temperature
        body["max_tokens"] = max_tokens
    return body


_UNAVAILABLE_MODELS: set[str] = set()


def chat_json(messages: list[dict[str, str]], *, timeout: float, temperature: float,
              max_tokens: int = 8000, model: str = "") -> tuple[dict[str, Any], int, int]:
    """Call the configured model. A model the provider does not offer falls back to OPENAI_MODEL."""
    if model in _UNAVAILABLE_MODELS:
        model = ""
    try:
        return _chat_json(messages, timeout=timeout, temperature=temperature, max_tokens=max_tokens, model=model)
    except ModelError as exc:
        text = str(exc).lower()
        if not model or not re.match(r"provider-http-(400|403|404)", text) or not re.search(
                r"model.{0,80}(not|invalid|unknown|unsupported|does not exist|access)|(invalid|unknown|unsupported|no such|no endpoints).{0,40}model"
                r"|model_not_found|unsupported (parameter|value).{0,60}reasoning", text):
            raise
        _UNAVAILABLE_MODELS.add(model)
        print(f"WARN model {model} unavailable; using OPENAI_MODEL instead", flush=True)
        return _chat_json(messages, timeout=timeout, temperature=temperature, max_tokens=max_tokens, model="")


def _chat_json(messages: list[dict[str, str]], *, timeout: float, temperature: float,
               max_tokens: int, model: str) -> tuple[dict[str, Any], int, int]:
    from scripts.content_gen.agent import resolve_chat_endpoint

    key = os.environ.get("OPENAI_API_KEY", "").strip()
    if not key:
        raise ModelError("OPENAI_API_KEY is not set")
    base, default_model = resolve_chat_endpoint(key)
    routed = "openrouter.ai" in base
    model = model or default_model
    if routed and "/" not in model:
        model = f"openai/{model}"
    elif not routed and model.startswith("openai/"):
        model = model.split("/", 1)[1]
    body = chat_body(model, messages, temperature=temperature, max_tokens=max_tokens, routed=routed)
    request = urllib.request.Request(f"{base}/chat/completions", data=json.dumps(body).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                              "User-Agent": "MajaFeedRefresh/2.0"})
    deadline = time.monotonic() + timeout
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - configured provider
            chunks = []
            while True:
                # Some providers keep the socket alive with whitespace, so enforce a wall clock.
                if time.monotonic() > deadline:
                    raise ModelError(f"timeout after {timeout:.0f}s")
                chunk = response.read1(65536) if hasattr(response, "read1") else response.read()
                if not chunk:
                    break
                chunks.append(chunk)
        payload = json.loads(b"".join(chunks).decode())
    except urllib.error.HTTPError as exc:
        raise ModelError(f"provider-http-{exc.code}: {exc.read(300).decode(errors='replace')}") from exc
    except TimeoutError as exc:
        raise ModelError(f"timeout after {timeout:.0f}s") from exc
    except urllib.error.URLError as exc:
        raise ModelError(f"provider-unreachable: {exc.reason}") from exc
    except (http.client.HTTPException, ConnectionError) as exc:
        raise ModelError(f"provider-connection-dropped: {exc!r}") from exc
    except (ValueError, OSError) as exc:
        raise ModelError(f"provider-bad-response: {exc}") from exc
    usage = payload.get("usage") or {}
    used_in, used_out = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
    try:
        content = payload["choices"][0]["message"]["content"] or ""
        content = re.sub(r"^```(?:json)?|```$", "", content.strip()).strip()
        parsed = json.loads(content)
    except (KeyError, IndexError, TypeError, ValueError) as exc:
        raise ModelError("invalid-json", used_in, used_out) from exc
    if not isinstance(parsed, dict):
        raise ModelError("invalid-json", used_in, used_out)
    return parsed, used_in, used_out


def budgeted_call(ledger: BudgetLedger, kind: str, pool: str, messages: list[dict[str, str]], *, retry: bool,
                  temperature: float, call: Callable[..., Any] = chat_json) -> dict[str, Any]:
    ledger.acquire(kind, pool, retry=retry)
    remaining = ledger.budget.max_runtime_seconds - ledger.elapsed
    timeout = max(10.0, min(float(ledger.budget.call_timeout_seconds), remaining))
    started = time.monotonic()
    model = ledger.budget.verification_model if kind == "verification" else ledger.budget.generation_model
    extra = {"model": model} if model else {}
    try:
        parsed, used_in, used_out = call(messages, timeout=timeout, temperature=temperature, **extra)
    except Exception as exc:
        ledger.record(kind, pool, retry=retry, ok=False, seconds=time.monotonic() - started,
                      input_tokens=getattr(exc, "input_tokens", 0), output_tokens=getattr(exc, "output_tokens", 0),
                      error=str(exc) or type(exc).__name__)
        raise
    ledger.record(kind, pool, retry=retry, ok=True, seconds=time.monotonic() - started,
                  input_tokens=used_in, output_tokens=used_out)
    return parsed


# ------------------------------------------------------------------ discovery

_SKIP_SECTIONS = re.compile(
    r"(?i)see also|references|external links|notes|further reading|bibliography|sources|citations|footnotes|"
    r"discography|filmography|controvers|legal|personal life|death|political|politics|reception|critical|"
    r"accolades|awards and nominations|ratings|television ratings|other ventures|philanthropy|in the media|"
    r"public image|artistry|influences|statistics|career statistics|honours|adaptations|remakes|soundtrack|"
    r"track listing|charts|certifications|release history|personnel|credits|lawsuit|arrest|allegation|views"
)
_UNSAFE = re.compile(
    r"(?i)\b(died|murder\w*|suicide|rape\w*|sexual\w*|assault\w*|abus\w*|arrest\w*|cancer|"
    r"terror\w*|massacre|riot\w*|scandal|controvers\w*|alleg\w*|accus\w*|lawsuit|court case|divorc\w*|"
    r"extramarital|drugs|election|bjp|politic\w*|religio\w* violence|"
    r"partition of|kashmir|hospital\w*|injur\w*|funeral|passed away|obituary|nude|naked|sex|sexual\w*|"
    r"pregnan\w*|abortion|caste|communal violence|lynch\w*|war crime|genocide|"
    r"erotic\w*|covid|bankrupt\w*|fraud|betting|gambl\w*|casino|porn\w*|prostitut\w*|slave\w*)\b"
)
_UNSAFE_HI_DEATH = re.compile(r"(मौत|मृत्यु)")
_UNSAFE_HI = re.compile(r"(हत्या|आत्महत्या|बलात्कार|यौन|बलात्|तलाक|गिरफ्तार|आतंक|दंगा|चुनाव|राजनीति|सट्टा|जुआ)")
_VOLATILE = re.compile(
    r"(?i)\b(currently|current|presently|as of|to date|so far|since \d{4}|upcoming|scheduled|is set to|will be|"
    r"expected to|will (?:host|be|take|play|release|star|feature)|is to be|set to|reportedly|rumou?r\w*|allegedly|is believed|believed to|said to|according to some|some sources|"
    r"disputed|debated|unclear|possibly|perhaps|probably|may have|might have|citation|this article|see also|"
    r"plays for|who plays as|(?:he|she|who) (?:also )?represents|is contracted|plays (?:domestic|club|franchise|t20|league) cricket|captains the|is the captain|serves as|incumbent|net worth|followers|subscribers|"
    r"according to|asserts?|argues?|opines?|writes that|wrote that|notes that|noted that|states that|stated that|"
    r"scholars?|historians?|critics?|reviewers?|etymolog\w*|derives from|derived from the|the (?:word|term|name) .{0,30}(?:means|comes|derives)|"
    r"has (?:won|scored|taken|received|earned|appeared|starred|played|sold)|have (?:won|sold)|"
    r"grossed|grossing|box office|crore|million views|billion|streams|peaked at|charted|number \d+ on|"
    r"this (?:match|series|season|film|album|song|performance|tournament|game|period|time|version|episode)|"
    r"the (?:same|following|next|previous|aforementioned|latter|former) (?:match|series|season|year|film|album|tournament|game|month|day|week)|"
    r"later that|earlier that|that (?:year|season|match|series|month)|the latter|the former|in the (?:second|third|fourth|fifth|first) (?:test|odi|t20i|match|game)|"
    r"he also|she also|they also|it also|however|nevertheless|meanwhile|subsequently|thereafter|in addition)\b"
)
_YEAR = re.compile(r"\b(1[5-9]|20)\d{2}\b")
_TIMED = {"cricket", "football", "kpop", "bollywood", "tv-serials"}
_VOLATILE_Q = re.compile(
    r"(?i)\b(will|going to|current|currently|presently|right now|nowadays|latest|most recent|this season|this year|upcoming|"
    r"highest[- ]paid|richest|net worth|how old|what age|now|today|these days|present[- ]day captain)\b|वर्तमान|मौजूदा|आजकल|इस समय|फिलहाल"
)
_RECORD_Q = re.compile(r"(?i)\b(most|highest|fastest|youngest|oldest|record(?! (label|company|deal|producer|contract|executive|deal))|all-time|leading (run|goal|wicket|scorer)|only|longest|biggest|best-selling)\b")
_VAGUE_Q = re.compile(
    r"(?i)(\bin the (?:[\w-]+ ){1,3}fact\b|\b(supplied|provided|given|cited|this|the above) (account|fact|facts|text|passage|source|excerpt|article|evidence)\b|\baccording to\b|\bas per\b|\bbased on the\b|\bin the (supplied|given)\b|\bwax (figure|statue)\b|\b(genus|binomial)\b|\bmeans?\b.{0,3}\?|\bsay .{0,30} means\b|\b(named|mentioned|pictured|shown|referenced) (here|above|below)\b|\b(pictured|depicted|shown in the (image|picture))\b|^what (did|does|has|have) .{0,40}\b(achieve|accomplish|do|receive|earn|gain|become|get)\b|^what happened|"
    r"^what is (true|special|notable|significant|unique|known)|^which (of the following|statement|achievement|accomplishment|feat|milestone|honou?r)|"
    r"\bwhat (achievement|accomplishment|feat|milestone|distinction|record|recognition)\b|\b(achieve|achieved|achievement|accomplished|accomplishment)\b|"
    r"^(which|what) (match|game|series|innings|season|occasion|event|incident)\b(?!.*\b(1[5-9]|20)\d{2}\b)|"
    r"\b(saw|witnessed)\b|\b\d+ for \d+\b|\b\d+/\d+\b|\bwhat (role|part) did .{0,30} play in (the )?(history|development)\b|"
    r"\b(meaning of|mean\??$|literal|etymology|word .{0,20} (come|derive)|name .{0,20} (come|derive|mean))|"
    r"\bwhat (type|kind|sort|category) of\b|\bwhat is .{0,40} (considered|regarded|described) (as|to be)\b|"
    r"\bhow (is|was) .{0,40} (described|regarded|considered|known)\b|\bwhat (is|was) .{0,40} (known|famous|noted) for\b|"
    r"\b(main|primary|key|chief|principal|most important) (ingredient|component)\b|"
    r"\balso (became|become|turned|won|starred|played|featured|appeared|was|is)\b|\bcommercial(ly)? success\w*|\bcritically acclaimed\b|"
    r"\b(later|early|earlier|some|other) (literature|texts?|sources|accounts|traditions|versions)\b|\bwhich (kind|type|sort|category) of\b|"
    r"\b(described|regarded|considered) as\?|,? as (described|depicted|mentioned|told|portrayed) (in|by)\b|\bwhich (district|corporation|tehsil|taluk)\b|"
    r"\b(in|from) (one|a|another|a certain) (?:\w+ )?(account|version|legend|tradition|telling|story|aspect)\b|"
    r"\b(specimens?|television commercial|tv commercial|ad(vertisement)? campaign)\b|"
    r"^(which|what) (?:\w+ )?(brother|sister|son|daughter|wife|husband|twin) (was|is) (?!.*\b(of|to|who|that)\b)[\w'’-]+( [\w'’-]+)?( in the [\w ]+)?\??$|"
    r"\b(one-day cup|county championship|t20 blast|county cricket|honorary|deputy superintendent)\b)"
)
_PLURAL_Q = re.compile(
    r"(?i)^(which|what) (?:\w+ ){0,2}(tournaments|cups|titles|trophies|awards|films|movies|shows|series are|teams|clubs|roles|characters|"
    r"songs|albums|countries|states|regions|places|cities|ingredients|festivals|medals|records|leagues|actors|actresses|players|members|"
    r"directors|weapons|names|children|sons|daughters|brothers|sisters|wives|works|books|honou?rs|prizes|competitions|championships)\b|"
    r"\b(sometimes|occasionally|optionally|alternatively|some (types|kinds|varieties|versions|forms|variants)|one of the|some of the|among the|primarily|mainly|mostly|typically|generally|usually|often|commonly|"
    r"(especially|particularly|very|widely|quite) popular)\b|"
    r"^(what|which) (event|ceremony|incident|thing|activity|development)\b|^what (took place|occurred)\b|"
    r"\b(a|an) (popular|common|favou?rite|staple)\b|\bpopular (sweet|dish|snack|food|treat|choice)\b|"
    r"\b(play(ed)?|featur\w*|appear\w*|starr?\w*) (?:\w+ ){0,3}(a|an) (lead|leading|main|supporting|pivotal|key|prominent|major) (role|part)\b"
)
_PRESENT_TEAM_Q = re.compile(
    r"(?i)\b(does|do|is|are)\b.{0,50}\b(represent|play for|plays for|captain|lead|coach|manage|belong|member|signed|contract|sponsor)\w*|"
    r"\b(who|which \w+) (captains|coaches|manages|owns|leads|represents|plays for)\b|\b(team|club|franchise|side) (does|do|is)\b")
_CAST_Q = re.compile(r"(?i)^(who|whom|whose)\b|\b(which|what) (?:[\w-]+ ){0,2}(actor|actress|singer|player|cricketer|footballer|star|celebrity|host|presenter|member|comedian|"
                     r"co-?star|captain|batsman|batter|bowler|striker|goalkeeper|idol|rapper|hero|heroine|lead)\b|\b(by|with|to|for) whom\b|"
                     r"\b(played|portrayed|starred|acted|sung|sang|hosted) by whom\b|\bwho (play|star|portray|host|sing|act)")
_COUNT_Q = re.compile(r"(?i)\bhow (many|much|long|far|tall|high|big|large|often)\b|\bwhat (percentage|number|score|price|amount)\b")
_TRIVIAL_Q = re.compile(
    r"(?i)(what (is|was) .{0,40}(full|real|birth) name|in which year was .{0,40} born|when was .{0,40} born|"
    r"where was .{0,40} born|birthplace|nationality|what (is|was) .{0,30}profession|what sport does|"
    r"which country is .{0,30} from|what language is the (film|series|show)|what genre|"
    r"which (country|national (team|side)) did .{0,40} (represent|play for)\b(?!.*\b(1[5-9]|20)\d{2}\b))"
)
# A player has one national side, so asking which one they won a World Cup with is trivial.
_OWN_NATION_Q = re.compile(r"(?i)\bwhich (country|nation|(national )?(team|side))\b.*\b(world cup|world title|world t20|t20 world cup|champions trophy|asia cup|euro \d{4})\b")
_WITH_Q = re.compile(r"(?i)\b(with|for|represent\w*|led|lead|captain\w*|help\w*)\b")
_VERSUS_Q = re.compile(r"(?i)\b(against|shar\w+|joint|beat|defeat\w*|face[ds]?|facing|opponent|host\w*)\b")
_VARIANT = re.compile(r"(?i)\b(some (narrate|describe|hold|maintain|identify|consider|regard|texts|sources|traditions|legends)|"
                      r"others (describe|narrate|hold|maintain|identify|consider|regard|say)|another (legend|account|tradition)|"
                      r"one (legend|account|tradition|version)|in (a|one|another) (legend|account|tradition|version)|"
                      r"vary(ing)? (accounts|versions)|accounts vary|versions vary)\b")
# Evidence that names one example among several cannot anchor an open "Which X did Y ..." question.
_EXAMPLE = re.compile(r"(?i)\b(includ(e|es|ed|ing)|such as|among (them|others|which)|for example|for instance|e\.g\.)\b")
_BOUNDED = re.compile(r"(?i)\b(first|last|final|debut\w*|only|maiden|title role|\d{4})\b")
# Answers the category name itself gives away.
_OBVIOUS = {
    "indian-foods": {"india", "indian", "indian subcontinent", "subcontinent", "south asia", "asia", "hindi"},
    "kpop": {"south korea", "korea", "korean", "seoul", "asia", "east asia"},
    "bollywood": {"india", "hindi", "mumbai", "bombay", "indian"},
    "tv-serials": {"india", "hindi", "indian"},
    "cricket": {"cricket"},
    "football": {"football", "soccer"},
}
_ABBREV = re.compile(r"(?:\b[A-Z]|\b(?:Mr|Mrs|Ms|Dr|St|Jr|Sr|No|vs|Mt|c|ca|approx|Inc|Ltd|Co|Gen|Col|Lt|Pt|Smt|Shri|Rs|U\.S|U\.K))\.$")
_INTERESTING = re.compile(
    r"(?i)\b(first|known as|nicknamed|called|won|award|directed|played|portrayed|starred|debut\w*|originat\w*|"
    r"made (?:from|with|of)|consists|ingredient|invented|discovered|built|founded|formed|defeated|scored|"
    r"son of|daughter of|wife of|husband of|brother|sister|father|mother|weapon|vehicle|mount|vahana|"
    r"located|situated|famous for|named after|inspired|based on|adapted|composed|sung|sang|wrote|written|"
    r"capital|largest|tallest|longest|oldest|captained|final|title|trophy|member|released)\b"
)


def split_sentences(paragraph: str) -> list[str]:
    # Some extracts drop the space after a full stop.
    paragraph = re.sub(r"(?<=[a-z]{3}[.!?])(?=[A-Z][a-z])", " ", paragraph)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z0-9\"“'(])", " ".join(paragraph.split()))
    out: list[str] = []
    for part in parts:
        if out and (_ABBREV.search(out[-1]) or out[-1].count("(") > out[-1].count(")") or part.startswith("(")):
            out[-1] = f"{out[-1]} {part}"
        else:
            out.append(part)
    return out


def article_facts(raw: str, *, limit: int = 9, rng: random.Random | None = None, focus: str = "",
                  category: str = "") -> list[dict[str, str]]:
    """Pick self-contained, checkable sentences. Each keeps its neighbours as context."""
    rng = rng or random.Random(0)
    scored: list[tuple[float, int, dict[str, str]]] = []
    section, depth, order = "", 0, 0
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        heading = re.fullmatch(r"(=+)\s*(.*?)\s*=+", line)
        if heading:
            level = len(heading.group(1))
            if level == 2 or not _SKIP_SECTIONS.search(section):
                section = heading.group(2)
            depth += 1
            continue
        if section and _SKIP_SECTIONS.search(section):
            continue
        sentences = split_sentences(line)
        for i, sentence in enumerate(sentences):
            order += 1
            if not 45 <= len(sentence) <= 320 or not sentence.endswith((".", "!", '."', ".”")):
                continue
            if _UNSAFE.search(sentence) or _VOLATILE.search(sentence) or _HEDGE.search(sentence) or _VARIANT.search(sentence) or sentence.count(",") > 9:
                continue
            if re.match(r"(?i)(this|these|those|such|there|here|then|thus|also|another|both|later|afterwards|following|during (this|that|the (match|series|season|tour)))\b", sentence):
                continue
            if category in _TIMED and depth > 3 and not _YEAR.search(sentence):
                # Deep career details without a date cannot anchor an unambiguous question.
                continue
            if len(re.findall(r"\d+", sentence)) > 5:
                continue
            if re.search(r"(?i)\b(one of the (greatest|best|finest|most)|considered|regarded as|widely (seen|viewed|hailed)|arguably|greatest)\b", sentence):
                continue
            if category == "indian-foods" and re.search(r"(?i)indian subcontinent|south asia", sentence):
                continue
            if category in {"cricket", "football"} and _CURRENT_SIDE.search(sentence):
                continue
            if re.search(r"[\u0900-\u0DFF\uAC00-\uD7AF\u4E00-\u9FFF]", sentence) and len(sentence) > 260:
                continue
            score = (3.5 if not section else max(-1.0, 1.5 - depth * 0.2)) + min(3, len(_INTERESTING.findall(sentence)))
            if re.search(r"(?i)\b(honorary|county cricket|one-day cup|t20 blast|commercial(ly)? success|critically acclaimed)\b", sentence):
                score -= 3
            if re.match(r"(He|She|It|They|His|Her|Its|Their)\b", sentence):
                score -= 0.7
            score += 0.5 * min(4, len(re.findall(r"(?<!^)\b[A-Z][a-z]{2,}", sentence)))
            if _YEAR.search(sentence):
                score += 0.5
            if focus and contains_phrase(sentence, focus):
                score += 2.5
            score += rng.random() * 1.5
            context = " ".join(sentences[max(0, i - 1): i + 2])
            scored.append((score, order, {"text": sentence, "context": context[:900], "prev": sentences[i - 1] if i else "",
                                          "next": sentences[i + 1] if i + 1 < len(sentences) else ""}))
        if order > 400:
            break
    best = sorted(scored, key=lambda row: -row[0])[:limit]
    return [row[2] for row in sorted(best, key=lambda row: row[1])]


@dataclass
class Subject:
    sid: str
    title: str
    url: str
    description: str
    page: dict[str, Any]
    pictured: dict[str, Any]
    image: dict[str, Any] | None
    facts: list[dict[str, str]]
    text: str
    trending: str = ""

    @property
    def name(self) -> str:
        return fi.base_title(self.title)

    @property
    def pictured_name(self) -> str:
        return fi.base_title(self.pictured["title"])

    @property
    def related(self) -> bool:
        return self.pictured["title"] != self.title

    @property
    def image_id(self) -> str:
        return self.pictured.get("wikidata") or ""


def fetch_headlines(category: str, limit: int = 8) -> list[dict[str, Any]]:
    from scripts.content_gen.news_trends import (
        CATEGORY_FEEDS,
        fetch_feed,
        parse_rss_items,
        trends_from_headlines,
    )

    if category not in {"cricket", "football", "bollywood", "tv-serials", "kpop"}:
        return []
    rows: list[dict[str, str]] = []
    for url in CATEGORY_FEEDS.get(category, ())[:3]:
        try:
            rows.extend(parse_rss_items(fetch_feed(url, timeout=6))[:15])
        except Exception:  # noqa: BLE001 - trends are optional
            continue
    trends = trends_from_headlines(category, rows, now=datetime.now(UTC))
    return [t for t in trends if not _UNSAFE.search(t["topic"])][:limit]


def _fits_category(category: str, page: dict[str, Any]) -> bool:
    cues = CATEGORY_CUES.get(category) or ()
    blob = f" {page.get('description', '')} ".lower()
    if category == "kpop" and "korea" not in blob and "k-pop" not in blob:
        return False
    if category in {"bollywood", "tv-serials"} and "india" not in blob and "hindi" not in blob:
        return False
    return not cues or any(cue in blob for cue in cues)


_OFF_TOPIC = re.compile(r"(?i)\b(politician|chief minister|prime minister|minister|name list|given name|surname|"
                        r"cheer to|military operations|production company|village in)\b")


def redirect_ok(category: str, requested: str, page: dict[str, Any]) -> bool:
    """A redirect that lands on an unrelated article must not stand in for the subject."""
    description = page.get("description") or ""
    if category != "general-knowledge" and _OFF_TOPIC.search(description):
        return False
    if fold(fi.base_title(requested)) == fold(fi.base_title(page["title"])):
        return True
    if category == "kpop":
        return _fits_category(category, page)
    if category in {"bollywood", "tv-serials"}:
        return _fits_category(category, page) or any(c in f" {description} ".lower() for c in CATEGORY_CUES[category])
    if category == "indian-foods":
        return not re.search(r"(?i)\b(born|species|minister|actor)\b", description)
    return True


def trending_subjects(category: str, headlines: list[dict[str, Any]]) -> list[tuple[str, str, str]]:
    """Map headlines onto known subjects, or discover a new pictured person."""
    found: list[tuple[str, str, str]] = []
    unknown: dict[str, str] = {}
    for row in headlines:
        topic = row["topic"]
        hit = next(((a, p) for a, p in SUBJECTS.get(category, [])
                    if len(fi.base_title(a)) > 4 and contains_phrase(topic, fi.base_title(a))), None)
        if hit:
            found.append((hit[0], hit[1], topic))
            continue
        for name in re.findall(r"\b[A-Z][a-z]+(?: [A-Z][a-z]+){1,2}\b", topic)[:2]:
            unknown.setdefault(name, topic)
    if unknown and len(found) < 2:
        for name, page in fi.lookup_pages(list(unknown)[:10]).items():
            if page["file"] and fi.subject_kind(page["description"]) == "person" and _fits_category(category, page):
                found.append((page["title"], page["title"], unknown[name]))
    return found


def expand_subjects(category: str, seeds: list[str], rng: random.Random) -> list[tuple[str, str]]:
    """Discover further subjects linked from known articles once the seed list runs low."""
    if not seeds or not CATEGORY_CUES.get(category):
        return []
    payload = get_json(wiki_api(), {"action": "query", "format": "json", "formatversion": 2, "generator": "links",
                                    "titles": rng.choice(seeds), "gplnamespace": 0, "gpllimit": 200,
                                    "prop": "description|pageimages", "piprop": "name", "pilicense": "free", "pilimit": 50})
    pages = ((payload or {}).get("query") or {}).get("pages") or []
    out = [(p["title"], p["title"]) for p in pages
           if p.get("pageimage") and _fits_category(category, {"description": p.get("description", "")})
           and not re.search(r"(?i)^(list|lists|index|outline) of|\b(award|awards|district|language|election)\b", p["title"])]
    rng.shuffle(out)
    return out[:20]


def discover(category: str, language: str, *, want: int, recent: list[str], registry: fi.ImageRegistry,
             rng: random.Random, headlines: list[dict[str, Any]] | None = None, need_facts: bool = True,
             exclude: set[str] | None = None) -> list[Subject]:
    exclude = set(exclude or ())
    used_rank = {fold(name): i for i, name in enumerate(reversed(recent))}  # recent is newest first
    catalogue = list(SUBJECTS.get(category, []))
    rng.shuffle(catalogue)
    fresh = [row for row in catalogue if fold(row[0]) not in used_rank and fold(fi.base_title(row[0])) not in used_rank]
    stale = sorted((row for row in catalogue if row not in fresh),
                   key=lambda row: used_rank.get(fold(row[0]), used_rank.get(fold(fi.base_title(row[0])), 0)))
    if len(fresh) < want * 2:
        fresh += [row for row in expand_subjects(category, [a for a, _ in catalogue], rng) if fold(row[0]) not in used_rank]
    hot = [row for row in trending_subjects(category, headlines or []) if fold(row[0]) not in used_rank][:2]
    ordered = [*hot, *((a, p, "") for a, p in fresh), *((a, p, "") for a, p in stale)]
    ordered = [row for row in ordered if row[0] not in exclude][: max(want * 3, 12)]

    pages = fi.lookup_pages([t for a, p, _ in ordered for t in (a, p)])
    infos = fi.commons_info([pages[p]["file"] for _, p, _ in ordered if p in pages and pages[p]["file"]])
    chosen: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None, str]] = []
    spare: list[tuple[dict[str, Any], dict[str, Any], dict[str, Any] | None, str]] = []
    taken: set[str] = set()
    for a, p, trend in ordered:
        page, pictured = pages.get(a), pages.get(p)
        if not page or not redirect_ok(category, a, page):
            continue
        if pictured and not redirect_ok(category, p, pictured):
            pictured = None
        pictured = pictured or page
        ident = pictured.get("wikidata") or pictured["title"]
        if ident in taken or page["title"] in exclude:
            continue
        info = infos.get(pictured["file"]) if pictured["file"] else None
        if fi.image_issue(info) or fi.shared_portrait(info, pictured["title"], pictured["description"]) \
                or registry.in_use(ident, language):
            if not registry.in_use(ident, language):
                spare.append((page, pictured, None, trend))
            continue
        taken.add(ident)
        chosen.append((page, pictured, info, trend))
        if len(chosen) >= want + 2:
            break
    chosen += spare[: max(0, want - len(chosen))]

    def load(row):
        return wiki_extract(row[0]["title"], timeout=12)

    with ThreadPoolExecutor(max_workers=6) as pool:
        articles = list(pool.map(load, chosen))
    subjects: list[Subject] = []
    for (page, pictured, info, trend), article in zip(chosen, articles, strict=True):
        if not article or article["disambiguation"]:
            continue
        focus = fi.base_title(pictured["title"]) if pictured["title"] != page["title"] else ""
        if focus and not contains_phrase(article["text"], focus):
            # The pairing is only trusted when the article itself names the person.
            continue
        if focus and category in {"cricket", "football"} and not _YEAR.search(page["title"]):
            # A club spans many eras. Keep only facts from the pictured player's own time there.
            article = {**article, "raw": "\n".join(
                s for line in article["raw"].splitlines() for s in split_sentences(line)
                if fi.names_subject(s, pictured["title"], fi.subject_kind(pictured["description"])))}
        facts = article_facts(article["raw"], limit=8 if need_facts else 4, rng=rng, focus=focus, category=category)
        if len(facts) < (3 if need_facts else 1):
            continue
        subjects.append(Subject(f"S{len(subjects) + 1}", article["title"], wiki_url(article["title"]),
                                page["description"], page, pictured, info, facts, article["text"], trend))
        if len(subjects) >= want:
            break
    return subjects


# ------------------------------------------------------------------ prompts

_STYLE = {
    "bollywood": "Ask about roles, co-stars, directors, songs and debuts. Ask about an award only when the question names both the award body and the film.",
    "tv-serials": "Ask about characters played, co-stars, creators and storylines of the show. Ask which channel only as 'Which channel first aired X?'. For an actor subject, ask only about their television work.",
    "mythology": "Ask about relationships, boons, curses and episodes, with at most one 'who was X's father' question per batch. When asking about an episode, name the specific deed "
                 "('Who delivered the Bhagavad Gita to Arjuna?'), never a bare 'who spoke to / met / helped / advised X' bounded only by 'before', 'after' or 'during' an event. Avoid mounts, weapons and held objects, which the picture usually shows. Be respectful. Never mock deities. Frame as 'In the Mahabharata...' where useful.",
    "cricket": "Ask which team, opponent, venue, tournament or nickname. Tie match facts to a named tournament and year, and ask for an opponent only in one identifiable match (a final, a debut, a first win). Never ask for the opponent in a two-team series such as the Ashes or the Border-Gavaskar Trophy. Never ask about bowling figures or minor scores.",
    "football": "Ask which club, opponent, tournament, host city or nickname. Tie match facts to a named tournament and year, and ask for an opponent only in one identifiable match (a final, a debut, a first goal).",
    "indian-foods": "Ask which state or city a dish comes from, or which distinctive ingredient, spice or cooking method it uses. Do not ask for the 'main' ingredient, an ingredient the dish is named after (corn in Makki ki roti), the meaning of its name or what it is called in another language. Ask for a cuisine when the answer is an adjective such as 'Gujarati'. "
                    "The answer is never India, the Indian subcontinent or South Asia. Mix origins with ingredients and methods, and never repeat an answer.",
    "general-knowledge": "Prefer surprising, memorable facts over textbook definitions. Avoid minor awards, local festivals and outdated Latin scientific names.",
    "kpop": "Ask about members, agencies, debut songs, albums and roles. At most one question per batch may ask which company formed a group.",
}

_ANGLES = ["a specific situation the reader is in", "a head-to-head comparison", "a playful hypothetical",
           "a nostalgic memory", "a friendly hot take to agree or disagree with using worded options",
           "what the reader would do", "which quality matters more", "a dilemma with a trade-off"]


def generation_messages(category: str, language: str, subjects: list[Subject], *, quizzes: int, polls: int,
                        avoid: list[str], rng: random.Random, feedback: list[str] | None = None,
                        themes: list[str] | None = None, suffix: str = "") -> list[dict[str, str]]:
    from scripts.content_gen.category_profiles import profile_for
    from scripts.content_gen.taxonomy import category_scope, formats_for

    profile = profile_for(category, language)
    scope = category_scope(category)
    hindi = language == "hi"
    this_or_that = "this_or_that" in formats_for(category)
    rules = [
        f"You write short, fun feed cards for an Indian mobile trivia app. Category: {scope['label']}.",
        f"Scope: {profile.get('topicBoundaries', '')} {profile.get('qualityStandards', '')}",
        "Return one JSON object with two arrays: {\"quizzes\": [...], \"polls\": [...]}. "
        f"Fill `quizzes` with {quizzes} items and `polls` with {polls} items." + (" Leave `polls` empty." if not polls else ""),
        "Every prompt is one natural question, 30-80 characters, at most 14 words. Every option is at most 32 characters. "
        "Set `subject` to the bare id such as \"S1\" and `fact` to the bare fact id such as \"S1.2\".",
        "Vary sentence openings. Never start two cards with the same three words. No emoji, no markdown.",
        "Avoid politics, religion disputes, tragedy, health, romance gossip, gambling words (bet, odds, stakes).",
    ]
    if hindi:
        rules += [
            "Hindi cards use paired fields. In every pair, `en` is English and `hi` is the same text in natural, conversational Hindi written only in Devanagari. "
            "A `hi` value with Latin letters is discarded. Write every name, team, song title and acronym in Devanagari by sound "
            "(बीटीएस, आईपीएल, न्यूज़ीलैंड, मुंबई इंडियंस, 'बॉय विद लव'). Use the supplied `hindiName` when given, and the spelling Indian audiences know (3 इडियट्स, not ईडियट्स). `explanation` is in Hindi.",
            "For Hindi quizzes choose answers that are proper names (people, places, teams, works), never numbers or years.",
            "Use ordinary digits (2019). Write Hindi the way people speak it: active voice ('किसने जीता?', not 'किसके द्वारा जीता गया'), correct gender ('के पिता', 'की माँ'). "
            "Keep the real name of a dish or work in Devanagari instead of translating a description of it. Never transliterate ordinary English words like 'leavened'.",
        ]
        if profile.get("hindiVoice"):
            rules.append(profile["hindiVoice"])
    else:
        rules.append("Write natural Indian English. No Hinglish words. Put film and show titles in single quotes.")
    if quizzes:
        rules += [
            f"Write exactly {quizzes} items in `quizzes`. All fields are required. Shape: " + (
                '{"subject":"S1","fact":"S1.2","question":{"en":"Which team did India beat in the 2011 World Cup final?",'
                '"hi":"2011 विश्व कप फाइनल में भारत ने किस टीम को हराया?"},"correct":{"en":"Sri Lanka","hi":"श्रीलंका"},'
                '"wrong":[{"en":"Pakistan","hi":"पाकिस्तान"},{"en":"Australia","hi":"ऑस्ट्रेलिया"}, ... 5 pairs in total],'
                '"explanation":"भारत ने 2011 का फाइनल श्रीलंका के खिलाफ जीता।"}' if hindi else
                '{"subject":"S1","fact":"S1.2","prompt":"...","answer":"...","distractors":["a","b","c","d","e"],"explanation":"..."}'),
            "QUIZ RULES: Use only the supplied facts. Each quiz uses a different subject when possible. " + _STYLE.get(category, ""),
            ("question.en must include the subject's `name` value exactly, and question.hi must include the same name in Devanagari. "
               if hindi else "The question must include the subject's `name` value exactly as given. ")
            + "A picture of that subject is shown, so the answer must be something else. Work the name in naturally and never mention that it is named or pictured.",
            "Ask a specific Who / Which / Where question that names the kind of answer expected, e.g. 'Which club did X join in 2019?'. "
            "Never ask 'What did X achieve', 'What is X known for', 'What type of', 'Which match saw', 'What event took place', 'How many', or what a word means. "
            "Never ask a plural question ('Which tournaments...') or one with several true answers. Avoid facts that list several things of the same kind. "
            "The answer must fit the question word: a place for Where, a person for Who.",
            "The English answer (correct.en for Hindi) must be copied word for word from the cited fact, 1-4 words. "
            "The question must not hint at the answer: no shared year, no 'Indian ... of which country', and distractors must all fit the question's scope.",
            "The cited fact alone must prove the whole answer, including every name and year in the question. Exactly one option may be correct, "
            "and the subject must not have other true answers in real life. Add the year, event or work when needed to make it unambiguous.",
            "Keep the detail that makes the fact unique. A year alone is not enough for something that happens many times a year: "
            "'Where did X perform in 1974?' and 'Which opponent faced India at X in 1952?' are wrong when the fact says 'first' or 'only'. "
            "Keep that qualifier ('Where did X become the first Indian singer to perform in 1974?') or pick another fact. "
            "Never ask which film, show, song or album someone simply appeared in, hosted or released in a given year.",
            "The question must be true of only one answer when read literally. 'Who spoke to Arjuna before the Kurukshetra War?' fits everyone Arjuna knew, "
            "because it drops what was said and why. Keep the specific act, purpose or moment from the fact, or pick another fact.",
            "Give 5 distractors: real, well-known things of exactly the same type, era, region and length as the answer, that are definitely wrong. "
            "Keep them short, without adding a country to every place. "
            "For a relationship question, offer people who hold that same relationship to someone else (other demons' sons for a demon's son). "
            "Do not choose an answer that contains a year (avoid 'Which tournament did X win in 1983?') or a compass region such as 'southern Siberia' or 'eastern Australia'. "
            "Never invent events, titles or award names. Never use anything mentioned in that subject's facts, a parent or subsidiary of the answer, "
            "or another name for the answer. People used as distractors share the answer's gender and profession.",
            "Never write 'according to', 'the supplied account', 'the text' or 'the fact'. Ask in the past tense about teams and roles, and name the year when asking which club someone played for. Skip facts about the team someone plays for now. "
            "No negation questions. No questions about current roles, ages, birth dates, nationality, or records that may change.",
            "Pick the most interesting, well-known fact a casual fan has a fair chance of knowing. Avoid obscure dates, exact counts, minor awards and future events. "
            "At most one question may have a year as its answer and at most one may be about an award. `explanation` is one short sentence naming the answer.",
            "Skip county cricket, reserve leagues, districts, contractors, a player's nationality, honorary titles, box-office verdicts and side details about things named after the subject. "
            "Never use 'also' in a question. Never let the category give the answer away (India for an Indian dish, South Korea for K-pop). "
            "Each quiz in the batch should ask about a different kind of fact. "
            "Never ask which country a player represented or won a tournament with. Ask about at most one debut per batch. "
            "Do not ask which place was named after the subject or where a name comes from. "
            "Never mention a club's home ground when asking for that club, or ask where a dish named after a place comes from. "
            "Never ask which award category one person won for one film. "
            "Never ask which of two finalists scored first or batted first, about commentary jobs, or what someone won 'before retiring'. Skip facts that give one example from a list "
            "('including', 'such as'), call something merely 'popular', or describe one version of a legend among several.",
        ]
    if polls:
        kinds = "\"poll\" (3 or 4 options) or \"this_or_that\" (exactly 2 options)" if this_or_that else "\"poll\" (2 to 4 options)"
        rules += [
            f"Write exactly {polls} items in `polls`, using different subjects from the quizzes where possible. kind is {kinds}. "
            + ('Shape: {"kind":"poll","subject":"S2","question":{"en":"...","hi":"..."},"choices":[{"en":"...","hi":"..."},{"en":"...","hi":"..."}]}'
               if hindi else 'Shape: {"kind":"poll","subject":"S2","prompt":"...","options":["...","..."]}'),
            "POLL RULES: No right answer. Make it specific and debatable, with balanced, tempting options. "
            "Sound like a friend asking, in plain everyday words. Do not open with 'For X, ...' or bolt the name on as a label ('X chat: ...'). "
            "Never write 'X or another ...'. Every option must directly answer the question. "
            "Never use 'favourite', 'do you like', 'which do you prefer', 'what would you choose', 'पसंदीदा', 'आप क्या चुनेंगे', or plain Yes/No.",
            "Angles to rotate: " + "; ".join(rng.sample(_ANGLES, 4)) + ".",
            "Do not assert facts beyond those supplied. No predictions about specific upcoming events.",
        ]
        if this_or_that and polls > 1:
            rules.append(f"Make {max(1, polls // 3)} of the polls 'this_or_that' with exactly two choices.")
        if subjects:
            rules.append("A poll's prompt includes its subject's `name` value" + (" in both question.en and question.hi." if hindi else ".")
                         + " No rating scales (very / moderately / not at all) and no 'Can't say'.")
            if this_or_that:
                rules.append(("For this_or_that you may instead pit two" if category == "mythology" else "For this_or_that, prefer to pit two") + " supplied subjects of the same kind against each other "
                             "(player with player, team with team, film with film): set kind \"this_or_that\", "
                             "\"versus\":[\"S2\",\"S3\"], and still fill the choices with their names in that order. "
                             "Compare them on a general quality and do not place them in another show, film or event.")
        if category == "mythology":
            rules.append("Mythology polls ask which part or lesson of that one subject's story stays with the reader, or compare two named subjects. "
                         "Never list other characters as options beside the subject, and never judge or rank deities' worth.")
        if category == "boys-girls":
            rules.append("Use one supplied theme per card and put it in `subject`. Light, kind, relatable. Never insult or stereotype a gender. "
                         "Often offer behaviour options rather than just 'Boys'/'Girls'.")
    if suffix:
        rules.append(suffix[:600])
    payload: dict[str, Any] = {}
    if subjects:
        payload["subjects"] = [{
            "id": s.sid, "name": s.name.split(",")[0] if len(s.name.split(",")[0]) > 3 else s.name,
            "about": s.description,
            **({"hindiName": s.page.get("hindi")} if hindi and s.page.get("hindi") else {}),
            **({"inTheNews": s.trending} if s.trending else {}),
            "facts": {f"{s.sid}.{i + 1}": f["text"] for i, f in enumerate(s.facts)},
        } for s in subjects]
    if themes:
        payload["themes"] = themes
    if avoid:
        payload["alreadyPublishedDoNotRepeat"] = avoid[:25]
    if feedback:
        payload["fixTheseProblemsFromLastAttempt"] = feedback[:8]
    return [{"role": "system", "content": "\n".join(rules)},
            {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


def verification_messages(cards: list[Card], category: str, language: str) -> list[dict[str, str]]:
    items = []
    for i, card in enumerate(cards):
        item = {"id": i, "article": card.subject.title if card.subject else "", "question": card.prompt,
                "options": card.labels, "evidence": card.excerpt, "context": card.context}
        elsewhere = related_sentences(card)
        if elsewhere:
            item["elsewhereInArticle"] = elsewhere
        if language == "hi":
            item["questionEn"] = card.prompt_en
            item["optionsEn"] = card.labels_en
        items.append(item)
    system = (
        "You are a strict fact checker for quiz cards. For each item, answer using the evidence and context, plus well-established knowledge.\n"
        "Return JSON: {\"results\":[{\"id\":0,\"choice\":<0-based index of the single correct option, or -1>,\"supported\":bool,"
        "\"otherAnswer\":\"another true answer or empty\",\"unique\":bool,\"clear\":bool,\"plausible\":bool,\"translationOk\":bool,\"suitable\":bool,\"issue\":\"short reason or empty\"}]}.\n"
        "Be demanding. A card is published to the public only if every check is true. When in doubt, answer false.\n"
        "supported: the evidence itself directly establishes that choice. Context may only clarify who a pronoun refers to. "
        "False if the link between question and answer is missing from the evidence, relies on outside assumptions, or misreads who did what.\n"
        "otherAnswer: before judging uniqueness, read the question exactly as worded, ignoring the evidence, and search your own knowledge and "
        "`elsewhereInArticle` for one other real thing that also answers it. Name it in a few words, or return an empty string when there is none. "
        "Typical cases: a year-only question about something recurring ('Which opponent faced India at Chepauk in 1952?' also fits Pakistan; "
        "'Where did X perform in 1974?' fits many cities), or a question that dropped the 'first', 'only' or 'record' detail from the evidence. "
        "Also typical: a bare interaction such as 'Who spoke to Arjuna before the Kurukshetra War?', which is literally true of his brothers and teacher too. "
        "Check each wrong option in turn against the literal wording and name it here if it is also true, even when the intended answer is the famous one. "
        "Leave it empty when the other answer is speculative, is only an earlier or alternative name of the same thing, "
        "or is an obscure technicality outside the options while the question clearly means the one famous case.\n"
        "unique: false whenever otherAnswer is filled. Also, no other option is also correct or arguably correct, now or historically, and the question as worded has one clear answer "
        "in real life (false for 'Which club did X win a title with?' when X won that title with several clubs, and for "
        "'Which team did X face in the 2012 World Cup?' when the question drops the detail that singled out one match).\n"
        "Also false when the evidence lists several valid answers of the same kind, when the question is open-ended (what did X achieve / win / do) and the subject has other achievements of that kind, "
        "or when the evidence presents one opinion, legend or disputed origin among several. "
        "Also false when a wrong option is another name, a parent company or a part of the answer, when the evidence offers the answer "
        "as one example ('including', 'such as', 'a popular'), or when the evidence itself says accounts differ. "
        "Also false when the evidence only states a player's present team and the question turns it into an undated past one.\n"
        "clear: the question is self-contained, grammatical, unambiguous, and does not give away its answer. "
        "False if it refers to an event without saying which one (missing year, tournament or work), if the answer does not fit the question word, "
        "or if it rests on an opinion such as 'one of the greatest'. False when a place named in the question points to the answer "
        "(a home stadium for a club, a city in a dish's name for its state), or when a dish's name contains the ingredient asked for "
        "(corn for Makki ki roti).\n"
        "plausible: every wrong option is a believable candidate from the same world, era and region as the answer. "
        "False when options come from unrelated centuries or continents (Alexander the Great offered as a Mughal emperor), "
        "or when a reader who knows nothing could pick the answer because the others are absurd (Best Actor or Best Director "
        "offered for an actress's award).\n"
        "translationOk: for Hindi, the Hindi question and every option mean the same as the English and read naturally. "
        "False for awkward machine translation, wrong gender agreement, or ordinary English words spelled in Devanagari. True for English.\n"
        "suitable: fits the category, is not offensive, and will stay true over time. False for cumulative totals of active people, "
        "for present-tense questions about which team or role someone holds, when a wrong option is invented, absurd, or of a different type "
        "than the answer, and when most wrong options are obviously impossible (for example men offered as someone's sister). "
        "Also false when the answer is simply a famous player's own country, when a two-team series name gives the opponent away, "
        "when the question asks for a dish's name in a regional language, when the category alone gives the answer away, when the fact is so obscure that a casual fan could only guess "
        "(minor domestic fixtures, side events named after the subject, off-topic trivia, obsolete Latin scientific names), or when the question is stilted or garbled.\n"
        "Judge every item independently and return a result for each id."
    )
    return [{"role": "system", "content": system},
            {"role": "user", "content": json.dumps({"category": category, "language": language, "items": items}, ensure_ascii=False)}]


# ------------------------------------------------------------------ validation


@dataclass
class Card:
    kind: str  # quiz | poll | this_or_that
    prompt: str
    labels: list[str]
    correct: int = -1
    prompt_en: str = ""
    labels_en: list[str] = field(default_factory=list)
    subject: Subject | None = None
    versus: list[Subject] = field(default_factory=list)
    theme: str = ""
    excerpt: str = ""
    context: str = ""
    explanation: str = ""
    content_type: str = ""
    content_format: str = ""
    score: float = 0.0
    verdict: dict[str, Any] = field(default_factory=dict)
    concept: str = ""
    visual: list[str] = field(default_factory=list)

    @property
    def is_quiz(self) -> bool:
        return self.kind == "quiz"

    @property
    def options(self) -> list[dict[str, Any]]:
        return [{"label": label, "isCorrect": i == self.correct} for i, label in enumerate(self.labels)]

    @property
    def subject_key(self) -> str:
        return self.subject.title if self.subject else self.theme

    def evidence(self, language: str) -> list[dict[str, Any]] | None:
        if not self.is_quiz or not self.subject or not self.excerpt:
            return None
        entry: dict[str, Any] = {"source": self.subject.url, "excerpt": self.excerpt, "grounding": GROUNDING_MODE}
        if language == "hi":
            entry["question"] = self.prompt_en
            entry["distractors"] = [label for i, label in enumerate(self.labels_en) if i != self.correct]
            if DEVANAGARI.search(self.labels[self.correct]):
                entry["alias"] = self.labels_en[self.correct]
        return [entry]


_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")


# Scholarly transliteration marks read as typos in a casual feed. Common accents such as é stay.
_SCHOLARLY = str.maketrans({
    **dict(zip("āīūēōṛṝḷṃṁḥṭḍṇṅṣĀĪŪĒŌṚḶṂṬḌṆṄṢ", "aiueorrlmmhtdnnsAIUEORLMTDNNS", strict=True)), "ś": "sh", "Ś": "Sh"})


def _text(value: Any) -> str:
    if not isinstance(value, (str, int, float)) or isinstance(value, bool):
        return ""
    return " ".join(str(value).translate(_DIGITS).translate(_SCHOLARLY).split())


def _find_subject(value: Any, subjects: dict[str, Subject]) -> Subject | None:
    raw = _text(value)
    if raw in subjects:
        return subjects[raw]
    match = re.match(r"(S\d+)\b", raw)
    if match:
        return subjects.get(match.group(1))
    return next((s for s in subjects.values() if raw and fold(raw) in {fold(s.name), fold(s.pictured_name)}), None)


def _texts(value: Any) -> list[str]:
    return [_text(v) for v in value] if isinstance(value, list) else []


def _cap(label: str) -> str:
    return label[:1].upper() + label[1:] if label[:1].islower() else label


def language_issue(language: str, prompt: str, labels: list[str]) -> str | None:
    blob = " ".join([prompt, *labels])
    if re.search(r"[\u0600-\u06FF\u0980-\u0DFF\uAC00-\uD7AF|·<>{}\[\]]|https?:|(?i:mustmention|hindiname|prompten)|\bS\d{1,2}\b", blob):
        return "invalid-characters"
    if language == "hi":
        if not DEVANAGARI.search(prompt):
            return "not-hindi"
        if LATIN.search(blob):
            return "latin-in-hindi"
        if any(not DEVANAGARI.search(label) for label in labels):
            return "label-without-devanagari"
        return None
    if DEVANAGARI.search(blob):
        return "devanagari-in-english"
    return None


def opening(prompt: str) -> str:
    return " ".join(fold(prompt).split()[:3])


_LAZY = re.compile(r"(?i)\b(your favou?rite|favou?rite .{0,20}\?$|do you like|which .{0,30} do you prefer|what would you (choose|pick)|which idea (around|about|behind)|enjoy exploring)\b|पसंदीदा")
_POLL_AS_FACT = re.compile(r"(?i)^(who (directed|wrote|sang|invented|founded)|in which year|what year)\b")


def _content_type(category: str, fmt: str, prompt_en: str, rng: random.Random) -> str:
    from scripts.content_gen.taxonomy import WORD_PUZZLE_TYPES, types_for

    allowed = [t for t in types_for(category, fmt) if t not in WORD_PUZZLE_TYPES and t not in {"prediction", "dialogue", "dialogues"}]
    if not allowed:
        return "facts" if fmt in {"quiz", "trivia"} else "opinion"
    low = prompt_en.lower()
    if fmt in {"quiz", "trivia"}:
        for word in ("who", "which"):
            if low.startswith(word) and word in allowed:
                return word
        rest = [t for t in allowed if t not in {"who", "which", "movie_guess", "song_guess", "recognition"}]
        return rng.choice(rest or allowed)
    for pref in (("versus",) if fmt == "this_or_that" else ("opinion", "debate", "pick_one", "hypothetical")):
        if pref in allowed and rng.random() < 0.6:
            return pref
    return rng.choice(allowed)


_ABROAD = re.compile(r"(?i)\b(myanmar|burm\w*|thailand|thai|vietnam\w*|china|chinese|japan\w*|korea\w*|indonesia\w*|malaysia\w*|"
                     r"philippin\w*|mexico|mexican|italy|italian|france|french|america\w*|europe\w*|africa\w*|turk\w*|persia\w*|iran\w*|pakistan\w*|khyber|sindh|baloch\w*|lahore|karachi|peshawar\w*|afghan\w*|bangladesh\w*|dhaka|sri lanka\w*|nepal\w*)\b")
_BOTANY = re.compile(r"(?i)\b(first described|taxonom\w*|botanical name|binomial|cultivar\w*|genus|chromosome\w*|hectare\w*|tonnes)\b")
_HINT_SKIP = frozenset("the and of in at for with cup world national team club film award cricket football league "
                       "international championship series final university college temple city state player tournament debut single album "
                       "best actor actress under season ground stadium railway bridge music entertainment group".split())


_DEMONYM = {"india": "india", "australia": "australia", "england": "english", "pakistan": "pakistan", "sri lanka": "sri lanka",
            "south africa": "south africa", "new zealand": "new zealand", "west indies": "west india", "bangladesh": "bangladesh",
            "afghanistan": "afghan", "zimbabwe": "zimbabw", "brazil": "brazil", "argentina": "argentin", "france": "french",
            "germany": "german", "spain": "spanish", "portugal": "portug", "italy": "italian", "netherlands": "dutch",
            "belgium": "belgi", "croatia": "croatia", "uruguay": "uruguay", "wales": "welsh", "egypt": "egypt",
            "norway": "norweg", "sweden": "swed", "poland": "polish", "south korea": "south korea", "japan": "japan"}
_TEAM_SUFFIX = re.compile(r"(?i)^(the )?|( (national|cricket|football|men's|women's))*( team| side)$")


def own_country(description: str, question: str, answer: str) -> bool:
    """Asking which country a player represented, when their nationality already says so."""
    if _VERSUS_Q.search(question) or re.search(r"(?i)\b(host\w*|venue|held|took place|played in|staged|toured|tour of)\b", question):
        return False
    name = fold(_TEAM_SUFFIX.sub("", answer.strip()))
    about = fold(description)
    for country, demonym in _DEMONYM.items():
        if (name == country or (name.startswith(demonym) and len(name.split()) <= len(country.split()))) and demonym in about:
            return True
    return False


_ETYMOLOGY = re.compile(r"(?i)\b(hence (the|its|his|her) name|gives? (it|the \w+) its name|derives? (its|the) name|name (is )?derived|"
                        r"(is|was) named (after|for)|etymolog\w*)\b")
_OPEN_ENDED_Q = re.compile(r"(?i)\b(which|what) (?:[\w-]+ )?(broadcaster|network|channel|sponsor|brand)\b|\bas an? (commentator|pundit|expert|mentor)\b|"
                           r"\b(win|won|score[ds]?|play(ed)?|join(ed)?) (just |shortly |right )?before (retir|leav|join|mov)")
_TWO_SIDED_Q = re.compile(r"(?i)^(which|what) (team|side|country|nation|club)\b.{0,30}\b(scored first|took the lead|opened the scoring|"
                          r"batted first|bowled first|won the toss|conceded|led at|dominated|had more)\b")
# A side meets many opponents in one tournament, so the question must single out one match.
_OPPONENT_Q = re.compile(r"(?i)^(against (which|whom)|(which|what) (?:[\w-]+ ){0,2}(team|side|country|nation|club|opponent|opposition|franchise)\b"
                         r".*\b(face[ds]?|meet|met|beat|defeat\w*|oppos\w*|lose to|lost to|against)\b|(who|whom) did .*\b(face|play|beat|defeat|meet)\b)")
_TOURNAMENT = re.compile(r"(?i)\b(world cup|world twenty ?20|world t20|t20 world cup|champions trophy|asia cup|asian cup|champions league|"
                         r"europa league|leagues cup|ipl|indian premier league|premier league|super league|euro|copa am[eé]rica|fa cup|"
                         r"tournament|season|edition)\b")
_ONE_MATCH = re.compile(r"(?i)\b(final|semi\w*|quarter\w*|round of|last (16|eight|four)|knockout|eliminator|qualifier|play-?offs?|opener|opening|"
                        r"first|last|debut\w*|maiden|only|century|hundred|fifty|hat-?trick|five|wickets?|goals?|brace|twice|thrice|title|"
                        r"decider|record|fastest|highest|best|when|after|where|while|to (win|lift|claim|reach|qualify|clinch)|won the|win the|"
                        r"retain\w*|defend\w*|eliminat\w*|knock\w*|\d{2,3} (runs|not out)|scor\w+ \d+)\b")


def open_opponent(question: str) -> bool:
    return bool(_OPPONENT_Q.search(question) and _TOURNAMENT.search(question) and not _ONE_MATCH.search(question))


# A side meets several opponents in one year, so a bare year cannot single out one of them.
_MEETING_Q = re.compile(r"(?i)^(?:in (?:19|20)\d{2},? )?(?:against (?:which|whom)|(?:which|what) (?:[\w-]+ ){0,2}"
                        r"(?:team|side|country|nation|club|opponent|opposition|franchise)\b"
                        r".*\b(face[ds]?|facing|meet|met|beat|defeat\w*|oppos\w*|lose to|lost to|against|versus|vs|play(ed)?)\b|"
                        r"(?:which|what) (?:opponent|opposition)\b|(?:who|whom) did .*\b(face|play|beat|defeat|meet)\b|"
                        r"(?:who|whom) (faced|played|beat|defeated|met)\b)")
_SINGLE_MEETING = re.compile(r"(?i)\b(final|semi\w*|quarter\w*|round of|last (16|eight|four|32)|knockout|eliminator|qualifier|play-?offs?|"
                             r"opener|opening|inaugural|first|last|debut\w*|maiden|only|decider|record|fastest|highest|lowest|best|biggest|"
                             r"largest|longest|youngest|oldest|hat-?trick|double[- ]centur\w+|triple|back-to-back|farewell|retirement|"
                             r"to (win|lift|claim|clinch|retain)|won the|win the|winning|title|retain\w*|eliminat\w*|knock\w* out|"
                             r"\d{1,2}(st|nd|rd|th)? (january|february|march|april|may|june|july|august|september|october|november|december)|"
                             r"(january|february|march|april|may|june|july|august|september|october|november|december) \d{1,2}\b|"
                             r"\d{3} (runs|not out)|scor\w+ \d{3}|all ten|ten wickets|\d+(st|nd|rd|th))\b")
_OWN_SIDE_Q = re.compile(r"(?i)\b(play(ed)? (?:[\w-]+ ){0,2}(for|with)|represent\w*|join(ed)?|sign(ed)?|captain(ed)?|hosted? (the )?(1|2)\d{3})\b")
_BILATERAL = re.compile(r"(?i)\b(the ashes|ashes (series|test)|ashes|border[- –]gavaskar|anderson[- –]tendulkar|pataudi trophy|"
                        r"freedom trophy|frank worrell|chappell[- –]hadlee|trans-tasman|wisden trophy|warne[- –]muralitharan|"
                        r"basil d.oliveira|benson (and|&) hedges|calcutta cup|supercl[aá]sico|el cl[aá]sico)\b")


def undated_meeting(question: str) -> bool:
    """'Which opponent faced India at Chepauk in 1952?' fits every side India met there that year."""
    if not _MEETING_Q.search(question) or _SINGLE_MEETING.search(question):
        return False
    if _YEAR.search(question) and re.search(r"(?i)\b(his|her|a|the) (?:[\w-]+ ){0,4}(century|hundred|five-wicket|ten-wicket)\b", question):
        return False
    return not (_OWN_SIDE_Q.search(question) and not _VERSUS_Q.search(question))


def bilateral_opponent(question: str) -> bool:
    """The name of a two-team series already tells the reader who the opponent was."""
    return bool(_BILATERAL.search(question) and _MEETING_Q.search(question))


# Things a person does many times over, which neither a year nor a bare verb can pin down.
_ANCHOR = re.compile(r"(?i)\b(first|last|final|debut\w*|only|maiden|inaugural|sole|record|biggest|highest|longest|best[- ]known|"
                     r"breakthrough|breakout|comeback|return\w*|farewell|title|award\w*|prize|won|win|earn\w*|receiv\w*|brought|"
                     r"fame|prominen\w*|recogni\w*|acclaim|launch\w*|as (a|an|the)\b|(?<!\w)['‘\"][^'‘’\"]{2,}['’\"](?!\w))")
_RECURRING_PLACE_Q = re.compile(r"(?i)^(?:in (?:19|20)\d{2},? )?(?:where|(?:in |at )?(?:which|what) (?:city|country|place|venue|town|hall|stadium)) "
                                r"(did|does|has|have) .*\b(perform\w*|sing|sang|tour\w*|visit\w*|travel\w*|appear\w*|play(ed)?|attend\w*|"
                                r"give|gave|hold|held|stage[d]?|work(ed)?|stay(ed)?)\b")
_RECURRING_WORK_Q = re.compile(r"(?i)^(?:in (?:19|20)\d{2},? )?(?:in |for |on )?(?:which|what) (?:(?:19|20)\d{2} )?(?:[\w-]+ )?"
                               r"(?:film|movie|show|series|serial|sitcom|song|single|track|drama)\b(?: did)? "
                               r"(?:[\w.'’-]+ ){1,4}?(?:star(red)?|appear(ed)?|act(ed)?|feature[d]?|release[d]?|sing|sang|record(ed)?|"
                               r"(?:co-?)?(?:host(ed)?|present(ed)?|anchor(ed)?)|perform(ed)?|work(ed)?)\b"
                               r"(?: (?:in|on|for|with))?(?: (?:in|during) (?:(?:january|february|march|april|may|june|july|august|"
                               r"september|october|november|december) )?(?:19|20)\d{2})?\??$")
_RECURRING_STARRING_Q = re.compile(r"(?i)^(?:which|what) (?:(?:19|20)\d{2} )?(?:film|movie|show|series|serial) (?:starred|featured) "
                                   r"(?:[\w.'’-]+ ?){1,3}(?: in (?:19|20)\d{2})?\??$")


def recurring_event(question: str, category: str) -> bool:
    """'Where did Lata Mangeshkar perform in 1974?' has many true answers once 'first' is dropped."""
    if category not in _TIMED and category != "general-knowledge":
        return False
    if _ANCHOR.search(question):
        return False
    if _RECURRING_PLACE_Q.search(question):
        # A named event or a stated feat inside the question still pins it down.
        return not re.search(r"(?i)\b(when|while|after|before|during the|at the|in the|for the|with the|\d{2,3} (runs|not out)|"
                             r"scor\w+|cup|trophy|games|olympics|festival|ceremony|concert for)\b", question)
    if category in {"bollywood", "tv-serials", "kpop"}:
        return bool(_RECURRING_WORK_Q.search(question) or _RECURRING_STARRING_Q.search(question))
    return False


# Everyday dealings between characters. Without a stated purpose, many people fit.
_INTERACT = (r"(?:sp(?:oke|eak|oken)(?: (?:to|with))?|talk(?:ed)?(?: (?:to|with))?|convers(?:e|ed)(?: with)?|met|meet|encounter(?:ed)?|"
             r"(?:had|have) an? (?:encounter|meeting|conversation|talk)(?: with)?|visit(?:ed)?|help(?:ed)?|aid(?:ed)?|assist(?:ed)?|"
             r"support(?:ed)?|advis(?:e|ed)|counsel(?:l?ed)?|guid(?:e|ed)|accompan(?:y|ied)|approach(?:ed)?|address(?:ed)?|"
             r"consol(?:e|ed)|comfort(?:ed)?|warn(?:ed)?|greet(?:ed)?|welcom(?:e|ed)|fought(?: (?:with|against))?|fight(?: (?:with|against))?|"
             r"battl(?:e|ed)(?: with)?|join(?:ed)?|went (?:to|with)|go (?:to|with)|saw|see|confront(?:ed)?|question(?:ed)?)")
_ASKER = r"(?:(?:with|to|from) )?(?:who|whom|(?:which|what) (?:[\w-]+ ){0,2}?(?:person|character|sage|god|goddess|deity|king|queen|prince|princess|"
_ASKER += r"warrior|demon|brother|sister|friend|teacher|guru|rishi|leader|ruler|general|hero|vanara|asura|ally|son|daughter))"
_FRAME = r"(?:the )?(?:[\w-]+ ){0,3}?(?:mahabharata?|ramayana?|puranas?|puranic \w+|epics?|mythology|scriptures?|legends?|story|tradition|texts?|veda|rigveda)"
_SPAN = r"(?:before|after|during|prior to|ahead of|following|at the (?:start|beginning|end) of|on the eve of|in the (?:[\w-]+ ){0,3}?(?:war|battle|exile))"
_NAME = r"(?:the )?(?:[\w'’.-]+ ?){1,3}?"
_OPEN_ACTIVE = re.compile(rf"(?i)^{_ASKER} {_INTERACT} {_NAME}(?: {_SPAN}\b[^,]*)?$")
_OPEN_PASSIVE = re.compile(rf"(?i)^{_ASKER} (?:did|does|had|has) {_NAME} {_INTERACT}(?: {_SPAN}\b[^,]*)?$")
_OPEN_BY = re.compile(rf"(?i)^(?:who|whom) was {_NAME} (?:helped|advised|visited|met|guided|warned|consoled|accompanied|approached|addressed) by(?: {_SPAN}\b[^,]*)?$")


def open_interaction(question: str) -> bool:
    """'Who spoke to Arjuna before the Kurukshetra War?' is literally true of everyone Arjuna knew."""
    q = question.strip().rstrip("?").strip()
    q = re.sub(rf"(?i)^(?:in|from|within) {_FRAME},? ", "", q)
    q = re.sub(rf"(?i),? (?:in|from) {_FRAME}$", "", q)
    span = re.match(rf"(?i)^({_SPAN}\b[^,]*), (.+)$", q)
    if span:
        q = f"{span.group(2)} {span.group(1)}"
    if re.search(r"(?i)\b(first|last|only|final|sole)\b", q):
        return False
    head = re.split(rf"(?i) {_SPAN}\b", q)[0]
    # A purpose or manner after the verb singles out one occasion.
    if re.search(r"(?i)\b(?:when|while|because|about|as|for|into|by way|so that|regarding|against the)\b", head):
        return False
    if re.search(r"(?i)\b(sp(?:oke|eak|oken)|talk(?:ed)?|convers(?:e|ed)|met|meet|encounter\w*|visit(?:ed)?)\b", head):
        # A place alone does not single out one conversation or meeting either.
        q = re.sub(r"(?i) (?:in|at|on|near|inside) (?:the )?(?:[\w'’-]+ ?){1,3}$", "", q)
    return bool(_OPEN_ACTIVE.match(q) or _OPEN_PASSIVE.match(q) or _OPEN_BY.match(q))


_CHART_Q = re.compile(r"(?i)\b(which|what) (?:[\w-]+ ){0,2}charts?\b")
_CHART_ANCHOR = re.compile(r"(?i)\b(first|top\w*|number one|no\.? ?1|peak\w*|only)\b")
_REGIONAL_NAME_Q = re.compile(r"(?i)\b(what|which name|by what name)\b.*\b(called|known|named)\b.*\b(in|by) (the )?[\w-]+( language| dialect| speakers)?\??$|"
                              r"\b(what|which) (is|was) the [\w-]+ (name|word|term) for\b|"
                              r"\b(in|among) [\w-]+( language| speakers)?,? (what|which name)\b.*\b(called|known)\b")
_STATE_Q = re.compile(r"(?i)\b(which|what) (indian )?state\b")
_CUISINE_WORD = re.compile(r"(?i)^(gujarati|bengali|punjabi|rajasthani|maharashtrian|bihari|kashmiri|assamese|goan|odia|oriya|sindhi|"
                           r"hyderabadi|awadhi|mughlai|marathi|kannada|tamil|telugu|malayali|keralite|konkani|mangalorean)( cuisine| food)?$")


# Ingredients that dishes are commonly named after.
_NAMED_INGREDIENT = {
    "makki": ("corn", "maize"), "makka": ("corn", "maize"), "bajra": ("millet",), "bajre": ("millet",), "jowar": ("sorghum", "millet"),
    "ragi": ("millet",), "sarson": ("mustard",), "aloo": ("potato",), "gobi": ("cauliflower",), "palak": ("spinach",),
    "matar": ("pea", "peas"), "paneer": ("cheese", "cottage"), "chana": ("chickpea", "chickpeas", "gram"), "chole": ("chickpea", "chickpeas"),
    "rajma": ("kidney", "bean", "beans"), "baingan": ("eggplant", "aubergine", "brinjal"), "besan": ("gram", "chickpea"),
    "methi": ("fenugreek",), "dahi": ("yogurt", "yoghurt", "curd"), "gajar": ("carrot",), "til": ("sesame",), "kaju": ("cashew",),
    "badam": ("almond",), "aam": ("mango",), "nariyal": ("coconut",), "moong": ("mung", "gram"), "bhindi": ("okra",),
    "mooli": ("radish",), "lauki": ("gourd",), "suji": ("semolina",), "sooji": ("semolina",), "atta": ("wheat",),
}


_OPTIONAL_Q = re.compile(r"(?i)\b(can|could|may|might) (also )?(be )?(used?|add\w*|made|make|prepar\w*|cook\w*|serv\w*|flavou?r\w*|replac\w*|substitut\w*|contain\w*|includ\w*|garnish\w*)\b")
_OPTIONAL_FACT = re.compile(r"(?i)\b(sometimes|occasionally|optionally|optional|alternatively|may (also )?be|can (also )?be|or (in|on|with) an?)\b")


def food_issue(question: str, answer: str, fact: str = "") -> str | None:
    if _REGIONAL_NAME_Q.search(question):
        return "regional-name-question"
    if _OPTIONAL_Q.search(question):
        return "ambiguous-question"
    # An optional ingredient or one of several methods leaves other options defensible.
    if _OPTIONAL_FACT.search(fact) and not re.search(r"(?i)\b(state|city|town|region|cuisine|origin\w*|where)\b", question):
        return "ambiguous-question"
    words = set(fold(answer).split())
    if any(words & set(_NAMED_INGREDIENT.get(w, ())) for w in fold(question).split()):
        return "answer-hinted-in-question"
    if _STATE_Q.search(question) and _CUISINE_WORD.match(answer.strip()):
        return "answer-does-not-fit-question"
    return None


_CHANNEL_Q = re.compile(r"(?i)\b(which|what) (tv |television )?(channel|network|broadcaster)\b")
_CHANNEL_MOVED = re.compile(r"(?i)\b(moved|shifted|later (aired|broadcast)|re-?aired|rerun|until|then on|and (on )?(sony|zee|star|colors|netflix|youtube))\b")


def channel_settled(question: str, fact: str, category: str) -> bool:
    """A show has one original channel, provided the evidence does not describe a move."""
    return category == "tv-serials" and bool(_CHANNEL_Q.search(question)) and bool(
        re.search(r"(?i)\b(first|original(ly)?|premier\w*|debut\w*|launch\w*)\b", question)) and not _CHANNEL_MOVED.search(fact)


_PRIZE_WORDS = frozenset("award awards trophy prize medal cup honour honor memorial lev the of for in".split())


def renamed_prize(answer: str, wrong: str) -> bool:
    """'Lev Yashin Trophy' offered beside 'Yashin Award' is the same prize under another name."""
    a, b = fold(answer).split(), fold(wrong).split()
    prizes = {"award", "trophy", "prize", "medal", "cup"}
    if not (prizes & set(a) and prizes & set(b)) or (prizes & set(a)) == (prizes & set(b)):
        return False
    x, y = set(a) - _PRIZE_WORDS, set(b) - _PRIZE_WORDS
    return bool(x and y and (x <= y or y <= x))


def same_answer(a: str, b: str) -> bool:
    """'Gujarat' and 'Gujarati cuisine' repeat one answer."""
    x, y = (re.sub(r" (cuisine|food|team|state)$", "", fold(v).removeprefix("the ")) for v in (a, b))
    if x == y:
        return True
    short, long = sorted((x, y), key=len)
    return len(short) >= 5 and " " not in short and long.startswith(short) and len(long) - len(short) <= 3


_FORCED_POLL = re.compile(r"(?i)\bor (another|some other|any other|other|a different|someone else|somebody else)\b|"
                          r"\b(chat|talk|poll|check|debate|corner|vibes?|edition|special)\s*:")


def forced_poll(question: str, labels: list[str], subject: Subject | None, versus: bool) -> bool:
    """The subject's name was bolted on to satisfy the naming rule."""
    if _FORCED_POLL.search(question):
        return True
    if subject is None or versus or len(labels) < 3:
        return False
    # 'Which character inspires you, Shakuni ...?' with Shakuni as one of several peers.
    named = [label for label in labels if contains_phrase(re.sub(r"(?<=\w)['’]s\b", "", label), subject.name)]
    return len(named) == 1 and bool(re.match(r"(?i)(which|whose|who)\b", question)) and len(fold(named[0]).split()) <= len(
        fold(subject.name).split()) + 2


# A present-day club says nothing about the clubs a player turned out for before.
_CURRENT_SIDE = re.compile(r"(?i)\b(he|she|who|and)\s+(also\s+|domestically\s+)?(represents|plays)\b|\b(is|are) (currently )?(contracted|signed|under contract)\b|"
                           r"\b(he|she) is (an? |the )?(captain|vice-captain|member|player) (of|for)\b|\bdomestically,? (he|she) (plays|represents)\b")
_CLUB_Q = re.compile(r"(?i)\b(which|what) (?:[\w'-]+ ){0,3}(team|side|club|franchise|outfit)\b")
_MEMBERSHIP_Q = re.compile(r"(?i)\b(represent\w*|play(ed)? (for|with)|played for|turn(ed)? out|win|won|captain(ed)?|led|lead|guide[d]?|help(ed)?|"
                           r"join(ed)?|sign(ed)?|move[d]?|with|for|coach(ed)?|manage[d]?)\b")
_ONE_SPELL = re.compile(r"(?i)\b((1[5-9]|20)\d{2}|first|last|debut\w*|maiden|only|inaugural|after|before|following|"
                        r"(two|three|four|five|six|seven|eight|\d+) (titles|trophies|cups|seasons|years|times)|twice|thrice|"
                        r"most|longest|record|treble|double)\b")


def open_membership(question: str) -> bool:
    """'Which IPL side did X play for when it won the title?' fits every club X won with."""
    return bool(_CLUB_Q.search(question) and _MEMBERSHIP_Q.search(question) and not _ONE_SPELL.search(question)
                and not _VERSUS_Q.search(question) and not _OPPONENT_Q.search(question))


_COMPASS = re.compile(r"(?i)^(?:the )?((?:north|south|east|west)[\w-]*ern|central)\s+(?:part of\s+|region of\s+)?(.+)$")


def overlapping_region(answer: str, wrong: str) -> bool:
    """'Southern Siberia' and 'Eastern Siberia' overlap, so both can be right."""
    a, b = _COMPASS.match(answer.strip()), _COMPASS.match(wrong.strip())
    return bool(a and b and fold(a.group(2)) == fold(b.group(2)))


_TEAM_Q = re.compile(r"(?i)^(which|what) (team|side|country|nation|club|franchise)\b")


def is_example(text: str, answer: str) -> bool:
    """True when the answer follows a marker that presents it as one of several."""
    marker = _EXAMPLE.search(text)
    return bool(marker) and answer.lower() in text[marker.end():].lower()


def gives_away(question: str, answer: str, wrong: list[str]) -> bool:
    """A word or year shared by the question and the answer, and by no distractor, leaks the answer."""
    asked = fold(question).split()
    codes = set(re.findall(r"\b[a-z]{1,2}(\d)\b", fold(question)))
    if codes & set(re.findall(r"\b\d\b", answer)) and all(re.search(r"\d", w) for w in wrong):
        return True
    if re.search(r"(?i)\b(named (after|in honou?r of|for)|honou?r of)\b", question) and any(
            len(a) >= 5 and len(w) >= 5 and a[:3] == w[:3] for a in fold(answer).split() for w in asked):
        return True
    others = {w for d in wrong for w in fold(d).split()}
    for word in fold(answer).split():
        if word in others:
            continue
        if word.isdigit():
            if word in asked:
                return True
            continue
        if len(word) < 4 or word in _HINT_SKIP:
            continue
        stem = word[:5] if len(word) >= 5 else word
        if any(w == word or (len(word) >= 5 and len(w) >= 5 and w.startswith(stem)) for w in asked):
            return True
    return False


# Well-known places whose mention in a question points straight at one answer.
_IMPLIED = {
    "liverpool": ("anfield",), "manchester united": ("old trafford",), "barcelona": ("camp nou",),
    "real madrid": ("bernabeu",), "arsenal": ("emirates stadium",), "chelsea": ("stamford bridge",),
    "bayern": ("allianz arena",), "dortmund": ("signal iduna", "westfalenstadion"), "paris saint germain": ("parc des princes",),
    "karnataka": ("mysore", "mysuru", "dharwad", "udupi", "mangalore", "mangaluru", "bengaluru", "bangalore"),
    "west bengal": ("kolkata", "calcutta"), "maharashtra": ("mumbai", "pune", "nagpur", "kolhapur", "kolhapuri"),
    "tamil nadu": ("chennai", "madras", "madurai", "tirunelveli"), "gujarat": ("ahmedabad", "surat"),
    "uttar pradesh": ("lucknow", "agra", "banaras", "varanasi", "banarasi"), "rajasthan": ("jaipur", "jodhpur", "bikaner", "bikaneri"),
    "telangana": ("hyderabad", "hyderabadi"), "kerala": ("kochi", "malabar"), "punjab": ("amritsar", "amritsari"),
    "odisha": ("bhubaneswar",), "bihar": ("patna",),
}
_HOME_GROUNDS = {
    "pakistan": ("karachi", "lahore", "rawalpindi", "multan", "gaddafi stadium"), "sri lanka": ("colombo", "galle", "kandy"),
    "bangladesh": ("dhaka", "mirpur", "chattogram"), "australia": ("sydney", "melbourne", "adelaide", "brisbane", "perth", "gabba"),
    "england": ("lords", "the oval", "edgbaston", "headingley", "trent bridge", "wembley"),
    "south africa": ("johannesburg", "cape town", "durban", "centurion"), "new zealand": ("auckland", "wellington", "christchurch"),
    "west indies": ("barbados", "jamaica", "trinidad", "antigua"),
}


def implied_answer(question: str, answer: str, wrong: list[str]) -> bool:
    """'Which club did X face at Anfield?' and 'Which state is Mysore pak from?' answer themselves."""
    for target, cues in _IMPLIED.items():
        if contains_phrase(answer, target) and not any(contains_phrase(w, target) for w in wrong) \
                and any(contains_phrase(question, cue) for cue in cues):
            return True
    if _MEETING_Q.search(question) and not _TOURNAMENT.search(question):
        for target, cues in _HOME_GROUNDS.items():
            if contains_phrase(answer, target) and any(contains_phrase(question, cue) for cue in cues):
                return True
    return False


def _sport_kind(subject: Subject) -> str:
    """Players pair with players, teams with teams and grounds with grounds."""
    if _YEAR.search(subject.title):
        return "event"
    if re.search(r"(?i)stadium|ground|arena|venue|park", subject.description):
        return "venue"
    if subject.related or re.search(r"(?i)\b(club|team|franchise)\b", subject.description):
        return "team"
    return "player" if fi.subject_kind(subject.description) == "person" else "other"


def _unpair(raw: dict[str, Any]) -> dict[str, Any]:
    """Flatten paired {en, hi} fields into the flat candidate shape."""
    if not isinstance(raw.get("question"), dict):
        return raw

    def side(value: Any, lang: str) -> Any:
        return value.get(lang) if isinstance(value, dict) else ""

    out = {**raw, "prompt": side(raw["question"], "hi"), "promptEn": side(raw["question"], "en")}
    if "correct" in raw:
        out["answer"], out["answerEn"] = side(raw["correct"], "hi"), side(raw["correct"], "en")
    for paired, flat in (("wrong", "distractors"), ("choices", "options")):
        if isinstance(raw.get(paired), list):
            out[flat] = [side(v, "hi") for v in raw[paired]]
            out[flat + "En"] = [side(v, "en") for v in raw[paired]]
    return out


def build_card(raw: Any, *, category: str, language: str, subjects: dict[str, Subject], rng: random.Random,
               themes: list[str] | None = None) -> tuple[Card | None, str | None]:
    from scripts.content_gen.taxonomy import formats_for

    if not isinstance(raw, dict):
        return None, "malformed-card"
    kind = _text(raw.get("kind")).lower().replace("-", "_").replace(" ", "_")
    if kind == "trivia":
        kind = "quiz"
    if kind not in {"quiz", "poll", "this_or_that"}:
        return None, "unknown-kind"
    hindi = language == "hi"
    if hindi:
        raw = _unpair(raw)
    prompt = _text(raw.get("prompt"))
    prompt_en = _text(raw.get("promptEn")) if hindi else prompt
    subject = _find_subject(raw.get("subject"), subjects)
    card = Card(kind=kind, prompt=prompt, labels=[], prompt_en=prompt_en, subject=subject)

    if kind == "quiz":
        cited = _text(raw.get("fact"))
        match = re.match(r"(S\d+)\.(\d+)", cited)
        if subject is None and match:
            subject = card.subject = subjects.get(match.group(1))
        if subject is None:
            return None, "unknown-subject"
        if not match and cited.isdigit():
            match = re.fullmatch(r"(S\d+)\.(\d+)", f"{subject.sid}.{cited}")
        if not match or match.group(1) != subject.sid or not 1 <= int(match.group(2)) <= len(subject.facts):
            return None, "unknown-fact"
        fact = subject.facts[int(match.group(2)) - 1]
        answer, wrong = _text(raw.get("answer")), _texts(raw.get("distractors"))
        answer_en = _text(raw.get("answerEn")) if hindi else answer
        wrong_en = _texts(raw.get("distractorsEn")) if hindi else wrong
        if not answer or len(wrong) < 3 or not all(wrong):
            return None, "invalid-options"
        if hindi and LATIN.search(answer):
            return None, "latin-in-hindi"
        if _COUNT_Q.search(prompt_en) and (category != "general-knowledge" or re.search(r"(?i)\b(has|have)\b", prompt_en)):
            return None, "count-question"
        if _VAGUE_Q.search(prompt_en):
            return None, "vague-question"
        if _PLURAL_Q.search(prompt_en):
            return None, "ambiguous-question"
        if hindi and (not prompt_en or not answer_en or len(wrong_en) != len(wrong) or not all(wrong_en)):
            return None, "missing-english-gloss"
        if not contains_phrase(fact["text"], answer_en):
            # The model sometimes cites a neighbouring id. Use the supplied sentence that holds the answer.
            asked = context_terms(prompt_en)
            others = [f for f in subject.facts if contains_phrase(f["text"], answer_en)]
            if others:
                fact = max(others, key=lambda f: len(asked & context_terms(f["text"])))
        keep: list[int] = []
        seen = {fold(answer), fold(answer_en)}
        for i, (label, label_en) in enumerate(zip(wrong, wrong_en, strict=True)):
            if fold(label) in seen or fold(label_en) in seen:
                continue
            if distractor_in_evidence(fact["text"], label_en, answer=answer_en, question=prompt_en):
                continue
            if contains_phrase(label_en, answer_en) or contains_phrase(answer_en, label_en) or len(label) > 34:
                continue
            if contains_phrase(label, answer) or contains_phrase(answer, label) or overlapping_region(answer_en, label_en) \
                    or renamed_prize(answer_en, label_en):
                continue
            if bool(NUMERIC.match(label_en)) != bool(NUMERIC.match(answer_en)):
                continue
            if hindi and (LATIN.search(label) or not (DEVANAGARI.search(label) or re.fullmatch(r"\d{3,4}", label))):
                continue
            seen |= {fold(label), fold(label_en)}
            keep.append(i)
        if len(keep) < 3:
            return None, "weak-distractors"
        # Prefer distractors the article never mentions, so they are unlikely to be second answers.
        keep = sorted(keep, key=lambda i: (mentions_loosely(fact["context"], wrong_en[i]), contains_phrase(subject.text, wrong_en[i])))[:3]
        wrong, wrong_en = [wrong[i] for i in keep], [wrong_en[i] for i in keep]
        if hindi and NUMERIC.match(answer) and re.fullmatch(r"\d{3,4}", answer):
            answer = f"साल {answer}"
            wrong = [f"साल {w}" if re.fullmatch(r"\d{3,4}", w) else w for w in wrong]
        if not hindi:
            answer, wrong = _cap(answer), [_cap(w) for w in wrong]
            answer_en, wrong_en = answer, wrong
        order = list(range(4))
        rng.shuffle(order)
        labels, labels_en = [answer, *wrong], [answer_en, *wrong_en]
        card.labels, card.labels_en, card.correct = [labels[i] for i in order], [labels_en[i] for i in order], order.index(0)
        card.excerpt, card.context = fact["text"], fact["context"]
        card.explanation = _text(raw.get("explanation"))[:300]
        if len(card.explanation) < 8 or not contains_phrase(card.explanation, answer) or (
                hindi and LATIN.search(card.explanation)):
            card.explanation = ""
        issue = strict_evidence_issue(question=prompt_en, answer=answer_en, excerpt=card.excerpt, source=subject.url,
                                      distractors=wrong_en)
        if issue in {"evidence-unrelated-to-question", "question-year-not-in-evidence", "question-detail-not-in-evidence"}:
            for wider in ((f"{fact['prev']} {fact['text']}" if fact.get("prev") else ""),
                          (f"{fact['text']} {fact['next']}" if fact.get("next") else "")):
                if wider and wider in subject.text and not _UNSAFE.search(wider) and not strict_evidence_issue(
                        question=prompt_en, answer=answer_en, excerpt=wider, source=subject.url, distractors=wrong_en):
                    card.excerpt, issue = wider, None
                    break
        if issue:
            return None, issue
        if hindi:
            if DEVANAGARI.search(answer) and not alias_confirmed(answer, answer_en):
                return None, "implausible-answer-alias"
            if contains_phrase(prompt, answer):
                return None, "answer-in-question"
        if any(contains_phrase(w, answer_en) or contains_phrase(answer_en, w) for w in wrong_en):
            return None, "overlapping-options"
        if category in {"cricket", "football"} and _PRESENT_TEAM_Q.search(prompt_en):
            return None, "volatile-fact"
        if _VOLATILE_Q.search(prompt_en) or _VOLATILE_Q.search(prompt):
            return None, "volatile-fact"
        if _RECORD_Q.search(prompt_en) and category in {"cricket", "football", "kpop", "bollywood", "tv-serials"} \
                and not re.search(r"\b(1[5-9]|20)\d{2}\b", prompt_en):
            return None, "unbounded-record"
        if _SCOPED_Q.search(prompt_en) and category in {"cricket", "football"}:
            # Distractors from other countries make the qualifier give the answer away.
            return None, "answer-hinted-in-question"
        if _ETYMOLOGY.search(fact["text"]) or _TWO_SIDED_Q.search(prompt_en) or (
                _OPEN_ENDED_Q.search(prompt_en) and not channel_settled(prompt_en, fact["text"], category)):
            return None, "ambiguous-question"
        if category in {"cricket", "football"} and bilateral_opponent(prompt_en):
            return None, "trivial-question"
        if category in {"cricket", "football"} and (open_opponent(prompt_en) or undated_meeting(prompt_en)):
            return None, "ambiguous-question"
        if _CHART_Q.search(prompt_en) and not _CHART_ANCHOR.search(prompt_en):
            return None, "ambiguous-question"
        if recurring_event(prompt_en, category):
            return None, "ambiguous-question"
        if category in {"mythology", "general-knowledge"} and open_interaction(prompt_en):
            return None, "ambiguous-question"
        if category == "general-knowledge" and re.search(r"(?i)\b(scientific|latin|taxonomic) name\b", prompt_en) \
                and re.search(r"(?i)\b(give|gave|given|assign\w*|coin\w*|original\w*|former\w*|first|1[6-9]\d{2})\b", f"{prompt_en} {card.excerpt}"):
            return None, "obscure-fact"
        if category == "indian-foods" and (weak := food_issue(prompt_en, answer_en, fact["text"])):
            return None, weak
        if _VARIANT.search(card.excerpt):
            return None, "disputed-account"
        if is_example(fact["text"], answer_en) and re.match(r"(?i)(in |on |at |for )?(which|what)\b", prompt_en) \
                and not _BOUNDED.search(prompt_en) and category not in {"indian-foods", "general-knowledge"}:
            return None, "example-from-a-list"
        if category in {"cricket", "football"} and _OWN_NATION_Q.search(prompt_en) and _WITH_Q.search(prompt_en) \
                and not _VERSUS_Q.search(prompt_en) and not re.search(r"(?i)\b(ipl|club|franchise|league)\b", prompt_en):
            return None, "trivial-question"
        if _TRIVIAL_Q.search(prompt_en) or fold(answer_en).removeprefix("the ") in _OBVIOUS.get(category, ()):
            return None, "trivial-question"
        if category in {"cricket", "football"} and re.search(r"(?i)\b(final|semi-?final|match|series|test|odi|t20i?|innings|season)\b", prompt_en) \
                and not _YEAR.search(prompt_en) and not _YEAR.search(answer_en) and not re.search(r"(?i)\b(debut|first|last|final (test|odi|match|international)|nickname)\b", prompt_en):
            return None, "missing-event-context"
        if category in {"cricket", "football"} and _sport_kind(subject) == "player" \
                and own_country(subject.description, prompt_en, answer_en):
            return None, "trivial-question"
        if category in {"cricket", "football"} and _sport_kind(subject) == "player":
            if _CURRENT_SIDE.search(fact["text"]) and not _YEAR.search(prompt_en):
                return None, "volatile-fact"
            if open_membership(prompt_en):
                return None, "missing-event-context"
        if gives_away(prompt_en, answer_en, wrong_en) or implied_answer(prompt_en, answer_en, wrong_en):
            return None, "answer-hinted-in-question"
        if _YEAR.search(answer_en) and sum(bool(_YEAR.search(w)) for w in wrong_en) >= 2:
            # Stamping one year on every option tends to invent events that never happened.
            return None, "year-stamped-options"
        if category == "indian-foods" and (_ABROAD.search(f"{answer_en} {prompt_en}") or _BOTANY.search(card.excerpt)
                                           or re.search(r"(?i)\b(from|in|of|originat\w+ in)\b[^.;]{0,60}\b(bangladesh|pakistan|sri lanka|nepal)\b",
                                                        fact["text"][max(0, fact["text"].lower().find(answer_en.lower()) - 12):][:90])):
            return None, "off-category"
        if len(answer_en.split()) > 5 or len(answer) > 34:
            return None, "answer-too-long"
        if any(int(y) >= datetime.now(UTC).year for y in re.findall(r"\b(20\d{2})\b", f"{prompt_en} {answer_en}")):
            return None, "unsettled-event"
        if re.search(r"(?i)\b(not|never|except|isn't|wasn't|didn't)\b", prompt_en):
            return None, "negative-question"
        card.content_format = "trivia" if rng.random() < 0.6 else "quiz"
        card.concept = f"fact:{fold(subject.title)}:{fold(answer_en)}"
    else:
        labels = _texts(raw.get("options"))
        labels_en = _texts(raw.get("optionsEn")) if hindi else labels
        versus = [_find_subject(v, subjects) for v in raw.get("versus") or []] if isinstance(raw.get("versus"), list) else []
        if not labels and len(versus) == 2 and all(versus):
            labels_en = [s.pictured_name for s in versus if s]
            labels = [s.pictured.get("hindi") or "" for s in versus if s] if hindi else labels_en
        if not 2 <= len(labels) <= 4 or not all(labels):
            return None, "invalid-options"
        if len(versus) == 2 and all(versus) and versus[0] is not versus[1] and len(labels) == 2:
            if category in {"cricket", "football"} and _sport_kind(versus[0]) != _sport_kind(versus[1]):
                return None, "mismatched-pairing"
            if len(labels_en) == 2 and all(
                    fi.names_subject(label, s.pictured_name, fi.subject_kind(s.pictured["description"]))
                    or fi.names_subject(label, s.name) for label, s in zip(labels_en, versus, strict=True)):
                # Placing two subjects inside a third work tends to invent a connection.
                if any(s not in versus and fi.subject_kind(s.description) == "thing" and contains_phrase(prompt_en, s.name)
                       and not any(contains_phrase(v.name, s.name) for v in versus if v) for s in subjects.values()):
                    return None, "versus-borrows-context"
                card.versus = [s for s in versus if s]
                card.subject = card.subject or versus[0]
        if subjects and card.subject is None:
            card.subject = next((s for s in subjects.values() if prompt_en and (
                fi.names_subject(prompt_en, s.pictured["title"]) or fi.names_subject(prompt_en, s.title))), None)
            if card.subject is None:
                return None, "unknown-subject"
        if not subjects:
            card.theme = _text(raw.get("subject"))[:80] or (themes or [""])[0]
        formats = formats_for(category)
        if kind == "this_or_that" and (len(labels) != 2 or "this_or_that" not in formats):
            kind = card.kind = "poll"
        card.labels, card.labels_en = labels, labels_en if len(labels_en) == len(labels) else []
        card.content_format = kind
        if _LAZY.search(prompt) or _LAZY.search(prompt_en):
            return None, "lazy-poll"
        if _POLL_AS_FACT.search(prompt_en):
            return None, "factual-question-as-poll"
        if forced_poll(prompt_en, card.labels_en, card.subject, bool(card.versus)):
            return None, "forced-subject-poll"
        if any(fold(label) in {"yes", "no", "maybe", "हाँ", "नहीं", "हा", "शायद"} or label in {"हाँ", "हां", "नहीं", "शायद"} for label in labels):
            return None, "yes-no-poll"
        if len(card.labels_en) >= 2 and all(re.match(r"(?i)(yes|no)\b[,!. ]", label) for label in card.labels_en[:2]):
            return None, "yes-no-poll"
        if sum(bool(re.match(r"(?i)(very|moderately|somewhat|slightly|not at all|not \w+ at all|neutral|can.?t say|extremely|highly)\b", label)) for label in card.labels_en) >= 2:
            return None, "rating-scale-poll"

    issue = language_issue(language, card.prompt, card.labels)
    if issue:
        return None, issue
    english = " ".join([card.prompt_en, *card.labels_en])
    shown = " ".join([card.prompt, *card.labels])
    if _UNSAFE.search(english) or _UNSAFE_HI.search(shown) or (category != "mythology" and _UNSAFE_HI_DEATH.search(shown)):
        return None, "sensitive-topic"
    if gambling_word(english):
        return None, "gambling-language"
    if len({fold(label) for label in card.labels}) != len(card.labels):
        return None, "duplicate-options"
    card.content_type = _content_type(category, card.content_format, card.prompt_en, rng)
    return card, None


def quality_issue(card: Card, *, category: str, language: str, history: list[PublishedPrompt],
                  settings: dict[str, Any] | None = None) -> str | None:
    """Run the same checks the API applies, before any verification call is spent."""
    from app.modules.content.quality import (
        Candidate,
        QualityThresholds,
        QualityWeights,
        evaluate_candidate,
    )
    from app.modules.content.verification import verify_moment
    from scripts.content_gen.agent import (
        lazy_poll_issue,
        mobile_prompt_issue,
        off_category_topic_issue,
        opinion_in_knowledge_issue,
        volatile_fact_issue,
    )
    from scripts.content_gen.taxonomy import format_to_tags

    settings = settings or {}
    fmt = card.content_format
    issue = (mobile_prompt_issue(card.prompt, card.labels) or lazy_poll_issue(fmt, card.prompt_en or card.prompt)
             or opinion_in_knowledge_issue(fmt, card.prompt_en or card.prompt)
             or off_category_topic_issue(category, re.sub(r"(?i)\bwomen['’]?s premier league\b", "WPL cricket",
                                                          card.prompt_en or card.prompt), card.labels_en or card.labels))
    if not issue and card.is_quiz:
        issue = volatile_fact_issue(card.prompt_en or card.prompt)
    if issue:
        return issue
    scoring = "correct_option" if card.is_quiz else "none"
    tags = format_to_tags(fmt, category)
    evidence = card.evidence(language)
    source = card.subject.url if evidence and card.subject else None
    concept = shared_concept(card.concept or None, card.prompt)
    dup = settings.get("duplicates") or {}
    issue = duplicate_reason(prompt=card.prompt, language=language, concept=concept, topic_id=None, history=history,
                             similarity_threshold=dup.get("nearSimilarity"))
    if issue:
        return issue
    if card.is_quiz:
        pages = {card.subject.url: card.subject.text} if card.subject else {}
        result = verify_moment(card.prompt, card.options, scoring_mode=scoring, content_format=fmt,
                               content_type=card.content_type, tags=tags, evidence=evidence, fetch=pages.get)
        if result.status != "verified":
            return result.reason or "unverified"
        if not evidence and not result.method.startswith("deterministic"):
            return "unverified"
        card.verdict = {"local": result.method}
    quality = settings.get("quality") or {}
    kwargs: dict[str, Any] = {}
    if quality.get("weights"):
        total = sum(quality["weights"].values()) or 1
        kwargs["weights"] = QualityWeights(**{k: v / total for k, v in quality["weights"].items()})
    if quality.get("approveThreshold") is not None:
        kwargs["thresholds"] = QualityThresholds(float(quality["approveThreshold"]), float(quality.get("reviewThreshold", 75)))
    candidate = Candidate(prompt=card.prompt, options=card.options, category=category, language=language,
                          content_format=fmt, content_type=card.content_type, scoring_mode=scoring, tags=tags,
                          content_class=content_class(category, card), source_reference=source, concept_id=concept,
                          concept_key=card.concept or None, explanation=card.explanation or None, evidence=evidence,
                          history=history)
    if evidence and card.subject:
        # The excerpt was just checked against this retrieved article.
        candidate.extra["fetch"] = {card.subject.url: card.subject.text}.get
    result_q = evaluate_candidate(candidate, **kwargs)
    card.score = result_q.overall_score
    if result_q.outcome != "approved":
        return result_q.rejection_reasons[0] if result_q.rejection_reasons else "quality-review"
    return None


def content_class(category: str, card: Card) -> str:
    if card.is_quiz:
        return "educational" if category in {"general-knowledge", "mythology"} else "evergreen"
    return "opinion"


def judge(card: Card, verdict: Any, language: str) -> str | None:
    """Fail closed: every check must be explicitly true and the blind choice must match."""
    if not isinstance(verdict, dict):
        return "verification-missing"
    choice = verdict.get("choice")
    if type(choice) is not int or choice != card.correct:
        return "verifier-disagrees"
    for name in ("supported", "unique", "clear", "plausible", "suitable", *(("translationOk",) if language == "hi" else ())):
        if verdict.get(name) is not True:
            return f"verifier-{name}"
    other = verdict.get("otherAnswer")
    if not isinstance(other, str):
        return "verifier-otherAnswer"
    if fold(other) not in {"", "none", "no", "n a", "na", "null", "empty", "nothing"} and not (
            card.labels_en and fold(other) == fold(card.labels_en[card.correct])):
        return f"verifier-other-answer: {other[:80]}"
    return None


def related_sentences(card: Card, limit: int = 4) -> list[str]:
    """Other sentences of the article from the same year, or naming a wrong option, which may hold a second answer."""
    if not card.subject or not card.excerpt:
        return []
    years = set(re.findall(r"\b(?:1[5-9]|20)\d{2}\b", card.prompt_en))
    wrong = [w for i, w in enumerate(card.labels_en) if i != card.correct and len(fold(w)) > 3]
    asked = context_terms(card.prompt_en) - context_terms(card.subject.name)
    scored: list[tuple[float, str]] = []
    for sentence in split_sentences(card.subject.text[:60000]):
        if not 30 <= len(sentence) <= 320 or sentence in card.excerpt or card.excerpt in sentence:
            continue
        same_year = any(y in sentence for y in years)
        named = any(contains_phrase(sentence, w) for w in wrong)
        if not (same_year or named):
            continue
        overlap = len(asked & context_terms(sentence))
        if same_year or overlap:
            scored.append((2 * same_year + 2 * named + overlap, sentence))
    return [s for _, s in sorted(scored, key=lambda row: -row[0])[:limit]]


# ------------------------------------------------------------------ pool run

COUNT_NAMES = ("attempted", "generated", "validated", "verified", "rejected", "held", "newlyPublished", "recovered", "failed")


@dataclass
class PoolResult:
    category: str
    language: str
    target: int
    cards: list[Card] = field(default_factory=list)
    counts: Counter[str] = field(default_factory=lambda: Counter({n: 0 for n in COUNT_NAMES}))
    rejections: list[dict[str, str]] = field(default_factory=list)
    error: str = ""
    deferred: str = ""
    tried: set[str] = field(default_factory=set)
    # Verified or validated surplus, used only when the API turns a chosen card away.
    spares: list[Card] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.category}:{self.language}"

    def reject(self, prompt: str, stage: str, reason: str) -> None:
        self.counts["rejected"] += 1
        self.rejections.append({"prompt": prompt[:200], "stage": stage, "reason": reason[:200]})


_DEBUT = re.compile(r"(?i)\b(debut\w*|first (?:[\w-]+ ){0,2}(film|movie|lead\w*|starring|acting|screen|television|tv|show|serial|single|song|album|role|direct\w*)"
                    r"|(start|start(ed)?|beg[ai]n|launch(ed)?) .{0,25}(career|acting|directing|as an? (actor|actress|director|lead))"
                    r"|launch(ed|ing)? (his|her|their)|began (his|her|their)|start(ed)? (his|her|their))\b")
_VENUE = re.compile(r"(?i)^where was .{0,60}\b(final|match|tournament|cup|trophy)\b.{0,30}\b(played|held|hosted)|"
                    r"\bwhich (venue|stadium|ground|city) hosted\b")
_SCOPED_Q = re.compile(r"(?i)^(which|what) (french|german|spanish|italian|english|dutch|portuguese|brazilian|argentine|australian|"
                       r"japanese|chinese|russian) (club|team|side|city|town|region|company|university|river)\b")
_TRANSFER_Q = re.compile(r"(?i)^(which|what) (?:[\w-]+ ){0,2}(club|team|side|franchise)\b.*\b(join(ed)?|sign(ed)?|move[d]?|bought|buy)\b")
_ORIGIN_Q = re.compile(r"(?i)\b(state|cuisine|region|origin\w*|come from|comes from|typical|speciality|specialty|delicacy)\b")
_AGENCY_Q = re.compile(r"(?i)^(which|what) (?:[\w-]+ ){0,2}(company|agency|label|division|entertainment)\b.*\b(form\w*|creat\w*|launch\w*|establish\w*|debut\w*)\b")
_KIN_Q = re.compile(r"(?i)(?:'s|’s|the|whose) (?:(?:elder|younger|twin|divine) )?(father|mother|brother|sister|son|daughter|wife|husband)\b")
_AWARD = re.compile(r"(?i)\b(award|prize|filmfare|oscar|honou?r)\b")


def _similar_in_batch(card: Card, others: list[Card], *, strict: bool = True) -> str | None:
    from app.modules.content.duplicates import token_similarity

    for other in others:
        if card.subject_key and card.subject_key == other.subject_key:
            return "same-subject-in-batch"
        if {s.sid + s.title for s in card.versus} & {s.sid + s.title for s in [*other.versus, *([other.subject] if other.subject else [])]}:
            return "same-subject-in-batch"
        if card.subject and any(card.subject.title == s.title for s in other.versus):
            return "same-subject-in-batch"
        if strict and opening(card.prompt) == opening(other.prompt):
            return "repeated-template"
        if strict and card.is_quiz and other.is_quiz and _AWARD.search(card.prompt_en) and _AWARD.search(other.prompt_en):
            return "too-many-award-questions"
        if strict and card.is_quiz and other.is_quiz and _DEBUT.search(card.prompt_en) and _DEBUT.search(other.prompt_en):
            return "too-many-debut-questions"
        if strict and card.is_quiz and other.is_quiz and _VENUE.search(card.prompt_en) and _VENUE.search(other.prompt_en):
            return "too-many-venue-questions"
        if strict and card.is_quiz and other.is_quiz and _TRANSFER_Q.search(card.prompt_en) and _TRANSFER_Q.search(other.prompt_en):
            return "too-many-transfer-questions"
        if strict and card.is_quiz and other.is_quiz and _AGENCY_Q.search(card.prompt_en) and _AGENCY_Q.search(other.prompt_en):
            return "too-many-agency-questions"
        if strict and card.is_quiz and other.is_quiz and (kin := _KIN_Q.search(card.prompt_en)) and (kin2 := _KIN_Q.search(other.prompt_en)) \
                and kin.group(1).lower() == kin2.group(1).lower():
            return "repeated-relationship-question"
        if token_similarity(card.prompt, other.prompt) >= 0.45:
            return "near-duplicate-in-batch"
        if card.is_quiz and other.is_quiz and card.labels_en and other.labels_en and (strict or _ORIGIN_Q.search(card.prompt_en)) \
                and same_answer(card.labels_en[card.correct], other.labels_en[other.correct]):
            return "repeated-answer"
        if card.is_quiz and other.is_quiz and NUMERIC.match(card.labels_en[card.correct] if card.labels_en else "x") \
                and NUMERIC.match(other.labels_en[other.correct] if other.labels_en else "x"):
            return "too-many-numeric-answers"
        if card.concept and card.concept == other.concept:
            return "concept-duplicate"
    return None


def mix_poll_formats(polls: list[Card], rng: random.Random) -> list[Card]:
    """Keep this-or-that in the mix: lead with one in about 40% of batches, then alternate."""
    pair = [c for c in polls if c.content_format == "this_or_that"]
    rest = [c for c in polls if c.content_format != "this_or_that"]
    if not pair or not rest:
        return polls
    first, second = (pair, rest) if rng.random() < 0.4 else (rest, pair)
    mixed = [c for group in zip(first, second, strict=False) for c in group]
    mixed += first[len(second):] + second[len(first):]
    return sorted(mixed, key=lambda c: not has_picturable_subject(c))


def has_picturable_subject(card: Card) -> bool:
    return bool(image_plan(card)[0])


_DEPICTED_Q = re.compile(r"(?i)\b(mount|vahana|vehicle|rides?|riding|weapons?|wield\w*|holds?|holding|colou?r|animal|bird)\b")


_PLACE_OF_ORIGIN_Q = re.compile(r"(?i)\b(which|what) (indian )?(city|town|state|region|cuisine)\b")


def plays_an_option(card: Card, subject: Subject) -> bool:
    """'Ganesh Gaitonde (Nawazuddin Siddiqui)': the pictured actor plays one of the options."""
    actor = re.escape(subject.pictured_name)
    for label in card.labels_en:
        name = re.escape(label)
        if re.search(rf"(?i){name}\s*\((?:played |portrayed )?(?:by )?{actor}|{actor}\s*\((?:as )?{name}|"
                     rf"{actor},? (?:who )?(?:as|plays|played|portrays|portrayed|essays|essayed|stars as|starred as) (?:the (?:role|character) of )?{name}|"
                     rf"{name},? (?:is |was )?(?:played|portrayed|essayed|enacted) by {actor}", subject.text or card.excerpt):
            return True
    return False


def image_plan(card: Card) -> tuple[list[tuple[str, Subject]], str]:
    """Which subjects may illustrate this card: [("prompt"|"0"|"1", subject)]."""
    if card.versus:
        if all(s.image and (fi.names_subject(label, s.pictured_name, fi.subject_kind(s.pictured["description"]))
                            or (s.related and fi.names_subject(label, s.title)))
               for s, label in zip(card.versus, card.labels_en, strict=False)):
            return [(str(i), s) for i, s in enumerate(card.versus)], ""
    subject = card.subject
    if subject is None:
        return [], "no-subject"
    if not subject.image:
        return [], "no-licensed-image"
    kind = fi.subject_kind(subject.pictured["description"])
    text = card.prompt_en or card.prompt
    named = fi.names_subject(text, subject.pictured["title"], kind) or (
        not subject.related and subject.page.get("requested") and fi.names_subject(text, subject.page["requested"], kind))
    if not named and subject.pictured.get("hindi") and DEVANAGARI.search(card.prompt):
        named = contains_phrase(card.prompt, subject.pictured["hindi"])
    if not named and subject.related and fi.names_subject(text, subject.title):
        # A poster-less work may be shown through its lead, when the work's article names them.
        # Beside a question asking for another person, that face would mislead.
        if card.is_quiz and _TEAM_Q.search(text) and _YEAR.search(subject.title):
            return [], "image-could-mislead"
        if card.is_quiz and re.search(r"\b(did|does|was|is) [A-Z][a-z]+ [A-Z][a-z]+ (play|portray|essay|act|enact)\b|\bplayed by [A-Z]", text) \
                and re.search(r"(?i)\b(role|character|part)\b", text):
            return [], "image-could-mislead"
        if card.is_quiz and plays_an_option(card, subject):
            return [], "image-would-reveal-answer"
        if card.is_quiz and _CAST_Q.search(text):
            crew = re.search(r"(?i)\b(direct|compos|produc|creat|wr[io]t|choreograph)", text)
            if not crew or re.search(r"(?i)director|filmmaker|producer|composer|writer|creator", subject.pictured["description"]):
                return [], "image-could-mislead"
        named = True
    if not named:
        return [], "subject-not-in-question"
    if card.is_quiz:
        answer = card.labels_en[card.correct]
        if fi.reveals_answer(subject.pictured["title"], answer, kind):
            return [], "image-would-reveal-answer"
        if any(fi.names_subject(label, subject.pictured["title"], kind) or contains_phrase(subject.pictured_name, label)
               for label in card.labels_en):
            return [], "image-matches-an-option"
        info = subject.image
        if len(fold(answer)) > 3 and contains_phrase(info.get("file", "").replace("_", " "), answer) and not (
                kind == "thing" and _PLACE_OF_ORIGIN_Q.search(text)
                and re.search(r"(?i)\b(dish|food|snack|sweet|dessert|bread|curry|cuisine|beverage|drink|confection\w*|rice|soup)\b",
                              subject.pictured["description"])):
            # A photo of a dish does not show the place its file name mentions.
            return [], "image-would-reveal-answer"
        if _DEPICTED_Q.search(text) and len(fold(answer)) > 3 and contains_phrase(
                f"{info.get('description', '')} {info.get('categories', '')}", answer):
            return [], "image-would-reveal-answer"
    return [("prompt", subject)], ""


def generate_pool(job: dict[str, Any], *, ledger: BudgetLedger, history: list[PublishedPrompt], recent_prompts: list[str],
                  recent_subjects: list[str], registry: fi.ImageRegistry, settings: dict[str, Any] | None = None,
                  headlines: list[dict[str, Any]] | None = None, call: Callable[..., Any] = chat_json,
                  finder: Callable[..., list[Subject]] = discover, rng: random.Random | None = None,
                  sleep: Callable[[float], None] = time.sleep, result: PoolResult | None = None,
                  retry_only: bool = False) -> PoolResult:
    """One pass over a pool. With retry_only, spend spare budget to fill a shortfall."""
    category, language = job["category"], job["language"]
    target = int(job["count"])
    quiz_target, poll_target = int(job.get("quizTarget") or 0), int(job.get("pollTarget") or 0)
    settings = settings or {}
    rng = rng or random.Random()
    result = result or PoolResult(category, language, target)
    key = result.key
    have_q = sum(c.is_quiz for c in result.cards)
    need_q, need_p = max(0, quiz_target - have_q), max(0, poll_target - (len(result.cards) - have_q))
    # Polls that filled in for missing quizzes give way when a retry finds quizzes.
    filler = [c for c in result.cards if not c.is_quiz][poll_target:] if retry_only and need_q else []
    if retry_only and need_q and ledger.blocked("verification", key, retry=True):
        filler = []
        need_q = 0
        if poll_target and category != "general-knowledge":
            need_p = target - len(result.cards)
    if need_q + need_p == 0:
        return result
    budget_n = ledger.budget.candidates_per_pool
    ask_q = min(8, max(need_q * 2 + 1, round(budget_n * need_q / (need_q + need_p)))) if need_q else 0
    ask_p = min(7, max(need_p + 2, budget_n - ask_q if not need_q else need_p + 2)) if need_p else 0

    subjects: list[Subject] = []
    themes: list[str] = []
    if category in SUBJECTS:
        # Discovery costs no model calls, so a dropped connection is retried in place.
        for attempt in range(2):
            try:
                subjects = finder(category, language, want=min(10, max(5, ask_q + min(ask_p, 3))), recent=recent_subjects,
                                  registry=registry, rng=rng, headlines=headlines, need_facts=bool(need_q),
                                  exclude={c.subject_key for c in result.cards} | result.tried)
                result.error = "" if subjects else "sources-unavailable"
            except Exception as exc:  # noqa: BLE001
                subjects, result.error = [], f"discovery-failed: {exc}"[:200]
            if subjects:
                break
            if attempt == 0:
                sleep(ledger.budget.retry_backoff_seconds)
        if not subjects:
            return result
        result.tried |= {s.title for s in subjects}
    else:
        pool_themes = POLL_THEMES.get(category, [])
        seen = {fold(s) for s in recent_subjects[:30]}
        themes = [t for t in pool_themes if fold(t) not in seen] or list(pool_themes)
        themes = rng.sample(themes, min(len(themes), ask_p + 1))

    overrides = settings.get("promptOverrides") or {}
    suffix = " ".join(filter(None, [settings.get("promptSuffix") or "", overrides.get(f"{category}:{language}") or overrides.get(category) or ""]))
    feedback = [f"{r['reason']}: {r['prompt'][:80]}" for r in result.rejections[-8:]] if retry_only else None
    messages = generation_messages(category, language, subjects, quizzes=ask_q, polls=ask_p, avoid=recent_prompts,
                                   rng=rng, feedback=feedback, themes=themes, suffix=suffix)
    try:
        if retry_only:
            sleep(ledger.budget.retry_backoff_seconds)
        payload = budgeted_call(ledger, "generation", key, messages, retry=retry_only, temperature=0.7, call=call)
    except BudgetExhausted as exc:
        if not retry_only:
            result.deferred = str(exc)
        return result
    except Exception as exc:  # noqa: BLE001
        result.counts["attempted"] += 1
        result.error = f"generation-failed: {exc}"[:200]
        # Nothing was written about these subjects, so a retry may use them again.
        result.tried -= {s.title for s in subjects}
        return result
    result.counts["attempted"] += 1
    result.error = ""
    raw_cards = list(payload.get("cards") or []) if isinstance(payload.get("cards"), list) else []
    for name, kind in (("quizzes", "quiz"), ("polls", "poll")):
        for raw in payload.get(name) if isinstance(payload.get(name), list) else []:
            if isinstance(raw, dict):
                raw_cards.append({**raw, "kind": "quiz" if kind == "quiz" else (raw.get("kind") if raw.get("kind") == "this_or_that" else "poll")})
    if not raw_cards:
        result.error = "generation-empty"
        return result

    by_id = {s.sid: s for s in subjects}
    quizzes: list[Card] = []
    polls: list[Card] = []
    for raw in raw_cards[:16]:
        if isinstance(raw, dict) and ((raw.get("kind") == "quiz" and not need_q) or (raw.get("kind") != "quiz" and not need_p)):
            continue
        result.counts["generated"] += 1
        prompt = _text(_unpair(raw).get("prompt")) if isinstance(raw, dict) else ""
        try:
            card, issue = build_card(raw, category=category, language=language, subjects=by_id, rng=rng, themes=themes)
            if card and not issue:
                issue = quality_issue(card, category=category, language=language, history=history, settings=settings)
        except Exception as exc:  # noqa: BLE001 - one malformed candidate must not sink the pool
            card, issue = None, f"validation-error: {type(exc).__name__}"
        if card and not issue:
            issue = _similar_in_batch(card, [*result.cards, *(quizzes if card.is_quiz else polls)], strict=False)
        if issue or card is None:
            result.reject(prompt, "validation", issue or "invalid")
            continue
        result.counts["validated"] += 1
        (quizzes if card.is_quiz else polls).append(card)

    quizzes.sort(key=lambda c: (not has_picturable_subject(c), -c.score))
    polls.sort(key=lambda c: (not has_picturable_subject(c), -c.score))
    polls = mix_poll_formats(polls, rng)
    verified: list[Card] = []
    if quizzes:
        batch = quizzes[: need_q + 3]
        try:
            reply = budgeted_call(ledger, "verification", key, verification_messages(batch, category, language),
                                  retry=retry_only, temperature=0.0, call=call)
            rows = reply.get("results") if isinstance(reply.get("results"), list) else []
            verdicts = {row.get("id"): row for row in rows if isinstance(row, dict) and type(row.get("id")) is int}
        except Exception as exc:  # noqa: BLE001 - fail closed for quizzes only
            verdicts = {}
            result.error = f"verification-failed: {exc}"[:200]
        for i, card in enumerate(batch):
            issue = judge(card, verdicts.get(i), language)
            if issue:
                detail = _text((verdicts.get(i) or {}).get("issue"))
                result.reject(card.prompt, "verification", f"{issue}: {detail}" if detail else issue)
                continue
            card.verdict["model"] = "passed"
            result.counts["verified"] += 1
            verified.append(card)
    if not retry_only:
        ledger.release(key, "verification")

    chosen = [c for c in result.cards if c not in filler]

    def take(pool: list[Card], n: int) -> None:
        # Prefer varied wording first; a shared opening alone does not waste a verified card.
        for strict in (True, False):
            for card in pool:
                if n <= 0 or len(chosen) >= target:
                    return
                if card not in chosen and not _similar_in_batch(card, chosen, strict=strict):
                    chosen.append(card)
                    n -= 1

    take(polls, need_p)
    take(verified, need_q)
    take(filler, target)
    # Fill any gap with surplus cards of an allowed kind.
    take(verified, target)
    if poll_target and category != "mythology":
        take(polls, min(target, 2) if quiz_target else target)
    chosen.sort(key=lambda c: not c.is_quiz)
    result.cards = chosen
    spare_pool = [*result.spares, *verified, *(polls if poll_target else [])]
    result.spares = [c for c in spare_pool if c not in chosen][:4]
    return result
