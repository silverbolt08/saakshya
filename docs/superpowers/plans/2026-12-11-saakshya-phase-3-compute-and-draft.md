# Saakshya Phase 3: Compute and Draft Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `saakshya analyse tonbo` turns the latest finished extraction run into admissible, conflict-checked facts, Decimal metrics with lineage and refusal codes, policy results with gating and a what-if bid, and an exceptions list. `saakshya render tonbo` then writes version N of the four outputs: the 7-tab Working with live formulas whose recalculation is verified, the 10-section IC Note (.docx and .pdf), the exception report (.pdf and .json) and the audit trail (.csv and .json).

**Architecture:**
- **Analysis** is a pure-function core: facts → metrics → policy → exceptions. A thin job persists one `analysis_runs` row plus its result rows and writes audit events.
- **Rendering** reads one analysis. It builds format-neutral models (a Working model and a Note model), then hands them to format writers (openpyxl, python-docx, reportlab).
- **The LLM** only writes narrative paragraphs. It gets placeholders instead of numbers, a deterministic critic checks every sentence, and calls go through `generate_for` with replay fixtures.

**Tech Stack:**
- Python 3.13, SQLAlchemy, Decimal (precision 34), PyYAML, Typer, FastAPI.
- openpyxl.
- New packages (the user approved them 2026-12-11): **python-docx**, **reportlab** and **pycel**. Add each with `python -m uv add <pkg>` in the task that first needs it.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Its §0 A5–A9 are binding; also §5A, §7.7–7.11, and §8 (audit only). Roadmap: `docs/superpowers/plans/2026-12-09-saakshya-roadmap.md`, Phase 3.

## Global Constraints

- **Running commands:** run everything from `backend/` with `python -m uv run …`; uv is not on PATH. Test with `python -m uv run pytest -q` and lint with `python -m uv run ruff check . ../scripts`.
- **Amounts:** use `Decimal` with context precision 34, never floats, until a format writer needs a number. Store values as decimal strings and round only for display.
- **Display rounding:**
  - percent, ratio, INR_crore and INR_per_share: 2 dp, ROUND_HALF_UP;
  - shares and count: 0 dp;
  - "days" metrics (unit `count`): 0 dp.
- **Refusal codes**, exactly these four: `DIV_BY_ZERO`, `NEGATIVE_DENOMINATOR`, `NON_COMPARABLE_PERIOD` and `UNIT_MISMATCH`. A refused metric shows `N/M (<CODE>)` together with its reason.
- **Time rules (A5, §5A):**
  - A document with `retrieved_at` (or `doc_date`) after the case `as_of` is INADMISSIBLE.
  - A changeable market figure retrieved more than **24 hours** before `as_of` is STALE, which is a warning.
  - A changeable figure with no `retrieved_at` is STALE, with the reason "retrieval time unknown".
- **Conflicts (§7.7):**
  - CONFLICT means there is *no* resolved value. The highest-rank source is stored only as a suggestion.
  - Metrics that depend on a CONFLICT input are BLOCKED, and policy rules that depend on one are MANUAL_REVIEW.
- **Policy statuses:** `PASS`, `FAIL`, `CONDITIONAL`, `MANUAL_REVIEW`.
- **Conclusion:** one of `CLEAR`, `BREACH` or `BLOCKED`, plus `provisional: true` while `signed_off_by` is null. The engine never outputs invest / don't invest.
- **Provenance tags and colours (A8):** one palette, shared by every writer. Define it once in `saakshya/render/style.py`:

  | Tag | Colour |
  |---|---|
  | EXTRACTED | blue `2F5EA8` |
  | CALCULATED | green `2E7D32` |
  | AI_NARRATIVE | violet `6A3FA0` |
  | EXCEPTION | amber: fill `FFE8B0`, font `8A5A00` |
- **Exceptions:**
  - six categories, exactly: `missing_field`, `conflict`, `stale_data`, `unsupported_calculation`, `low_confidence`, `policy_breach`;
  - severity is `high`, `medium` or `low`, and each exception carries a `hard_block` flag;
  - hard blocks cannot be dismissed in bulk.
- **Residency (A9):** every LLM call goes through `saakshya.llm.base.generate_for(provider, documents, system, prompt, schema)`. A narrative prompt never contains CME, policy or proposal data, nor any metric derived from them.
- **Synthetic data:** every Working sheet and every page of the IC Note PDF and the exception report PDF carries the line `SYNTHETIC – FOR PROTOTYPE – contains fictional bank data` whenever the case has any `is_synthetic` document.
- **Audit:** every state change goes through `saakshya.audit.append_event`. The DB stores naive UTC; JSON outputs use `saakshya.db.iso_utc`.
- **Citations:** these use the PDF page, 1-based, written as `"<DOC> p.<n>"`, where DOC is `RHP`, `Anchor filing`, `NSE filing`, `Price band ad`, `Rating rationale`, `Snapshot` or `CME summary`. Cite by `(document_id, page_no)`, never by `Page.id`.
- **Schema:** new tables only, with no migrations; after a schema change, delete `storage/` and re-seed. The real DB at repo-root `storage/` may be changed only through the CLI. A test copies it to `tmp_path` first and skips if it is absent.
- **Commits** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on branch `saakshya-phase-3`.
- **CLI exit codes:** 0 ok, 1 failure, 2 input error.

## Review Focus

1. **A metric whose input is in CONFLICT, or depends on a metric that is BLOCKED, renders as text and never as a formula.** It is BLOCKED; every policy rule that uses it is MANUAL_REVIEW; and the conclusion is BLOCKED. In the Working, its cell is text ("Blocked – conflict in issue.total_issue_size_at_upper"), and no formula refers to a text cell. Tests: Task 4 (metric), Task 5 (policy) and Task 7 (Working).
2. **A post-`as_of` snapshot never becomes a fact, even when it is the only candidate.** The fact is INADMISSIBLE and does not feed gate 5 of another candidate. Test: Task 2.
3. **A narrative sentence never carries a bare number, a confidential fact, or a citation to a page it was not given.** It also may not cite a CME, policy or proposal-derived metric. Each such sentence is rejected, and after 3 attempts the paragraph falls back. Test: Task 8.
4. **A bulk dismissal that includes any hard block raises and dismisses nothing.** A single hard block can be dismissed only with a non-empty reason. Test: Task 6.
5. **A what-if bid of 0, a negative bid, or a bid that is not a number is an input error.** The CLI exits 2 and the API returns 422, with no audit event. A valid bid writes exactly one `policy.what_if` event. Test: Task 5.

---

## File structure

```
backend/saakshya/
  analyse/__init__.py
  analyse/admissibility.py   # Task 2: document admissibility, stale flag
  analyse/facts.py           # Task 2–3: Fact, resolve_facts (period→basis map, conflicts)
  analyse/dsl.py             # Task 4: parser, Decimal evaluator, Excel translation
  analyse/metrics.py         # Task 4: metrics.yaml loader + engine + RoNW method
  analyse/cme.py             # Task 5: CME workbook reader
  analyse/policy.py          # Task 5: policy engine, conclusion, what-if
  analyse/exceptions.py      # Task 6: build_exceptions, dismiss_exceptions
  pipeline/analyse_job.py    # Task 6: run_analysis (persist + audit), load_analysis
  render/__init__.py
  render/style.py            # Task 7: palette, number formats, banner text
  render/working.py          # Task 7: Working model + openpyxl writer
  render/recalc.py           # Task 7: pycel recalculation check
  render/narrative.py        # Task 8: prompts, critic, draft_narrative
  render/note.py             # Task 9: Note model, docx + pdf writers
  render/reports.py          # Task 10: exception report pdf/json, audit csv/json
  pipeline/render_job.py     # Task 10: render_outputs, OutputVersion
config/admissibility.yaml    # Task 2
config/materiality.yaml      # Task 3
config/metrics.yaml          # Task 4
data/cases/tonbo/analysis.yaml  # Task 5: case analysis settings (synthetic confirmations)
```

Modified: `extract/tables.py` and `verify/gates_345.py` (Task 1); `verify/score.py` (Task 2, to expose candidate scoring); `models.py` (Tasks 2, 6, 10); `catalog.py` and `config/field_catalog.yaml` (Task 4, one field); `policy/rules.py` and `config/policy_rules.yaml` (Task 5, `measure` key); `cli.py`; `api/routes_cases.py` (Task 5).

---

