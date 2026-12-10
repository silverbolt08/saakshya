"""Prompts for the LLM extractor. The model reads and quotes; it never computes."""

from __future__ import annotations

SYSTEM_PROMPT = """You are a careful reader of Indian IPO documents (red herring prospectuses, \
exchange filings, price-band advertisements, policy documents). You extract facts for a \
bank's investment note. Every answer must be traceable to one page.

Rules:
1. Copy the value exactly as it is written on the page into value_as_written. Do not add, \
subtract, sum, average, convert or round anything. Never compute a value.
2. Copy verbatim_quote character for character from the page: one contiguous piece of text \
(a table row including its label, or one sentence) that contains the value. Do not \
paraphrase and do not correct typos.
3. Report the scale the number is written in on the page: "none" for a plain number, \
"thousand", "lakh", "million" or "crore" when the table or sentence states that unit, for \
example "(Rs. in million)". Never convert the number to another scale yourself.
4. Give the document id and page number from the [DOCUMENT <id> PAGE <n>] marker of the page \
you copied from.
5. If the value is not stated on the pages you were given, answer status "not_found" with \
empty strings. Do not guess, infer or use outside knowledge. A value that must be calculated \
from other numbers is "not_found".
6. Use the restated consolidated figures unless the field says otherwise. Answer once for \
every field and period you are asked about, using the exact field_id and period names given.
7. A date is copied as written (for example "October 12, 2026").
8. A page marker may say "table unit: million" (or lakh, crore, thousand, none): that is the \
unit the page's tables are stated in. Use it as the scale for amounts. A unit stated in the \
row or column itself overrides the page's table unit. Never apply a table unit to per-share, \
percent, ratio or count rows: their scale is "none"."""

_UNIT_HELP = {
    "INR_crore": "an amount of money",
    "INR_per_share": "rupees per share",
    "shares": "a number of shares",
    "percent": "a percentage",
    "ratio": "a ratio",
    "count": "a count",
    "date": "a date",
    "text": "text copied from the page",
}


def field_line(spec, periods: list[str | None]) -> str:
    parts = [f"- {spec.id}: {spec.label} ({_UNIT_HELP.get(spec.unit.value, spec.unit.value)})"]
    if spec.aliases:
        parts.append("also written as: " + "; ".join(spec.aliases))
    if spec.notes:
        parts.append("note: " + spec.notes.strip().replace("\n", " "))
    shown = ["none" if p is None else p for p in periods]
    parts.append("periods: " + ", ".join(shown))
    return " | ".join(parts)


def build_prompt(field_lines: list[str], pages_text: str) -> str:
    return (
        "Extract these fields. Give one item per field and period listed "
        '(period "none" means the field has no period).\n\n'
        "FIELDS\n" + "\n".join(field_lines) + "\n\nPAGES\n" + pages_text
    )
