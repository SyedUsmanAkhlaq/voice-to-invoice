"""The AI layer is plain Python, so these tests need no database."""

import json

import httpx
import pytest

from apps.voice.ai.checks import run_checks
from apps.voice.ai.providers import (
    ExtractionError,
    LLMExtractor,
    OpenAICompatibleClient,
    ProviderUnavailable,
)
from apps.voice.ai.rules import RuleBasedExtractor
from apps.voice.ai.schemas import CatalogEntry, ExtractedLine, Extraction
from apps.voice.ai.text import normalize

CATALOG = [
    CatalogEntry(sku="VALVE", name="Half inch shutoff valve", aliases=["shutoff valve"]),
    CatalogEntry(sku="BRK", name="20 amp circuit breaker", aliases=["breaker"]),
    CatalogEntry(sku="SW", name="Light switch", aliases=["switch"]),
    CatalogEntry(sku="LAB", name="Standard labor", kind="labor"),
]


def billed(note: str) -> dict:
    result = RuleBasedExtractor().extract(note, CATALOG)
    return {line.sku or line.description: line.quantity for line in result.lines}


@pytest.mark.parametrize(
    ("spoken", "expected"),
    [
        ("Two and a half hours", "2.5 hours"),
        ("an hour and a half", "1.5 hours"),
        ("half an hour", "0.5 hours"),
        ("a couple of valves", "2 valves"),
        ("twenty five feet", "25 feet"),
        ("half inch valve", "half inch valve"),  # a size, left alone
    ],
)
def test_normalize(spoken, expected):
    assert normalize(spoken) == expected


@pytest.mark.parametrize(
    ("note", "expected"),
    [
        ("Replaced two shutoff valves, took an hour.", {"VALVE": 2, "LAB": 1}),
        ("Fitted a 20 amp breaker. 45 minutes.", {"BRK": 1, "LAB": 0.75}),
        ("Used five switches, no wait, 3.", {"SW": 3}),
        ("Didn't need to replace the breaker. Fitted a switch.", {"SW": 1}),
        ("Also replaced the ceiling fan.", {"ceiling fan": 1}),
    ],
)
def test_rule_extraction(note, expected):
    assert billed(note) == expected


def test_follow_up_and_customer_are_picked_up():
    result = RuleBasedExtractor().extract(
        "Done at Mrs Khan's. Need to come back on Friday for the breaker.", CATALOG
    )
    assert result.customer_name == "Khan"
    assert result.follow_up_needed
    assert not result.lines  # planned work is not billed


def codes(extraction, transcript, customer=None):
    return {flag.code for flag in run_checks(extraction, CATALOG, transcript, customer)}


def test_checks_catch_a_model_that_makes_things_up():
    invented = Extraction(
        lines=[
            ExtractedLine(description="Light switch", quantity=7, sku="SW"),
            ExtractedLine(description="Jacuzzi", quantity=1, sku="FAKE-SKU"),
        ]
    )
    found = codes(invented, "I fixed the front door.")
    assert {"quantity_not_heard", "item_not_heard", "not_in_price_list", "no_labor"} <= found


def test_checks_catch_what_the_extractor_left_out():
    found = codes(
        Extraction(lines=[ExtractedLine(description="x", quantity=1, sku="SW")]),
        "Fitted a switch and 3 shutoff valves.",
    )
    assert {"number_not_billed", "item_not_billed"} <= found


def test_checks_safety_and_wrong_customer():
    found = codes(
        Extraction(customer_name="Malik"), "There was a gas leak at Mr Malik's.", "Sarah Khan"
    )
    assert {"safety_mention", "customer_mismatch", "no_lines"} <= found


def llm(*answers, status=200):
    """An LLMExtractor wired to a fake server that returns the given answers."""
    replies = iter(answers)

    def handler(request):
        if status != 200:
            return httpx.Response(status)
        return httpx.Response(200, json={"choices": [{"message": {"content": next(replies)}}]})

    client = OpenAICompatibleClient(
        "http://llm.test/v1", "key", transport=httpx.MockTransport(handler)
    )
    return LLMExtractor(client, "test-model")


GOOD = json.dumps({"lines": [{"description": "Light switch", "quantity": 2, "sku": "SW"}]})


def test_llm_reads_valid_json_even_inside_a_code_fence():
    result = llm(f"```json\n{GOOD}\n```").extract("two switches", CATALOG)
    assert result.lines[0].quantity == 2


def test_llm_gets_one_chance_to_repair_bad_output():
    bad = json.dumps({"lines": [{"description": "Light switch", "quantity": -1}]})
    assert llm(bad, GOOD).extract("two switches", CATALOG).lines[0].sku == "SW"
    with pytest.raises(ExtractionError):
        llm("not json", "still not json").extract("two switches", CATALOG)


@pytest.mark.parametrize("status", [429, 503])
def test_llm_reports_temporary_failures_separately(status):
    with pytest.raises(ProviderUnavailable):
        llm(status=status).extract("two switches", CATALOG)
