"""Source-grounded replenishment for identification mini-game packs.

Subjects come from the curated catalogue and skip everyone already in the pack.
Each hint must cite a sentence retrieved from that subject's article, and an
independent verification call must identify the subject from the hints alone.
"""

from __future__ import annotations

import json
import random
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from typing import Any

from app.modules.content.budget import DEFAULT_BUDGET, Budget, BudgetExhausted, BudgetLedger
from app.modules.content.game_metrics import Candidate, GameMetrics
from app.modules.content.game_replenish import concept_key, generated_id, prepare_generated_item
from app.modules.content.grounding import (
    _loose,
    alias_plausible,
    contains_phrase,
    context_terms,
    fold,
    mentions_loosely,
    unsupported_names,
)
from app.modules.content.sources import wiki_extract, wiki_url
from scripts.content_gen import feed_images as fi
from scripts.content_gen import grounded as g
from scripts.content_gen.grounded_subjects import SUBJECTS

PACKS: dict[str, dict[str, Any]] = {
    "cricketer": {"category": "cricket", "tags": ["cricket", "sports"], "what": "cricketer",
                  "groups": {"bat": "batter", "bowl": "bowler", "all": "all-rounder", "wk": "wicketkeeper"}},
    "footballer": {"category": "football", "tags": ["football", "sports"], "what": "footballer",
                   "groups": {"fwd": "forward", "mid": "midfielder, defender or goalkeeper", "leg": "retired legend",
                              "ind": "Indian player"}},
    "myth_figure": {"category": "mythology", "tags": ["mythology"], "what": "figure from Hindu mythology",
                    "groups": {"god": "god", "goddess": "goddess", "hero": "hero, sage or ally", "villain": "antagonist"}},
}
_NOT_FIGURE = {"Samudra Manthan", "Amrita", "Sudarshana Chakra", "Trishula", "Kurukshetra War", "Bhagavad Gita", "Ramayana",
               "Mahabharata", "Savitri and Satyavan", "Murugan", "Navagraha", "Mount Kailash", "Ayodhya", "Dwarka", "Lanka",
               "Pushpaka Vimana", "Swayamvara", "Ashvamedha", "Shumbha and Nishumbha", "Gajendra Moksha", "Govardhan Hill",
               "Yamuna in Hinduism", "Nala (Ramayana)", "Ronaldo (Brazilian footballer)", "Kamakhya",
               "Mohammad Azharuddin", "Navjot Singh Sidhu", "Ajay Jadeja", "Lava (Ramayana)", "Kusha (Ramayana)"}
_DANGLING = re.compile(r"(?i)\b(the club|the team|the side|the epic|the franchise|the tournament|the series|the match|the film|the war|"
                       r"(in|during|for) (his |her |their |the )?first season|that (year|season|match)|there)\s*$|\b(with|for|at|joined) the (club|team|side)\b|"
                       r"\b(the formation|the curse|\d{4} tournament|only)\b|^(represents|plays|captains|holds|coaches|leads)\b|\ball-time\b|"
                       r"\b(ranji trophy|vijay hazare|under-1[0-9]|u-?1[0-9]|under-2[0-9]|county)\b")
_COMMON_PARTS = {"singh", "kumar", "khan", "sharma", "de", "van", "di", "junior", "सिंह", "कुमार", "खान", "शर्मा"}
_EMOJI = re.compile(r"[\u2190-\u2BFF\U0001F000-\U0001FAFF\u20E3]")


def game_ledger(cfg: dict[str, Any] | None) -> BudgetLedger:
    """A separate, capped budget so mini-games never draw on the feed's calls."""
    merged = {**DEFAULT_BUDGET, **(cfg or {})}
    jobs = max(0, int(merged["gameJobsPerRun"]))
    # One spare call of each kind, shared by the run, covers a dropped connection.
    spare = 1 if jobs else 0
    return BudgetLedger(replace(Budget.from_config(merged), generation_calls=jobs + spare, verification_calls=jobs + spare,
                                max_retries_per_pool=spare, max_runtime_seconds=600, max_cost_usd=0.05))


class SourcesUnavailable(RuntimeError):
    pass


_TRANSIENT = re.compile(r"^(provider-unreachable|provider-connection-dropped|provider-http-(429|5\d\d)|timeout|invalid-json)")


