# Saakshya Phase 2 (Read and verify) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `saakshya extract tonbo --provider ollama|gemini|replay|none` reads every page and routes the key sections to deep parsing. It runs a rule extractor and an LLM extractor, reads scanned pages with two OCR engines, passes every candidate through the five gates, hunts for missing mandatory fields, and stores one gated value per field and period. `saakshya eval extraction tonbo` then scores the stored values against the Phase 1 gold set for each provider.

**Architecture:**
- Pages already sit in SQLite from the Foundation work: text, word boxes in PDF points, an OCR flag and section spans.
- A BM25 index over all pages, plus the section spans, picks pages for each field.
- Two extractors write `field_candidates`, and nothing is overwritten. One is rule-based, over standard ICDR tables. The other is an LLM with JSON-schema output, which allows `not_found`.
- Pure gate functions (1–2 already exist in `saakshya/verify/gates.py`; 3–5 are new) score each candidate by the number of gates passed. The best candidate per (field, period) becomes a `field_values` row.
- The LLM sits behind one `LLMProvider` interface: Ollama (local), Gemini (cloud), Replay (recorded) and Fake (tests). A residency guard stops internal documents from reaching a non-local provider.

**Tech Stack:** Python 3.13, SQLAlchemy 2 on SQLite, PyMuPDF, pytesseract with Tesseract 5.4, rapidocr-onnxruntime, rank-bm25, google-genai, ollama, Pydantic v2, Typer, pytest and ruff. Run everything through `python -m uv run …` from `backend/`.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Its §0 amendments are binding (A2 gates, A3 coverage, A4 two-engine OCR, A9 residency).

## Global Constraints

- **Field and value formats:**
  - Field IDs, periods and units follow the Phase 1 catalog in `config/field_catalog.yaml`, loaded by `saakshya.catalog.load_field_catalog`. Never invent a field ID.
  - Amounts are Decimal or decimal strings, never floats.
  - INR_crore values are exact conversions through `saakshya.verify.gates.to_canonical`.
  - Pages are 1-based. Citations are `(document_id, page_no)`, never `Page.id`.
- **Gates (spec §0 A2):**
  - Gate 1: the quote is on the page (exact, normalised).
  - Gate 2: every digit matches exactly.
  - Gate 3: right row, period column and unit.
  - Gate 4: the arithmetic holds.
  - Gate 5: independent sources agree.
  - A gate that cannot apply is `n/a` and counts as passed.
  - The class follows the count of gates passed: 5 → `usable`, 4 → `review`, 3 or fewer → `exception`.
  - Confidence is never the model's own opinion.
  - **Gates 1–2 must be reused from `saakshya/verify/gates.py` as they are. Never weaken them.**
- **No fabrication:**
  - A field with no candidate that passes gates 1 and 2 gets status `missing`. It is never inferred.
  - The LLM prompt allows `not_found` and never asks for a guess.
- **Residency (A9):**
  - A document whose confidentiality is `internal` or `confidential` may be sent only to a provider whose `capabilities.local` is True.
  - Any other attempt raises `ResidencyError` before any network call.
- **LLM calls:**
  - Temperature 0, plus a fixed seed where the provider supports one.
  - Every call goes through `ReplayProvider` when recording or replaying is enabled.
  - Tests never touch the network or a GPU. They use `FakeProvider` or replay fixtures.
- **Audit:** every write to `field_candidates` or `field_values` appends an audit event through `saakshya.audit.append_event`, one per extraction run per document, not one per row.
- **Secrets:** the Gemini key comes from the `GEMINI_API_KEY` env var or from `backend/.env`, which is gitignored. It is never logged and never committed.
- **Schema changes:** there are no migrations. A schema change means deleting `storage/` and re-seeding.
- **Commits:**
  - Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
  - Work on branch `saakshya-phase-2`.
  - `pytest -q` and `ruff check . ../scripts` stay green.
  - Never run `ruff format` on files the task doesn't change.

## Review Focus

