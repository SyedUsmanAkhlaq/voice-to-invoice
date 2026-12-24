"""Find the price list item that a free-text description refers to."""

from difflib import SequenceMatcher

from apps.voice.ai.schemas import CatalogEntry
from apps.voice.ai.text import normalize, tokens

MATCH_THRESHOLD = 0.75


def phrases(entry: CatalogEntry) -> list[list[str]]:
    return [tokens(normalize(p)) for p in [entry.name, *entry.aliases] if p.strip()]


def score(description: str, entry: CatalogEntry) -> float:
    wanted = tokens(normalize(description))
    best = 0.0
    for phrase in phrases(entry):
        if wanted == phrase:
            return 1.0
        if set(phrase) <= set(wanted):  # "brass shutoff valve" contains "shutoff valve"
            best = max(best, 0.9)
        best = max(best, SequenceMatcher(None, " ".join(wanted), " ".join(phrase)).ratio())
    return best


def best_match(
    description: str, catalog: list[CatalogEntry], kind: str | None = None
) -> tuple[CatalogEntry | None, float]:
    candidates = [e for e in catalog if kind is None or e.kind == kind]
    if not candidates:
        return None, 0.0
    entry = max(candidates, key=lambda e: score(description, e))
    value = score(description, entry)
    return (entry, value) if value >= MATCH_THRESHOLD else (None, value)
