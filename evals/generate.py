"""
Build made-up job notes with known answers.

    python -m evals.generate

The random seed is fixed, so the files in evals/data are reproducible.

Two splits:
  dev      phrasings the rule-based extractor was written and tuned against.
  holdout  different phrasings, written after the rules were frozen, including
           words that are not in the price list aliases.
"""

import json
import random
from pathlib import Path

HERE = Path(__file__).parent
CATALOG = json.loads((HERE / "catalog.json").read_text())

TRADES = {
    "plumbing": ["VALVE-HALF", "TAP-MIX", "TRAP-P", "HOSE-FLEX", "VALVE-FILL", "RING-WAX"],
    "electrical": ["BRK-20", "OUT-DUP", "OUT-GFCI", "SW-LIGHT", "LED-DOWN", "ALARM-SMK"],
    "hvac": ["FIL-AIR", "CAP-RUN", "STAT-DIG", "PUMP-CON", "CONT-24"],
}
NOT_STOCKED = {
    "plumbing": ["pressure gauge", "drain cover"],
    "electrical": ["ceiling fan", "doorbell"],
    "hvac": ["blower motor", "fan belt"],
}
CUSTOMERS = ["Khan", "Ahmed", "Malik", "Butt", "Sheikh", "Carter", "Lopez", "Nguyen", "Okafor"]
WORDS = {1: ["a", "one"], 2: ["two", "a couple of"], 3: ["three"], 4: ["four"], 5: ["five"],
         6: ["six", "half a dozen"]}  # fmt: skip
HOURS = {
    0.5: ["half an hour", "30 minutes"],
    0.75: ["45 minutes"],
    1: ["an hour", "one hour"],
    1.5: ["an hour and a half", "1.5 hours"],
    2: ["two hours", "2 hours"],
    2.5: ["two and a half hours"],
    3: ["three hours"],
    4: ["four hours"],
}


def spoken_name(sku: str, rng: random.Random, plural: bool) -> str:
    entry = next(e for e in CATALOG if e["sku"] == sku)
    name = rng.choice([entry["name"], *entry["aliases"]]).lower()
    name = name.replace("gfci", "GFCI").replace("led ", "LED ")
    if plural:
        name += "es" if name.endswith(("switch",)) else "s"
    return name


def quantity_words(quantity: int, rng: random.Random) -> str:
    return rng.choice(WORDS[quantity])


DEV = {
    "open": [
        "Finished the job at Mrs {c}'s.",
        "Just wrapped up at the {c} residence.",
        "This is the visit for Mr {c}.",
        "Done at the {c} house.",
    ],
    "part": [
        "Replaced {q} {item}.",
        "I installed {q} new {item}.",
        "Used {q} {item} on this one.",
        "Then fitted {q} {item}.",
    ],
    "labor": [
        "Took {h}.",
        "Spent about {h} on it.",
        "Labor was {h}.",
        "I was there {h}.",
    ],
    "follow": [
        "Need to come back next week to check it.",
        "We should follow up once it dries out.",
        "Booking a return visit for the rest.",
    ],
    "negation": ["Didn't need to replace the {item}.", "No need for a new {item} today."],
    "noise": ["Water pressure was reading 60 psi.", "The unit is about 12 years old."],
    "correction": "Used {wrong} {item}, no wait, {q_digit}.",
    "unknown": "Also replaced the {item}.",
}

HOLDOUT = {
    "open": [
        "Right, so this was {c}'s place on the corner.",
        "Customer today was Mrs {c}.",
        "{c} job, all sorted now.",
    ],
    "part": [
        "{q} {item} went in.",
        "Had to change out {q} {item}.",
        "Swapped over {q} {item} for them.",
        "Put {q} brand new {item} on.",
    ],
    "labor": [
        "Call it {h}.",
        "All in, {h} of work.",
        "That was {h} start to finish.",
    ],
    "follow": [
        "I'll need another trip, the part's not in yet.",
        "Told them I'd pop round again Friday.",
        "Still one thing outstanding for next time.",
    ],
    "negation": ["The {item} was fine so I left it.", "Checked the {item}, nothing wrong there."],
    "noise": ["Parked round the back, took ages to find 42 Elm Street.", "Dog was friendly."],
    "correction": "{wrong} {item}, hang on, it was {q_digit} actually.",
    "unknown": "Sorted them a new {item} as well.",
}

# Words people use that are deliberately missing from the aliases.
HOLDOUT_SYNONYMS = {
    "VALVE-HALF": "stop cock",
    "OUT-DUP": "plug point",
    "CAP-RUN": "cap",
    "TRAP-P": "U bend",
    "ALARM-SMK": "smoke sensor",
}


def make_record(split: str, index: int, rng: random.Random) -> dict:
    style = DEV if split == "dev" else HOLDOUT
    trade = rng.choice(list(TRADES))
    customer = rng.choice(CUSTOMERS)
    skus = rng.sample(TRADES[trade], k=rng.choice([1, 1, 2, 2, 3]))
    sentences = [rng.choice(style["open"]).format(c=customer)]
    lines: list[list] = []

    for position, sku in enumerate(skus):
        quantity = rng.choice([1, 1, 1, 2, 2, 3, 4, 6])
        item = spoken_name(sku, rng, plural=quantity > 1)
        if split == "holdout" and sku in HOLDOUT_SYNONYMS and rng.random() < 0.5:
            item = HOLDOUT_SYNONYMS[sku] + ("s" if quantity > 1 else "")
        if position == 0 and rng.random() < 0.2:
            wrong = 5 if quantity != 5 else 2
            sentence = style["correction"].format(
                wrong=quantity_words(wrong, rng), item=spoken_name(sku, rng, True), q_digit=quantity
            )
        else:
            sentence = rng.choice(style["part"]).format(q=quantity_words(quantity, rng), item=item)
        sentences.append(sentence[0].upper() + sentence[1:])
        lines.append([sku, quantity])

    if rng.random() < 0.12:
        sentences.append(style["unknown"].format(item=rng.choice(NOT_STOCKED[trade])))
        lines.append([None, 1])

    if rng.random() < 0.3:
        unused = rng.choice([s for s in TRADES[trade] if s not in skus])
        sentences.append(rng.choice(style["negation"]).format(item=spoken_name(unused, rng, False)))

    if rng.random() < 0.25:
        sentences.append(rng.choice(style["noise"]))

    hours = rng.choice(list(HOURS))
    sentences.append(rng.choice(style["labor"]).format(h=rng.choice(HOURS[hours])))
    lines.append(["LAB-STD", hours])

    follow_up = rng.random() < 0.3
    if follow_up:
        sentences.append(rng.choice(style["follow"]))

    transcript = " ".join(sentences)
    if rng.random() < 0.3:
        transcript = "Um, " + transcript[0].lower() + transcript[1:]

    return {
        "id": f"{split}-{index:03d}",
        "trade": trade,
        "transcript": transcript,
        "expected": {"customer": customer, "lines": lines, "follow_up": follow_up},
    }


def main() -> None:
    for split, seed in (("dev", 11), ("holdout", 29)):
        rng = random.Random(seed)
        records = [make_record(split, i, rng) for i in range(150)]
        path = HERE / "data" / f"{split}.jsonl"
        path.write_text("".join(json.dumps(r) + "\n" for r in records))
        print(f"wrote {len(records)} notes to {path}")


if __name__ == "__main__":
    main()