1. **A financial table where the period columns are in the order stub, FY2026, FY2025, FY2024.** A candidate whose number sits under the FY2025 header but is labelled FY2026 must fail gate 3, even though gates 1–2 pass.
2. **A table whose unit header says "₹ in million"** while the candidate claims scale `none` or `crore`: gate 3 fails.
3. **A scanned page where Tesseract reads 852.18 and RapidOCR reads 852.13.** Gate 2 fails for a candidate of 852.18 and for one of 852.13.
4. **The internal policy PDF** (confidentiality confidential) handed to `GeminiProvider` raises `ResidencyError` before any HTTP call. The same document passes with `OllamaProvider` or `FakeProvider` flagged local.
5. **The LLM returns a page number outside the document, a quote not on that page, or invalid JSON.** The candidate is stored with gate 1 failed (or the call is retried once for invalid JSON, then logged as an extraction error). The run never crashes.

---

### Task 1: Parse fixes and partial seed

**Files:**
- Modify:
  - `backend/saakshya/parse/sections.py`: fix the stale snapshot and normalise U+FFFD.
  - `backend/saakshya/settings.py`: add `tessdata_dir: Path | None = None` and `gemini_api_key: str | None = None`, and read `backend/.env`.
  - `backend/saakshya/parse/ocr.py`: pass `--tessdata-dir` when set.
  - `backend/saakshya/ingest/manifest.py` and `backend/saakshya/cli.py`: add `seed --allow-missing`.
- Test: `backend/tests/test_sections.py`, `test_ocr.py`, `test_settings.py`, `test_manifest.py`, `test_cli.py`

**Interfaces:**
- Produces:
  - `Settings.tessdata_dir` (env `SAAKSHYA_TESSDATA_DIR`).
  - `Settings.gemini_api_key`, read from env `GEMINI_API_KEY` and also from a `.env` file in `backend/`. Use pydantic-settings `env_file`. The prefixed `SAAKSHYA_GEMINI_API_KEY` also works.
  - `seed_case(..., allow_missing: bool = False)`. When it is True, required files that are missing are reported and skipped instead of refusing.
- Steps (TDD):
  1. Failing tests:
     - A TOC line `MANAGEMENT\ufffdS DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS ..... 405` maps to section `mdna`. Use the same normalisation as `saakshya.verify.gates.normalise_text` (U+FFFD and curly quotes fold to `'`).
     - `build_section_map` commits or ends its read transaction after loading pages and before computing, and a concurrent writer during the compute does not raise SQLite error 517. Test this with two sessions on a file DB, as the Foundation concurrency test does.
     - `ocr_image` passes `--tessdata-dir <dir>` in its config when `tessdata_dir` is set. Monkeypatch `pytesseract.image_to_data` and assert on the config string.
     - `available_langs` uses the same dir.
     - `seed --allow-missing` registers the RHP while the anchor and NSE files are absent, prints them as `skipped required (missing)`, and exits 0. Without the flag, the behaviour is unchanged.
  2. Implement.
  3. Run on the real case: set `SAAKSHYA_TESSDATA_DIR=C:/Users/Acer/AppData/Local/saakshya/tessdata`, delete `storage/`, run `saakshya seed tonbo --allow-missing`, and confirm the section map finds `mdna` (31/32 or better). Record the count in the report.
  4. Commit: `fix(parse): mdna via U+FFFD normalisation, short read txn in section map, tessdata dir, seed --allow-missing`.
  5. The hin-dependent test that was skipped now runs when `SAAKSHYA_TESSDATA_DIR` points at the user folder. Keep it skipping when hin is absent.

### Task 2: Second OCR engine and dual reading

**Files:**
- Create: `backend/saakshya/parse/ocr_rapid.py`
- Modify:
  - `backend/saakshya/models.py`: add `Page.ocr_b_text: Text default ""` and `Page.ocr_b_confidence: Float | None`.
  - `backend/saakshya/parse/pdf.py`: run engine B on scanned pages.
  - `backend/saakshya/pipeline/ingest_job.py`
  - `backend/saakshya/verify/gates.py`: add `ocr_engines_agree`.
