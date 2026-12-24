"""Normalise spoken English so "a couple of valves" and "2 valve" compare equal."""

import re

UNITS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7,
    "eight": 8, "nine": 9, "ten": 10, "eleven": 11, "twelve": 12, "thirteen": 13,
    "fourteen": 14, "fifteen": 15, "sixteen": 16, "seventeen": 17, "eighteen": 18,
    "nineteen": 19,
}  # fmt: skip
TENS = {
    "twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60,
    "seventy": 70, "eighty": 80, "ninety": 90,
}  # fmt: skip

_UNIT = "|".join(UNITS)
_TEN = "|".join(TENS)
_NUMBER = rf"(?:\d+(?:\.\d+)?|{_UNIT}|{_TEN})"

# Sounds that carry no meaning in a voice note.
FILLERS = re.compile(r"\b(um+|uh+|erm+|you know|like i said)\b,?\s*")


def _value(word: str) -> float:
    return float(UNITS.get(word) or TENS.get(word) or word)


def _fmt(number: float) -> str:
    return str(int(number)) if number == int(number) else str(number)


# Order matters: longer phrases must be replaced before their parts.
_PHRASES: list[tuple[re.Pattern, object]] = [
    (re.compile(r"\bhalf a dozen\b"), "6"),
    (re.compile(r"\ba dozen\b"), "12"),
    (re.compile(r"\ba couple(?: of)?\b"), "2"),
    # "two and a half hours" -> "2.5 hours"
    (
        re.compile(rf"\b({_NUMBER}) and a half (hours?|hrs?)\b"),
        lambda m: f"{_fmt(_value(m[1]) + 0.5)} {m[2]}",
    ),
    (re.compile(r"\b(?:an|one|1) hour and a half\b"), "1.5 hours"),
    (re.compile(r"\bhalf an hour\b"), "0.5 hours"),
    (re.compile(r"\bquarter of an hour\b"), "0.25 hours"),
    (re.compile(r"\ban hour\b"), "1 hour"),
    # "twenty five" or "twenty-five" -> "25"
    (
        re.compile(rf"\b({_TEN})[\s-]({_UNIT})\b"),
        lambda m: _fmt(_value(m[1]) + _value(m[2])),
    ),
    (re.compile(rf"\b({_UNIT}|{_TEN})\b"), lambda m: _fmt(_value(m[1]))),
]


def singular(word: str) -> str:
    if word.endswith(("ches", "shes", "xes", "sses")):  # switches, boxes
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def normalize(text: str) -> str:
    """Lower case, digits instead of number words, no fillers."""
    text = text.lower().replace("’", "'")
    text = FILLERS.sub("", text)
    for pattern, replacement in _PHRASES:
        text = pattern.sub(replacement, text)
    return re.sub(r"\s+", " ", text).strip()


def tokens(text: str) -> list[str]:
    """Words of an already normalised string, made singular."""
    return [singular(t) for t in re.findall(r"\d+(?:\.\d+)?|[a-z']+", text)]