def _call(ledger: BudgetLedger, kind: str, pool: str, messages: list[dict[str, str]], *, temperature: float,
          call: Callable[..., Any], sleep: Callable[[float], None]) -> dict[str, Any]:
    try:
        return g.budgeted_call(ledger, kind, pool, messages, retry=False, temperature=temperature, call=call)
    except g.ModelError as exc:
        if not _TRANSIENT.match(str(exc)) or any(r.retry and r.kind == kind for r in ledger.records) \
                or ledger.blocked(kind, pool, retry=True):
            raise
    sleep(ledger.budget.retry_backoff_seconds)
    return g.budgeted_call(ledger, kind, pool, messages, retry=True, temperature=temperature, call=call)


def _key(name: str) -> str:
    return " ".join(_loose(w) for w in fold(name).split())


def known_names(peers: list[dict[str, Any]]) -> tuple[set[str], set[str]]:
    names = {_key(str(n)) for p in peers for n in (p.get("answer"), *(p.get("aliases") or [])) if n}
    return names, {concept_key(str(p.get("id") or "")) for p in peers}


def catalogue(pack_id: str, peers: list[dict[str, Any]], rng: random.Random) -> list[str]:
    names, concepts = known_names(peers)
    rows = [a for a, p in SUBJECTS[PACKS[pack_id]["category"]]
            if a == p and a not in _NOT_FIGURE and not re.search(r"\d", a)
            and _key(fi.base_title(a)) not in names and generated_id(pack_id, a, "en") not in concepts]
    # The catalogue lists the best-known subjects first; draw from the head with some variety.
    head = rows[:40]
    rng.shuffle(head)
    return head


def _fits(pack_id: str, description: str) -> bool:
    low = description.lower()
    if pack_id == "cricketer":
        return "cricketer" in low
    if pack_id == "footballer":
        return bool(re.search(r"footballer|football player|soccer player", low))
    if re.search(r"\b(born|film|television)\b", low):
        return False
    # "Warrior in the epic Mahabharata" and "goddess of the river Ganges" describe figures.
    if re.search(r"\b(god|goddess|deity|character|hero|heroine|warrior|king|queen|prince|princess|sage|guru|demon\w*|antagonist|"
                 r"son|daughter|wife|husband|brother|sister|father|mother|consort|pandava|kaurava|patriarch|personification)\b", low):
        return True
    return not re.search(r"\b(city|town|river|mountain|hill|text|epic|ritual|weapon|festival|concept)\b", low)


def _evidence(text: str, name: str) -> tuple[str, str] | None:
    """(excerpt, form of the name it contains), copied from the article."""
    from app.modules.content.verification import _norm

    words = name.split()
    forms = [name, *([words[-1]] if len(words) > 1 and len(words[-1]) > 3 else [])]
    sentences = g.split_sentences(text[:3000])
    for form in forms:
        for sentence in sentences:
            if 20 <= len(sentence) <= 600 and contains_phrase(sentence, form) and _norm(form) in _norm(sentence) \
                    and not re.search(r"\b(not|never|no longer)\b", _norm(sentence)):
                return sentence, form
    return None


def load_subjects(pack_id: str, language: str, peers: list[dict[str, Any]], want: int, rng: random.Random) -> list[dict[str, Any]]:
    names, _ = known_names(peers)
    titles = catalogue(pack_id, peers, rng)
    pages = fi.lookup_pages(titles)
    if titles and not pages:
        raise SourcesUnavailable
    picked = []
    for title in titles:
        page = pages.get(title)
        if not page or not _fits(pack_id, page["description"]) or _key(fi.base_title(page["title"])) in names:
            continue
        hindi = page.get("hindi") or ""
        if language == "hi" and hindi and _key(hindi) in names:
            continue
        picked.append(page)
        if len(picked) >= want:
            break
    with ThreadPoolExecutor(max_workers=6) as pool:
        articles = list(pool.map(lambda p: wiki_extract(p["title"], timeout=12), picked))
    if picked and not any(articles):
        raise SourcesUnavailable
    out = []
    for page, article in zip(picked, articles, strict=True):
        if not article or article["disambiguation"]:
            continue
        name = fi.base_title(page["requested"])
        proof = _evidence(article["text"], name)
        facts = [f["text"] for f in g.article_facts(article["raw"], limit=8, rng=rng)]
        if not proof or len(facts) < 3:
            continue
        out.append({"id": f"S{len(out) + 1}", "title": page["requested"], "name": name, "hindi": page.get("hindi") or "",
                    "about": page["description"], "url": wiki_url(article["title"]), "proof": proof, "facts": facts})
    return out


