"""
The shape every extractor must return.

This module (and the rest of apps/voice/ai) imports no Django, so it can be tested
and evaluated on its own, and reused if the AI part ever moves to another service.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Kind = Literal["part", "labor"]


class CatalogEntry(BaseModel):
    """What an extractor is told about one price list item. No prices on purpose."""

    sku: str
    name: str
    kind: Kind = "part"
    aliases: list[str] = []


class ExtractedLine(BaseModel):
    description: str = Field(min_length=1, max_length=200)
    quantity: float = Field(gt=0, le=1000)  # hours when kind is "labor"
    kind: Kind = "part"
    sku: str | None = None


class Extraction(BaseModel):
    model_config = ConfigDict(extra="ignore")  # ignore chatty extra keys from an LLM

    customer_name: str | None = None
    summary: str = Field(default="", max_length=1000)
    lines: list[ExtractedLine] = Field(default_factory=list, max_length=50)
    follow_up_needed: bool = False
    follow_up_note: str | None = None


class Flag(BaseModel):
    """Something a human should look at before the report becomes an invoice."""

    code: str
    message: str
    severity: Literal["warn", "block"] = "warn"
    line: int | None = None  # index into the report lines