- Test: `backend/tests/test_ocr_rapid.py`, `test_parse_pdf.py`, `test_gates.py`

**Interfaces:**
- Produces:
  - `rapid_ocr_image(image_path: Path) -> OcrResult`. It returns the same `OcrResult` type as Tesseract: word boxes in image pixels and a mean confidence of 0–100. The RapidOCR engine is created once with `functools.lru_cache`.
  - `parse_document(..., ocr=..., ocr_b: Callable[[Path], OcrResult] | None = None)`. On scanned pages, engine A (Tesseract) stays the page `text`/`words_json`, and engine B fills `ocr_b_text`/`ocr_b_confidence`.
  - `gates.ocr_engines_agree(value: str, unit: Unit, scale: Scale, text_b: str) -> bool`. It is True iff some number in `parse_numbers(text_b)` equals the value after `to_canonical`; the same exactness as gate 2.
- Steps (TDD):
  1. Failing tests:
     - `rapid_ocr_image` on a rendered PNG of the text "Total 852.18 crore" returns text containing `852.18`.
     - `parse_document` with fake `ocr` and `ocr_b` callables fills both texts on a scanned page and leaves `ocr_b_text` empty on text pages.
     - `ocr_engines_agree("852.18", INR_crore, "crore", "Total 852.13 crore")` is False.
  2. Implement.
  3. Run on the real synthetic policy scan, and report how many of its pages have a numeric token that differs between the two engines.
  4. Commit: `feat(ocr): RapidOCR as second engine; dual-reading agreement check`.

### Task 3: Full-page index and section routing

**Files:**
- Create: `backend/saakshya/index/__init__.py`, `backend/saakshya/index/page_index.py`
- Test: `backend/tests/test_page_index.py`

**Interfaces:**
- Consumes: the `Page` and `SectionSpan` models, and `FieldSpec.target_sections` / `doc_types`.
- Produces:
  - `PageRef(document_id: int, page_no: int)` (frozen dataclass).
  - `PageHit(ref: PageRef, score: float)`.
  - `PageIndex.build(session, case_id) -> PageIndex`. It indexes every page of every parsed document in the case. The tokeniser uses `normalise_text` and keeps numbers as tokens. The text is the page `text`, plus `ocr_b_text` for scanned pages.
  - `PageIndex.search(query: str, *, doc_types: set[DocType] | None = None, pages: set[PageRef] | None = None, k: int = 8) -> list[PageHit]`.
  - `route_pages(session, case_id, spec: FieldSpec) -> list[PageRef]`. It returns all pages inside the spans of `spec.target_sections` for documents whose doc_type is in `spec.doc_types`. A non-RHP doc type with empty target sections means all of that document's pages.
- Steps (TDD):
  1. Failing tests on a tmp DB with two small documents:
     - the index covers every page;
     - search finds a page by a rare phrase and by a number token ("12,174,046" and "12174046" both hit it);
     - the doc_type filter works;
     - `route_pages` returns only pages in the target spans.
  2. Implement.
  3. Run on real Tonbo after the Task 1 seed: the time to build the index for 554 pages, and the top hit for "Offer for Sale 12,174,046", which must be PDF p.89.
  4. Commit: `feat(index): BM25 index over every page plus section routing`.

### Task 4: LLM provider layer and residency guard

**Files:**
- Create: `backend/saakshya/llm/__init__.py`, `base.py`, `fake.py`, `replay.py`, `ollama_provider.py`, `gemini_provider.py`, `router.py`
- Modify: `backend/saakshya/settings.py`: add `llm_provider: str = "ollama"`, `ollama_model: str = "qwen2.5:7b"`, `ollama_host: str = "http://127.0.0.1:11434"`, `gemini_model: str = "gemini-2.5-flash"`, `replay_dir: Path` (default `repo_root / "data" / "replay"`) and `replay_mode: Literal["off", "record", "replay"] = "off"`.
- Test: `backend/tests/test_llm.py`