### Task 1: Basis spreads across spanned columns, and two recall recoveries

The final Phase 2 review found the problem on the restated-statement pages pp.332/334/335/336. There, FY2026 is tagged `consolidated` and FY2024 `standalone`, but Q1FY2027 and FY2025 have `basis = NULL`, although both are consolidated. The cause is that a basis heading sets the basis only on the column directly beneath it (`tables.py` ~L400–417, L485). Phase 3's NON_COMPARABLE_PERIOD check needs every column in a mixed block tagged.

**Files:** Modify `backend/saakshya/extract/tables.py` and `backend/saakshya/verify/gates_345.py`. Tests go in `backend/tests/test_tables.py` and `backend/tests/test_gates_345.py`.

**Interfaces:**
- Produces: no new names. `Column.basis` is set for every period column in a block whose header region holds a basis heading.

- [ ] **Step 1: Look at the real header words.**
  - Print the word boxes (text, x0, x1, top) of the header region on RHP pp.332 and 334 from the real DB. Open it read-only: `file:../storage/saakshya.db?mode=ro`.
  - Write down, in the task report, which words make up "Restated Consolidated…" or "Consolidated" and "Standalone", and their x-spans relative to the four period columns.
- [ ] **Step 2: Write failing tests.**
  - Build the fixture by copying the real p.332 header word coordinates into a synthetic page.
  - `test_basis_heading_spans_its_columns`: every period column in the block gets a basis. Q1FY2027, FY2026 and FY2025 are `consolidated`; FY2024 is `standalone`.
  - `test_single_basis_heading_applies_to_whole_block`: a block with only a "Consolidated" heading tags all of its period columns.
  - `test_no_basis_heading_leaves_none`: a block with no heading leaves every basis as None.
- [ ] **Step 3: Implement.** A basis heading covers the period columns between its own left boundary and the next basis heading's left boundary, in left-to-right order. The first heading's region starts at the block's first column; the last heading's region runs to the block's last column. Do not use nearest-centre assignment: it ties when a heading is centred over three columns.
- [ ] **Step 4: Recall recovery 1, incorporation date.**
  - Test `test_date_quote_up_to_300_chars_when_single_date`: `issuer.incorporation_date`, value 2003-12-18, quoted with the real 237-character RHP quote, passes gate 3. Also add the converse: the existing two-date probe (lock-in 50% / remaining) still fails.
  - Implement: the date row check allows a quote of up to 300 characters when the quote holds exactly one date. Otherwise the existing `TEXT_QUOTE_MAX` (200) still applies.
- [ ] **Step 5: Recall recovery 2, ROCE on p.417.**
  - Find out why the p.417 ROCE values no longer overlap their column spans after the stricter `full()` rule.
  - If the column spans are too narrow, widen how header spans are measured; never loosen `full()`.
  - Test with the real p.417 coordinates: `restated_summary` yields `financial.roce` for FY2026 = `14.54`.
- [ ] **Step 6: Run on real data.**
  - Copy repo-root `storage/` to the scratchpad and point `SAAKSHYA_STORAGE_DIR` at the copy.
  - Run `saakshya extract tonbo --provider replay`, then `saakshya eval extraction tonbo --include-unverified`.
  - **Expected:** usable-wrong 0, and usable ≥ 97. Report the counts and the basis of each period on pp.332/334/409/417.
- [ ] **Step 7: Check and commit.** Run the full suite and ruff, then commit with `fix(extract): basis headings span their columns; date and ROCE recall`.

---

### Task 2: Admissibility, time rules and the fact layer

A **fact** is the analysis-time view of one (field, period). Phase 3 re-chooses each value using only candidates from admissible documents. Gate 5 is re-scored on those same candidates, so a late snapshot can no longer act as a second source. Phase 2's `FieldValue` rows are left untouched.

**Files:**
- Create: `backend/saakshya/analyse/__init__.py`, `analyse/admissibility.py`, `analyse/facts.py` and `config/admissibility.yaml`.
- Modify: `verify/score.py` and `models.py`.
- Test: `backend/tests/test_admissibility.py` and `backend/tests/test_facts.py`.

**Interfaces:**
- Consumes:
  - `eval.extraction.latest_finished_run(session, slug)`
  - `extract.llm_extract.case_periods(session, case_id)` (newest first)
  - `verify.score.{Scored, choose, classify}`
  - `catalog.FieldCatalog`
- Produces:
  - `verify/score.py`: `score_candidates(session, case_id, run_id, catalog, *, document_ids: set[int] | None = None, validators=None) -> dict[tuple[str, str | None], list[Scored]]`. This is the grouping body of `build_field_values`, extracted. When `document_ids` is given, candidates from other documents are dropped **before** gates 4–5 are computed. `build_field_values` then calls it with no change in behaviour.
  - `analyse/admissibility.py`:
    - `AdmissibilityRules`, loaded by `load_admissibility(path) -> AdmissibilityRules`. It has the fields `stage_doc_types: dict[LifecycleStage, set[DocType]]`, `changeable_categories: set[str]` and `stale_after_hours: int`.
    - `document_admissible(doc: Document, case: Case, rules) -> tuple[bool, str | None]`, which returns `(ok, reason)`.
    - `is_stale(retrieved_at: datetime | None, as_of: datetime, rules) -> tuple[bool, str | None]`.
  - `analyse/facts.py`:
    - `FactStatus = Literal["OK", "REVIEW", "MISSING", "CONFLICT", "INADMISSIBLE"]`.
    - `@dataclass(frozen=True) class Alternative`, with fields `value: str`, `document_id: int`, `page_no: int | None`, `rank: int | None` and `candidate_id: int`.
    - `@dataclass(frozen=True) class Fact`, with fields:
      - `field_id`, `period`, `status: FactStatus`, `value: str | None`, `unit: Unit`;
      - `basis: str | None`, `basis_source: Literal["column", "case_map"] | None`;
      - `candidate_id`, `document_id`, `page_no`, `quote`;
      - `retrieved_at: datetime | None`, `stale: bool`, `gates_passed: int`;
      - `alternatives: tuple[Alternative, ...]`, `suggested_candidate_id: int | None`, `reasons: tuple[str, ...]`.
    - `resolve_facts(session, case_id, run_id, catalog, *, admissibility, materiality=None) -> list[Fact]`. The `materiality` argument is None until Task 3. The function returns one Fact per catalog field (for the issue profile) and expected period, in the same set `build_field_values` produces.
    - `basis_map(facts: list[Fact]) -> dict[str, str]`.
  - `models.py`: `AnalysisRun` and `FactRow`, both append-only (FactRow uses the same trigger pattern as `FieldCandidate`).
    - `AnalysisRun` columns: `id` (str pk, `<UTC yyyymmddTHHMMSSZ>-analysis`), `case_id`, `extraction_run_id`, `lifecycle_stage`, `as_of`, `bid_amount` (str | None), `conclusion` (str | None), `provisional` (bool), `created_at`.
    - `FactRow` columns: `analysis_id`, `field_id`, `period`, `status`, `value`, `unit`, `basis`, `basis_source`, `candidate_id`, `document_id`, `page_no`, `retrieved_at`, `stale`, `gates_passed`, `alternatives_json`, `suggested_candidate_id`, `reasons_json`.

- [ ] **Step 1: Write `config/admissibility.yaml`** with exactly this content:
  ```yaml
  stale_after_hours: 24
  changeable_categories: [market]
  stage_doc_types:
    pre_anchor:   [rhp, price_band_ad, rating_rationale, exchange_filing, investment_policy, cme_summary]
    post_anchor:  [rhp, price_band_ad, rating_rationale, exchange_filing, investment_policy, cme_summary, anchor_filing]
    bidding:      [rhp, price_band_ad, rating_rationale, exchange_filing, investment_policy, cme_summary, anchor_filing, market_snapshot]
    post_listing: [rhp, price_band_ad, rating_rationale, exchange_filing, investment_policy, cme_summary, anchor_filing, market_snapshot]
  ```
- [ ] **Step 2: Write failing admissibility tests** (`test_admissibility.py`). The case `as_of` is 2026-10-14 12:30 UTC.
  - `test_snapshot_after_as_of_is_inadmissible`: `retrieved_at` 2026-10-14 23:02 UTC → `(False, "retrieved after as_of …")`.
  - `test_doc_type_not_admitted_at_stage`: a `market_snapshot` at `post_anchor` → False, with a reason naming the stage.
  - `test_doc_date_after_as_of_is_inadmissible`.
  - `test_rhp_without_times_is_admissible`.
  - `test_stale_after_24h`: retrieved 2026-10-13 12:29 → stale. Retrieved 2026-10-13 12:31 → not stale.
  - `test_unknown_retrieval_is_stale`: `None` → `(True, "retrieval time unknown")`.