def generation_messages(pack_id: str, language: str, subjects: list[dict[str, Any]], used_emoji: list[str]) -> list[dict[str, str]]:
    spec = PACKS[pack_id]
    hint = '{"fact":"S1.2","en":"...","hi":"..."}' if language == "hi" else '{"fact":"S1.2","en":"..."}'
    name = '"hindiName":"...",' if language == "hi" else ""
    rules = [
        f"Write clues for a 'guess the {spec['what']}' mobile game played by casual Indian fans.",
        f'Return JSON: {{"items":[{{"subject":"S1",{name}"group":"...","emoji":"🏹🎯","difficulty":0.4,"hints":[{hint},{hint}]}}]}}. One item per subject.',
        "Each item has exactly two hints, each citing a different supplied fact. A hint is a short phrase of 3-8 words, at most 55 characters, "
        "stating one thing that the cited fact directly says. Copy names and years from the fact. Add nothing from memory.",
        "Never include any part of the subject's name or a nickname containing it. The first hint is broader; together the two hints must point to this subject alone.",
        "Every hint describes the subject themself, starting with a verb or a noun phrase ('Captained ...', 'Younger brother of ...'). "
        "Never write a hint about someone or something else, and never leave a dangling reference such as 'the club', 'the epic' or 'in first season'.",
        "Choose the two facts fans most associate with the subject. Use the past tense for sport. Never claim someone is the 'only' one or holds a record. Avoid birth dates, months, current roles, career totals, transfer fees, "
        "civilian awards, youth or domestic cricket and obscure details.",
        "group is one of: " + "; ".join(f"{k} = {v}" for k, v in spec["groups"].items()) + ".",
        "emoji is two or three emoji that suggest the subject. Every item's emoji must differ from each other and from usedEmoji.",
        "difficulty is between 0.2 and 0.7.",
    ]
    if language == "hi":
        rules.append("hindiName is the subject's name spelled the way Indian Hindi media write it (वेन रूनी, ज़्लाटन इब्राहिमोविच).")
        rules.append("`hi` is the same hint in natural, everyday Hindi in Devanagari only, with ordinary digits. No Latin letters.")
    if pack_id == "myth_figure":
        rules.append("Be respectful towards deities.")
    payload = {"subjects": [{"id": s["id"], "name": s["name"], "about": s["about"],
                             "facts": {f"{s['id']}.{i + 1}": f for i, f in enumerate(s["facts"])}} for s in subjects],
               "usedEmoji": used_emoji}
    return [{"role": "system", "content": "\n".join(rules)}, {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]


def reveals(hint: str, name: str) -> bool:
    if mentions_loosely(hint, name):
        return True
    return any(len(w) > 2 and w not in _COMMON_PARTS and mentions_loosely(hint, w) for w in fold(name).split())


def build(raw: Any, subjects: dict[str, dict[str, Any]], pack_id: str, language: str, used_emoji: set[str]) -> tuple[dict | None, str]:
    if not isinstance(raw, dict) or raw.get("subject") not in subjects:
        return None, "unknown-subject"
    subject = subjects[raw["subject"]]
    hints = raw.get("hints")
    if not isinstance(hints, list) or len(hints) != 2 or not all(isinstance(h, dict) for h in hints):
        return None, "invalid-hints"
    cited, english, shown = [], [], []
    for hint in hints:
        match = re.fullmatch(rf"{subject['id']}\.(\d+)", str(hint.get("fact") or ""))
        if not match or not 1 <= int(match.group(1)) <= len(subject["facts"]) or match.group(1) in cited:
            return None, "unknown-fact"
        cited.append(match.group(1))
        fact = subject["facts"][int(match.group(1)) - 1]
        en = g._text(hint.get("en"))
        text = g._text(hint.get("hi")) if language == "hi" else en
        if not 8 <= len(en) <= 70 or not 6 <= len(text) <= 80:
            return None, "hint-length"
        if g.language_issue(language, text, [text]):
            return None, "hint-language"
        if reveals(en, subject["name"]) or (language == "hi" and reveals(text, subject["hindi"])):
            return None, "hint-reveals-answer"
        if set(re.findall(r"\d+", fold(en))) - set(re.findall(r"\d+", fold(fact))):
            return None, "hint-number-not-in-evidence"
        if set(re.findall(r"\d+", fold(text))) - set(re.findall(r"\d+", fold(fact))):
            return None, "hint-number-not-in-evidence"
        if unsupported_names(en, f"{fact} {subject['about']}", subject["name"]) or not context_terms(en) & context_terms(fact):
            return None, "hint-not-in-evidence"
        if g._UNSAFE.search(en) or g._UNSAFE_HI.search(text) or g._VOLATILE_Q.search(en):
            return None, "unsuitable-hint"
        english.append(en)
        shown.append(text)
        if _DANGLING.search(en):
            return None, "weak-hint"
    answer = subject["name"]
    if language == "hi":
        answer = g._text(raw.get("hindiName")) or subject["hindi"]
        if not g.DEVANAGARI.search(answer) or g.LATIN.search(answer) or len(answer) > 40:
            return None, "invalid-hindi-name"
        if fold(answer) != fold(subject["hindi"]) and not alias_plausible(answer, subject["name"]):
            return None, "implausible-hindi-name"
        if any(reveals(text, answer) for text in shown):
            return None, "hint-reveals-answer"
    group = raw.get("group")
    if group not in PACKS[pack_id]["groups"]:
        return None, "invalid-group"
    emoji = g._text(raw.get("emoji")).replace(" ", "")
    if not _EMOJI.search(emoji) or re.search("[🔫🔪💀🩸]", emoji) or re.search(r"[A-Za-z\u0900-\u097F]", emoji) or len(emoji) > 24 or emoji in used_emoji:
        return None, "invalid-emoji"
    difficulty = raw.get("difficulty")
    return {"subject": subject, "answer": answer, "group": group, "emoji": emoji, "hints": shown, "hintsEn": english,
            "facts": [subject["facts"][int(c) - 1] for c in cited],
            "difficulty": min(0.8, max(0.2, float(difficulty))) if isinstance(difficulty, (int, float)) else 0.45}, ""


def verification_messages(pack_id: str, language: str, items: list[dict[str, Any]]) -> list[dict[str, str]]:
    system = (
        f"You check clues for a 'guess the {PACKS[pack_id]['what']}' game. Each item gives the intended answer, two clues and one supporting fact per clue.\n"
        'Return JSON: {"results":[{"id":0,"supported":bool,"distinctive":bool,"fair":bool,"translationOk":bool}]}.\n'
        "Be strict; when in doubt answer false.\n"
        "supported: each clue is directly and accurately established by its own fact, without distortion. False if a fact is about someone else.\n"
        "Also false for 'only' claims and records that may have been broken, and for present-tense club or captaincy.\n"
        "distinctive: the two clues together fit only this figure among well-known ones, and neither clue contains their name. "
        "False if either clue is about another person or thing, or refers to 'the club' or 'the epic' without saying which.\n"
        "fair: a casual Indian fan could reasonably guess it from these clues; the clues are respectful, grammatical and will stay true. "
        "False for obscure domestic or youth statistics and minor details.\n"
        "translationOk: for Hindi, shownName is a spelling Indian readers recognise for answer, and each clue means the same as cluesEn "
        "and reads naturally. True for English."
    )
    rows = [{"id": i, "answer": it["subject"]["name"], "clues": it["hints"], "facts": it["facts"],
             **({"cluesEn": it["hintsEn"], "shownName": it["answer"]} if language == "hi" else {})}
            for i, it in enumerate(items)]
    return [{"role": "system", "content": system}, {"role": "user", "content": json.dumps({"items": rows}, ensure_ascii=False)}]


def judge(item: dict[str, Any], verdict: Any, language: str) -> str | None:
    if not isinstance(verdict, dict):
        return "verification-missing"
    for check in ("supported", "distinctive", "fair", *(("translationOk",) if language == "hi" else ())):
        if verdict.get(check) is not True:
            return f"verifier-{check}"
    return None


def to_item(item: dict[str, Any], pack_id: str, locale: str, language: str) -> dict[str, Any]:
    subject = item["subject"]
    excerpt, form = subject["proof"]
    answer = item["answer"]
    aliases = [form] if form != answer else []
    return prepare_generated_item(pack_id, locale, {
        "conceptKey": subject["title"], "answer": answer, "aliases": aliases, "hints": item["hints"],
        "categories": list(PACKS[pack_id]["tags"]), "difficulty": item["difficulty"], "distractorGroup": item["group"],
        "media": [{"kind": "emoji", "value": item["emoji"]}],
        "evidence": [{"source": subject["url"], "excerpt": e} for e in dict.fromkeys([excerpt, *item["facts"]])],
    })


def generate(pack_id: str, locale: str, count: int, peers: list[dict[str, Any]], ledger: BudgetLedger, *,
             call: Callable[..., Any] = g.chat_json, loader: Callable[..., list[dict[str, Any]]] = load_subjects,
             rng: random.Random | None = None, sleep: Callable[[float], None] = time.sleep,
             metrics: GameMetrics | None = None,
             ) -> tuple[list[dict[str, Any]], list[str]]:
    """Return verified candidates and the reasons others were dropped.

    `metrics`, when given, receives one entry per generated candidate. Returned
    candidates stay open there, in the same order, for the caller to settle.
    """
    language = "hi" if locale.lower().startswith("hi") else "en"
    pool = f"game:{pack_id}:{locale}"
    rng = rng or random.Random()
    track = metrics if metrics is not None else GameMetrics(run_id="", pack_id=pack_id, locale=locale)

    def stop(reason: str, earlier: list[str] | None = None) -> tuple[list[dict[str, Any]], list[str]]:
        track.error(reason)
        track.abandon(reason, stage="verification")
        return [], [*(earlier or []), reason]

    subjects = []
    for attempt in range(2):
        try:
            subjects = loader(pack_id, language, peers, min(12, count + 3), rng)
            break
        except SourcesUnavailable:
            if attempt:
                return stop("sources-unavailable")
            track.retries += 1
            sleep(ledger.budget.retry_backoff_seconds)
    if not subjects:
        return stop("no-new-subjects")
    used = {str(m.get("value")) for p in peers if p.get("locale") == locale for m in p.get("media") or [] if isinstance(m, dict)}
    taken, _ = known_names(peers)
    ledger.reserve(pool, PACKS[pack_id]["category"])
    dropped: list[str] = []
    try:
        reply = _call(ledger, "generation", pool, generation_messages(pack_id, language, subjects, sorted(used)),
                      temperature=0.5, call=call, sleep=sleep)
        by_id = {s["id"]: s for s in subjects}
        names = {s["id"]: s["name"] for s in subjects}
        items = []
        tracked: list[Candidate] = []
        for raw in reply.get("items") if isinstance(reply.get("items"), list) else []:
            sid = raw.get("subject") if isinstance(raw, dict) else None
            sid = sid if isinstance(sid, str) else None
            entry = track.add(names.get(sid, ""))
            item, reason = build(raw, by_id, pack_id, language, used)
            if item and _key(item["answer"]) in taken:
                item, reason = None, "duplicate-answer"
            if item is None:
                dropped.append(reason)
                # Reporting only: name repeated subjects and clues as duplicates.
                emoji = g._text(raw.get("emoji")).replace(" ", "") if isinstance(raw, dict) else ""
                if reason == "unknown-subject" and sid in names:
                    track.reject(entry, "build", "duplicate-subject")
                elif reason == "invalid-emoji" and emoji in used:
                    track.reject(entry, "build", "duplicate-clue")
                else:
                    track.reject(entry, "build", reason)
                continue
            by_id.pop(item["subject"]["id"])
            used.add(item["emoji"])
            items.append(item)
            tracked.append(entry)
        if not items:
            return [], dropped
        checked = _call(ledger, "verification", pool, verification_messages(pack_id, language, items),
                        temperature=0, call=call, sleep=sleep)
    except BudgetExhausted as exc:
        return stop(str(exc), dropped)
    except g.ModelError as exc:
        # Nothing unverified leaves here; the caller decides whether the run failed.
        return stop(f"model-failed: {exc}"[:160], dropped)
    finally:
        track.retries += sum(1 for r in ledger.records if r.pool == pool and r.retry)
        ledger.release(pool)
    results = checked.get("results") if isinstance(checked.get("results"), list) else []
    verdicts = {r.get("id"): r for r in results if isinstance(r, dict) and type(r.get("id")) is int}
    out = []
    for i, item in enumerate(items):
        reason = judge(item, verdicts.get(i), language)
        if reason:
            dropped.append(reason)
            track.reject(tracked[i], "verification", reason)
        else:
            out.append(to_item(item, pack_id, locale, language))
            tracked[i].item_id, tracked[i].label = out[-1]["id"], str(out[-1].get("answer") or "")[:120]
            if len(out) > count:
                tracked[i].validated = True
                track.settle(tracked[i], "surplus", stage="selection")
    return out[:count], dropped
