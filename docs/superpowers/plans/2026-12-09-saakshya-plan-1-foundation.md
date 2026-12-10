# Saakshya Plan 1: Foundation, Data Pack & Ingestion — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build a repo and backend that register every case document with full metadata and checksum, parse and OCR it (English + Hindi), map the RHP into its standard sections, keep a tamper-evident audit log, and serve all of it over an API. Also generate the synthetic internal documents and the ground-truth scaffold.

**Architecture:** One Python package `saakshya` (FastAPI + SQLAlchemy 2 on SQLite). Original files are stored immutably by SHA-256. Parsing uses PyMuPDF for text, word boxes and page images; Tesseract OCRs pages that have no text layer. Section mapping reads the RHP table of contents plus the printed-page offset, falling back to a header scan. A Typer CLI (`saakshya seed <case>`) loads a case from a YAML manifest.

**Tech Stack:** Python 3.13, uv, FastAPI, Uvicorn, SQLAlchemy 2, Pydantic v2 + pydantic-settings, PyMuPDF, pytesseract + Tesseract 5 (`eng`, `hin`), Pillow, NumPy, PyYAML, Typer, openpyxl, pytest, httpx, ruff.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Roadmap and cross-plan contracts: `docs/superpowers/plans/2026-12-09-saakshya-roadmap.md`.

## Global Constraints

- Repo root: `C:\AU_Hackathon`. Backend in `backend/`, package `backend/saakshya/`, tests in `backend/tests/`, YAML config in `config/`, case data in `data/cases/<slug>/`.
- Python ≥ 3.13; dependencies managed with `uv` (`backend/pyproject.toml`).
- Amounts and numbers are never stored as floats: use `Decimal` in code and decimal strings in the DB.
- Page numbers are 1-based PDF page indices.
- Originals are immutable: stored at `storage/originals/<sha256>.<ext>`, never modified or deleted by code.
- Every state-changing operation calls `saakshya.audit.append_event`.
- Document hierarchy ranks (spec §7.7): `rhp`=1; `exchange_filing`, `price_band_ad`, `rating_rationale`=2; `anchor_filing`=3; `investment_policy`, `cme_summary`=4; `market_snapshot`=5; `previous_note`=6; `template`=null (never evidence).
- `market_snapshot` documents **require** `retrieved_at` and `source_url`.
- Synthetic files carry the watermark text `SYNTHETIC – FOR PROTOTYPE` on every page or sheet.
- Synthetic policy values (verbatim): version `3.2`, effective `2026-04-01`. Clauses:
  - `IP/EQ/4.2.1` rating ≥ BBB− with Stable outlook
  - `IP/EQ/4.2.2` post-issue market cap ≥ ₹2,000 crore at the upper band
  - `IP/EQ/4.2.3` restated PAT > 0 in each of the 3 preceding FYs
  - `IP/EQ/4.2.4` post-issue free float ≥ 10%
  - `IP/EQ/4.2.5` bank holding < 1% of post-issue paid-up capital
  - `IP/EQ/4.3.1` industry/group allotment exposure ≤ ₹50 crore
  - `IP/EQ/5.1.1` stop-loss at 5% below acquisition price
  - `IP/EQ/4.4.1` single-issuer IPO limit ₹25 crore
  - `IP/EQ/4.4.2` annual IPO investment limit ₹300 crore per FY
  - `IP/EQ/4.4.3` overall equity capital-market-exposure sub-limit ₹1,000 crore
- Synthetic CME (as on `2026-09-30`):
  - FY2027 YTD IPO investments ₹212 crore
  - overall equity CME ₹742 crore
  - existing exposure to industry "Defence & Aerospace Electronics" ₹38 crore
  - existing Tonbo holding 0
  - issuers are fictional (`Issuer 01` … `Issuer 18`)
- Git commits end with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. **Same file uploaded twice under another name** → one stored original; the second registration returns the existing document with `duplicate_of` set; no new file on disk. (Task 4)
2. **PDF with mixed text and scanned pages** → only pages without a text layer are OCR'd; text pages keep their native text. (Task 6)
3. **Corrupt or password-protected PDF** → that document's `parse_status="failed"` with a readable `parse_error`; other documents in the case still parse; the API returns 200 for the case. (Task 5)
4. **RHP whose TOC can't be parsed** → header-scan fallback; sections not found are listed as missing, never invented. (Task 7)
5. **Filenames with spaces or non-ASCII characters (e.g. Hindi)** → stored by checksum, original name kept in metadata and returned unchanged by the API. (Task 4)

---

## File Structure