- [ ] **Step 3: Implement `admissibility.py`** so that Step 2 passes. Compare in naive UTC; the case `as_of` is stored naive UTC.
- [ ] **Step 4: Write failing fact tests** (`test_facts.py`). Build them on DB fixtures in the style of `test_score.py`.
  - `test_only_inadmissible_candidate_gives_inadmissible_fact`: one snapshot candidate retrieved after `as_of` → status INADMISSIBLE, value None, and a reason naming the document.
  - `test_inadmissible_candidate_does_not_confirm_gate5`:
    - An RHP rule candidate and a late snapshot LLM candidate carry the same value.
    - The snapshot is dropped before scoring, so gate 5 is n/a, and the fact is OK on gates 1–4 plus n/a.
    - Assert that gate 5's result is "n/a" and that its detail does not cite the snapshot's document.
    - Add the converse: with the snapshot's `retrieved_at` moved to before `as_of` and the stage set to `bidding`, gate 5 passes on the agreement.
  - `test_review_value_passes_through`: a FieldValue-equivalent with 4 of 5 gates → REVIEW, with the value kept.
  - `test_basis_map_fills_null_basis`:
    - Facts carry FY2024 `standalone` from one page, and FY2026 `consolidated`.
    - A FY2026 fact with basis None gets `consolidated` and `basis_source="case_map"`.
    - A period whose known bases disagree is not filled, and both reasons are listed.
  - `test_changeable_fact_flags_stale`: a `market.*` fact from a snapshot retrieved 30 h before `as_of` → stale True, status unchanged.
- [ ] **Step 5: Extract `score_candidates`, then implement `resolve_facts` and `basis_map`.**
  - Extract `score_candidates` from `build_field_values`. Keep `test_score.py` green with no edits.
  - In `resolve_facts`:
    1. Admissible document ids come from `document_admissible`.
    2. Score the groups with `document_ids=admissible`.
    3. `choose` picks the value; its status is `classify` mapped as usable→OK, review→REVIEW, exception→REVIEW. An exception-status value is kept for review, never used as OK.
    4. With no evidenced candidate: if any candidate came from an inadmissible document, the fact is INADMISSIBLE; otherwise MISSING.
  - Build the `basis_map` only from facts with `basis_source == "column"`.
- [ ] **Step 6: Add the `AnalysisRun` and `FactRow` models.** Test `test_fact_rows_are_append_only` (an UPDATE raises), following the existing trigger test.
- [ ] **Step 7: Check and commit.** Run the full suite and ruff, then commit `feat(analyse): admissibility, time rules and the fact layer`.

---

### Task 3: Conflict engine with per-field materiality

**Files:**
- Create: `config/materiality.yaml`.
- Modify: `analyse/facts.py`.
- Test: `backend/tests/test_conflicts.py`.

**Interfaces:**
- Produces:
  - `Materiality`, loaded by `load_materiality(path) -> Materiality`.
  - `values_agree(a: str, b: str, unit: Unit, field_id: str, materiality: Materiality) -> bool`.
  - `resolve_facts(..., materiality=...)` now returns status CONFLICT where values disagree.

- [ ] **Step 1: Write `config/materiality.yaml`.**
  ```yaml
  # Default "rounding": two numbers agree when they differ by no more than half a unit in the
  # last decimal place of the LESS precise one (852.18 vs 852.2 agree; 852.18 vs 852.09 do not).
  defaults: {INR_crore: rounding, INR_per_share: rounding, percent: rounding, ratio: rounding,
             shares: exact, count: exact, date: exact, text: same_text}
  fields: {}   # per-field override: {abs: "<decimal>"} or {rel_pct: "<decimal>"}
  ```
- [ ] **Step 2: Write failing tests.**
  - `test_rounding_agreement`:
    - `("852.18", "852.2")` agree;
    - `("852.18", "852.09")` disagree;
    - `("8,521.8", …)` is out of scope: values arrive canonical;
    - shares `("57282100", "57282101")` disagree;
    - text uses `same_text_value`.
  - `test_field_override_abs`: with override `{abs: "0.10"}`, `852.18` and `852.09` agree.
  - `test_conflict_has_no_value`:
    - Two candidates pass gates 1–3 in admissible documents: an RHP at rank 1 with 852.18, and an exchange filing at rank 2 with 852.09.
    - Result: status CONFLICT, value None, `alternatives` holds both with their ranks, and `suggested_candidate_id` is the RHP candidate.
  - `test_same_document_two_pages_disagree_is_conflict`: RHP p.396 gives 956.26 and p.12 gives 963.58 → CONFLICT. This is the FY2024 borrowings case deferred from Phase 1.
  - `test_agreeing_sources_are_not_conflict`.
  - `test_candidate_failing_gate3_is_not_a_conflict_source`: a gate-3 failure never creates a conflict.
- [ ] **Step 3: Implement.**
  - **Conflict sources:** candidates that pass gates 1, 2 and 3 and come from admissible documents.
  - **Grouping:** values are grouped by `values_agree`. Two or more groups → CONFLICT.
  - **Suggestion:** the lowest rank number (unranked last), then the lowest page, then the lowest candidate id.
- [ ] **Step 4: Report on real data.**
  - Run `resolve_facts` on a copy of the real DB.
  - List every CONFLICT in the report, with its alternatives and pages. Say for each whether the page text truly disagrees (open the page and look).
  - A conflict caused by an extraction mistake is a defect: fix it at its cause or report it.
- [ ] **Step 5: Check and commit.** Run the full suite and ruff, then commit `feat(analyse): conflict engine with rounding-aware materiality`.

---

### Task 4: Safe expression DSL, metrics, refusal codes, lineage and both RoNW methods

**Files:**
- Create: `analyse/dsl.py`, `analyse/metrics.py` and `config/metrics.yaml`.
- Modify: `config/field_catalog.yaml`, adding `anchor.anchor_top5_amount`: unit INR_crore, point_in_time, non_critical, mainboard and sme, doc_types `[anchor_filing]`, target_sections `[]`. Confirm that the anchor-filing-only field validator allows an empty section list; if it does not, give the field the minimum the validator needs.
- Test: `backend/tests/test_dsl.py` and `backend/tests/test_metrics.py`.

**Interfaces:**
- Produces:
  - `dsl.py`:
    - `Ref`, a frozen dataclass with `kind: Literal["field","metric","cme","proposal","threshold"]`, `id: str` and `period: str | None`. The period is an explicit period, `"prev"`, `"latest_fy"` or None.
    - `parse(expr: str) -> Node`.
    - `refs(node) -> list[Ref]`.
    - `evaluate(node, resolve: Callable[[Ref], Operand]) -> Decimal`, which raises `Refusal(code, reason)`.
    - `Operand`, a dataclass with `value: Decimal`, `unit: Unit` and `basis: str | None`.
    - `to_excel(node, cell_of: Callable[[Ref], str]) -> str`. It returns a formula string starting with `=`, and maps `avg(a,b)` to `AVERAGE(a,b)`.
  - `metrics.py`:
    - `MetricSpec`, with `id`, `label`, `formula`, `unit`, `periods: Literal["each","latest_fy","none"]`, `stub: Literal["allow","refuse"] = "allow"`, `cross_check: str | None` and `notes: str = ""`.
    - `load_metrics(path, catalog) -> list[MetricSpec]`. It validates every ref and rejects dependency cycles.
    - `MetricStatus = Literal["OK","REVIEW","BLOCKED","MISSING_INPUT","REFUSED"]`.
    - `MetricResult`, with:
      - `metric_id`, `period`, `status`, `result: Decimal | None`, `display: str`, `unit`;
      - `formula`, `excel_hint: str` (the formula with refs written as `field:…@FY2026` names);
      - `inputs: tuple[InputLineage, ...]`, `refusal_code: str | None`, `reason: str | None`;
      - `cross_check: CrossCheck | None`.
    - `InputLineage`, with `ref: str`, `value: str | None`, `status: str`, `source: str | None`, for example `"RHP p.332"`.
    - `compute_metrics(specs, facts, periods, *, cme: dict[str, Decimal] | None, bid: Decimal | None, thresholds: dict[str, Decimal]) -> list[MetricResult]`. Here `periods` is `case_periods` order, newest first.
    - `ronw_method(results, facts) -> Literal["average","closing","neither","undetermined"]`.