**Interfaces:**
- Produces:
  - `Capabilities(local: bool, max_input_tokens: int, json_schema: bool)`.
  - `class LLMProvider(Protocol)`: `name: str`, `model: str`, `capabilities: Capabilities`, and `generate_json(system: str, prompt: str, schema: dict) -> dict`. It raises `LLMError` on transport errors or non-JSON output.
  - `FakeProvider(responses: list[dict] | Callable[[str, str, dict], dict], local=True)`.
  - `ReplayProvider(inner: LLMProvider | None, replay_dir: Path, mode)`:
    - The key is sha256 of the canonical JSON of `{provider, model, system, prompt, schema}`.
    - Files are stored at `<replay_dir>/<provider>/<key>.json`.
    - In `replay` mode a missing key raises `ReplayMiss`.
    - It inherits the inner provider's capabilities. In replay-only use, the provider name and local flag are read from the replay file.
  - `OllamaProvider` uses the `ollama` client with `format=schema` and `options={temperature: 0, seed: 0}`, and has `local=True`.
  - `GeminiProvider` uses `google.genai`. It calls `client.models.generate_content` with `config={"response_mime_type": "application/json", "response_json_schema": schema, "temperature": 0}` and has `local=False`. Without a key it raises `LLMError("GEMINI_API_KEY not set")`.
  - `ResidencyError(Exception)`.
  - `guard(provider, document) -> None` raises when `document.confidentiality in {internal, confidential}` and `not provider.capabilities.local`.
  - `make_provider(settings, name: str | None = None) -> LLMProvider` wraps the chosen provider in `ReplayProvider` when `replay_mode != "off"`.
- Steps (TDD):
  1. Failing tests:
     - Fake round trip.
     - Replay: record then replay gives an identical dict with no inner call. A replay miss raises.
     - Residency: Gemini with a confidential document raises `ResidencyError`, and an `httpx` / `google.genai` client is never constructed (monkeypatch the constructor to fail the test). Fake-local with a confidential document passes.
     - Gemini without a key raises `LLMError`.
     - `make_provider` returns the right class for each name.
     - The Ollama and Gemini call shapes are tested with monkeypatched clients only.
  2. Implement.
  3. Run one live smoke test of Ollama (`qwen2.5:7b`) from a throwaway script outside the repo: a tiny JSON schema prompt. Report the latency. A live Gemini call runs only if a key is present.
  4. Commit: `feat(llm): provider interface, replay cache, Ollama and Gemini, residency guard`.

### Task 5: Candidate store and rule extractors

**Files:**
- Modify: `backend/saakshya/models.py`: add `FieldCandidate` and `FieldValue`.
- Create:
  - `backend/saakshya/extract/__init__.py`
  - `backend/saakshya/extract/tables.py`: row and column geometry.
  - `backend/saakshya/extract/rules.py`
- Test: `backend/tests/test_tables.py`, `backend/tests/test_rule_extractors.py`

**Interfaces:**
- `FieldCandidate` (table `field_candidates`) has these columns:
  - `id`, `case_id`, `field_id`, `period` (nullable);
  - `value` (str, nullable when `status == "not_found"`), `unit`, `scale`;
  - `document_id`, `page_no` (nullable), `quote` (Text, nullable), `row_label` (nullable);
  - `extractor` (`"rule:<name>"` or `"llm:<provider>:<model>"`);
  - `status` (`found` | `not_found` | `error`), `error` (nullable);
  - `run_id` (str), `created_at`.
  - Rows are never updated or deleted by the pipeline.
- `FieldValue` (table `field_values`) is unique on `(case_id, field_id, period, run_id)` and has these columns:
  - `id`, `case_id`, `field_id`, `period`, `run_id`;
  - `status` (`usable` | `review` | `exception` | `missing`);
  - `value`, `unit` and `candidate_id` (nullable for missing);
  - `gates_json`: a JSON list of 5 `{gate, result: pass|fail|n/a, detail}`;
  - `gates_passed` (int).
  - `created_at`.
