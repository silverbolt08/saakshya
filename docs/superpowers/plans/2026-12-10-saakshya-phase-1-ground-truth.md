# Saakshya Phase 1 (Ground truth) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Fix the answer key before any extraction exists, by writing four config files that later phases are measured against:
- the mandatory field catalog;
- a page-cited gold set for Tonbo;
- the policy rules transcribed with their clause text;
- a map from every IPO Working tab and IC Note section to its fields, metrics and rules.

All four are checked by one CLI command.

**Architecture:**
- Four YAML files under `config/` and `data/cases/tonbo/`, each with a Pydantic loader that validates it.
- One pure library, `saakshya/verify/gates.py`, implements gates 1–2 from spec §0 A2. The same functions are reused in Phase 2.
- `saakshya groundtruth check <case>` opens the case's PDFs directly with PyMuPDF; no DB or seed is needed. It runs gates 1–2 on every gold entry and cross-checks every ID across the four files.

**Tech Stack:** Python 3.13, Pydantic v2, PyYAML, PyMuPDF, Typer, pytest, ruff. Run everything through `python -m uv run …` from `backend/`.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Its §0 amendments are binding.

## Global Constraints

- Field IDs match `^[a-z]+\.[a-z0-9_]+$`, with category ∈ `issuer, issue, financial, valuation, market, risk, objects, anchor, rating`. The period is never part of the ID.
- Periods are `FY2024`, `FY2025`, `FY2026`, `Q1FY2027` (pattern `^(FY\d{4}|Q[1-4]FY\d{4})$`) or null.
- Units are `saakshya.domain.Unit`. Amounts are decimal strings in canonical units: INR_crore for money, INR_per_share for per-share money, and shares for share counts. Never floats.
- PDF pages are 1-based.
- Gate 2 is **exact**. Every digit, decimal point and sign of the value must equal a number in the quote after scaling. There is no fuzzy tolerance on numbers: 852.13 never matches 852.18.
- Gate 1 is exact after normalisation on text pages. Normalisation means:
  - Unicode NFKC;
  - U+FFFD, ’ and ‘ → `'`; “ and ” → `"`; – and — → `-`;
  - collapse whitespace;
  - casefold.
  Loose word matching applies only on OCR pages, and never to digits.
- The synthetic policy source of truth is `data/cases/_synthetic/investment_policy.md`: Version 3.2, effective 01-Apr-2026. Clause references look like `IP/EQ/4.2.1`.
- Nothing in this phase calls an LLM at run time.
- **Synthetic data rules:**
  - Internal figures stay synthetic, name no real bank, and are labelled synthetic.
  - Tonbo values come only from the real public RHP at `data/cases/tonbo/public/rhp.pdf` (554 pages; printed page = PDF page − 5 in the main body).
- **Commits:**
  - Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Work on branch `saakshya-phase-1`.
  - `pytest -q` and `ruff check . ../scripts` stay green.

## Review Focus

1. **A ₹ million quote vs a ₹ crore value** (e.g. "8,521.83" in a "₹ in million" table): gate 2 must pass only with `scale: million` and the exact converted value `852.183`. It must fail with the wrong scale.
2. **Indian digit grouping** (`1,21,74,046`) and western grouping (`12,174,046`) both parse to the same number. A bracketed `(123.45)` parses as negative.
3. **A quote spanning a line break or hyphenation on the PDF page** must still pass gate 1, after whitespace collapse.
4. **A gold entry whose field_id is not in the catalog**, or an output-map reference to an unknown field or rule, makes the check exit non-zero with a message naming the ID.
5. **A missing document file** (e.g. anchor_intimation.pdf not yet fetched) makes the check report those entries as `SKIPPED (document missing)`. It does not crash, and it does not count them as passing.

---

### Task 1: Field catalog

**Files:**
- Create: `backend/saakshya/catalog.py`, `config/field_catalog.yaml`
- Test: `backend/tests/test_catalog.py`

**Interfaces:**
- Produces:
  - `FieldSpec`, a Pydantic model with `extra="forbid"`. Its fields:
    - `id: str`
    - `label: str`
    - `category: Literal[...]` (the nine categories)
    - `unit: Unit`
    - `periods: Literal["point_in_time", "annual_3", "annual_3_plus_stub"]`
    - `mandatory: Literal["critical", "non_critical"]`
    - `applies_to: list[IssueProfile]` (non-empty)
    - `target_sections: list[str]`
    - `doc_types: list[DocType]` (non-empty, in source-hierarchy order)
    - `notes: str = ""`
  - `FieldCatalog`, with `fields: list[FieldSpec]` and methods `get(id) -> FieldSpec` (KeyError if unknown), `ids() -> set[str]` and `mandatory(profile: IssueProfile) -> list[FieldSpec]`.
  - `load_field_catalog(path, sections_path) -> FieldCatalog`.

