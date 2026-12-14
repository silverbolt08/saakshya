"""Evidence check for `rating.rating`: a rating needs a grade beside an agency name.

The extractor used to store a risk-factor paragraph as the rating. A value is accepted only
when it holds a grade and the same grade stands in the same sentence of the quote as an
agency name. The grade pattern is a copy of `analyse.policy._RATING_RE` (importing it here
would be a cycle: policy -> facts -> llm_extract -> rating); a test keeps the two equal.
"""

import re

AGENCIES = (
    "CRISIL", "Crisil", "ICRA", "CARE", "India Ratings", "IND", "Acuité", "Acuite",
    "Brickwork", "Infomerics", "CareEdge",
)  # fmt: skip
NO_EVIDENCE = "no rating grade beside an agency name"

GRADE_RE = re.compile(
    r"(?<![A-Za-z0-9])(AAA|AA|A|BBB|BB|B|C|D)\s*([+\-\u2212\u2013])?(?![A-Za-z0-9])"
    r"(?=(?i:\s*(?:$|[/,;(\[]|stable\b|negative\b|positive\b|developing\b|outlook\b|with\b)))"
)
_AGENCY_RE = re.compile(
    r"(?<![A-Za-z0-9])(?:" + "|".join(re.escape(a) for a in AGENCIES) + r")(?![A-Za-z0-9])"
    r"(?![- ]?AS\b)"  # "IND AS" is an accounting standard, not the agency
)
_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")
_ABBREV_RE = re.compile(r"\b(?:Ltd|Pvt|Co|Inc|No|Rs|Dr|Mr|Ms)\.$")


def _grades(text: str) -> set[str]:
    return {
        m.group(1) + ("-" if m.group(2) in ("-", "\u2212", "\u2013") else m.group(2) or "")
        for m in GRADE_RE.finditer(text)
    }


def _sentences(text: str) -> list[str]:
    out: list[str] = []
    for part in _SPLIT_RE.split(" ".join(text.split())):
        if out and _ABBREV_RE.search(out[-1]):
            out[-1] += " " + part
        else:
            out.append(part)
    return out


def rating_evidence_ok(value: str, quote: str) -> bool:
    wanted = _grades(value or "")
    if not wanted:
        return False
    return any(
        _AGENCY_RE.search(s) and wanted & _grades(s) for s in _sentences(quote or "")
    )
