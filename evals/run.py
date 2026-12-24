"""
Measure an extractor against the made-up notes.

    python -m evals.run                     # rule-based, no API key needed
    python -m evals.run --extractor llm     # needs LLM_BASE_URL, LLM_API_KEY, LLM_MODEL
"""

import argparse
import json
import os
import time
from collections import Counter
from pathlib import Path

from apps.voice.ai.checks import resolve_lines, run_checks
from apps.voice.ai.providers import ExtractionError, LLMExtractor, OpenAICompatibleClient
from apps.voice.ai.rules import RuleBasedExtractor
from apps.voice.ai.schemas import CatalogEntry, Extraction

HERE = Path(__file__).parent


def load_catalog() -> list[CatalogEntry]:
    return [CatalogEntry(**e) for e in json.loads((HERE / "catalog.json").read_text())]


def load_split(name: str) -> list[dict]:
    return [json.loads(line) for line in (HERE / "data" / f"{name}.jsonl").read_text().splitlines()]


def ratio(a: float, b: float) -> float | None:
    return a / b if b else None  # None means "nothing to measure", not zero


def f1(overlap: int, predicted: int, expected: int) -> tuple[float, float, float]:
    precision = ratio(overlap, predicted) or 0.0
    recall = ratio(overlap, expected) or 0.0
    return precision, recall, ratio(2 * precision * recall, precision + recall) or 0.0


def score(extractor, records: list[dict], catalog: list[CatalogEntry], pause: float = 0) -> dict:
    total = Counter()
    for record in records:
        try:
            result = extractor.extract(record["transcript"], catalog)
        except ExtractionError:
            result = Extraction()
            total["extraction_errors"] += 1
        time.sleep(pause)  # free API tiers limit requests per minute
        expected = record["expected"]

        predicted_parts, predicted_hours = Counter(), 0.0
        for line, entry in resolve_lines(result.lines, catalog):
            if line.kind == "labor":
                predicted_hours += line.quantity
            else:
                predicted_parts[(entry.sku if entry else None, float(line.quantity))] += 1
        true_parts = Counter(
            (sku, float(q)) for sku, q in expected["lines"] if not str(sku).startswith("LAB")
        )
        true_hours = sum(q for sku, q in expected["lines"] if str(sku).startswith("LAB"))

        total["predicted"] += predicted_parts.total()
        total["expected"] += true_parts.total()
        total["overlap"] += (predicted_parts & true_parts).total()
        items_predicted = Counter(sku for sku, _ in predicted_parts.elements())
        items_true = Counter(sku for sku, _ in true_parts.elements())
        total["item_overlap"] += (items_predicted & items_true).total()

        labor_ok = abs(predicted_hours - true_hours) < 0.01
        follow_ok = result.follow_up_needed == expected["follow_up"]
        customer_ok = (result.customer_name or "").lower() == expected["customer"].lower()
        billing_ok = predicted_parts == true_parts and labor_ok
        total["labor"] += labor_ok
        total["follow_up"] += follow_ok
        total["customer"] += customer_ok
        total["billing"] += billing_ok

        flagged = bool(run_checks(result, catalog, record["transcript"], expected["customer"]))
        # "Clean" = billed correctly and nothing unusual, so any flag is a false alarm.
        clean = billing_ok and all(sku for sku, _ in expected["lines"])
        total["wrong"] += not billing_ok
        total["wrong_flagged"] += (not billing_ok) and flagged
        total["clean"] += clean
        total["clean_flagged"] += clean and flagged

    count = len(records)
    precision, recall, parts_f1 = f1(total["overlap"], total["predicted"], total["expected"])
    return {
        "notes": count,
        "part_precision": precision,
        "part_recall": recall,
        "part_f1": parts_f1,
        "item_f1_ignoring_quantity": f1(
            total["item_overlap"], total["predicted"], total["expected"]
        )[2],
        "labor_hours_exact": ratio(total["labor"], count),
        "follow_up_accuracy": ratio(total["follow_up"], count),
        "customer_accuracy": ratio(total["customer"], count),
        "billing_fully_correct": ratio(total["billing"], count),
        "wrong_reports_flagged": ratio(total["wrong_flagged"], total["wrong"]),
        "false_alarms_on_clean_reports": ratio(total["clean_flagged"], total["clean"]),
        "extraction_errors": total["extraction_errors"],
    }


def build(name: str):
    if name == "rules":
        return RuleBasedExtractor()
    client = OpenAICompatibleClient(os.environ["LLM_BASE_URL"], os.environ["LLM_API_KEY"])
    return LLMExtractor(client, os.environ["LLM_MODEL"])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extractor", choices=["rules", "llm"], default="rules")
    parser.add_argument("--limit", type=int, default=0, help="only the first N notes per split")
    parser.add_argument("--pause", type=float, default=0, help="seconds between requests")
    args = parser.parse_args()

    extractor, catalog = build(args.extractor), load_catalog()
    results = {}
    for split in ("dev", "holdout"):
        records = load_split(split)
        records = records[: args.limit] if args.limit else records
        results[split] = score(extractor, records, catalog, args.pause)

    print(f"Extractor: {extractor.name}\n")
    print(f"| {'metric':<29} | {'dev':>7} | {'holdout':>7} |")
    print(f"|{'-' * 31}|{'-' * 9}|{'-' * 9}|")
    for metric in results["dev"]:
        cells = [results[s][metric] for s in results]
        text = [
            "n/a" if c is None else f"{c:.1%}" if isinstance(c, float) else str(c) for c in cells
        ]
        print(f"| {metric:<29} | {text[0]:>7} | {text[1]:>7} |")


if __name__ == "__main__":
    main()