```
.gitignore
README.md                              # stub now, completed in Plan 7
.github/workflows/ci.yml
config/
  source_hierarchy.yaml                # doc_type → rank
  rhp_sections.yaml                    # canonical section keys + title aliases
backend/
  pyproject.toml
  saakshya/
    __init__.py
    settings.py                        # Settings (pydantic-settings)
    domain.py                          # enums shared by every plan
    db.py                              # engine, SessionLocal, init_db()
    models.py                          # Case, Document, Page, SectionSpan, User, AuditEvent
    audit.py                           # append_event, verify_chain
    ingest/registry.py                 # register_document, sha256_file
    ingest/manifest.py                 # load_manifest, seed_case
    parse/pdf.py                       # parse_document
    parse/ocr.py                       # ocr_image
    parse/sections.py                  # build_section_map
    pipeline/ingest_job.py             # run_ingest_job (parse + sections for one document)
    api/app.py                         # create_app()
    api/routes_cases.py
    api/routes_documents.py
    cli.py                             # Typer app: seed, verify-audit
    groundtruth.py                     # GroundTruth model + load_ground_truth
  tests/
    conftest.py                        # tmp settings, in-memory DB, fixtures
    fixtures/pdfs.py                   # make_text_pdf, make_scanned_pdf, make_rhp_like_pdf
    test_*.py
scripts/
  make_synthetic_policy.py
  make_synthetic_cme.py
data/cases/
  _synthetic/investment_policy.md      # policy source text (authored in Task 10)
  tonbo/manifest.yaml
  tonbo/public/ tonbo/synthetic/ tonbo/ground_truth.yaml
  tonbo/ACQUISITION.md                 # where each public file came from
storage/                               # gitignored
```

---

### Task 1: Repo bootstrap & tooling

**Files:**
- Create: `.gitignore`, `README.md`, `backend/pyproject.toml`, `backend/saakshya/__init__.py`, `backend/saakshya/settings.py`, `backend/tests/conftest.py`, `backend/tests/test_settings.py`, `.github/workflows/ci.yml`

**Interfaces:**
- Produces: `saakshya.settings.Settings` with fields `repo_root: Path`, `config_dir: Path` (= repo_root/"config"), `data_dir: Path` (= repo_root/"data"), `storage_dir: Path` (= repo_root/"storage"), `db_url: str` (default `sqlite:///{storage_dir}/saakshya.db`), `tesseract_cmd: str | None`; env prefix `SAAKSHYA_`. `get_settings() -> Settings` (lru_cached).
- Produces: pytest fixture `settings(tmp_path) -> Settings` with storage_dir and db under `tmp_path`, and fixture `session` (SQLAlchemy Session on that DB). Added to `conftest.py` in Task 2.

- [ ] **Step 1:** `git init` in `C:\AU_Hackathon`. Create a `.gitignore` covering `storage/`, `.venv/`, `__pycache__/`, `*.pyc`, `.env`, `node_modules/`, `.pytest_cache/`. Install uv with `pip install uv` if `uv --version` fails.
- [ ] **Step 2:** Create `backend/pyproject.toml` (project `saakshya`, `requires-python = ">=3.13"`, the dependencies from Tech Stack, `[project.scripts] saakshya = "saakshya.cli:app"`, pytest `testpaths=["tests"]`, ruff line-length 100). Run `cd backend; uv sync`. Expected: `.venv` created without errors.
- [ ] **Step 3: Write the failing test** `tests/test_settings.py`:

```python
def test_settings_paths_derive_from_repo_root(tmp_path, monkeypatch):
    monkeypatch.setenv("SAAKSHYA_REPO_ROOT", str(tmp_path))
    from saakshya.settings import Settings
    s = Settings()
    assert s.config_dir == tmp_path / "config"
    assert s.storage_dir == tmp_path / "storage"
    assert s.db_url == f"sqlite:///{(tmp_path / 'storage' / 'saakshya.db').as_posix()}"
```

- [ ] **Step 4:** Run `uv run pytest tests/test_settings.py -v`. Expected: FAIL (module missing).
- [ ] **Step 5:** Implement `Settings` in `saakshya/settings.py`. `repo_root` defaults to the parent of `backend/`; derived paths are computed in a model validator unless set explicitly.
- [ ] **Step 6:** Run `uv run pytest -v` and `uv run ruff check .`. Expected: PASS, no lint errors.
- [ ] **Step 7:** Add `.github/workflows/ci.yml`: on push/PR, windows-latest and ubuntu-latest, install Tesseract (choco / apt `tesseract-ocr tesseract-ocr-hin`), `uv sync`, `uv run ruff check .`, `uv run pytest`. Add a `README.md` stub: name, one-line pitch, "setup in progress".
- [ ] **Step 8: Commit** `chore: bootstrap saakshya backend, settings, CI`.

---

### Task 2: Domain enums, DB and core models

**Files:**
- Create: `backend/saakshya/domain.py`, `backend/saakshya/db.py`, `backend/saakshya/models.py`, `backend/tests/test_models.py`
- Modify: `backend/tests/conftest.py`

**Interfaces:**
- Produces in `domain.py` (all `StrEnum`):
  - `DocType`: `rhp, exchange_filing, price_band_ad, rating_rationale, anchor_filing, investment_policy, cme_summary, market_snapshot, previous_note, template`
  - `Confidentiality`: `public, internal, confidential`
  - `IssueProfile`: `mainboard, sme`
  - `LifecycleStage`: `pre_anchor, post_anchor, bidding, post_listing`
  - `ParseStatus`: `pending, parsing, parsed, failed`
  - `Role`: `analyst, reviewer, approver, viewer`