- [ ] **Step 1: Write failing tests** in `tests/test_catalog.py`:
  - `test_loads_repo_catalog`: the real `config/field_catalog.yaml` loads, has ≥ 75 fields, covers all eight problem-statement categories (issuer, issue, financial, valuation, market, risk, objects, anchor), and has ≥ 50 critical fields for mainboard.
  - `test_rejects_duplicate_id`.
  - `test_rejects_unknown_section_key`: every `target_sections` entry must be a `key` in `config/rhp_sections.yaml`.
  - `test_rejects_bad_id_pattern`: `"Issue.Price"` is rejected.
  - `test_get_unknown_raises_keyerror`.

- [ ] **Step 2: Run them and see them fail.** Run `python -m uv run pytest tests/test_catalog.py -q` and expect ImportError.

- [ ] **Step 3: Implement `catalog.py` and write `config/field_catalog.yaml`.**
  - The YAML has about 80 fields. Start from the spec §7.4 list:
    - issuer identity: legal name, CIN, incorporation date, registered office, promoters, industry;
    - issue structure: type, price band lower and upper, face value, bid lot, total issue size in shares and in ₹ at the upper band, fresh issue size, OFS size, selling shareholders, employee reservation and discount if any;
    - reservation: QIB, NII and retail percentages;
    - dates: bid/offer open, close, anchor bid date, allotment, listing;
    - BRLMs, registrar, listing exchanges;
    - shares: pre- and post-issue share capital, pre- and post-issue promoter holding;
    - restated financials (`annual_3_plus_stub`): revenue from operations, total income, EBITDA, PAT, net worth, total borrowings, cash and equivalents;
    - EPS basic and diluted, RoNW, NAV per share;
    - peer comparison P/E, if disclosed;
    - objects of the offer amounts;
    - top risk factors (text);
    - contingent liabilities;
    - outstanding litigation count;
    - anchor fields: anchor shares, anchor price, anchor amount, number of anchor investors, MF share, lock-in dates;
    - rating fields: rating, agency, outlook (non_critical; Tonbo's bank facilities are rated BBB+/Stable by Crisil, RHP p.75, though the Offer itself is unrated).
  - Each field gets a one-line `notes` in plain English, because the user has no finance background.
  - Market fields (subscription, listing price) are `non_critical`, with doc_types `[market_snapshot]`.

- [ ] **Step 4: Run the tests and see them pass.** Also run `ruff check .`.

- [ ] **Step 5: Commit:** `feat(catalog): mandatory field catalog with loader and validation`.

### Task 2: Gates 1–2 library and the check command

**Files:**
- Create: `backend/saakshya/verify/__init__.py`, `backend/saakshya/verify/gates.py`, `backend/saakshya/groundtruth_check.py`
- Modify:
  - `backend/saakshya/groundtruth.py`: add `scale` to `GroundTruthEntry`.
  - `backend/saakshya/cli.py`: add a `groundtruth` sub-app with a `check` command.
- Test: `backend/tests/test_gates.py`, `backend/tests/test_groundtruth_check.py`

**Interfaces:**
- Consumes: `load_field_catalog` (Task 1), `load_ground_truth` (existing), and the case `manifest.yaml` (existing; `documents[].path` and `meta.doc_type`).
- Produces in `saakshya.verify.gates`:
  - `normalise_text(s: str) -> str`: the Global Constraints normalisation.
  - `quote_on_page(quote: str, page_text: str, *, ocr: bool = False) -> bool`: gate 1. On OCR pages, a quote passes if ≥ 90% of its non-numeric words appear in order on the page, and **all** of its numeric tokens appear exactly.
  - `parse_numbers(text: str) -> list[Decimal]`: handles Indian and western comma grouping, decimals, a leading minus, `(x)` meaning negative, and an optional ₹ / Rs. prefix.
  - `Scale = Literal["none", "thousand", "lakh", "million", "crore"]`, with `SCALE_FACTOR = {none: 1, thousand: 10**3, lakh: 10**5, million: 10**6, crore: 10**7}`.
  - `to_canonical(n: Decimal, scale: Scale, unit: Unit) -> Decimal`. For INR_crore it returns `n * factor / 10**7`; for every other numeric unit it returns `n * factor`. It is exact Decimal arithmetic with no rounding.
  - `value_in_quote(value: str, unit: Unit, quote: str, scale: Scale = "none") -> bool`: gate 2. For numeric units, `Decimal(value) == to_canonical(n, scale, unit)` must hold for some n in `parse_numbers(quote)`. For date and text units, it is a normalised substring test; for dates, the value's day, month name or number, and year must all appear in the quote.
- `GroundTruthEntry.scale: Scale = "none"`. This is the scale the number is *written in* inside the quote.
- `groundtruth_check.run_check(case_dir: Path, config_dir: Path) -> CheckReport`. `CheckReport` holds:
  - `rows: list[CheckRow]`, where each row has field_id, period, status ∈ {PASS, FAIL_GATE1, FAIL_GATE2, SKIPPED_DOC_MISSING, SKIPPED_MISSING_EXPECTED} and detail;
  - `unknown_ids`;
  - `coverage`: mandatory critical catalog fields with ≥ 1 entry, divided by all mandatory critical fields;
  - `verified_count`;
  - `ok: bool`, which is true only when there are no FAIL rows and no unknown IDs.
- CLI: `saakshya groundtruth check <slug>` prints a table plus a summary, and exits with 1 when not ok. Paths resolve from the repo root (`data/cases/<slug>`, `config/`).

- [ ] **Step 1: Write failing tests.**
  - `test_gates.py`:
    - `parse_numbers("₹ 1,21,74,046 and 12,174,046") == [Decimal("12174046")]*2`;
    - `parse_numbers("(123.45)") == [Decimal("-123.45")]`;
    - `value_in_quote("852.183","INR_crore","Total 8,521.83","million")` is True;
    - the same with `"852.18"` is False;
    - the same with scale `"none"` is False;
    - `value_in_quote("852.18","INR_crore","852.13")` is False;
    - `quote_on_page("Offer for Sale: Up to\n12,174,046 Equity Shares", page)` is True for a page containing the single-spaced text;
    - curly vs straight apostrophe and U+FFFD pass gate 1;
    - OCR mode passes a word typo but fails a digit typo.
  - `test_groundtruth_check.py`, using a tmp case dir with a 1-page PDF made with PyMuPDF:
    - a correct entry gives PASS;
    - a wrong value gives FAIL_GATE2;
    - a wrong quote gives FAIL_GATE1;
    - a doc_type whose file is missing gives SKIPPED_DOC_MISSING;
    - an unknown field_id lands in unknown_ids with `ok=False`;
    - `expected_status: missing` gives SKIPPED_MISSING_EXPECTED.

- [ ] **Step 2: Run them and see them fail.**

- [ ] **Step 3: Implement.** The check maps doc_type to a path from the manifest. A glob entry such as `public/snapshots/*.pdf` is ambiguous, so it is resolved by an entry's optional `doc_path` attribute. Add `doc_path: str | None` to `GroundTruthEntry`: a path relative to the case dir, required when the doc_type maps to a glob.

- [ ] **Step 4: Run the tests and see them pass, then run the full suite and ruff.**

- [ ] **Step 5: Commit:** `feat(verify): exact gates 1-2 and 'groundtruth check' command`.

### Task 3: Pre-fill the Tonbo gold set

**Files:**
- Modify: `data/cases/tonbo/ground_truth.yaml`

**Interfaces:**
- Consumes: the catalog (Task 1), and the `GroundTruthEntry` scale and doc_path fields and the check command (Task 2).

- [ ] **Step 1: Read the real RHP and write entries.** Use PyMuPDF text from `data/cases/tonbo/public/rhp.pdf`.
  - Write one entry per (field, period) for every catalog field that Tonbo's RHP discloses. Aim for ≥ 80 entries, including each period of the restated financials.
  - Each entry has the value in canonical units, its `scale`, the 1-based PDF `page`, and a `quote` copied **verbatim** from that page's extracted text. Keep the quote short: one line or one table row.
  - Set `verified_by: null` and `verified_at: null`.
  - A field the RHP does not disclose gets `expected_status: missing`. For example, a credit rating if none is stated.
  - Never compute a value that the page does not state. Totals in ₹ crore that only appear in ₹ million become `scale: million` with the exact converted value.
  - Prefer the RHP's own pages over the cover page when both state a value, and cite the most specific section, e.g. THE OFFER at PDF p.89.

- [ ] **Step 2: Run `saakshya groundtruth check tonbo`.** Every RHP entry must be PASS. Fix the quotes or values until it is; never relax the gates.

- [ ] **Step 3: Write `data/cases/tonbo/GROUND_TRUTH_NOTES.md`.** It is a short guide for the user's hand verification: how to open each page, what each unit and scale means, and a checklist ordered by page.

- [ ] **Step 4: Commit:** `data(tonbo): pre-filled gold set (unverified), all quotes pass gates 1-2`.

### Task 4: Policy rules transcription

**Files:**
- Create: `backend/saakshya/policy/__init__.py`, `backend/saakshya/policy/rules.py`, `config/policy_rules.yaml`
- Modify: `backend/saakshya/groundtruth_check.py`, so that it validates the policy file too.
- Test: `backend/tests/test_policy_rules.py`

**Interfaces:**
- Produces:
  - `PolicyRuleSet`, with:
    - `policy_id`, `version` ("3.2"), `effective_date` (2026-04-01);
    - `source_path` (the scanned PDF, relative to the case dir) and `source_text_path` (the markdown);
    - `signed_off_by: str | None`, `signed_off_at: date | None`, set together;
    - `rules: list[PolicyRule]`.
  - `PolicyRule`, with:
    - `id` (the clause ref or a limit ID), `title`;
    - `kind: Literal["check", "limit"]`;
    - `clause_text`, quoted verbatim from the markdown, with `**` stripped;
    - `inputs: list[str]`: catalog field IDs, `metric.<id>` (defined in Phase 3), `cme.<id>` (from the CME workbook) or `proposal.bid_amount`;
    - `comparator: Literal[">=", ">", "<", "<=", "rating_at_least", "all_positive", "monitor"]`;
    - `threshold: str | None` (decimal string or rating) and `unit`;
    - `manual_review_when: list[str]`, conditional_when and `judgement_call: str | None`.
  - `load_policy_rules(path, case_dir) -> PolicyRuleSet`. It validates that each `clause_text` occurs in `normalise_text(markdown)`, and that every bare field input is a catalog ID.

- [ ] **Step 1: Write failing tests:**
  - the repo file loads with the 7 clauses `IP/EQ/4.2.1`–`4.2.5`, `4.3.1` and `5.1.1`, plus the issuer, annual and CME limits that Section 5 of the markdown defines;
  - an altered clause_text is rejected;
  - an unknown field input is rejected;
  - a sign-off with only one of the two fields set is rejected.

- [ ] **Step 2: Run them and see them fail. Step 3: implement and transcribe**, including these judgement calls:
  - `manual_review_when` for 4.2.1 includes "no rating" and "rating licence not cleared". A `judgement_call` records the rating-licence question.
  - 4.2.3 carries the interim-loss `judgement_call`.
  - 5.1.1 uses comparator `monitor` and status CONDITIONAL.
  - Leave the sign-off null.

- [ ] **Step 4: Run the tests and see them pass, then the full suite and ruff. Step 5: commit:** `feat(policy): transcribed policy rules with clause text verified against source`.

### Task 5: Output map

**Files:**
- Create: `backend/saakshya/output_map.py`, `config/output_map.yaml`
- Modify: `backend/saakshya/groundtruth_check.py`, so that it validates the map and prints the list of `metric.*` IDs referenced, which is Phase 3's to-do list.
- Test: `backend/tests/test_output_map.py`

**Interfaces:**
- Produces:
  - `OutputMap`, with `working_tabs` (exactly 7) and `note_sections` (exactly 10).
  - Each tab has `name` and `rows: [{label, ref}]`.
  - Each section has `name`, `verified_facts: [ref]`, `calculated_facts: [ref]`, `narrative_topics: [str]` and `source_sections: [section key]`.
  - A `ref` is `field:<id>[@<period>]`, `metric:<id>`, `rule:<id>` or `text:<literal>`.
  - `load_output_map(path, catalog, rules) -> OutputMap`. It rejects unknown field or rule refs and unknown section keys, and `metric_ids()` returns the metric refs as a set.
- The tabs, in order:
  1. Summary
  2. Extracted Data
  3. Financial Analysis
  4. Valuation
  5. Anchor Analysis
  6. Limits & Policy Tests
  7. Exceptions & Sources
- The sections, in order:
  1. Executive Summary
  2. Company & Industry Profile
  3. Issue Details
  4. Financial Analysis
  5. Strengths
  6. Risks
  7. Valuation
  8. Anchor Assessment
  9. Compliance Status
  10. Recommendation (fields left for the IC, no system text)

- [ ] **Step 1: Write failing tests:**
  - the repo map loads with 7 and 10 entries in that order;
  - an unknown field ref is rejected;
  - an unknown rule ref is rejected;
  - Recommendation has no narrative_topics;
  - every critical catalog field appears in at least one tab or section.

- [ ] **Step 2: Run them and see them fail. Step 3: implement and write the YAML. Step 4: run the tests and see them pass, then run `saakshya groundtruth check tonbo`, the full suite and ruff. Step 5: commit:** `feat(outputs): 7-tab Working and 10-section IC Note map to fields, metrics and rules`.