**DSL grammar:**
- numbers;
- the operators `+ - * /` and parentheses;
- unary minus;
- refs of the form `kind:id` with an optional `@period`;
- the single function `avg(x, y)`.
- Anything else is a `ValueError` at load time. A recursive-descent parser is used; no `eval`, no `ast`.

**Units:**
- `+` and `-` need equal units, otherwise the result is refused with `UNIT_MISMATCH`.
- `*` and `/` combine freely; the spec's declared `unit` is the result unit.
- A plain number has no unit, and adding a plain number to a unit-bearing operand is allowed.

**Refusals and statuses:**
- Division by 0 → `DIV_BY_ZERO`.
- A negative denominator → `NEGATIVE_DENOMINATOR`. Every metric in this phase treats a negative denominator as meaningless; for example, P/E with negative EPS.
- Two operands with different known `basis` → `NON_COMPARABLE_PERIOD`.
- A `stub: refuse` metric evaluated for the stub period → `NON_COMPARABLE_PERIOD`, with the reason "stub period vs annual".
- If a known basis meets an unknown basis, the result is computed and the status is REVIEW, with the reason "basis unknown for <ref>".
- The status takes the worst input: CONFLICT → BLOCKED; MISSING or INADMISSIBLE → MISSING_INPUT; REVIEW → REVIEW.
- A metric input that is BLOCKED gives BLOCKED; one that is REFUSED or MISSING_INPUT gives MISSING_INPUT.
- No input means `proposal:bid_amount` is None → MISSING_INPUT, with the reason "no proposed bid".

- [ ] **Step 1: Write failing DSL tests.**
  - `test_parse_and_evaluate`: `field:a / field:b * 100` with a=1, b=4 (both percent) → `Decimal("25")`.
  - `test_unit_mismatch_on_add`.
  - `test_div_by_zero`.
  - `test_negative_denominator`.
  - `test_rejects_unknown_syntax`: `__import__`, `field:a ** 2` and `foo(1)` each raise ValueError.
  - `test_to_excel`: `(field:x - field:x@prev) / field:x@prev * 100` with `cell_of` mapping to D5/C5 → `"=(D5-C5)/C5*100"`; and `avg(field:n, field:n@prev)` → `"=AVERAGE(D7,C7)"`.
  - `test_decimal_precision`: `1/3*3` evaluates under precision 34. The display rounds to `1.00`.
- [ ] **Step 2: Implement `dsl.py`.**
- [ ] **Step 3: Write `config/metrics.yaml`** defining these 32 metrics. `policy_conclusion` is not a metric: the renderer maps `metric:policy_conclusion` to the policy conclusion.

  | id | formula | unit | periods / stub | cross_check |
  |---|---|---|---|---|
  | revenue_growth | `(field:financial.revenue_from_operations - field:financial.revenue_from_operations@prev) / field:financial.revenue_from_operations@prev * 100` | percent | each / refuse | |
  | ebitda_margin | `field:financial.ebitda / field:financial.revenue_from_operations * 100` | percent | each / allow | financial.ebitda_margin |
  | pat_margin | `field:financial.pat / field:financial.total_income * 100` | percent | each / allow | financial.pat_margin |
  | ronw_average | `field:financial.pat / avg(field:financial.net_worth, field:financial.net_worth@prev) * 100` | percent | each / allow | financial.ronw |
  | ronw_closing | `field:financial.pat / field:financial.net_worth * 100` | percent | each / allow | financial.ronw |
  | roce | the RHP's own definition, found in the KPI notes near RHP p.409/417, written in the DSL | percent | each / allow | financial.roce |
  | debt_equity | `field:financial.total_borrowings / field:financial.net_worth` | ratio | each / allow | financial.debt_equity |
  | interest_coverage | `field:financial.ebitda / field:financial.finance_costs` | ratio | each / allow | |
  | receivable_days | `field:financial.trade_receivables / field:financial.revenue_from_operations * 365` | count | each / refuse | |
  | inventory_days | `field:financial.inventories / field:financial.revenue_from_operations * 365` | count | each / refuse | |
  | working_capital_days | `metric:receivable_days + metric:inventory_days` (notes: "excludes payables, not extracted") | count | each / refuse | |
  | market_cap_at_upper | `field:issue.price_band_upper * field:issue.post_issue_share_capital / 10000000` | INR_crore | none | issue.market_capitalisation_at_upper |
  | pe_at_upper | `field:issue.price_band_upper / field:financial.eps_diluted@latest_fy` | ratio | none | valuation.issuer_pe_diluted_at_upper_band |
  | pb_at_upper | `field:issue.price_band_upper / field:financial.nav_per_share@latest_fy` | ratio | none | valuation.price_to_nav |
  | ev_at_upper | `metric:market_cap_at_upper + field:financial.total_borrowings@latest_fy - field:financial.cash_and_equivalents@latest_fy` | INR_crore | none | |
  | ev_ebitda_at_upper | `metric:ev_at_upper / field:financial.ebitda@latest_fy` | ratio | none | |
  | mcap_to_sales_at_upper | `metric:market_cap_at_upper / field:financial.revenue_from_operations@latest_fy` | ratio | none | |
  | anchor_pct_of_issue | `field:anchor.anchor_portion_shares / field:issue.total_issue_shares * 100` | percent | none | |
  | anchor_price_vs_upper | `(field:anchor.anchor_price - field:issue.price_band_upper) / field:issue.price_band_upper * 100` | percent | none | |
  | anchor_top5_share | `field:anchor.anchor_top5_amount / field:anchor.anchor_amount * 100` | percent | none | |
  | free_float_pct | `100 - field:issuer.promoter_group_holding_post_issue` | percent | none | |
  | stop_loss_level | `field:issue.price_band_upper * (1 - threshold:IP/EQ/5.1.1 / 100)` | INR_per_share | none | |
  | bank_holding_pct | `(cme:issuer_existing_holding + proposal:bid_amount) / metric:market_cap_at_upper * 100` | percent | none | |
  | bank_holding_headroom_pct | `threshold:IP/EQ/4.2.5 - metric:bank_holding_pct` | percent | none | |
  | industry_exposure_after_bid | `cme:industry_exposure_existing + proposal:bid_amount` | INR_crore | none | |
  | industry_headroom | `threshold:IP/EQ/4.3.1 - metric:industry_exposure_after_bid` | INR_crore | none | |
  | issuer_exposure_after_bid | `cme:issuer_utilised + proposal:bid_amount` | INR_crore | none | |
  | issuer_headroom | `threshold:IP/EQ/4.4.1 - metric:issuer_exposure_after_bid` | INR_crore | none | |
  | annual_ipo_after_bid | `cme:annual_ipo_utilised + proposal:bid_amount` | INR_crore | none | |
  | annual_ipo_headroom | `threshold:IP/EQ/4.4.2 - metric:annual_ipo_after_bid` | INR_crore | none | |
  | equity_cme_after_bid | `cme:equity_cme_utilised + proposal:bid_amount` | INR_crore | none | |
  | equity_cme_headroom | `threshold:IP/EQ/4.4.3 - metric:equity_cme_after_bid` | INR_crore | none | |

  Notes on the table:
  - `@prev` is the next older period in `case_periods`. For Q1FY2027 that is FY2026, which RoNW averaging uses.
  - `@latest_fy` is the newest annual period.
  - `cme:` and `proposal:` values carry unit INR_crore, and `threshold:` takes the rule's unit.
  - For `roce`: if no definition reproduces the extracted `financial.roce` for at least two periods within display rounding, use `(field:financial.ebitda - field:financial.depreciation) / (field:financial.net_worth + field:financial.total_borrowings) * 100`, and let the cross-check report the mismatch. Write down which formula was chosen, and why, in `notes`.
