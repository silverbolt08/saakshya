"""Table geometry: which period column a number sits under, which row it is on, and the unit.

Pure functions over `WordBox` lists (PDF points, top-left origin). Everything here is
deliberately strict: when a header, a cell or a unit is ambiguous the functions return
nothing for it rather than a guess. Gate 3 (right row, right period column, right unit)
reuses these functions, so the extractors and the verifier share one notion of a column.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from decimal import Decimal
from itertools import pairwise
from typing import Literal

from saakshya.parse.types import WordBox
from saakshya.verify.gates import Scale, normalise_text, parse_numbers

# --- periods -----------------------------------------------------------------------------

_MONTHS = [
    "january", "february", "march", "april", "may", "june",
    "july", "august", "september", "october", "november", "december",
]  # fmt: skip
_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_MDY = re.compile(rf"\b{_MON}\s+(\d{{1,2}})(?:st|nd|rd|th)?\s*,?\s*(\d{{4}})(?!\d)")
_DMY = re.compile(rf"(?<!\d)(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MON}\s*,?\s*(\d{{4}})(?!\d)")
# Numeric day-month-year ("30-06-2026", "31/03/2025", "30.06.2026"), as gates.py _DMY_NUM.
_DMY_NUM = re.compile(r"(?<![\d.])(\d{1,2})[\-/.](\d{1,2})[\-/.](\d{4})(?!\d)")
_FY = re.compile(
    r"\b(?:fiscal(?:\s+year)?|financial\s+year|f\.?\s?y\.?)\s*'?\s*(\d{4}|\d{2})"
    r"(?:\s*-\s*(\d{4}|\d{2}))?(?!\d)"
)
_SPLIT_YEAR = re.compile(r"(?<![\d\-])((?:19|20)\d{2})\s*-\s*(\d{2}|\d{4})(?![\d\-])")
_LONG_PERIOD = re.compile(r"\b(six|nine|6|9)\s*-?\s*months?\b|\bhalf[\s-]+year")
_QUARTER = re.compile(r"\b(three|3)\s*-?\s*months?\b|\bquarter\b")
_CAL_YEAR = re.compile(r"\byear\s+ended\b|\btwelve\s+months\b")
_AS_AT = re.compile(r"\bas\s+(?:at|of|on)\b")
# Columns that are not the issuer's reported (restated consolidated) figures.
_NOT_REPORTED = re.compile(
    r"\bpro\s?-?\s?forma\b|\bstandalone\b|\bprojected\b|\bestimated\b|\bunaudited\b"
)

# (month, day) of a quarter end -> (quarter, fiscal-year offset from the calendar year)
_QUARTER_ENDS = {(6, 30): (1, 1), (9, 30): (2, 1), (12, 31): (3, 1), (3, 31): (4, 0)}


def _month(word: str) -> int | None:
    for i, name in enumerate(_MONTHS, start=1):
        if name.startswith(word.rstrip(".")[:3]):
            return i
    return None


def _full_year(y: str, base: int | None = None) -> int:
    if len(y) == 4:
        return int(y)
    if base is not None:
        return base // 100 * 100 + int(y)
    return 2000 + int(y)


def _fy_from_pair(first: str, second: str | None) -> int | None:
    a = _full_year(first)
    if second is None:
        return a
    b = _full_year(second, a)
    return b if b == a + 1 else None


def period_label(header: str) -> str | None:
    """Map a column header to FY2026 / Q1FY2027 (Indian fiscal year ends March 31). Dates may
    be written out ("June 30, 2026", "30 June 2026") or numeric day-month-year ("30-06-2026").

    March 31 -> FY of that year. A quarter only when the header says "three months" or
    "quarter": June 30 / September 30 / December 31 / March 31 -> Q1 / Q2 / Q3 / Q4 (of the
    fiscal year that contains it). The one exception is "As at June 30, YYYY", the Q1 stub
    balance-sheet date RHPs print beside "three months ended June 30". Bare stub dates,
    "period ended", six- or nine-month periods, calendar years, two different dates, a bare
    year, and pro forma / standalone / projected / estimated / unaudited columns give None.
    """
    h = normalise_text(header)
    if _NOT_REPORTED.search(h):
        return None
    dates: set[tuple[int, int, int]] = set()
    for m in _MDY.finditer(h):
        dates.add((int(m[3]), _month(m[1]) or 0, int(m[2])))
    for m in _DMY.finditer(h):
        dates.add((int(m[3]), _month(m[2]) or 0, int(m[1])))
    for m in _DMY_NUM.finditer(h):  # only a quarter end survives the check below
        dates.add((int(m[3]), int(m[2]), int(m[1])))
    fys: set[int | None] = set()
    for m in _FY.finditer(h):
        fys.add(_fy_from_pair(m[1], m[2]))
    if not dates and not fys:
        for m in _SPLIT_YEAR.finditer(h):
            fys.add(_fy_from_pair(m[1], m[2]))
    if None in fys or len(fys) > 1 or len(dates) > 1:
        return None
    if dates:
        year, month, day = next(iter(dates))
        if (month, day) not in _QUARTER_ENDS or _LONG_PERIOD.search(h):
            return None
        q, offset = _QUARTER_ENDS[(month, day)]
        fy = year + offset
        if fys and fys != {fy}:
            return None
        if _QUARTER.search(h):
            return f"Q{q}FY{fy}"
        if q == 4:
            return f"FY{fy}"
        if q == 1 and _AS_AT.search(h) and not _CAL_YEAR.search(h):
            return f"Q1FY{fy}"
        return None
    if fys:
        return f"FY{next(iter(fys))}"
    return None


# --- units -------------------------------------------------------------------------------

_CUR = r"(?:₹|rs\.?|inr)"
_SCALE = r"(millions?|mn|lakhs?|lacs?|crores?|cr\.?|thousands?|'000)"


def scale_key(word: str) -> str:
    w = word.rstrip(".")
    if w in ("million", "millions", "mn"):
        return "million"
    if w.startswith(("lakh", "lac")):
        return "lakh"
    if w in ("crore", "crores", "cr"):
        return "crore"
    return "thousand"  # thousand(s), '000


_PAREN = re.compile(r"\([^()]{0,100}\)")
_HAS_CUR = re.compile(r"₹|(?<!\w)rs\b|(?<!\w)inr\b")
# A whole parenthetical that states a unit: "(₹ in million)", "(in ₹ million, except ...)",
# "(Amount in ₹ crores)", "(₹ '000)", "(in ₹)" (plain rupees), "(in lakhs)".
_UNIT_PAREN = re.compile(
    rf"\(\s*(?:all\s+)?(?:(?:amounts?|figures?)\s+)?(?:are\s+)?(?:in\s+)?(?:({_CUR})\s*)?"
    rf"(?:in\s+)?(?:{_SCALE}(?![\w']))?\s*(?:[,;][^()]*)?\)"
)
# "(Face value INR 10 per share)" describes the EPS row, not the table's unit.
_FACE_VALUE = re.compile(r"\bface\s+value\b|\bper\s+(?:equity\s+)?share\b")
_UNIT_PROSE = re.compile(rf"\b(?:amounts?\s+are\s+)?in\s+{_SCALE}\s+of\s+indian\s+rupees")


def unit_scale(page_text: str) -> Scale | None:
    """The scale a page's tables are stated in: "(₹ in million)", "(in ₹ mn)", "(Rs. in lacs)",
    "(₹ in Cr.)", "(₹ '000)", "(All amounts are in Million of Indian Rupees ...)"; "(in ₹, ...)"
    is "none". None when no unit is stated, when two different units are stated, or when a
    parenthetical mentions the rupee but does not resolve to a unit."""
    t = normalise_text(page_text)
    found: set[str] = set()
    for p in _PAREN.finditer(t):
        m = _UNIT_PAREN.fullmatch(p[0])
        if m and (m[1] or m[2]):
            found.add(scale_key(m[2]) if m[2] else "none")
        elif _HAS_CUR.search(p[0]) and not _FACE_VALUE.search(p[0]):
            return None
    for m in _UNIT_PROSE.finditer(t):
        found.add(scale_key(m[1]))
    if len(found) != 1:
        return None
    return found.pop()  # type: ignore[return-value]


# Trailing pieces of a row label that are not part of its name: units, note numbers,
# footnote markers and formula references such as "(VII) = (V/VI)".
_ROMAN = r"(?:[ivxlcdm]+|[a-z])"
_TRAIL = [
    (re.compile(rf"\(\s*(?:in\s+)?{_CUR}\s*(?:in\s+)?{_SCALE}?\s*\)$"), "cur"),
    (re.compile(rf"{_CUR}\s*(?:in\s+)?{_SCALE}$"), "cur"),
    (re.compile(r"%\s*\(\d{1,2}\)$"), "percent"),
    (re.compile(r"\(\s*%\s*\)$"), "percent"),
    (re.compile(r"(?<!\w)%$"), "percent"),
    (re.compile(r"\(\s*(?:in\s+)?(?:times|x)\s*\)$|(?<!\w)times$"), "times"),
    (re.compile(r"\(\s*\d{1,2}\s*\)$"), None),
    (re.compile(rf"(?:=\s*)?\(\s*\(?{_ROMAN}(?:\s*[=+\-/–]\s*\(?{_ROMAN}\)?)+\s*\)$"), None),
    (re.compile(rf"\(\s*{_ROMAN}\s*\)$"), None),
    (re.compile(r"(?<![\w.])\d{1,3}$"), None),
    (re.compile(r"[*#^=]+$"), None),
]


# A list marker before a row's name: "I. ", "IX. ", "A. ", "1. ", "(a) ", "(iv) ".
_LEAD_MARKER = re.compile(r"^(?:(?:[ivxlcdm]{1,5}|[a-z]|\d{1,2})\.|\((?:[ivxlcdm]{1,5}|[a-z]|\d{1,2})\))\s+")


def clean_label(label: str) -> tuple[str, str | None]:
    """(core label, unit hint). The core is normalised with trailing units, note numbers,
    footnote markers and formula references removed. The unit hint is a scale word
    ("million", "lakh", ...), "inr" (plain rupees), "percent", "times", None, or
    "conflict" when the label states two different units."""
    s = _LEAD_MARKER.sub("", normalise_text(label), count=1)
    units: set[str] = set()
    changed = True
    while changed and s:
        changed = False
        for rx, kind in _TRAIL:
            m = rx.search(s)
            if not m:
                continue
            if kind == "cur":
                units.add(scale_key(m[1]) if m[1] else "inr")
            elif kind:
                units.add(kind)
            s = s[: m.start()].rstrip(" ,:;-–")
            changed = True
            break
    if len(units) > 1:
        return s, "conflict"
    return s, (units.pop() if units else None)


# --- geometry ----------------------------------------------------------------------------


Basis = Literal["consolidated", "standalone"]
_BASIS_WORD = re.compile(r"\b(consolidated|standalone)\b")
# A statement title at the start of a line ("RESTATED CONSOLIDATED STATEMENT OF ...",
# "Restated Standalone Financial Information"), not the word inside a sentence.
_BASIS_TITLE = re.compile(
    r"^\s*restated\s+(consolidated|standalone)\s+(?:summary\s+)?"
    r"(?:statements?|summary|financial\s+(?:information|statements?))\b"
)


@dataclass(frozen=True)
class Column:
    header: str
    period: str | None
    x0: float
    x1: float
    y0: float = 0.0  # top of the header block the column belongs to
    y1: float = 0.0  # bottom of the header block
    basis: Basis | None = None  # as the column header states it; None when not stated

    @property
    def center(self) -> float:
        return (self.x0 + self.x1) / 2


@dataclass
class Line:
    words: list[WordBox]
    y0: float
    y1: float

    @property
    def center(self) -> float:
        return (self.y0 + self.y1) / 2


@dataclass
class Row:
    label: str  # the row label as written (label lines joined)
    label_words: list[WordBox]
    cells: dict[str, WordBox]  # period -> the number word under that period's column
    value_words: list[WordBox] = field(default_factory=list)  # every word right of the label
    unit_hint: str | None = None
    basis: dict[str, Basis | None] = field(default_factory=dict)  # period -> column basis


def group_lines(words: list[WordBox]) -> list[Line]:
    """Words grouped into visual lines by vertical centre, top to bottom, each x-sorted."""
    lines: list[Line] = []
    for w in sorted(words, key=lambda w: ((w.y0 + w.y1) / 2, w.x0)):
        c = (w.y0 + w.y1) / 2
        h = max(w.y1 - w.y0, 1.0)
        if lines and abs(c - lines[-1].center) <= max(0.45 * h, 2.0):
            ln = lines[-1]
            ln.words.append(w)
            ln.y0, ln.y1 = min(ln.y0, w.y0), max(ln.y1, w.y1)
        else:
            lines.append(Line([w], w.y0, w.y1))
    for ln in lines:
        ln.words.sort(key=lambda w: w.x0)
    return lines


_ANCHOR = re.compile(
    r"^\(?(?:fy'?)?(?:(?:19|20)\d{2}(?:-(?:\d{2}|\d{4}))?|\d{2})[*#^)]*[,.:;]?$", re.IGNORECASE
)
_YEARISH = re.compile(r"(19|20)\d{2}|^fy", re.IGNORECASE)
_FISCAL_WORD = re.compile(r"\b(fiscal|financial year|fy)\b")
_NUMERIC = re.compile(r"^\(?[-–−]?\d[\d,]*(?:\.\d+)?\)?[*#^]*$")
NIL = {"-", "–", "—", "−", "nil", "na", "n.a.", "n/a", "[●]", "[•]"}


_NUM_DATE_ANCHOR = re.compile(r"^\d{1,2}[-/.]\d{1,2}[-/.](?:19|20)\d{2}[,.:;]?$")


def _is_anchor(w: WordBox) -> bool:
    t = w.text
    if _NUM_DATE_ANCHOR.match(t):  # "30-06-2026" heads a column like "2026" does
        return True
    return bool(_ANCHOR.match(t)) and bool(_YEARISH.search(t)) and not t.startswith("(")


def word_height(words: list[WordBox]) -> float:
    hs = sorted(w.y1 - w.y0 for w in words)
    return hs[len(hs) // 2] if hs else 10.0


def _phrases(words: list[WordBox], gap: float) -> list[list[WordBox]]:
    out: list[list[WordBox]] = []
    for w in sorted(words, key=lambda w: w.x0):
        if out and w.x0 - out[-1][-1].x1 <= gap:
            out[-1].append(w)
        else:
            out.append([w])
    return out


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def find_period_columns(words: list[WordBox], page_text: str = "") -> list[Column]:
    """Every period column on the page, from header blocks of two or more year-ending
    headers ("June 30, 2026", "Fiscal 2026", "2025-26", or a year with its month and day
    stacked above it). Header words above a year are assigned to the column they overlap;
    a phrase spanning several columns ("For the year ended March 31,") is applied to each.
    A bare-year column inherits "Fiscal" when another column of its block says "Fiscal".
    Columns whose header maps to no period are dropped. `page_text` is accepted for
    callers that only have both; geometry alone decides."""
    del page_text
    if not words:
        return []
    lines = group_lines(words)
    h = word_height(words)
    gap = min(max(0.6 * h, 4.0), 8.0)
    anchors = [(i, w) for i, ln in enumerate(lines) for w in ln.words if _is_anchor(w)]
    # Blocks: anchors on nearby lines that do not overlap each other horizontally.
    blocks: list[list[tuple[int, WordBox]]] = []
    for i, w in sorted(anchors, key=lambda a: (lines[a[0]].center, a[1].x0)):
        if blocks:
            last_i, _ = blocks[-1][-1]
            near = lines[i].center - lines[last_i].center <= 1.6 * h + 2
            clash = any(_overlap(w.x0, w.x1, o.x0, o.x1) > 0 for _, o in blocks[-1])
            if near and not clash:
                blocks[-1].append((i, w))
                continue
        blocks.append([(i, w)])
    out: list[Column] = []
    for block in blocks:
        if len(block) >= 2:
            out.extend(_block_columns(lines, block, gap, h))
    return out


def _block_columns(
    lines: list[Line], block: list[tuple[int, WordBox]], gap: float, h: float
) -> list[Column]:
    block.sort(key=lambda a: a[1].x0)
    anchor_ids = {id(w) for _, w in block}
    used: set[int] = set(anchor_ids)
    # Same-line segment: the words just left of the year, up to a column-sized gap.
    heads: list[list[tuple[float, float, str]]] = []
    ext: list[list[float]] = []
    for i, a in block:
        seg = [a]
        ws = [w for w in lines[i].words if w.x1 <= a.x0 + 0.1]
        for w in sorted(ws, key=lambda w: -w.x1):
            if id(w) in anchor_ids or seg[0].x0 - w.x1 > gap:
                break
            seg.insert(0, w)
        used.update(id(w) for w in seg)
        heads.append([(lines[i].center, w.x0, w.text) for w in seg])
        ext.append([min(w.x0 for w in seg), max(w.x1 for w in seg)])
    first = min(i for i, _ in block)
    last = max(i for i, _ in block)
    region = list(range(first, last + 1))
    k = first - 1
    while k >= 0 and len(region) < last - first + 7:
        if lines[region[0]].y0 - lines[k].y1 > 1.2 * h:
            break
        region.insert(0, k)
        k -= 1
    base = [tuple(e) for e in ext]
    centers = [(e[0] + e[1]) / 2 for e in base]
    spacing = min((b - a for a, b in pairwise(centers)), default=60.0)
    spanning: list[tuple[float, float, str, list[int]]] = []
    for li in region:
        free = [w for w in lines[li].words if id(w) not in used]
        for ph in _phrases(free, gap):
            text = " ".join(w.text for w in ph)
            if _UNIT_PAREN.fullmatch(normalise_text(text)) or _UNIT_PROSE.search(
                normalise_text(text)
            ):
                continue
            p0, p1 = ph[0].x0, ph[-1].x1
            if p0 < base[0][0] - spacing:
                continue  # starts in the label area: a title or "Particulars", not a header
            hit = [j for j, (b0, b1) in enumerate(base) if _overlap(p0, p1, b0, b1) > 0]
            if not hit:
                pc = (p0 + p1) / 2
                j = min(range(len(base)), key=lambda j: abs(centers[j] - pc))
                if abs(centers[j] - pc) <= spacing / 2 and p1 - p0 < spacing:
                    hit = [j]
            if len(hit) == 1:
                heads[hit[0]].append((lines[li].center, p0, text))
                ext[hit[0]][0] = min(ext[hit[0]][0], p0)
                ext[hit[0]][1] = max(ext[hit[0]][1], p1)
            elif hit:
                spanning.append((lines[li].center, p0, text, hit))
    for y, x, text, hit in spanning:
        for j in hit:
            heads[j].append((y, x, text))
    headers = [" ".join(t for _, _, t in sorted(hd)) for hd in heads]
    # Basis: "Standalone" is accepted only beside a Consolidated column of the same block, or
    # under a caption that says consolidated (e.g. a restated consolidated statement showing
    # the year before the issuer had subsidiaries); a standalone-only block is refused.
    bases: list[Basis | None] = []
    for hd in headers:
        found = set(_BASIS_WORD.findall(normalise_text(hd)))
        bases.append(found.pop() if len(found) == 1 else None)  # type: ignore[arg-type]
    titles = set()
    for i in range(max(region[0] - 3, 0), region[-1] + 1):
        m = _BASIS_TITLE.match(normalise_text(" ".join(w.text for w in lines[i].words)))
        if m:
            titles.add(m[1])
    if "standalone" in titles and "consolidated" not in bases:
        bases = ["standalone"] * len(bases)  # a standalone statement: every column is standalone
    consolidated = "consolidated" in bases or "consolidated" in titles
    periods: list[str | None] = []
    for hd, b in zip(headers, bases, strict=True):
        both = len(set(_BASIS_WORD.findall(normalise_text(hd)))) > 1
        if both or (b == "standalone" and not consolidated):
            periods.append(None)
        else:
            periods.append(period_label(_BASIS_WORD.sub(" ", normalise_text(hd))))
    if any(_FISCAL_WORD.search(normalise_text(hd)) and not _MDY.search(normalise_text(hd))
           for hd in headers):  # fmt: skip
        for j, a in enumerate(block):
            if (
                periods[j] is None
                and normalise_text(headers[j]).strip("*#^,.") == a[1].text.strip("*#^,.").lower()
            ):
                periods[j] = period_label(f"Fiscal {headers[j]}")
    # A basis heading covers every kept column from its own to just before the next heading;
    # the first heading reaches back to the block's first column, the last on to its last.
    kept = [j for j in range(len(block)) if periods[j] is not None]
    anchors_at = [j for j in kept if bases[j] is not None]
    if anchors_at:
        lead: Basis | None = (
            "consolidated"
            if bases[anchors_at[0]] == "consolidated" or "consolidated" in titles
            else None
        )  # columns left of the first heading: a lone Standalone heading says nothing of them
        for j in kept:
            prior = [a for a in anchors_at if a <= j]
            bases[j] = bases[prior[-1]] if prior else lead
    # A column's span is its header words; a number sits right-aligned under a year and can
    # overhang it. Each span grows to the midpoint of the gap to its neighbour (never past it).
    spans = [(e[0], e[1]) for e in ext]
    for j in range(len(spans) - 1):
        if spans[j + 1][0] > spans[j][1]:
            mid = (spans[j][1] + spans[j + 1][0]) / 2
            ext[j][1], ext[j + 1][0] = mid, mid
    y0 = min(lines[i].y0 for i in region)
    y1 = max(lines[i].y1 for i, _ in block)
    cols = [
        Column(headers[j], periods[j], ext[j][0], ext[j][1], y0, y1, bases[j])
        for j in range(len(block))
        if periods[j] is not None
    ]
    if len({c.period for c in cols}) != len(cols):
        return []  # the same period twice in one block: we cannot tell the columns apart
    return cols


def cell_number(text: str) -> Decimal | None:
    """The single number a table cell holds ("(177.37)", "1,046.18", "(4.31)*"), or None."""
    if not _NUMERIC.match(text):
        return None
    nums = parse_numbers(text.rstrip("*#^"))
    return nums[0] if len(nums) == 1 else None


def header_blocks(columns: list[Column]) -> list[list[Column]]:
    groups: dict[tuple[float, float], list[Column]] = {}
    for c in columns:
        groups.setdefault((c.y0, c.y1), []).append(c)
    return [sorted(g, key=lambda c: c.x0) for _, g in sorted(groups.items())]


def _split(
    line: Line, cols: list[Column]
) -> tuple[list[WordBox], dict[str, WordBox], list[WordBox]]:
    """(label words, period -> number word, words right of the label) for one line."""
    left = min(c.x0 for c in cols)
    label = [w for w in line.words if (w.x0 + w.x1) / 2 < left]
    rest = [w for w in line.words if (w.x0 + w.x1) / 2 >= left]
    hits: dict[str, list[WordBox]] = {}
    bad: set[str] = set()
    for w in rest:
        ov = [(c, _overlap(w.x0, w.x1, c.x0, c.x1)) for c in cols]
        ov = sorted(((c, o) for c, o in ov if o > 0), key=lambda co: -co[1])
        if not ov:
            continue
        if len(ov) > 1 and ov[1][1] > 0.25 * (w.x1 - w.x0):
            bad.update(c.period for c, _ in ov if c.period)
            continue
        col = ov[0][0]
        assert col.period is not None
        if w.text.lower() in NIL:
            continue
        if cell_number(w.text) is None:
            bad.add(col.period)
            continue
        hits.setdefault(col.period, []).append(w)
    cells = {p: ws[0] for p, ws in hits.items() if len(ws) == 1 and p not in bad}
    return label, cells, rest


def _row_basis(cols: list[Column], cells: dict[str, WordBox]) -> dict[str, Basis | None]:
    by_period = {c.period: c.basis for c in cols}
    return {p: by_period.get(p) for p in cells}


def _label_text(words: list[WordBox]) -> str:
    return " ".join(w.text for w in words)


_MARKER = re.compile(r"^(?:[*#^†‡]+|\(\s*(?:\d{1,2}|[a-z]{1,4})\s*\)[*#^]*)$", re.IGNORECASE)


def block_end(lines: list[Line], cols: list[Column], h: float) -> float:
    """Where the table under a header block ends: at a vertical gap of more than 2.5 line
    heights; at a line with text inside the columns' span (a new header row such as
    "Pre-Offer | As adjusted", or prose running across the table); or at a label-only line
    whose next line with cells does not fill every column (a new table titled only in the
    label area). Numbers, blanks ("-", "NA"), footnote markers and unit statements do not
    end it."""
    x0, x1 = min(c.x0 for c in cols), max(c.x1 for c in cols)
    top = cols[0].y1
    below = [ln for ln in lines if ln.y0 >= top - 1 and ln.y1 > top + 1]  # after the header

    def inside(ln: Line) -> list[WordBox]:
        return [w for w in ln.words if x0 <= (w.x0 + w.x1) / 2 <= x1]

    def full(ln: Line) -> bool:
        """Every column has a token overlapping it (the test `_split` uses; looser than cell
        assignment: this only asks whether the row spans the whole table)."""
        right = [w for w in ln.words if (w.x0 + w.x1) / 2 >= x0]  # values may overhang x1
        hit = set()
        for w in right:
            best = max(cols, key=lambda c: _overlap(w.x0, w.x1, c.x0, c.x1))
            if _overlap(w.x0, w.x1, best.x0, best.x1) > 0:
                hit.add(best.period)
        return all(c.period in hit for c in cols)

    prev = top
    for k, ln in enumerate(below):
        if ln.y0 - prev > 2.5 * h:
            return ln.y0
        ins = inside(ln)
        text = " ".join(w.text for w in ins)
        unit_line = bool(ins) and _UNIT_PAREN.fullmatch(normalise_text(text)) is not None
        if not unit_line:
            for w in ins:
                t = w.text
                if t.lower() in NIL or cell_number(t) is not None or _MARKER.match(t):
                    continue
                return ln.y0
        if not ins:
            # A label-only line (section heading, wrapped label, or a new table's title):
            # still inside the table only if the next line with cells fills every column.
            nxt = next((m for m in below[k + 1 :] if inside(m)), None)
            if nxt is not None and nxt.y0 - ln.y1 <= 2.5 * h and not full(nxt):
                return ln.y0
        prev = max(prev, ln.y1)
    return float("inf")


def find_rows(words: list[WordBox], label_regex: str, columns: list[Column]) -> list[Row]:
    """Every row whose label (trailing units, notes and formula refs removed, normalised)
    fully matches `label_regex`, with its number cells under the nearest header block
    above it, as long as the row is still inside that block's table (see `block_end`). A label may wrap onto a second line, and the numbers may sit on the line
    just below a label that has none."""
    if not columns:
        return []
    rx = re.compile(label_regex, re.IGNORECASE)
    lines = group_lines(words)
    blocks = header_blocks(columns)
    h = word_height(words)
    ends = [block_end(lines, b, h) for b in blocks]
    out: list[Row] = []

    def block_for(ln: Line) -> list[Column] | None:
        """The nearest header block above the line, if the line is still inside its table."""
        above = [(b, e) for b, e in zip(blocks, ends, strict=True) if b[0].y1 <= ln.y0 + 1]
        if not above or ln.y0 >= above[-1][1] - 0.5:
            return None
        return above[-1][0]

    def matches(text: str) -> tuple[bool, str | None]:
        core, unit = clean_label(text)
        return (bool(core) and rx.fullmatch(core) is not None), unit

    for i, ln in enumerate(lines):
        cols = block_for(ln)
        if cols is None:
            continue
        lab, cells, rest = _split(ln, cols)
        if not lab:
            continue
        nxt = lines[i + 1] if i + 1 < len(lines) else None
        close = nxt is not None and nxt.y0 - ln.y1 <= 0.8 * h and block_for(nxt) is cols
        ok, unit = matches(_label_text(lab))
        if ok and cells:
            out.append(Row(_label_text(lab), lab, cells, rest, unit, _row_basis(cols, cells)))
            continue
        if cells or rest or not close:
            continue
        assert nxt is not None
        lab2, cells2, rest2 = _split(nxt, cols)
        if not cells2:
            continue
        if ok and not lab2:
            out.append(Row(_label_text(lab), lab, cells2, rest2, unit, _row_basis(cols, cells2)))
            continue
        ok2, unit2 = matches(_label_text(lab + lab2))
        if lab2 and ok2:
            out.append(
                Row(
                    _label_text(lab + lab2),
                    lab + lab2,
                    cells2,
                    rest2,
                    unit2,
                    _row_basis(cols, cells2),
                )
            )
    return out


def row_values(words: list[WordBox], label_regex: str, columns: list[Column]) -> dict[str, str]:
    """period -> the number as written, for the first row matching `label_regex`."""
    rows = find_rows(words, label_regex, columns)
    if not rows:
        return {}
    return {p: w.text for p, w in rows[0].cells.items()}