- `tables.py`:
  - `Column(header: str, period: str | None, x0: float, x1: float)`.
  - `find_period_columns(words: list[WordBox], page_text: str) -> list[Column]`. It detects headers such as "June 30, 2026", "Three months ended June 30, 2026", "March 31, 2026", "Fiscal 2026", "FY 2026" and "2025-26", and maps each to a period label through `period_label(header) -> str | None` (Indian FY: March 31, 2026 → FY2026; June 30, 2026 three months → Q1FY2027).
  - `row_values(words, label_regex: str, columns) -> dict[str, str]`. It maps each period to the number token as written, found on the row whose label matches and lying horizontally within that column.
  - `unit_scale(page_text) -> Scale | None`. It reads "(₹ in million)", "(in ₹ million)", "(₹ in lakhs)", "(₹ in crore)" and the like.
- `rules.py` has extractor functions that each take `(session, case_id, document)` and return a list of unsaved `FieldCandidate`, plus `RULE_EXTRACTORS: dict[str, Callable]`. The set:
  - `the_offer`: OFS shares, employee reservation, total offer shares and face value, from THE OFFER section.
  - `capital_structure`: pre- and post-issue share capital and promoter holding.
  - `restated_summary`: every `annual_3_plus_stub` financial field whose catalog label or alias matches a row on the summary/restated statement pages, across all detected period columns.
  - `offer_dates`: bid open and close, anchor date, allotment and listing.
  - Each candidate's quote must be a contiguous substring of the page text that contains the number as written.
- Add `aliases: list[str] = []` to `FieldSpec`. Populate it for every `annual_3_plus_stub` field with the row labels the Tonbo RHP uses (e.g. `financial.revenue_from_operations`: ["Revenue from operations"]). The gold-set quotes in `data/cases/tonbo/ground_truth.yaml` show the real labels.
- Steps (TDD):
  1. Failing tests:
     - `period_label` cases.
     - `find_period_columns` and `row_values` on a synthetic PDF page built with PyMuPDF that has four columns in the order stub, FY2026, FY2025, FY2024. Each value lands under the right period.
     - `unit_scale` cases.
     - Each rule extractor on a small synthetic page.
     - A real-data test, skipped if `storage/` is not seeded: run the rules on Tonbo and compare against the gold set. **Every rule candidate that has a gold entry must equal it exactly.** Report the count.
  2. Implement.
  3. Run on real Tonbo and report candidates by extractor and the match rate against gold.
  4. Commit: `feat(extract): candidate store, table geometry, rule extractors`.

### Task 6: LLM extractor

**Files:**
- Create: `backend/saakshya/extract/llm_extract.py`, `backend/saakshya/extract/prompts.py`
- Test: `backend/tests/test_llm_extract.py`

**Interfaces:**
- Consumes: Task 3 routing and the index, the Task 4 provider and guard, and Task 5 `FieldCandidate`.
- Produces: `extract_with_llm(session, case_id, provider, catalog, *, run_id, fields: list[FieldSpec] | None = None, pages_override: dict[str, list[PageRef]] | None = None) -> list[FieldCandidate]`.
  - It groups fields by their first target section, or by doc_type for non-RHP documents.
  - For each group it picks pages: routed pages, trimmed to what fits `capabilities.max_input_tokens` (estimate 4 chars per token). If the routed pages exceed the budget, it uses the top BM25 hits for the group's labels and aliases among the routed pages.
  - It sends the page texts, each prefixed `[DOCUMENT <id> PAGE <n>]`.
  - The schema is `{"items": [{"field_id", "period", "status": "found"|"not_found", "value_as_written", "scale": none|thousand|lakh|million|crore, "document_id", "page", "verbatim_quote", "row_label"}]}`, with `field_id` and `period` as enums of the requested ones.
  - It converts `value_as_written` with `parse_numbers` plus `to_canonical`. A value that won't parse becomes a candidate with `status="error"`.
  - It calls `guard(provider, document)` before every call.
  - Invalid JSON is retried once, then becomes an `error` candidate for each requested field.
- The system prompt in `prompts.py` says:
  - Copy the quote verbatim from the page.
  - Never compute, sum or convert.
  - Use `not_found` when the value is not stated.
  - Report the scale the number is written in.