- [ ] **Step 4: Write failing metric tests.** Facts are built in memory.
  - `test_margin_matches_prospectus`: Tonbo FY2024 values give `ebitda_margin` display `26.23` and `pat_margin` display `15.87`, and both cross-checks pass. The inputs are ebitda 112.324, revenue 428.189, pat 68.543 and total_income 431.896.
  - `test_ronw_both_methods_and_method_match`:
    - FY2026: pat 50.88, nw 553.159, nw FY2025 490.138 → `ronw_average` display `9.75`, which matches the extracted 9.75; `ronw_closing` display `9.20`.
    - Q1FY2027: pat −17.737, nw 538.537 → average `−3.25`.
    - `ronw_method(...) == "average"`.
  - `test_growth_refuses_stub` → REFUSED `NON_COMPARABLE_PERIOD`.
  - `test_growth_refuses_mixed_basis`: revenue FY2024 standalone and FY2025 consolidated → REFUSED `NON_COMPARABLE_PERIOD`.
  - `test_growth_missing_prior_period`: FY2024 has no FY2023 → MISSING_INPUT.
  - `test_pe_negative_eps_refused`: EPS −3.2 → REFUSED `NEGATIVE_DENOMINATOR`, display `N/M (NEGATIVE_DENOMINATOR)`.
  - `test_conflict_input_blocks_and_propagates`: `issue.price_band_upper` CONFLICT → `market_cap_at_upper` BLOCKED, and `bank_holding_pct` and `ev_ebitda_at_upper` BLOCKED.
  - `test_demo_industry_exposure`: cme 38, bid 15 → `industry_exposure_after_bid` 53.00, `industry_headroom` −3.00. Bid 10 → 48.00 and 2.00.
  - `test_no_bid_gives_missing_input`.
  - `test_lineage_lists_inputs_with_sources`: each `InputLineage` carries the value, the status and `"RHP p.<n>"`.
  - `test_cross_check_mismatch_recorded`: a computed 26.23 against an extracted 26.24 → `cross_check.matches` is False.
- [ ] **Step 5: Implement `metrics.py`.** Evaluate in dependency order. Display uses the Global Constraints rounding.
- [ ] **Step 6: Run on real data.**
  - Run the engine on the real-DB copy's facts with cme None and bid None.
  - In the report, list every metric and period with its status and display, and the RoNW method found.
- [ ] **Step 7: Check and commit.** Run the full suite and ruff, then commit `feat(analyse): Decimal metrics DSL with refusals, lineage and RoNW method`.

---

### Task 5: CME reader, policy engine with gating, and the audited what-if

**Files:**
- Create: `analyse/cme.py`, `analyse/policy.py` and `data/cases/tonbo/analysis.yaml`.
- Modify: `policy/rules.py` (add the optional `measure: str | None` to `PolicyRule`; the loader validates it as a field id or `metric.<id>`), `config/policy_rules.yaml`, `cli.py` and `api/routes_cases.py`.
- Test: `backend/tests/test_cme.py`, `backend/tests/test_policy_engine.py` and `backend/tests/test_whatif.py`.

**Interfaces:**
- Produces:
  - `cme.py`:
    - `CmeInputs`, a dataclass with:
      - `as_on: date`;
      - `issuer_existing_holding`, `issuer_utilised`, `industry_exposure_existing`, `annual_ipo_utilised`, `equity_cme_utilised`, all `Decimal | None`;
      - `limits: dict[str, Decimal]`, keyed by clause;
      - `confirmed: dict[str, bool]`;
      - `sources: dict[str, str]`, for example `"CME summary, Limits row 5"`.
    - `read_cme(path, *, issuer_label: str, bank_industry: str) -> CmeInputs`. The header is on row 2 and row 1 is the watermark.
    - `cme_values(c: CmeInputs) -> dict[str, Decimal]`, for metrics.
  - `policy.py`:
    - `RuleResult`, with `rule_id`, `title`, `status`, `measure_display: str | None`, `threshold: str | None`, `comparator`, `reasons: tuple[str, ...]`, `inputs: tuple[InputLineage, ...]` and `near_limit: bool`.
    - `PolicyReport`, with `results`, `conclusion: Literal["CLEAR","BREACH","BLOCKED"]`, `provisional: bool`, `reasons: tuple[str, ...]` and `interim_loss: str | None`.
    - `evaluate_policy(rules: PolicyRuleSet, facts, metrics, cme: CmeInputs | None, case_cfg: CaseAnalysisConfig, as_of: datetime) -> PolicyReport`.
    - `CaseAnalysisConfig`, loaded by `load_case_config(path)`, with fields `cme_issuer_label: str`, `bank_industry: str`, `industry_mapping_confirmed_by: str | None` and `rating_licence_cleared: bool`.
    - `what_if(session, case_slug, bid: Decimal, *, actor: str) -> PolicyReport`. It recomputes the bid-dependent metrics and the policy from the latest analysis's facts, and writes one `policy.what_if` audit event with the bid, every rule status and the conclusion.
  - CLI: `saakshya whatif <slug> --bid <decimal>`.
  - API: `POST /cases/{slug}/what-if`, body `{"bid_amount": "15"}` → the `PolicyReport` as JSON.

- [ ] **Step 1: Write `data/cases/tonbo/analysis.yaml`.**
  ```yaml
  # Analysis settings for this case. The CME data is fictional; the confirmation below is a
  # fictional stand-in for Risk Management's sign-off so the prototype can show the 4.3.1 test.
  cme_issuer_label: "Tonbo"
  bank_industry: "Defence & Aerospace Electronics"
  industry_mapping_confirmed_by: "Risk Management (synthetic)"
  rating_licence_cleared: false
  ```
- [ ] **Step 2: Add `measure` to each rule in `config/policy_rules.yaml`.**

  | Rule | measure |
  |---|---|
  | 4.2.1 | `rating.rating` |
  | 4.2.2 | `metric.market_cap_at_upper` |
  | 4.2.3 | `financial.pat` |
  | 4.2.4 | `metric.free_float_pct` |
  | 4.2.5 | `metric.bank_holding_pct` |
  | 4.3.1 | `metric.industry_exposure_after_bid` |
  | 4.4.1 | `metric.issuer_exposure_after_bid` |
  | 4.4.2 | `metric.annual_ipo_after_bid` |
  | 4.4.3 | `metric.equity_cme_after_bid` |
  | 5.1.1 | `metric.stop_loss_level` |

  Also: `test_policy_rules.py` still passes, and a new test checks that an unknown `measure` is rejected.
- [ ] **Step 3: Write failing CME tests** against the real synthetic workbook `data/cases/tonbo/synthetic/cme_summary_2026-09-30.xlsx`.
  - industry exposure for "Defence & Aerospace Electronics" = `38` (14 + 9 + 15);
  - `annual_ipo_utilised` = `212`;
  - `equity_cme_utilised` = `742`;
  - `issuer_utilised` = `0`, from the "Single issuer (Tonbo)" row, and `confirmed["issuer_existing_holding"]` is True with `issuer_existing_holding` = `0`, because no Holdings row names the issuer and the Limits row confirms zero;
  - limits `{"IP/EQ/4.4.2": 300, "IP/EQ/4.4.3": 1000, "IP/EQ/4.4.1": 25}`;
  - `as_on` = 2026-09-30.
  - An unknown issuer label → `issuer_utilised` None and `confirmed` False.
- [ ] **Step 4: Implement `cme.py`.**
- [ ] **Step 5: Write failing policy tests.** Facts and metrics are in memory; the rules are the real `config/policy_rules.yaml`.
  - `test_demo_bid_15_fails_4_3_1`: industry 53 > 50 → FAIL, with reasons naming the 38 + 15.
  - `test_demo_bid_10_passes_with_near_limit`: 48 → PASS, `near_limit` True (headroom 2 < 10% of 50).
  - `test_missing_input_manual_review`: no price band → 4.2.2 and 4.2.5 MANUAL_REVIEW with a reason naming `issue.price_band_upper`; conclusion BLOCKED.
  - `test_conflict_input_manual_review`: price band CONFLICT → 4.2.2 MANUAL_REVIEW "conflict"; conclusion BLOCKED.
  - `test_review_input_manual_review`: a REVIEW input → MANUAL_REVIEW.
  - `test_profitability_three_fy_pass_and_interim_loss_flag`: PAT FY2024–26 positive and Q1FY2027 −17.737 → 4.2.3 PASS, and `report.interim_loss` names Q1FY2027 and −17.74 (crore).
  - `test_rating_licence_not_cleared_manual_review`: a valid "BBB+" Stable → MANUAL_REVIEW "rating licence not cleared".
  - `test_rating_scale`: with the licence cleared, BBB− Stable → PASS, BB+ Stable → FAIL and BBB+ Negative → FAIL.
  - `test_stop_loss_conditional`: 5.1.1 is CONDITIONAL, and `measure_display` is the trigger price.
  - `test_unconfirmed_industry_mapping`: `industry_mapping_confirmed_by: null` → 4.3.1 MANUAL_REVIEW.
  - `test_cme_limit_mismatch`: a CME limit for 4.4.2 different from the rule threshold → 4.4.2 MANUAL_REVIEW "CME limit differs from policy".
  - `test_effective_date_after_as_of_blocks_all`.
  - `test_conclusion_values`:
    - all PASS or CONDITIONAL → CLEAR;
    - any FAIL with no MANUAL_REVIEW → BREACH;
    - any MANUAL_REVIEW → BLOCKED, even with a FAIL, which is listed in the reasons;
    - `provisional` is True while `signed_off_by` is null.