- Produces in `db.py`: `make_engine(db_url: str) -> Engine` (SQLite WAL + foreign keys on), `make_session_factory(engine) -> sessionmaker`, `init_db(engine) -> None` (`Base.metadata.create_all`), `Base` (DeclarativeBase).
- Produces in `models.py`:
  - `Case(id: int, slug: str unique, issuer_name: str, issue_profile: IssueProfile, lifecycle_stage: LifecycleStage, as_of: datetime, created_at: datetime)`
  - `Document(id: int, case_id: FK, doc_type: DocType, file_name: str, version_label: str | None, doc_date: date | None, source_owner: str, confidentiality: Confidentiality, sha256: str, storage_path: str, ingested_at: datetime, retrieved_at: datetime | None, source_url: str | None, hierarchy_rank: int | None, page_count: int | None, parse_status: ParseStatus, parse_error: str | None, duplicate_of: FK Document | None, is_synthetic: bool)`
  - `Page(id, document_id: FK, page_no: int, width_pt: float, height_pt: float, text: str, words_json: str, is_scanned: bool, ocr_confidence: float | None, printed_page_no: int | None, image_path: str)`, unique `(document_id, page_no)`
  - `SectionSpan(id, document_id: FK, section_key: str, title_as_found: str, start_page: int, end_page: int, method: str)` (`method` ∈ `toc`, `header_scan`)
  - `User(id, username: str unique, display_name: str, role: Role)`
  - `AuditEvent`: defined in Task 3.
- `conftest.py` fixtures: `settings`, `engine`, `session` (fresh DB per test under `tmp_path`).

- [ ] **Step 1: Write the failing test** `tests/test_models.py::test_case_document_page_roundtrip`: create a Case (`slug="tonbo"`, `issue_profile=IssueProfile.mainboard`, `lifecycle_stage=LifecycleStage.post_anchor`), a Document (`doc_type=DocType.rhp`, `hierarchy_rank=1`) and a Page (`page_no=1`). Re-query and assert `doc.case.slug == "tonbo"`, `doc.pages[0].page_no == 1`, `doc.parse_status == ParseStatus.pending`.
- [ ] **Step 2: Write the failing test** `test_page_unique_per_document`: inserting two Pages with the same `(document_id, page_no)` raises `IntegrityError`.
- [ ] **Step 3:** Run `uv run pytest tests/test_models.py -v`. Expected: FAIL.
- [ ] **Step 4:** Implement `domain.py`, `db.py`, `models.py` and the conftest fixtures.
- [ ] **Step 5:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 6: Commit** `feat: domain enums and core data model`.

---

### Task 3: Tamper-evident audit log

**Files:**
- Create: `backend/saakshya/audit.py`, `backend/tests/test_audit.py`
- Modify: `backend/saakshya/models.py` (add `AuditEvent`)

**Interfaces:**
- Produces `AuditEvent(id, case_id: FK | None, actor: str, action: str, entity_type: str, entity_id: str, before_json: str | None, after_json: str | None, reason: str | None, version: int | None, ts: datetime (UTC), prev_hash: str, hash: str)`.
- Produces `append_event(session, *, case_id: int | None, actor: str, action: str, entity_type: str, entity_id: str | int, before: dict | None = None, after: dict | None = None, reason: str | None = None, version: int | None = None) -> AuditEvent`. Use `actor="system"` for pipeline actions.
- Produces `verify_chain(session, case_id: int | None = None) -> ChainReport` where `ChainReport(ok: bool, checked: int, first_bad_event_id: int | None)`.
- Hash: `sha256(prev_hash + canonical_json(event fields except hash))`. Canonical JSON uses `sort_keys=True, separators=(",", ":"), default=str`. The genesis `prev_hash` is `"0"*64`. The chain is **global** (ordered by id); `case_id` only filters which events count toward `checked`.

- [ ] **Step 1: Write the failing tests** in `tests/test_audit.py`:

```python
def test_chain_links_events(session):
    e1 = append_event(session, case_id=None, actor="system", action="create", entity_type="case", entity_id=1)
    e2 = append_event(session, case_id=None, actor="system", action="update", entity_type="case", entity_id=1,
                      before={"x": 1}, after={"x": 2}, reason="fix")
    assert e2.prev_hash == e1.hash
    assert verify_chain(session).ok is True

def test_tampering_is_detected(session):
    append_event(session, case_id=None, actor="system", action="create", entity_type="case", entity_id=1)
    e2 = append_event(session, case_id=None, actor="system", action="update", entity_type="case", entity_id=1,
                      after={"x": 2})
    e2.after_json = '{"x": 999}'
    session.commit()
    report = verify_chain(session)
    assert report.ok is False and report.first_bad_event_id == e2.id
```

- [ ] **Step 2:** Run `uv run pytest tests/test_audit.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `AuditEvent` and `audit.py`. `append_event` reads the latest event's hash, computes the new hash, adds the event and flushes (the caller commits).
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: hash-chained append-only audit log`.

---

### Task 4: Document registry

**Files:**
- Create: `config/source_hierarchy.yaml`, `backend/saakshya/ingest/__init__.py`, `backend/saakshya/ingest/registry.py`, `backend/tests/test_registry.py`

