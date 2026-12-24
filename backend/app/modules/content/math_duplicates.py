"""Math-only duplicate checks. Other categories keep the shared token rules."""

from __future__ import annotations

import re

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_NUMBER_RE = re.compile(r"\d+(?:[.,]\d+)?")
_CURRENCY_RE = re.compile(r"[₹$€£]")
_SPACE_RE = re.compile(r"\s+")
_COMMA_RE = re.compile(r"(?<=\d),(?=\d)")
_EXPR_RE = re.compile(r"-?\d+(?:\.\d+)?(?:\s*[+\-*/]\s*-?\d+(?:\.\d+)?)+")
_TOKEN_RE = re.compile(r"-?\d+(?:\.\d+)?|[+\-*/]")
_PERCENT_RATE_FIRST = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(?:%|percent|प्रतिशत)\s*(?:of|का|की|के)?\s*(-?\d+(?:\.\d+)?)"
)
_PERCENT_WHOLE_FIRST = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*(?:का|की|के|of)\s*(-?\d+(?:\.\d+)?)\s*(?:%|percent|प्रतिशत)"
)
_WORD_OPS = (
    (re.compile(r"multiplied by|गुणा(?:\s+करें)?"), "*"),
    (re.compile(r"divided by|भाग(?:\s+दें)?"), "/"),
    (re.compile(r"\bplus\b|जोड़(?:ें)?"), "+"),
    (re.compile(r"\bminus\b|घटा(?:एं|एँ)?"), "-"),
    (re.compile(r"×"), "*"),
    (re.compile(r"÷"), "/"),
    (re.compile(r"−"), "-"),
    (re.compile(r"(?<=\d)\s*[xX]\s*(?=\d)"), "*"),
)


def normalize_math_text(prompt: str) -> str:
    text = (prompt or "").translate(_DEVANAGARI_DIGITS).lower()
    text = _COMMA_RE.sub("", text)
    for pattern, op in _WORD_OPS:
        text = pattern.sub(f" {op} " if op in {"*", "/", "+", "-"} else op, text)
    return _SPACE_RE.sub(" ", text).strip()


def _sorted_numbers(numbers: list[str]) -> list[str]:
    return sorted(numbers, key=lambda item: (float(item), item))


def math_calculation_key(prompt: str) -> str | None:
    """Canonical key for an explicit calculation, ignoring wording and commutative order."""
    text = normalize_math_text(prompt)
    rate_first = _PERCENT_RATE_FIRST.search(text)
    if rate_first:
        return f"pct:{rate_first.group(1)}:{rate_first.group(2)}"
    whole_first = _PERCENT_WHOLE_FIRST.search(text)
    if whole_first:
        return f"pct:{whole_first.group(2)}:{whole_first.group(1)}"
    match = _EXPR_RE.search(text)
    if not match:
        return None
    tokens = _TOKEN_RE.findall(match.group(0))
    numbers = [token for token in tokens if token not in {"+", "-", "*", "/"}]
    operators = [token for token in tokens if token in {"+", "-", "*", "/"}]
    if not numbers or len(operators) != len(numbers) - 1:
        return None
    if operators and all(op == "+" for op in operators):
        return "+:" + "+".join(_sorted_numbers(numbers))
    if operators and all(op == "*" for op in operators):
        return "*:" + "*".join(_sorted_numbers(numbers))
    if operators and all(op in {"+", "-"} for op in operators):
        signed = [numbers[0].lstrip("+"), *[f"{'' if op == '+' else '-'}{number}" for op, number in zip(operators, numbers[1:], strict=True)]]
        return "sum:" + ",".join(sorted(signed))
    return "expr:" + "".join(tokens)


def math_template(prompt: str) -> str:
    text = _CURRENCY_RE.sub("¤", normalize_math_text(prompt))
    text = _NUMBER_RE.sub("#", text)
    return _SPACE_RE.sub(" ", text).strip()


def math_repeat_reason(prompt: str, history_prompts: list[str]) -> str | None:
    """Return a math-only duplicate reason, or None when the calculation is new."""
    key = math_calculation_key(prompt)
    template = math_template(prompt)
    saw_number = "#" in template or "¤" in template
    current = normalize_math_text(prompt)
    for previous in history_prompts:
        if not previous:
            continue
        if key and math_calculation_key(previous) == key:
            return "math-equivalent"
        if (
            saw_number
            and math_template(previous) == template
            and normalize_math_text(previous) != current
        ):
            return "superficial-variation"
    return None