- [ ] **Step 6: Implement `policy.py`.**
  - **Comparators:** compare the measure's unrounded Decimal against `Decimal(threshold)`.
  - **Rating scale**, best to worst: `AAA, AA+, AA, AA-, A+, A, A-, BBB+, BBB, BBB-, BB+, BB, BB-, B+, B, B-, C, D`.
  - **Rating input:** parse the rating from `rating.rating`; an unparseable value → MANUAL_REVIEW "rating not parseable". The outlook must be `Stable`.
  - **Near-limit:** `kind: limit` rules and 4.3.1 set `near_limit` when the headroom is under 10% of the threshold.
- [ ] **Step 7: Write failing what-if tests**, using a DB fixture that holds one persisted analysis. The persistence comes from Task 6, so make the test seed an `AnalysisRun` and its rows directly through the models.
  - `test_whatif_writes_one_audit_event`: bid 15 → 4.3.1 FAIL, and exactly one `policy.what_if` event whose `after_json` has `bid_amount: "15"` and the statuses.
  - `test_whatif_rejects_bad_bid`: "0", "-5" and "abc" → ValueError, no event; the CLI exits 2; the API returns 422.
  - `test_whatif_api`.
- [ ] **Step 8: Implement** `what_if`, the CLI command and the API route.
- [ ] **Step 9: Check and commit.** Run the full suite and ruff, then commit `feat(analyse): CME reader, gated policy engine and audited what-if`.

---

### Task 6: Exceptions, persistence and `saakshya analyse`

**Files:**
- Create: `analyse/exceptions.py` and `pipeline/analyse_job.py`.
- Modify: `models.py` and `cli.py`.
- Test: `backend/tests/test_exceptions.py` and `backend/tests/test_analyse_job.py`.

**Interfaces:**
- Produces:
  - `exceptions.py`:
    - `ExceptionItem`, with `category`, `severity`, `hard_block: bool`, `entity_type: Literal["field","metric","rule","document"]`, `entity_id: str`, `period: str | None` and `message: str`.
    - `build_exceptions(facts, metrics, policy: PolicyReport, inadmissible_docs: list[tuple[int, str]], catalog, profile) -> list[ExceptionItem]`.
    - `dismiss_exceptions(session, exception_ids: list[int], *, actor: str, reason: str) -> list[ExceptionDismissal]`. It raises `BulkDismissError` or `ValueError`.
  - `models.py` (append-only):
    - `MetricRow`, which mirrors `MetricResult`, with `inputs_json` and `cross_check_json`;
    - `PolicyRow`, which mirrors `RuleResult`;
    - `AnalysisException` (`analysis_id` plus the `ExceptionItem` fields);
    - `ExceptionDismissal` (`exception_id`, `actor`, `reason`, `ts`).
  - `analyse_job.py`:
    - `run_analysis(session, case_slug, *, extraction_run: str | None = None, bid: Decimal | None = None, actor: str = "cli") -> AnalysisRun`.
    - `latest_analysis(session, case_slug) -> AnalysisRun | None`.
    - `load_analysis(session, analysis_id) -> LoadedAnalysis`, with `run`, `facts: list[Fact]`, `metrics: list[MetricResult]`, `policy: PolicyReport` and `exceptions: list[tuple[int, ExceptionItem]]`.
  - CLI: `saakshya analyse <slug> [--run RUN] [--bid AMOUNT]`. It prints:
    - the fact status counts;
    - the conflicts;
    - the metric status counts;
    - each rule's status;
    - the conclusion, with "(provisional – rules not signed off)" when that applies;
    - the exception counts by category and severity.

**Exception mapping** (exact):

| Source | category | severity | hard_block |
|---|---|---|---|
| critical field MISSING (for the profile) | missing_field | high | yes |
| non-critical field MISSING | missing_field | low | no |
| fact CONFLICT | conflict | high | yes |
| stale fact | stale_data | medium | no |
| inadmissible document | stale_data | low | no |
| fact INADMISSIBLE (critical field) | missing_field | high | yes |
| metric REFUSED | unsupported_calculation | medium | no |
| cross-check mismatch | unsupported_calculation | medium | no |
| fact REVIEW | low_confidence | medium | no |
| rule FAIL | policy_breach | high | yes |
| rule MANUAL_REVIEW | policy_breach | medium | no |
| conclusion BLOCKED | policy_breach | high | yes |
| interim loss flag | policy_breach | medium | no |

- [ ] **Step 1: Write failing exception tests.** Each row of the mapping table gets one `test_<row>` that asserts the category, severity and hard_block.
- [ ] **Step 2: Write failing dismissal tests.**
  - `test_bulk_dismiss_with_hard_block_dismisses_nothing`: ids [soft, hard] → `BulkDismissError`, zero dismissal rows and zero audit events.
  - `test_single_hard_block_needs_reason`: reason "" → ValueError; reason "IC accepts" → one dismissal and one `exception.dismissed` event.
  - `test_bulk_dismiss_soft_only`: two soft → two dismissals and two events.
  - `test_cannot_dismiss_twice`.
- [ ] **Step 3: Implement `exceptions.py` and the four models.**
- [ ] **Step 4: Write failing job tests.**
  - `test_run_analysis_persists_and_audits`: one `AnalysisRun`; FactRow, MetricRow, PolicyRow and AnalysisException rows; audit `analysis.started` then `analysis.finished` (with the counts and conclusion); and `verify_chain` ok.
  - `test_run_analysis_needs_finished_run`: a case with no `extraction.run_finished` → ValueError naming the case. The CLI exits 1.
  - `test_failed_analysis_writes_analysis_failed_and_no_rows`: force an exception mid-job → no rows committed and one `analysis.failed` event.
  - `test_load_analysis_roundtrip`: the loaded facts, metrics and policy equal what `run_analysis` computed.
  - `test_analyse_is_deterministic`: two runs on the same extraction give identical results, apart from ids and timestamps.
- [ ] **Step 5: Implement `analyse_job.py` and the CLI command.**
  - The CME file is the case's `cme_summary` Document, read through its `storage_path`. If it is missing, `cme` is None and the bid-dependent rules are MANUAL_REVIEW "CME summary not registered".
  - The thresholds come from the rules.
- [ ] **Step 6: Run on real data.**
  - On the real-DB copy, run `saakshya analyse tonbo --bid 10`, then `--bid 15`.
  - Put both outputs in the report.
  - **Expected:** 4.3.1 PASS (near limit) at bid 10 and FAIL at bid 15. The conclusion is BLOCKED in both, because the price band is missing.
- [ ] **Step 7: Check and commit.** Run the full suite and ruff, then commit `feat(analyse): exceptions, persistence and saakshya analyse`.

---

### Task 7: The 7-tab IPO Working with live formulas and verified recalculation

**Files:**
- Create: `render/__init__.py`, `render/style.py`, `render/working.py` and `render/recalc.py`.
- Run `python -m uv add pycel`.
- Test: `backend/tests/test_working.py`.

**Interfaces:**
- Consumes: `LoadedAnalysis`, `OutputMap` (`load_output_map`), the metric specs, and `dsl.to_excel`.
- Produces:
  - `style.py`:
    - `TAG_COLOURS: dict[Tag, str]`, where `Tag = Literal["EXTRACTED","CALCULATED","AI_NARRATIVE","EXCEPTION"]`;
    - `EXCEPTION_FILL`;
    - `BANNER = "SYNTHETIC – FOR PROTOTYPE – contains fictional bank data"`;
    - `number_format(unit) -> str`;
    - `doc_label(doc) -> str`.
  - `working.py`:
    - `build_working(analysis: LoadedAnalysis, output_map, metric_specs, periods, *, synthetic: bool) -> WorkingModel`;
    - `write_working(model, path) -> dict[str, Expected]`, which returns the expected value of every formula cell as `{"Sheet!C5": Decimal | str}`.
  - `recalc.py`: `verify_recalc(path, expected) -> RecalcReport`, with `checked: int` and `mismatches: list[tuple[str, str, str]]` (cell, expected, got).

