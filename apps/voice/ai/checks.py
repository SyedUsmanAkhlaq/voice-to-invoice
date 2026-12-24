"""
Deterministic checks on whatever an extractor returned.

An LLM can sound confident and still be wrong, so nothing it says is trusted until
it has been compared with the transcript and the price list.
"""

import re
from itertools import combinations

from apps.voice.ai.matching import best_match, phrases
from apps.voice.ai.rules import (
    CORRECTION,
    FOLLOW_UP,
    NEGATION,
    SIZE_WORDS,
    find_items,
    split_clauses,
)
from apps.voice.ai.schemas import CatalogEntry, ExtractedLine, Extraction, Flag
from apps.voice.ai.text import normalize, tokens

MAX_PART_QUANTITY = 20
MAX_LABOR_HOURS = 12
SAFETY = re.compile(
    r"\b(gas leak|smell(?:s|ed|ing)? (?:of )?gas|exposed (?:live )?wir\w+|sparking|"
    r"carbon monoxide|flooding|burn(?:ing|t) smell)\b"
)


def resolve_lines(
    lines: list[ExtractedLine], catalog: list[CatalogEntry]
) -> list[tuple[ExtractedLine, CatalogEntry | None]]:
    """Pair each line with a real price list item, or None."""
    by_sku = {e.sku: e for e in catalog}
    resolved = []
    for line in lines:
        entry = by_sku.get(line.sku or "")  # an LLM may invent a SKU, so look it up
        if entry is None:
            entry, _ = best_match(line.description, catalog, kind=line.kind)
        resolved.append((line, entry))
    return resolved


def heard(quantity: float, text: str) -> bool:
    """Was this number said, either directly or as the sum of two mentions?"""
    numbers = [float(n) for n in re.findall(r"\d+(?:\.\d+)?", text)]
    numbers += [round(int(m) / 60, 2) for m in re.findall(r"(\d+)\s*min", text)]
    return quantity in numbers or any(a + b == quantity for a, b in combinations(numbers, 2))


# A number followed by one of these is a measurement or a time, not a count of parts.
NOT_A_COUNT = SIZE_WORDS | {"hour", "hr", "minute", "min", "year", "month", "day", "percent"}


def unused_numbers(text: str, quantities: list[float]) -> list[float]:
    """
    Counts that were spoken but appear on no line. This looks for what the extractor
    left out, which checking the extracted lines alone can never find.
    """
    # In "5 valves, no wait, 3" the 5 was taken back by the speaker.
    text = re.sub(rf"\b\d+(?:\.\d+)?\b(?=[^.\d]*{CORRECTION.pattern})", "", text)
    words = tokens(text)
    spoken = [
        float(word)
        for word, following in zip(words, [*words[1:], ""], strict=True)
        if re.fullmatch(r"\d+(\.\d+)?", word) and following not in NOT_A_COUNT
    ]
    return sorted(
        {
            n
            for n in spoken
            if n != 1  # "this one", "one more thing": too noisy to flag
            and n not in quantities
            and not any(q - n in spoken for q in quantities)  # 2 + 2 billed as 4
        }
    )


def items_left_out(text: str, billed: set[str], catalog: list[CatalogEntry]) -> list[str]:
    names = []
    for clause in split_clauses(text):
        if NEGATION.search(clause) or FOLLOW_UP.search(clause):
            continue
        names += [e.name for _, e in find_items(tokens(clause), catalog) if e.sku not in billed]
    return sorted(set(names))


def run_checks(
    extraction: Extraction,
    catalog: list[CatalogEntry],
    transcript: str,
    expected_customer: str | None = None,
) -> list[Flag]:
    flags: list[Flag] = []
    text = normalize(transcript)
    said = set(tokens(text))
    resolved = resolve_lines(extraction.lines, catalog)

    if not resolved:
        flags.append(Flag(code="no_lines", message="Nothing billable was found.", severity="block"))
    elif not any(line.kind == "labor" for line, _ in resolved):
        flags.append(Flag(code="no_labor", message="No labor time was mentioned."))

    for index, (line, entry) in enumerate(resolved):
        label = entry.name if entry else line.description
        if entry is None:
            flags.append(
                Flag(
                    code="not_in_price_list",
                    message=f"'{label}' is not in the price list.",
                    severity="block",
                    line=index,
                )
            )
        limit = MAX_LABOR_HOURS if line.kind == "labor" else MAX_PART_QUANTITY
        if line.quantity > limit:
            flags.append(
                Flag(code="large_quantity", message=f"Check quantity of {label}.", line=index)
            )
        # A quantity of 1 is often implied ("replaced the valve"), others must be heard.
        if line.quantity != 1 and not heard(line.quantity, text):
            flags.append(
                Flag(
                    code="quantity_not_heard",
                    message=f"{line.quantity:g} x {label} was not said in the note.",
                    line=index,
                )
            )
        # The item must share at least one word with what was actually said.
        if line.kind == "part" and entry:
            if not any(said.intersection(phrase) for phrase in phrases(entry)):
                flags.append(
                    Flag(code="item_not_heard", message=f"Was {label} mentioned?", line=index)
                )

    for number in unused_numbers(text, [line.quantity for line, _ in resolved]):
        flags.append(
            Flag(code="number_not_billed", message=f"'{number:g}' was said but is not billed.")
        )
    for name in items_left_out(text, {e.sku for _, e in resolved if e}, catalog):
        flags.append(Flag(code="item_not_billed", message=f"{name} was mentioned, not billed."))

    if expected_customer and extraction.customer_name:
        if extraction.customer_name.lower() not in expected_customer.lower():
            flags.append(
                Flag(
                    code="customer_mismatch",
                    message=f"Note mentions '{extraction.customer_name}', "
                    f"job is for '{expected_customer}'.",
                )
            )
    if match := SAFETY.search(text):
        flags.append(Flag(code="safety_mention", message=f"Possible safety issue: {match[0]}."))
    return flags