**Interfaces:**
- Consumes: `Document`, `append_event`, `Settings.storage_dir`, `Settings.config_dir`.
- `config/source_hierarchy.yaml`: a mapping `doc_type → rank`, with the values in Global Constraints (`template: null`).
- Produces `DocumentMeta` (Pydantic): `doc_type: DocType, source_owner: str, confidentiality: Confidentiality, version_label: str | None = None, doc_date: date | None = None, retrieved_at: datetime | None = None, source_url: str | None = None, is_synthetic: bool = False`. A validator raises `ValueError("market_snapshot requires retrieved_at and source_url")` when either is missing for `market_snapshot`.
- Produces `sha256_file(path: Path) -> str` (streamed in 1 MiB chunks).
- Produces `register_document(session, settings, case: Case, file_path: Path, meta: DocumentMeta, original_name: str | None = None) -> Document`:
  - computes the checksum and copies the file to `storage/originals/<sha256><suffix>` only if it isn't already there;
  - `file_name = original_name or file_path.name`;
  - `hierarchy_rank` comes from the YAML;
  - `parse_status=pending`;
  - logs audit event `action="register_document"`.
  - If a Document with the same sha256 already exists **in the same case**, it creates a new Document row with `duplicate_of=<existing id>` and `parse_status=parsed` (it reuses pages; nothing is re-parsed), and logs `action="register_duplicate"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_registry.py`:
  - `test_register_stores_original_and_metadata`: registering a small PDF gives `doc.sha256 == sha256_file(src)`, a stored file at `storage/originals/<sha>.pdf` with identical bytes, `doc.hierarchy_rank == 1` for `DocType.rhp`, and an audit event with `action == "register_document"`.
  - `test_duplicate_is_linked_not_copied` (Review Focus 1): the same bytes under another filename gives the second doc `duplicate_of == first.id`; exactly one file in `storage/originals/`.
  - `test_snapshot_requires_timestamp_and_url`: `DocumentMeta(doc_type=DocType.market_snapshot, source_owner="NSE", confidentiality=Confidentiality.public)` raises `ValidationError`.
  - `test_non_ascii_filename_preserved` (Review Focus 5): registering `tmp_path / "जनसत्ता विज्ञापन.pdf"` gives `doc.file_name == "जनसत्ता विज्ञापन.pdf"`, and the stored path contains only hex + `.pdf`.
- [ ] **Step 2:** Run `uv run pytest tests/test_registry.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `registry.py` and the YAML.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: document registry with checksums, hierarchy rank, dedupe`.

---

### Task 5: PDF parsing (text, word boxes, page images, scanned detection)

**Files:**
- Create: `backend/tests/fixtures/__init__.py`, `backend/tests/fixtures/pdfs.py`, `backend/saakshya/parse/__init__.py`, `backend/saakshya/parse/pdf.py`, `backend/tests/test_parse_pdf.py`

**Interfaces:**
- Fixture helpers in `tests/fixtures/pdfs.py`, built with PyMuPDF:
  - `make_text_pdf(path, pages: list[str], footers: list[str] | None = None) -> Path`
  - `make_scanned_pdf(path, pages: list[str], font: str | None = None) -> Path`: renders each page's text to an image and inserts the image only, so there is no text layer
  - `make_mixed_pdf(path, pages: list[tuple[str, bool]]) -> Path`: `True` means scanned
- Produces `WordBox` (Pydantic): `text: str, x0: float, y0: float, x1: float, y1: float` (PDF points, origin top-left).
- Produces `parse_document(session, settings, document: Document, ocr: Callable[[Path], OcrResult] | None = None) -> list[Page]`:
  - per page: native text and `page.get_text("words")` → `words_json`;
  - renders a PNG at 150 dpi to `storage/pages/<doc_id>/<page_no>.png`;
  - `is_scanned = len(native_text.strip()) < 40`;
  - for scanned pages, calls `ocr(image_path)` when provided (wired in Task 6) and stores its text, words and mean confidence;
  - sets `page_count` and `parse_status=parsed`.
  - On any exception it sets `parse_status=failed` and `parse_error=str(exc)`, logs audit `action="parse_failed"` and **returns []** rather than raising (Review Focus 3).
  - Words from OCR are scaled from image pixels to PDF points (`× 72/150`).

- [ ] **Step 1: Write the failing tests** in `tests/test_parse_pdf.py`:
  - `test_text_pdf_pages_and_words`: a 3-page text PDF gives 3 Pages with `page_no` 1..3, page 2 `text` containing the injected string, `words_json` that decodes to a list whose first item has keys `text, x0, y0, x1, y1`, and the image file existing.
  - `test_scanned_page_detected_without_ocr`: a scanned PDF with `ocr=None` gives `is_scanned is True`, `text == ""`, and `parse_status == parsed`.
  - `test_corrupt_pdf_marks_failed`: given bytes `b"%PDF-1.4 garbage"`, `parse_document` returns `[]`, `doc.parse_status == ParseStatus.failed`, and `doc.parse_error` is non-empty.
  - `test_encrypted_pdf_marks_failed`: a PDF saved by PyMuPDF with `encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="x"` gives `parse_status == failed`.
- [ ] **Step 2:** Run `uv run pytest tests/test_parse_pdf.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the fixtures and `parse/pdf.py`.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: PDF parsing with word boxes, page images, scanned detection`.

---

### Task 6: OCR (English + Hindi) for scanned pages

**Files:**
- Create: `backend/saakshya/parse/ocr.py`, `backend/tests/test_ocr.py`

**Interfaces:**
- Consumes: `parse_document(..., ocr=...)` from Task 5.
- Produces `OcrResult` (Pydantic): `text: str, words: list[WordBox]` (coordinates in **image pixels**), `mean_confidence: float` (0–100, mean over words with conf ≥ 0).
- Produces `ocr_image(image_path: Path, langs: str = "eng+hin") -> OcrResult`, via `pytesseract.image_to_data(..., output_type=Output.DICT)`. It honours `Settings.tesseract_cmd`.
- Produces `available_langs() -> set[str]`.