**Layout** (exact):
- Sheets in output-map order: Summary, Extracted Data, Financial Analysis, Valuation, Anchor Analysis, Limits & Policy Tests, Exceptions & Sources.
- Rows:
  - row 1 is the banner, when the case is synthetic;
  - row 2 is the sheet title;
  - row 3 is the header: `Item | Ref | Value | <periods oldest→newest> | Status | Source`;
  - data starts on row 4.
- Point-in-time values go in column C, and period values in the period columns.
- **Extracted Data** holds every field ref as a literal value, coloured EXTRACTED. Each value cell has a comment: `"<doc label> p.<n> · gates <k>/5 · <extractor>"`. A stale value adds "· STALE (retrieved …)".
- **Field refs in other tabs** are formulas linking to their Extracted Data cell (`='Extracted Data'!E12`).
- **Metric refs:**
  - A metric with status OK or REVIEW is an Excel formula from `to_excel`, with `cell_of` resolving to its home cells. A metric's home is its first occurrence in output-map order. A dependency with no row anywhere is added under a "Supporting calculations" sub-header at the bottom of the referring tab, and so are the cme, proposal and threshold inputs, as literal input cells on Limits & Policy Tests.
  - A metric with any other status is text: `N/M (<CODE>) – <reason>`, `Blocked – conflict in <ref>`, or `Not available – <ref> missing`, coloured EXCEPTION.
  - A formula never refers to a text cell. If one would have to, the dependent is itself not OK (Task 4 propagation), so it is text.
- **Rule rows:**
  - For numeric comparators, when the rule's measure is OK, the row is a live formula such as `=IF(<measure cell><=<threshold cell>,"PASS","FAIL")`. Editing the bid cell then recomputes headroom and PASS/FAIL in Excel.
  - MANUAL_REVIEW and CONDITIONAL are text, with their reasons in the Source column.
- **`metric:policy_conclusion`** is the conclusion text plus "(provisional)".
- **Exceptions & Sources** holds:
  - the exception table: category, severity, hard block, entity, period and message;
  - the source register: document, doc type, page, field, period and a quote of up to 200 characters.
- Freeze panes at row 4; set sensible column widths.

- [ ] **Step 1: Write failing tests** on an in-memory `LoadedAnalysis` fixture with Tonbo-like numbers.
  - `test_seven_tabs_in_order_with_banner`.
  - `test_margin_cell_is_formula_and_recalcs`: the `ebitda_margin` FY2024 cell starts with `=`, and pycel's recalculated value equals `Decimal("26.2324…")` within 1e-9 relative.
  - `test_refused_metric_is_text_not_formula`.
  - `test_blocked_dependents_are_text`: a price-band CONFLICT → `market_cap_at_upper`, `pe_at_upper` and `bank_holding_pct` cells are text, and no formula in the workbook refers to them.
  - `test_rule_row_live_if`: bid cell 10 → 4.3.1 recalcs to "PASS". Change the bid cell to 15 in openpyxl, save, recalc with pycel → "FAIL".
  - `test_extracted_cell_comment_has_source`.
  - `test_verify_recalc_reports_mismatch`: tamper one formula and assert a mismatch is listed.
- [ ] **Step 2: Implement `style.py`, `working.py` and `recalc.py`.** Numbers are written from Decimal with `float(...)` only at the openpyxl boundary.
- [ ] **Step 3: Run on real data.**
  - Build the Working from the real-copy analysis at bid 10, run `verify_recalc`, and record `checked` with **0 mismatches** in the report.
  - Open the file in Excel, if it is available, only to confirm it opens without a repair prompt; note the result.
- [ ] **Step 4: Check and commit.** Run the full suite and ruff, then commit `feat(render): 7-tab Working with live formulas and verified recalculation`.

---

### Task 8: Narrative with placeholders, a deterministic critic and fallback

**Files:**
- Create: `render/narrative.py` and `data/replay/<provider>/…`, the recorded fixtures.
- Test: `backend/tests/test_narrative.py`.

**Interfaces:**
- Consumes: `generate_for`, the providers from `saakshya.llm.router` (the same selection as `saakshya extract`), `PageIndex`/`route_pages`, `LoadedAnalysis` and `NoteSection`.
- Produces:
  - `NARRATIVE_SCHEMA`: `{sentences: [{text: str, fact_ids: [str], source_pages: [int]}]}`.
  - `allowed_facts(section, analysis) -> dict[str, str]`, mapping fact id to its label and display. It is **only** `field:` refs, plus `metric:` refs whose inputs (transitively) contain no `cme:`, `proposal:` or `threshold:` ref. `rule:` refs and `metric:policy_conclusion` are never allowed.
  - `critic(sentence, allowed: set[str], excerpts: dict[int, str]) -> str | None`, which returns the rejection reason, or None if the sentence is accepted.
  - `NarrativeResult`, with `section`, `sentences: list[NarrativeSentence]`, `status: Literal["ok","fallback"]`, `attempts: int` and `rejections: list[str]`.
  - `draft_narrative(section: NoteSection, analysis, rhp_doc, index, provider, *, max_attempts=3) -> NarrativeResult`. Excerpts are up to 6 routed pages from the section's `source_sections`, each trimmed to 2,500 characters, with the page number.

**Critic rules**, each a rejection reason:
1. No `fact_ids` and no `source_pages`: "no citation".
2. A digit outside a `{{…}}` placeholder: "bare number".
3. A placeholder or fact id not in `allowed`: "fact not allowed: <id>".
4. A cited page not among the excerpt pages: "page not supplied: <n>".
5. Keyword overlap below 0.3 between the sentence's content words (lowercased, with stopwords and placeholders removed) and the union of its cited pages' words: "unsupported by cited page".

**Rejection, retry and fallback:**
- A paragraph with any rejected sentence is re-requested, up to `max_attempts` attempts in total, with the reasons appended to the prompt.
- After that it falls back to `status="fallback"` with one sentence: "AI narrative unavailable – reviewer to draft." plus a bullet list of the allowed facts.
- An `LLMError`, a replay miss or invalid JSON also falls back, with the reason recorded. None of these crashes the run.
- Provider `none` falls back at once.

- [ ] **Step 1: Write failing critic tests**, one for each rule above, plus `test_placeholder_digits_are_fine`: `{{metric:pe_at_upper}}` holds no digit, while `{{field:financial.pat@FY2026}}` holds digits inside the placeholder, which is fine.
- [ ] **Step 2: Write failing residency tests.**
  - `test_allowed_facts_excludes_confidential`: the Compliance Status section's allowed set holds no `metric:industry_exposure_after_bid`, no `metric:bank_holding_pct` and no `rule:`.
  - `test_prompt_has_no_cme_values`: the prompt string sent to a `FakeProvider` contains neither "38" nor "742" for the Tonbo CME.
- [ ] **Step 3: Write failing flow tests**, using `FakeProvider` with scripted responses.
  - `test_ok_paragraph`.
  - `test_retry_then_ok`: the first response has a bare number and the second is clean → `attempts` 2, status ok.
  - `test_three_rejections_fallback`.
  - `test_invalid_json_fallback`.
  - `test_provider_none_fallback`.
- [ ] **Step 4: Implement `narrative.py`.**
  - The system prompt states the rules: placeholders for every number; cite the fact ids and page numbers given; say nothing that the excerpts do not support; return at most 6 sentences per section.
- [ ] **Step 5: Record fixtures.**
  - Use the real-copy analysis: run the 8 sections that have narrative topics with `--provider ollama --record`, live, local, with no download. The public RHP fixtures go to `data/replay/`.
  - In the report, give per section the status, attempts and rejection reasons, and quote 2 accepted sentences.
  - A replay run must then reproduce the same results.
- [ ] **Step 6: Check and commit.** Run the full suite and ruff, then commit `feat(render): cited narrative with placeholder-only numbers, critic and fallback`, including the fixtures.

---

### Task 9: The 10-section IC Note as .docx and .pdf

