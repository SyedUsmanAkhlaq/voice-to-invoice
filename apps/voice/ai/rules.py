"""
A rule-based extractor: no model, no network, same answer every time.

It is here for three reasons: a baseline to measure the LLM against, a fallback
when the AI provider is down, and a way to run the whole app without an API key.
"""

import re

from apps.voice.ai.matching import phrases
from apps.voice.ai.schemas import CatalogEntry, ExtractedLine, Extraction
from apps.voice.ai.text import normalize, tokens

# A number followed by one of these is a size ("20 amp breaker"), not a quantity.
SIZE_WORDS = {"inch", "mm", "amp", "volt", "gauge", "ton", "gallon", "watt", "psi", "degree"}
NEGATION = re.compile(r"\b(didn't|did not|don't need|no need|not (?:need|replac)|without)\b")
CORRECTION = re.compile(r"\b(?:no wait|sorry|actually|i mean|make that|scratch that)\b")
# The pause in "no wait, 3" must not separate the marker from the new number.
CORRECTION_PAUSE = re.compile(rf"({CORRECTION.pattern})\s*[,.]+\s*")
FOLLOW_UP = re.compile(
    r"\b(come back|go back|follow[- ]?up|return visit|another visit|need(?:s)? to order|"
    r"on order|revisit)\b"
)
HOURS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:hours?|hrs?)\b")
MINUTES = re.compile(r"(\d+)\s*(?:minutes?|mins?)\b")
UNKNOWN_ITEM = re.compile(
    r"\b(?:replaced|installed|fitted|used|swapped out|put in)\s+(?:(\d+)|a|an|the)\s+"
    r"(?:new\s+)?([a-z][a-z ]{2,40})"
)
STOP_WORDS = {"on", "in", "at", "for", "to", "and", "with", "under", "because", "which", "so"}
CUSTOMER_PATTERNS = [
    re.compile(r"\b(?:Mr|Mrs|Ms|Dr)\.? ([A-Z][a-z]+)"),
    re.compile(r"\bthe ([A-Z][a-z]+) (?:residence|place|house|flat|job)\b"),
    re.compile(r"\b(?:at|for) ([A-Z][a-z]+)'s\b"),
]


def split_clauses(text: str) -> list[str]:
    # A full stop only ends a clause when it is not inside a number such as 2.5.
    parts = re.split(r"(?<!\d)\.|\.(?!\d)|[,;!?]|\b(?:and|then|also|plus|but)\b", text)
    return [p.strip() for p in parts if p.strip()]


def quantity_before(words: list[str], start: int) -> float | None:
    """The closest number in the few words before an item, ignoring sizes."""
    for index in range(start - 1, max(start - 5, -1), -1):
        word = words[index]
        if re.fullmatch(r"\d+(\.\d+)?", word):
            following = words[index + 1] if index + 1 < len(words) else ""
            if following not in SIZE_WORDS:
                return float(word)
        if word in {"a", "an"}:
            return 1.0
    return None


def find_items(words: list[str], catalog: list[CatalogEntry]) -> list[tuple[int, CatalogEntry]]:
    """All price list mentions in a clause. Longer names win over shorter ones."""
    options = sorted(
        ((p, e) for e in catalog if e.kind == "part" for p in phrases(e)),
        key=lambda pair: len(pair[0]),
        reverse=True,
    )
    used: set[int] = set()
    found = []
    for phrase, entry in options:
        size = len(phrase)
        for start in range(len(words) - size + 1):
            span = range(start, start + size)
            if words[start : start + size] == phrase and not used.intersection(span):
                used.update(span)
                found.append((start, entry))
    return sorted(found, key=lambda pair: pair[0])


def labor_entry(text: str, catalog: list[CatalogEntry]) -> CatalogEntry | None:
    labor = [e for e in catalog if e.kind == "labor"]
    for entry in labor:
        # A special rate is used only when it is mentioned, e.g. "emergency callout".
        if (
            any(w in text for w in ("emergency", "after hours"))
            and "emergency" in entry.name.lower()
        ):
            return entry
    return next((e for e in labor if "standard" in e.name.lower()), labor[0] if labor else None)


def unknown_item(clause: str) -> tuple[str, float] | None:
    """Something was fitted that is not in the price list. Better flagged than lost."""
    match = UNKNOWN_ITEM.search(clause)
    if not match:
        return None
    words = []
    for word in match[2].split():
        if word in STOP_WORDS:
            break
        words.append(word)
    if not words:
        return None
    return " ".join(words[:4]), float(match[1] or 1)


class RuleBasedExtractor:
    name = "rules-v1"

    def extract(self, transcript: str, catalog: list[CatalogEntry]) -> Extraction:
        text = CORRECTION_PAUSE.sub(r"\1 ", normalize(transcript))
        parts: dict[str, ExtractedLine] = {}
        unknown: list[ExtractedLine] = []
        hours = 0.0
        follow_up: str | None = None
        last: str | None = None  # what a later "no wait, 3" would correct

        for clause in split_clauses(text):
            if FOLLOW_UP.search(clause):
                follow_up = follow_up or clause
                continue
            correction = CORRECTION.search(clause)
            if NEGATION.search(clause):
                continue

            words = tokens(clause)
            items = find_items(words, catalog)

            times = [float(h) for h in HOURS.findall(clause)]
            times += [round(int(m) / 60, 2) for m in MINUTES.findall(clause)]
            if times:
                hours = sum(times) if correction else hours + sum(times)
                last = "labor"

            for start, entry in items:
                quantity = quantity_before(words, start) or 1.0
                if entry.sku in parts and not correction:
                    parts[entry.sku].quantity += quantity
                else:
                    parts[entry.sku] = ExtractedLine(
                        description=entry.name, quantity=quantity, sku=entry.sku
                    )
                last = entry.sku

            # "no wait, 3" names no item: it fixes the previous one.
            if correction and not items and not times:
                number = re.search(r"\d+(?:\.\d+)?", clause[correction.end() :])
                if number and last == "labor":
                    hours = float(number[0])
                elif number and last in parts:
                    parts[last].quantity = float(number[0])

            if not items and (extra := unknown_item(clause)):
                unknown.append(ExtractedLine(description=extra[0], quantity=extra[1]))

        lines = [*parts.values(), *unknown]
        if hours and (rate := labor_entry(text, catalog)):
            lines.append(
                ExtractedLine(description=rate.name, quantity=hours, kind="labor", sku=rate.sku)
            )

        customer = next(
            (m[1] for p in CUSTOMER_PATTERNS if (m := p.search(transcript))),
            None,
        )
        return Extraction(
            customer_name=customer,
            summary=transcript.strip()[:300],
            lines=lines,
            follow_up_needed=follow_up is not None,
            follow_up_note=follow_up,
        )