- [ ] **Step 1 (user step, needs permission):** Hindi language data is not installed (`tesseract --list-langs` shows only `eng`, `osd`). Ask the user to download `hin.traineddata` (about 1–2 MB, from the official `tesseract-ocr/tessdata_best` or `tessdata` GitHub repo) into `C:\Program Files\Tesseract-OCR\tessdata\`. Then run `tesseract --list-langs`. Expected: `hin` is listed.
- [ ] **Step 2: Write the failing tests** in `tests/test_ocr.py`:
  - `test_ocr_reads_english`: make a scanned PDF page with the text `"Price Band: Rs 665 to Rs 700 per Equity Share"`, parse it with `ocr=ocr_image`, and assert the page text (normalised by lowercasing and stripping spaces) contains `"665"` and `"700"`, `page.ocr_confidence > 60`, and that the word boxes are within the page's point dimensions.
  - `test_ocr_reads_hindi`: skipped unless `"hin" in available_langs()` and `C:\Windows\Fonts\Nirmala.ttc` exists. Render `"मूल्य दायरा ₹665 से ₹700"` with that font and assert OCR text contains `"665"` and `"मूल्य"`.
  - `test_mixed_pdf_only_ocrs_scanned_pages` (Review Focus 2): a 3-page mixed PDF (text, scanned, text) with a spy wrapping `ocr_image` gives a spy call count of 1, page 2 `is_scanned` true, and pages 1 and 3 `ocr_confidence is None`.
- [ ] **Step 3:** Run `uv run pytest tests/test_ocr.py -v`. Expected: FAIL.
- [ ] **Step 4:** Implement `ocr.py`, and make the default `ocr` in `run_ingest_job` (Task 8) `ocr_image`.
- [ ] **Step 5:** Run `uv run pytest -v`. Expected: PASS (the Hindi test passes, or is skipped only if Step 1 was not done).
- [ ] **Step 6: Commit** `feat: Tesseract OCR (eng+hin) for scanned pages`.

---

### Task 7: RHP section map

**Files:**
- Create: `config/rhp_sections.yaml`, `backend/saakshya/parse/sections.py`, `backend/tests/test_sections.py`
- Modify: `backend/tests/fixtures/pdfs.py` (add `make_rhp_like_pdf`)

**Interfaces:**
- `config/rhp_sections.yaml`: a list of `{key, aliases[]}`. Keys (ICDR order):
  - `definitions`, `risk_factors`, `introduction`, `summary_of_offer_document`, `the_offer`
  - `general_information`, `capital_structure`, `objects_of_the_offer`, `basis_for_offer_price`
  - `statement_of_tax_benefits`, `industry_overview`, `our_business`, `key_regulations`, `history_and_corporate_structure`
  - `our_management`, `our_promoters`, `our_group_companies`, `dividend_policy`, `restated_financial_information`
  - `other_financial_information`, `capitalisation_statement`, `financial_indebtedness`, `mdna`
  - `outstanding_litigation`, `government_approvals`, `other_regulatory_disclosures`
  - `terms_of_the_offer`, `offer_structure`, `offer_procedure`, `main_provisions_of_aoa`, `material_contracts`, `declaration`

  Aliases are the usual uppercase titles, e.g. `mdna`: ["MANAGEMENT'S DISCUSSION AND ANALYSIS OF FINANCIAL CONDITION AND RESULTS OF OPERATIONS"].
- Fixture `make_rhp_like_pdf(path) -> Path`: 14 pages. Pages 1–2 are a cover with no footer number. Page 3 is a TOC with lines like `RISK FACTORS ........ 3` and `CAPITAL STRUCTURE ........ 7`, using printed numbers. Pages 3–14 have footer printed numbers 1–12 at the bottom, and each section's first page starts with its uppercase title. That gives offset = +2.
- Produces `detect_printed_page_numbers(pages: list[Page]) -> dict[int, int]` (page_no → printed number): the last purely numeric word whose `y0 >= 0.92 * page.height_pt`.
- Produces `build_section_map(session, settings, document: Document) -> SectionMapResult` where `SectionMapResult(spans: list[SectionSpan], missing_keys: list[str], method: str, offset: int | None)`.
- Algorithm:
  1. Offset = the mode of `page_no - printed` over detected pages.
  2. The TOC is the first page within the first 20 whose text contains `CONTENTS`. Parse its lines with the regex `^(?P<title>[A-Z][A-Z0-9 ,'&()\-/]+?)\s*\.{2,}\s*(?P<printed>\d{1,4})\s*$`, matching titles to keys via case-insensitive, whitespace-normalised aliases.
  3. `start = printed + offset`; `end = next start - 1` (the last section ends at `page_count`).
  4. If the TOC yields fewer than 5 matched keys, use header scan instead: a section starts on a page whose first 3 text lines contain an alias in uppercase.
  5. Persist the spans and log audit `action="section_map_built"`.

- [ ] **Step 1: Write the failing tests** in `tests/test_sections.py`:
  - `test_printed_page_offset`: for `make_rhp_like_pdf`, `detect_printed_page_numbers` maps page 3→1 and page 14→12, and the result's `offset == 2`.
  - `test_toc_sections_mapped`: `method == "toc"`, the `capital_structure` span has `start_page == 9` (printed 7 + 2), the `risk_factors` span ends the page before the next span starts, and the last span's `end_page == 14`.
  - `test_header_scan_fallback_and_missing` (Review Focus 4): with a variant fixture that has no TOC page, `method == "header_scan"`, `risk_factors` is found, and `missing_keys` contains `"material_contracts"` (absent in the fixture) with no span for it.
- [ ] **Step 2:** Run `uv run pytest tests/test_sections.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the YAML, fixture and `sections.py`.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: RHP section map from TOC with header-scan fallback`.

---

### Task 8: Ingest job, API and CLI

**Files:**
- Create: `backend/saakshya/pipeline/__init__.py`, `backend/saakshya/pipeline/ingest_job.py`, `backend/saakshya/api/__init__.py`, `backend/saakshya/api/app.py`, `backend/saakshya/api/routes_cases.py`, `backend/saakshya/api/routes_documents.py`, `backend/saakshya/cli.py`, `backend/tests/test_api_ingest.py`

**Interfaces:**
- Produces `run_ingest_job(session, settings, document_id: int) -> None`:
  - skips documents with `duplicate_of` set;
  - runs `parse_document(..., ocr=ocr_image)`;
  - for `doc_type == rhp`, also runs `build_section_map`;
  - sets `parse_status=parsing` first.
- Produces `create_app(settings: Settings | None = None) -> FastAPI` with routes (all JSON unless noted):
  - `POST /cases` with body `{slug, issuer_name, issue_profile, lifecycle_stage, as_of}` → 201 Case
  - `GET /cases/{case_id}` → Case plus document counts by `parse_status`
  - `POST /cases/{case_id}/documents`: multipart `file` plus form field `meta` (a JSON string of `DocumentMeta`). Responds 201 with the Document and schedules `run_ingest_job` in `BackgroundTasks`. Invalid meta → 422.
  - `GET /cases/{case_id}/documents` → a list including `sha256, ingested_at, retrieved_at, parse_status, hierarchy_rank, page_count, is_synthetic, duplicate_of`
  - `GET /documents/{doc_id}/sections` → spans plus `missing_keys`
  - `GET /documents/{doc_id}/pages/{page_no}` → `{page_no, printed_page_no, text, words, is_scanned, ocr_confidence}`
  - `GET /documents/{doc_id}/pages/{page_no}/image` → PNG
  - `GET /documents/{doc_id}/file` → the original PDF (`application/pdf`)
- Produces CLI `saakshya` (Typer) with:
  - `serve` (uvicorn on 127.0.0.1:8000)
  - `seed <slug>` (from Task 9)
  - `verify-audit [--case <slug>]`, which prints `ok` or the first bad event id and exits 1 on failure

- [ ] **Step 1: Write the failing tests** in `tests/test_api_ingest.py`, using `fastapi.testclient.TestClient(create_app(settings))`:
  - `test_upload_parse_and_read_page`: create a case, upload `make_text_pdf` as `rhp` with meta, then `GET /cases/{id}/documents` shows `parse_status == "parsed"` (TestClient runs background tasks before returning), `GET .../pages/1` contains the text, and the image endpoint returns `image/png`.
  - `test_snapshot_without_timestamp_is_422`: uploading with `meta={"doc_type":"market_snapshot",...}` and no `retrieved_at` returns 422.
  - `test_failed_document_does_not_break_case` (Review Focus 3): upload a corrupt PDF and a valid PDF; `GET /cases/{id}` returns 200 with counts `{"failed": 1, "parsed": 1}`.
- [ ] **Step 2:** Run `uv run pytest tests/test_api_ingest.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the ingest job, app, routes and CLI. The session is a per-request dependency; the background job opens its own session.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS. Then run `uv run saakshya serve` and open `http://127.0.0.1:8000/docs`. Expected: the OpenAPI page lists the routes above.
- [ ] **Step 5: Commit** `feat: ingestion API, background parse job, CLI`.

---

### Task 9: Case manifest & seeding

**Files:**
- Create: `backend/saakshya/ingest/manifest.py`, `data/cases/tonbo/manifest.yaml`, `backend/tests/test_manifest.py`

**Interfaces:**
- Manifest schema (`CaseManifest`, Pydantic):
  - `slug, issuer_name, issue_profile, lifecycle_stage, as_of`
  - `documents: list[{path (relative to the manifest dir), original_name?, meta: DocumentMeta}]`
- `data/cases/tonbo/manifest.yaml`:
  - `slug: tonbo`, `issuer_name: "Tonbo Imaging India Limited"`, `issue_profile: mainboard`, `lifecycle_stage: post_anchor`, `as_of: 2026-10-14T18:00:00+05:30`
  - entries for: `public/rhp.pdf` (rhp), `public/anchor_intimation.pdf` (anchor_filing), `public/nse_issue_information.pdf` (market_snapshot), `public/nse_post_anchor_parameters.pdf` (exchange_filing), `public/price_band_ad_financial_express.pdf` and `public/price_band_ad_jansatta.pdf` (price_band_ad), `public/rating_rationale.pdf` (rating_rationale; `optional: true`), `public/snapshots/*.pdf` (market_snapshot, each with `retrieved_at` + `source_url`), `synthetic/investment_policy_scanned.pdf` (investment_policy, confidential, is_synthetic), `synthetic/cme_summary_2026-09-30.xlsx` (cme_summary, confidential, is_synthetic)
- Produces `load_manifest(path: Path) -> CaseManifest`.
- Produces `seed_case(session, settings, manifest_path: Path, *, run_jobs: bool = True) -> SeedReport`, where `SeedReport(case_id: int, registered: int, skipped_missing_optional: list[str], missing_required: list[str])`. It is idempotent: re-seeding an existing slug reuses the case. Before calling `register_document`, `seed_case` checks for an existing Document with the same sha256 and doc_type in the case; if one exists, it reuses that document and registers nothing new. A missing required file is reported and causes CLI exit code 2; missing optional files are skipped.
- `.xlsx` files are registered but not parsed as PDFs (`parse_status=parsed`, `page_count=None`). CME parsing belongs to Plan 3.

- [ ] **Step 1: Write the failing tests** in `tests/test_manifest.py`:
  - `test_seed_registers_all_present_files`: with a tmp manifest of 2 PDFs (one required, one optional and absent), `registered == 1`, `skipped_missing_optional == ["public/rating_rationale.pdf"]` and `missing_required == []`.
  - `test_seed_is_idempotent`: seeding twice gives one Case row, the same Document count both times, and the second `SeedReport.registered == 0`.
  - `test_missing_required_reported`: a required file absent gives `missing_required == ["public/rhp.pdf"]`.
- [ ] **Step 2:** Run `uv run pytest tests/test_manifest.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `manifest.py`, wire up `saakshya seed <slug>` (it resolves `data/cases/<slug>/manifest.yaml`), and write `tonbo/manifest.yaml`.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5: Commit** `feat: YAML case manifests and idempotent seeding`.

---

### Task 10: Synthetic Investment Policy (scanned)

**Files:**
- Create: `data/cases/_synthetic/investment_policy.md`, `scripts/make_synthetic_policy.py`, `backend/tests/test_synthetic_policy.py`

**Interfaces:**
- `investment_policy.md`: a generic, **fictional** bank equity/IPO investment policy extract that names no real bank, titled `Investment Policy – Equity & IPO Investments (Extract)`, `Version 3.2, effective 01-Apr-2026`.
  - Sections: Scope & Definitions; Governance & Approval Authority (IC, maker-checker); Eligibility Criteria (the `IP/EQ/4.2.x` clauses); Concentration (`4.3.1`); Limits (`4.4.x`); Stop-loss & Monitoring (`5.1.1`); Valuation & Reporting; Exceptions & Deviations (unrated issuers need IC exception approval); Record-keeping & Audit.
  - Use the clause wording and thresholds verbatim from Global Constraints. Length is about 13 pages at 11 pt.
  - Every page has the footer `SYNTHETIC – FOR PROTOTYPE · Page n of 13` and a header `CONFIDENTIAL`.
- Produces `scripts/make_synthetic_policy.py` with CLI `python scripts/make_synthetic_policy.py --out data/cases/tonbo/synthetic/investment_policy_scanned.pdf --seed 7`. It:
  1. Lays out the markdown to a clean PDF with PyMuPDF `Story`/`insert_htmlbox` (markdown → simple HTML).
  2. Rasterises each page at 200 dpi.
  3. Applies a rotation uniformly drawn from ±0.8°, Gaussian noise σ=6, JPEG quality 70, and a slight grey background (all from `--seed`).
  4. Writes an image-only PDF.
- The scanning effects are deterministic for a given seed.

- [ ] **Step 1: Write the failing test** `tests/test_synthetic_policy.py::test_policy_is_scanned_and_ocr_recovers_clauses`. Run the script to a tmp path, then assert:
  - 13 pages (accept 12–14 if the layout shifts; assert `12 <= n <= 14`);
  - every page has `len(page.get_text().strip()) == 0`;
  - OCR of all pages contains `"IP/EQ/4.2.1"`, `"2,000"`, `"50"` and `"Version 3.2"` after whitespace normalisation;
  - OCR text contains `"SYNTHETIC"`.
- [ ] **Step 2:** Run `uv run pytest tests/test_synthetic_policy.py -v`. Expected: FAIL.
- [ ] **Step 3:** Write the policy markdown and the script.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS. Generate the real file into `data/cases/tonbo/synthetic/`.
- [ ] **Step 5: Commit** `feat: synthetic scanned investment policy generator`.

---

### Task 11: Synthetic Capital Market Exposure summary

**Files:**
- Create: `scripts/make_synthetic_cme.py`, `backend/tests/test_synthetic_cme.py`

**Interfaces:**
- Produces `scripts/make_synthetic_cme.py --out data/cases/tonbo/synthetic/cme_summary_2026-09-30.xlsx`. Sheets:
  - `Holdings`: columns `Issuer, Group, Industry, Instrument, Acquisition Date, Shares, Cost (INR crore)`. 18 rows `Issuer 01`…`Issuer 18`, fictional groups, at least 3 industries including `Defence & Aerospace Electronics` with a cost total of exactly **38.00**.
  - `Limits`: rows `(Limit, Clause, Limit INR crore, Utilised INR crore)`:
    - Annual IPO investments FY2027 YTD: `IP/EQ/4.4.2`, 300, **212.00**
    - Overall equity CME: `IP/EQ/4.4.3`, 1000, **742.00**
    - Single issuer (Tonbo): `IP/EQ/4.4.1`, 25, **0.00**
  - `About`: `As on 30-Sep-2026`, `SYNTHETIC – FOR PROTOTYPE`, `Confidentiality: Confidential`.
- Holdings costs must sum to the overall equity CME utilised (742.00), and the IPO rows acquired in Apr–Sep 2026 must sum to 212.00. Generate with fixed numbers, not random ones.

- [ ] **Step 1: Write the failing test** `tests/test_synthetic_cme.py::test_cme_totals_reconcile`. Run the script to a tmp path, load it with openpyxl, and assert:
  - holdings cost sum `== Decimal("742.00")`;
  - Defence & Aerospace Electronics sum `== Decimal("38.00")`;
  - Apr–Sep 2026 IPO rows sum `== Decimal("212.00")`;
  - the `Limits` sheet has the 3 clauses above;
  - the `About` sheet contains `"SYNTHETIC"`.
- [ ] **Step 2:** Run `uv run pytest tests/test_synthetic_cme.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement the script.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS. Generate the real file.
- [ ] **Step 5: Commit** `feat: synthetic CME summary generator`.

---

### Task 12: Public data pack + ground-truth scaffold

**Files:**
- Create: `backend/saakshya/groundtruth.py`, `backend/tests/test_groundtruth.py`, `data/cases/tonbo/ACQUISITION.md`, `data/cases/tonbo/ground_truth.yaml`

**Interfaces:**
- Produces the `GroundTruthEntry` (Pydantic) fields:
  - `field_id: str` (pattern `^[a-z]+\.[a-z0-9_]+$`)
  - `value: str`
  - `unit` (one of the canonical units in the roadmap)
  - `period: str | None` (pattern `^(FY\d{4}|Q[1-4]FY\d{4})$` or null)
  - `doc_type: DocType`
  - `page: int | None`
  - `quote: str | None`
  - `expected_status: Literal["found","missing"] = "found"`
  - `verified_by: str | None`
  - `verified_at: date | None`
- Produces `GroundTruth(case: str, entries: list[GroundTruthEntry])` and `load_ground_truth(path) -> GroundTruth`. It rejects duplicate `(field_id, period)` pairs. Its method `scorable() -> list[GroundTruthEntry]` returns only entries with `verified_by` set.

- [ ] **Step 1: Write the failing tests** in `tests/test_groundtruth.py`:
  - `test_duplicate_field_period_rejected`
  - `test_scorable_excludes_unverified`
  - `test_missing_entries_have_no_page_required`: an `expected_status="missing"` entry with `page=None` is valid.
- [ ] **Step 2:** Run `uv run pytest tests/test_groundtruth.py -v`. Expected: FAIL.
- [ ] **Step 3:** Implement `groundtruth.py`.
- [ ] **Step 4:** Run `uv run pytest -v`. Expected: PASS.
- [ ] **Step 5 (user step, needs permission for each download):** Collect the public files into `data/cases/tonbo/public/` under the manifest's names:
  - the RHP (SEBI "Public Issues → Red Herring Documents" or the NSE/BSE IPO page);
  - the anchor intimation (BSE/NSE corporate announcements, around 14-Oct-2026);
  - NSE issue information and post-anchor parameters, saved as PDF with the retrieval time noted;
  - the two price-band ads (exchange issue documents or the newspaper e-paper);
  - a rating rationale, if any;
  - Chittorgarh and InvestorGain snapshots saved as PDF.

  Record each file's source URL, retrieval timestamp and SHA-256 in `ACQUISITION.md`, and put the `retrieved_at` and `source_url` for snapshots into `manifest.yaml`. The implementer lists exact URLs found and asks the user before each download.
- [ ] **Step 6:** Run `uv run saakshya seed tonbo`. Expected:
  - exit 0;
  - `uv run saakshya verify-audit --case tonbo` prints `ok`;
  - `GET /documents/<rhp id>/sections` shows `method == "toc"` and at least 25 of the 32 keys found;
  - the policy document's pages are `is_scanned` with `ocr_confidence > 70`;
  - the Jansatta ad's OCR text contains Devanagari.

  Record any section keys that are missing in `ACQUISITION.md`. Those feed Plan 2's alias tuning.
- [ ] **Step 7:** Pre-fill `ground_truth.yaml` with about 80 entries covering the field categories in spec §7.4. Pre-fill them independently of the pipeline (read the RHP pages directly), and set `verified_by: null` on every entry.
- [ ] **Step 8 (user step):** The user verifies each entry against its page, sets `verified_by`/`verified_at`, and corrects values. This takes about 2–3 hours. Expected: `load_ground_truth(...).scorable()` returns at least 75 entries.
- [ ] **Step 9: Commit** `data: Tonbo public data pack manifest, acquisition log, ground truth`. Commit the PDFs too, or use Git LFS if the total exceeds 100 MB; check the size first.

---

## Plan 1 done when

- `uv run pytest` passes and `uv run ruff check .` is clean.
- `uv run saakshya seed tonbo` registers the whole Tonbo pack and parses/OCRs it, and the RHP section map shows at least 25 of 32 sections.
- `uv run saakshya verify-audit` prints `ok`.
- Ground truth has at least 75 verified entries.
- Next: write Plan 2 in detail (`2026-12-xx-saakshya-plan-2-extraction.md`) using the real section map and the ground-truth field list.