**Files:**
- Create: `render/note.py`.
- Run `python -m uv add python-docx reportlab`.
- Test: `backend/tests/test_note.py`.

**Interfaces:**
- Produces:
  - `NoteLine`, with:
    - `tag: Tag | Literal["IC"]`;
    - `label: str | None`, `text: str`;
    - `citations: tuple[str, ...]`, for example `("RHP p.332",)`;
    - `exception: bool`.
  - `NoteSectionModel`, with `name`, `lines: list[NoteLine]` and `narrative_status: str | None`.
  - `Note`, with `case_name`, `as_of`, `stage`, `analysis_id`, `version: int`, `sections` (exactly 10, in output-map order), `synthetic: bool` and `conclusion_line: str`.
  - `build_note(analysis, output_map, narratives: dict[str, NarrativeResult], *, version: int, synthetic: bool) -> Note`.
  - `write_docx(note, path)`.
  - `write_pdf(note, path, *, font_path: str | None = None)`.

**Rules:**
- `field:` lines → EXTRACTED, with the citation of the fact's document and page. A field with several periods renders as one line: `FY2024 x · FY2025 y · …`.
- `metric:` lines → CALCULATED, with the citation `"Saakshya calculation (<formula>)"`.
- `rule:` lines → CALCULATED, with the status, the measure and the threshold.
- Narrative sentences → AI_NARRATIVE.
- Placeholders are filled from `analysis`. A placeholder that is not OK or REVIEW fills as `[not available]` and marks the line `exception=True`.
- Non-OK facts and metrics render their display text with `exception=True` (amber).
- `text:` lines → tag "IC", rendered as blank lines for the committee to fill in.
- The Recommendation section never holds a system conclusion.
- The Executive Summary's `metric:policy_conclusion` line reads `Policy screen: <CLEAR|BREACH|BLOCKED> (provisional – rules not signed off)`. It never reads "invest" or "recommend".
- Every line is tagged:
  - in docx, as a coloured `[EXTRACTED]`, `[CALCULATED]` or `[AI NARRATIVE]` prefix, with citations as footnote-style superscript numbers and a Sources list at the end of each section;
  - in pdf, as the same prefix and colour, with citations in a per-section "Sources" block.
- Header: the case name, as_of (IST), the stage, the analysis id and `Draft v<N>`. Footer: the banner when synthetic, and the page number.
- **PDF font:** register the first TTF that exists among `font_path`, `C:/Windows/Fonts/arial.ttf`, `C:/Windows/Fonts/Nirmala.ttc` and `/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf`, and use "₹" only if that font has the glyph; otherwise write "INR".

- [ ] **Step 1: Write failing tests.**
  - `test_ten_sections_in_order`.
  - `test_every_line_tagged`.
  - `test_recommendation_has_no_system_conclusion`: no line in Recommendation carries a CALCULATED, EXTRACTED or AI tag, and no section contains "invest in" or "recommend subscribing".
  - `test_placeholder_fill_and_missing`.
  - `test_docx_roundtrip`: python-docx reads back all 10 headings and an `[EXTRACTED]` prefix.
  - `test_pdf_text_has_banner_and_tags`: PyMuPDF text of every page holds the banner when synthetic, and the document holds `[CALCULATED]`.
  - `test_pdf_currency_glyph_or_inr`: the text contains "₹" or "INR"; never a missing-glyph box (U+25A1) or "?".
- [ ] **Step 2: Implement `note.py`.**
- [ ] **Step 3: Run on real data.** Render the note from the real-copy analysis with the Task 8 replay narratives, and attach page counts and a 20-line text excerpt to the report.
- [ ] **Step 4: Check and commit.** Run the full suite and ruff, then commit `feat(render): 10-section IC Note in docx and pdf with provenance tags`.

---

### Task 10: Exception report, audit export, output versions and `saakshya render`

**Files:**
- Create: `render/reports.py` and `pipeline/render_job.py`.
- Modify: `models.py` (`OutputVersion`) and `cli.py`.
- Test: `backend/tests/test_reports.py` and `backend/tests/test_render_job.py`.

**Interfaces:**
- Produces:
  - `write_exception_json(analysis, path)`. The schema is `{case, analysis_id, generated_at, counts: {<category>: {high, medium, low}}, items: [{id, category, severity, hard_block, entity_type, entity_id, period, message, dismissal: null | {actor, reason, ts}}]}`.
  - `write_exception_pdf(analysis, path, *, synthetic)`: grouped by category, hard blocks first, with the severity colours.
  - `write_audit_csv(session, case_id, path)` and `write_audit_json(session, case_id, path)`.
    - The columns are `id, ts, actor, action, entity_type, entity_id, reason, version, prev_hash, hash, before_json, after_json`, with `ts` as `iso_utc`.
    - The JSON wraps the list as `{case, chain_ok: bool, events: [...]}`, where `chain_ok` comes from `verify_chain`.
  - `OutputVersion` (append-only), with `id`, `case_id`, `version: int` (unique per case), `analysis_id`, `provider`, `created_at` and `files_json` (`[{name, sha256, bytes}]`).
  - `render_outputs(session, case_slug, *, analysis_id: str | None = None, provider_name: str = "replay", record: bool = False, actor: str = "cli") -> OutputVersion`.
    - It writes `storage/outputs/<slug>/v<N>/` holding:
      - `IPO_Working_v<N>.xlsx`
      - `IC_Note_v<N>.docx`
      - `IC_Note_v<N>.pdf`
      - `Exceptions_v<N>.pdf`
      - `Exceptions_v<N>.json`
      - `Audit_v<N>.csv`
      - `Audit_v<N>.json`
      - `manifest.json`
    - It runs `verify_recalc` and refuses, with no version written and exit 1, if anything mismatches.
    - It writes the audit event `output.rendered` (version, analysis_id and the file hashes) **before** the audit export, so the export includes its own render event.
  - CLI: `saakshya render <slug> [--analysis ID] [--provider replay|ollama|gemini|none] [--record]`. It prints the version, the folder, the recalc `checked/0 mismatches`, and the narrative status per section.

- [ ] **Step 1: Write failing tests.**
  - `test_exception_json_schema_and_counts`.
  - `test_exception_pdf_has_banner_and_hard_blocks_first`.
  - `test_audit_export_chain_ok_and_columns`.
  - `test_render_creates_v1_then_v2_without_overwrite`: two renders → v1 and v2 folders, both kept, with versions 1 and 2.
  - `test_existing_version_folder_refuses`.
  - `test_recalc_mismatch_refuses_render`: monkeypatch `verify_recalc` to report a mismatch → exit 1, no `OutputVersion`, and no `output.rendered` event.
  - `test_manifest_hashes_match_files`.
  - `test_render_needs_analysis`: no analysis → a ValueError naming the case; the CLI exits 1.
- [ ] **Step 2: Implement `reports.py`, `render_job.py`, the model and the CLI.**
- [ ] **Step 3: Run end to end on real data**, on the real-DB copy:
  1. `saakshya extract tonbo --provider replay`
  2. `saakshya analyse tonbo --bid 10`
  3. `saakshya render tonbo --provider replay`
  4. `saakshya verify-audit --case tonbo`

  **Expected:** v1 written, recalc 0 mismatches, chain ok. Put the CLI outputs and the folder listing in the report.
- [ ] **Step 4: Check and commit.** Run the full suite and ruff, then commit `feat(render): exception report, audit export, versioned outputs and saakshya render`.

---

## Acceptance for the phase

These figures are against the unverified gold set and the current files, with the price-band ad, anchor and NSE documents still absent.

- Usable-wrong stays 0 after Task 1.
- `saakshya analyse tonbo --bid 10`:
  - 4.3.1 PASS with the near-limit flag, and 4.4.1–4.4.3 PASS;
  - 4.2.2 and 4.2.5 MANUAL_REVIEW, because the price band is missing;
  - 4.2.1 MANUAL_REVIEW;
  - 4.2.3 PASS, with the interim-loss flag;
  - 5.1.1 CONDITIONAL;
  - conclusion BLOCKED (provisional).
- `--bid 15` turns 4.3.1 to FAIL.
- `saakshya render tonbo` writes v1:
  - the Working with recalculation verified, 0 mismatches;
  - the IC Note .docx and .pdf, 10 sections, every line tagged;
  - the exception report .pdf and .json;
  - the audit .csv and .json, with chain_ok true.
