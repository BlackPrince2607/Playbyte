"""Word problems whose answer follows uniquely from the wording.

The generator fills these templates and the verifier matches the whole prompt
against the same templates, so no free text can change their meaning.
"""

from __future__ import annotations

import random
import re
from collections.abc import Callable
from dataclasses import dataclass

NAMES = {"en": ("Asha", "Ravi", "Meera", "Kabir", "Neha", "Arjun", "Isha", "Dev", "Tara", "Zoya", "Imran", "Leela"),
         "hi": ("आशा", "रवि", "मीरा", "कबीर", "नेहा", "अर्जुन", "ईशा", "देव", "तारा", "ज़ोया", "इमरान", "लीला")}
ITEMS = {"en": ("pens", "mangoes", "tickets", "notebooks", "samosas", "kites", "candles", "postcards", "mugs", "plants"),
         "hi": ("पेन", "आम", "टिकट", "रजिस्टर", "समोसे", "खिलौने", "दीये", "पोस्टकार्ड", "मग", "गमले")}
GOODS = {"en": ("A jacket", "A lamp", "A backpack", "A watch", "A speaker", "A cycle", "A kettle", "A racket"),
         "hi": ("जैकेट", "लैंप", "बैग", "घड़ी", "स्पीकर", "साइकिल", "केतली", "रैकेट")}
RIDES = {"en": ("A bus", "A train", "A scooter", "A cab", "A truck", "A ferry"),
         "hi": ("बस", "ट्रेन", "स्कूटर", "टैक्सी", "ट्रक", "नाव")}
SWEETS = {"en": ("laddoos", "marbles", "stickers", "cookies", "shells", "stamps", "buttons", "coins"),
          "hi": ("लड्डू", "कंचे", "स्टिकर", "बिस्कुट", "आम", "डाक टिकट", "बटन", "सिक्के")}
SLOTS = {"N": NAMES, "I": ITEMS, "G": GOODS, "R": RIDES, "S": SWEETS}


@dataclass(frozen=True)
class Template:
    key: str
    kind: str  # arithmetic | percentages | ratios | patterns
    unit: dict[str, str]
    text: dict[str, str]
    solve: Callable[..., float]
    draw: Callable[[random.Random], tuple[int, ...]]


def _u(en: str, hi: str) -> dict[str, str]:
    return {"en": en, "hi": hi}


RUPEE = _u("₹{}", "{} रुपये")
PLAIN = _u("{}", "{}")


def _series(rng: random.Random) -> tuple[int, ...]:
    start, step = rng.randint(2, 30), rng.randint(3, 14)
    return tuple(start + step * i for i in range(4))


def _next(a: int, b: int, c: int, d: int) -> float:
    return d + (b - a) if b - a == c - b == d - c else float("nan")


def _avg3(rng: random.Random) -> tuple[int, ...]:
    mid = rng.randint(20, 80)
    x, y = rng.randint(-12, 12), rng.randint(-9, 9)
    return (mid + x, mid + y, mid - x - y)


def _discount(rng: random.Random) -> tuple[int, ...]:
    return rng.randrange(200, 3000, 100), rng.choice((10, 15, 20, 25, 30, 40))


def _share(rng: random.Random) -> tuple[int, ...]:
    people = rng.randint(3, 9)
    return people * rng.randint(4, 15), people


def _ratio(rng: random.Random) -> tuple[int, ...]:
    a, b = rng.choice(((2, 3), (3, 5), (1, 4), (3, 4), (4, 5), (2, 5), (5, 7)))
    return a, b, b * rng.randint(3, 12)


def _think(rng: random.Random) -> tuple[int, ...]:
    x, m, k = rng.randint(4, 25), rng.randint(2, 7), rng.randint(3, 20)
    return m, k, x * m + k