- Steps (TDD):
  1. Failing tests with `FakeProvider` on a tmp DB:
     - a found item becomes a candidate with a canonical value;
     - `not_found` becomes a not_found candidate;
     - an out-of-range page is stored as-is (gate 1 catches it later);
     - invalid JSON is retried once, then produces error candidates;
     - a confidential document with a non-local fake raises `ResidencyError`;
     - the prompt contains the page markers and stays within budget.
  2. Implement.
  3. Run live on real Tonbo with Ollama for one group (THE OFFER plus the restated summary) through `ReplayProvider` in record mode. Commit the replay fixtures under `data/replay/ollama/` so tests and CI can replay them. Report the latency and how many candidates match gold.
  4. Commit: `feat(extract): schema-constrained LLM extractor with page markers and residency guard`.

### Task 7: Gates 3–5, confidence and field values

**Files:**
- Create: `backend/saakshya/verify/gates_345.py`, `backend/saakshya/verify/score.py`, `config/validators.yaml`
- Test: `backend/tests/test_gates_345.py`, `backend/tests/test_score.py`

**Interfaces:**
- `GateResult(gate: int, result: Literal["pass", "fail", "n/a"], detail: str)`.
- `gate3(candidate, page: Page, spec: FieldSpec) -> GateResult`:
  - **Row:** the quote or `row_label` contains the field label or one of its aliases (normalised). This is n/a for `text` and `date` fields and for non-table quotes.
  - **Period:** for a field with periods, the quoted number's word box lies within the column whose `period_label` equals the candidate's period (Task 5 geometry). It fails if the number sits in another period's column. It is n/a if the page has no detectable period columns and the field is point_in_time.
  - **Unit:** if `unit_scale(page.text)` is found, it must equal the candidate's scale for numbers inside the table. It fails on a mismatch.
- `gate4(candidate, peers: list[candidate-like], validators) -> GateResult`. It applies the rules in `config/validators.yaml`, for example:
  - `financial.total_income = financial.revenue_from_operations + financial.other_income` for the same period, tolerance 0.01 in the written scale;
  - `anchor.anchor_amount = anchor.anchor_shares × anchor.anchor_price`.
  - It is n/a when no validator involves the field or a peer is missing.
- `gate5(candidate, others: list[FieldCandidate]) -> GateResult`:
  - It passes if another candidate from a different extractor, or from a different document, has exactly the same canonical value and period.
  - It fails if any found candidate disagrees.
  - It is n/a if no other candidate exists.
- `ocr_engines_agree` from Task 2 is folded into gate 2 for scanned pages: gate 2 = `value_in_quote(...) and (not page.is_scanned or ocr_engines_agree(..., page.ocr_b_text))`.
- `score.py`:
  - `evaluate(candidate, page, spec, peers, others) -> list[GateResult]` runs all five gates, with gates 1–2 from `saakshya.verify.gates`.
  - `classify(results) -> status`: 5 → usable, 4 → review, ≤3 → exception.
  - `choose(candidates_with_results) -> best`: the highest number of gates passed, then the rule extractor over the LLM, then the higher source rank.
  - `build_field_values(session, case_id, run_id, catalog) -> list[FieldValue]`. It covers every catalog field and period that applies to the case's issue profile; one with no found candidate becomes `missing`.
- Steps (TDD):
  1. Failing tests for each gate, covering every Review Focus case:
     - the wrong-period column;
     - the unit mismatch;
     - OCR engine disagreement;
     - the arithmetic validator passes and fails;
     - agreement passes, fails and is n/a;
     - `classify` boundaries;
     - `choose` tie-breaks;
     - a missing field becomes a `missing` FieldValue.
  2. Implement.
  3. Run on real Tonbo using the Task 5 rule candidates and the Task 6 replayed LLM candidates. Report the status counts.
  4. Commit: `feat(verify): gates 3-5, gate-count confidence, field values`.

### Task 8: Gap hunt, the extract command and audit