TEMPLATES: tuple[Template, ...] = (
    Template("buy", "arithmetic", RUPEE,
             _u("{N} buys {0} {I} at ₹{1} each. What is the total bill?", "{N} ने {0} {I} खरीदे, हर एक ₹{1} का। कुल बिल कितना होगा?"),
             lambda a, b: a * b, lambda r: (r.randint(3, 12), r.randrange(15, 95, 5))),
    Template("change", "arithmetic", RUPEE,
             _u("{N} spends ₹{0} on {I} and pays with ₹{1}. How much change is due?", "{N} ने ₹{0} के {I} खरीदे और ₹{1} दिए। कितने रुपये वापस मिलेंगे?"),
             lambda a, b: b - a, lambda r: (r.randrange(110, 480, 5), 500)),
    Template("speed", "arithmetic", _u("{} km", "{} किमी"),
             _u("{R} moves at {0} km per hour for {1} hours. How far does it go?", "{R} की रफ़्तार {0} किमी प्रति घंटा है। {1} घंटे में कितनी दूरी होगी?"),
             lambda a, b: a * b, lambda r: (r.randrange(25, 95, 5), r.randint(2, 7))),
    Template("discount", "percentages", RUPEE,
             _u("{G} priced at ₹{0} is {1}% cheaper today. What do you pay?", "{G} की कीमत ₹{0} है और {1}% छूट है। कितना देना होगा?"),
             lambda a, b: a * (100 - b) / 100, _discount),
    Template("save", "percentages", RUPEE,
             _u("{N} saves {0}% of ₹{1} every month. How much is saved?", "{N} की मासिक बचत ₹{1} का {0}% है। बचत कितनी है?"),
             lambda a, b: a * b / 100, lambda r: (r.choice((5, 10, 15, 20, 25, 30, 40)), r.randrange(2000, 20000, 1000))),
    Template("share", "arithmetic", PLAIN,
             _u("{N} shares {0} {S} equally among {1} friends. How many does each get?", "{N} ने कुल {0} {S} {1} दोस्तों में बराबर बाँटे। हर दोस्त को कितने मिले?"),
             lambda a, b: a / b, _share),
    Template("ratio", "ratios", PLAIN,
             _u("{N} mixes tea and milk in the ratio {0}:{1}. With {2} cups of milk, how many cups of tea?", "{N} की रेसिपी में चाय और दूध {0}:{1} के अनुपात में हैं। {2} कप दूध के लिए कितने कप चाय?"),
             lambda a, b, c: c * a / b, _ratio),
    Template("think", "arithmetic", PLAIN,
             _u("{N} multiplies a number by {0}, adds {1} and gets {2}. What was the number?", "{N} ने एक संख्या को {0} से गुणा किया और {1} जोड़े, तो {2} मिला। संख्या क्या थी?"),
             lambda m, k, t: (t - k) / m, _think),
    Template("average", "arithmetic", PLAIN,
             _u("{N} scored {0}, {1} and {2} in three rounds. What is the average?", "{N} के तीन राउंड के अंक {0}, {1} और {2} हैं। औसत कितना है?"),
             lambda a, b, c: (a + b + c) / 3, _avg3),
    Template("series", "patterns", PLAIN,
             _u("{N}'s number trail goes {0}, {1}, {2}, {3}. What comes next?", "{N} की संख्या शृंखला {0}, {1}, {2}, {3} है। आगे क्या आएगा?"),
             _next, _series),
    Template("age", "arithmetic", _u("{} years", "{} साल"),
             _u("{N} is {0}. In {1} years, how old will a cousin twice {N}'s present age be?", "{N} की उम्र {0} साल है और भाई की इससे दोगुनी। {1} साल बाद भाई की उम्र क्या होगी?"),
             lambda a, b: 2 * a + b, lambda r: (r.randint(6, 24), r.randint(3, 12))),
    Template("area", "arithmetic", _u("{} sq m", "{} वर्ग मीटर"),
             _u("{N}'s garden is {0} m long and {1} m wide. What is its area?", "{N} का बगीचा {0} मीटर लंबा और {1} मीटर चौड़ा है। क्षेत्रफल कितना है?"),
             lambda a, b: a * b, lambda r: (r.randint(8, 30), r.randint(4, 15))),
    Template("pages", "arithmetic", _u("{} days", "{} दिन"),
             _u("{N} reads {1} pages a day. How many days will a {0}-page book take?", "रोज़ {1} पन्ने पढ़कर {N} को {0} पन्नों की किताब पूरी करने में कितने दिन लगेंगे?"),
             lambda a, b: a / b, lambda r: (lambda p, d: (p * d, p))(r.randrange(12, 40, 3), r.randint(6, 18))),
)


def _compile(text: str, language: str) -> re.Pattern[str]:
    out, seen = "", set()
    for part in re.split(r"(\{\w\})", text):
        slot = part[1:-1] if re.fullmatch(r"\{\w\}", part) else ""
        if slot.isdigit():
            out += rf"(?P<n{slot}>\d{{1,6}})"
        elif slot in SLOTS:
            out += f"(?P={slot})" if slot in seen else f"(?P<{slot}>" + "|".join(map(re.escape, SLOTS[slot][language])) + ")"
            seen.add(slot)
        else:
            out += re.escape(part)
    return re.compile(out)


_COMPILED = [(t, _compile(t.text[lang], lang)) for t in TEMPLATES for lang in ("en", "hi")]


def solve(prompt: str) -> float | None:
    text = (prompt or "").strip()
    for template, pattern in _COMPILED:
        match = pattern.fullmatch(text)
        if match:
            values = [int(v) for k, v in sorted(match.groupdict().items()) if k[0] == "n"]
            try:
                result = float(template.solve(*values))
            except ZeroDivisionError:
                return None
            return result if result == result else None
    return None


def draw(template: Template, language: str, rng: random.Random) -> tuple[str, int, tuple[int, ...]]:
    values = template.draw(rng)
    fills = {slot: rng.choice(options[language]) for slot, options in SLOTS.items()}
    return template.text[language].format(*values, **fills), int(template.solve(*values)), values