**Files:**
- Create: `backend/saakshya/extract/gap_hunt.py`, `backend/saakshya/pipeline/extract_job.py`
- Modify: `backend/saakshya/cli.py`
- Test: `backend/tests/test_gap_hunt.py`, `backend/tests/test_extract_job.py`

**Interfaces:**
- `hunt_gaps(session, case_id, provider, catalog, index, run_id, missing: list[tuple[str, str|None]]) -> list[FieldCandidate]`. For each mandatory field still `missing` or `exception` after the first pass, it searches the **full** index with the field's label, aliases and notes keywords (top k=5, any doc type allowed for that field). It then asks the LLM only about that field, on those pages. Found values go through the same gates. It never fills a value by inference.
- `run_extraction(session, settings, case_slug, provider_name: str | None) -> ExtractionReport`:
  1. Creates `run_id = <utc timestamp>-<provider>`.
  2. Runs the rule extractors on every document.
  3. Runs the LLM extractor, unless the provider is `none`.
  4. Builds field values.
  5. Runs the gap hunt.
  6. Rebuilds the field values.
  7. Appends audit events: `extraction.run_started`, `extraction.candidates_written` (one per document, with counts), and `extraction.run_finished` (with status counts).
- `ExtractionReport(run_id, counts_by_status, candidates_by_extractor, seconds, gap_hunt_found)`.
- CLI:
  - `saakshya extract <slug> [--provider ollama|gemini|replay|none] [--record]`. `--record` sets `replay_mode=record`. The `replay` provider replays recorded calls with no network.
  - It prints a table of field, period, status, value, page and gates (e.g. `✓✓✓n/a✓`) and the summary.
- Steps (TDD):
  1. Failing tests with FakeProvider:
     - the gap hunt finds a field only on a page outside its target sections;
     - the gap hunt never produces a value for a field absent from every page;
     - `run_extraction` with provider `none` produces rule-only values and the audit events;
     - the audit chain verifies afterwards (`verify_chain`).
  2. Implement.
  3. Run live on real Tonbo:
     - `saakshya extract tonbo --provider ollama --record` (timed);
     - then `--provider replay` reproduces identical field values.
     - Commit the new replay fixtures.
  4. Commit: `feat(pipeline): gap hunt and 'saakshya extract' with audit events`.

### Task 9: Accuracy against the gold set

**Files:**
- Create: `backend/saakshya/eval/__init__.py`, `backend/saakshya/eval/extraction.py`
- Modify: `backend/saakshya/cli.py`
- Test: `backend/tests/test_eval_extraction.py`

**Interfaces:**
- `score_extraction(session, case_slug, run_id: str | None, gold: GroundTruth, *, include_unverified: bool) -> ExtractionScore`. The latest run is used if `run_id` is None.
  - Each gold `found` entry is compared with the `field_values` row for the same (field, period).
  - It is **correct** iff the status is usable or review and the value equals the gold value exactly (Decimal equality for numeric units; normalised equality for text and date).
  - Gold `missing` and `not_applicable` entries are correct iff the status is `missing`.
  - Exception rows count as not correct, but are reported separately ("flagged, not wrong").
- `ExtractionScore` holds: accuracy, n, correct, wrong (a usable or review value that differs: **the dangerous number**), flagged (exception), missed (missing while gold is found), by_category, and a list of the wrong rows.
- CLI:
  - `saakshya eval extraction <slug> [--run RUN] [--include-unverified]`.
  - By default it scores only verified gold entries, and says so when there are none.
  - `--include-unverified` is for development and is labelled "UNVERIFIED GOLD" in the output.
- Steps (TDD):
  1. Failing tests on constructed field values and gold:
     - correct, wrong, flagged and missed counting;
     - the missing / not_applicable handling;
     - the verified-only default.
  2. Implement.
  3. Run on real Tonbo for each available provider: `none` (rules only), `ollama` and `gemini` if a key is present. Use `--include-unverified`, because the user has not verified yet.
  4. Write the results table, with per-provider accuracy, wrong, flagged, missed and seconds, into `docs/bakeoff.md`. Label it unverified.
  5. Commit: `feat(eval): extraction accuracy vs gold per provider; bake-off results`.
