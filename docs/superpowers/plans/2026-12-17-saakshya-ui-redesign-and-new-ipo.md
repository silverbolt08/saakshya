# Workspace Redesign and New IPO Page Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task (the user chose native execution, no subagents). Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Restyle the React workspace into a bold, consistent product and add a New IPO page that runs the full live pipeline on an uploaded prospectus, with live progress.

**Architecture:** Backend gains a `PipelineJob` table, a runner that calls the existing ingest → extract → analyse → render → score functions in a worker thread, and `/pipeline/*` routes; per-case settings for UI-made cases live in `storage/cases/<slug>/analysis.yaml`. Frontend keeps its stack and every page; a shared visual system (tokens + a few components) is applied page by page, then a `/cases/new` page drives the runner by polling.

**Tech Stack:** FastAPI, SQLAlchemy/SQLite, Python 3.13 (`python -m uv`), React 19 + TypeScript + Vite, Tailwind 4, shadcn/radix, TanStack Query, react-pdf, lucide-react, Vitest + RTL, Playwright.

**Spec:** `docs/superpowers/specs/2026-12-17-saakshya-ui-redesign-and-new-ipo-design.md`

## Global Constraints

- Provenance colours: extracted #2F5EA8, calculated #2E7D32, AI narrative #6A3FA0, exception fill #FFE8B0 / text #8A5A00 (`PROVENANCE` in `frontend/src/lib/provenance.ts`). Palette tokens in `frontend/src/index.css`: ink #0E2A24, saffron #E9A23B, mist #EEF3F0, jade #2F7A64, vermilion #C2473A.
- Mask text exactly `Masked – DCM-only` (en dash). Watermark exactly `SYNTHETIC – FOR PROTOTYPE`.
- The browser computes no money, metric or percentage; bar widths may only be ratios of server integers or the server `utilisation_pct` string (as `Gauge` does today).
- Nothing on screen recommends investing or not.
- Keep the accessible names/roles the existing 77 Vitest tests and `frontend/e2e/demo.ts` use; change a test only when its intent is unchanged, and say so in the commit.
- Every state change goes through `saakshya.audit.append_event`. LLM calls only via `generate_for` (residency fail-closed).
- Amounts as decimal strings / `Decimal`, never floats. DB naive UTC; API `iso_utc`.
- No new npm or Python dependency without asking the user.
- Commits end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branch `saakshya-ui`; merge only when the user says.
- Tests: `cd backend; python -m uv run pytest -q` (SAAKSHYA_STORAGE_DIR unset) + `python -m uv run ruff check . ../scripts`; `cd frontend; npm run lint; npm test -- --run; npm run build`.

## Review Focus

1. A non-PDF or unreadable upload → 422 with nothing written, or a `parse` stage failure with the reader's message; the case never looks finished.
2. A slug that already exists as a case or as a `data/cases/<slug>/` folder (e.g. `tonbo`) → 409, nothing written.
3. The API restarts mid-run → the job shows `interrupted`, and Retry resumes from the stage that was running.
4. Ollama stops answering mid-extraction → `extract` fails with the provider's message; Retry re-runs extraction.
5. A viewer opens `/cases/new` → no form (message "Starting a pipeline needs the run permission"), and the server answers 403 to a direct POST.

---

### Task 1: Case settings outside `data/`, the bank's shared files, CME builder in the package

**Files:**
- Create: `backend/saakshya/case_config.py`, `backend/saakshya/synthetic_cme.py`, `data/bank/investment_policy_scanned.pdf` (copy of `data/cases/tonbo/synthetic/investment_policy_scanned.pdf`), `data/bank/README.md` (one paragraph: synthetic bank files shared by UI-made cases)
- Modify: `backend/saakshya/pipeline/analyse_job.py` (lines ~140, ~183), `backend/saakshya/eval/checks.py` (~488), `backend/saakshya/groundtruth_check.py` (~149), `scripts/make_synthetic_cme.py` (import from the package)
- Test: `backend/tests/test_case_config.py`, `backend/tests/test_synthetic_cme.py`

**Interfaces:**
- Produces: `case_config_path(settings: Settings, slug: str) -> Path` — `data_dir/cases/<slug>/analysis.yaml` if it exists, else `storage_dir/cases/<slug>/analysis.yaml` (returned even if absent, so callers raise as today).
- Produces: `write_case_config(settings, slug, cfg: CaseAnalysisConfig) -> Path` — writes YAML to `storage_dir/cases/<slug>/analysis.yaml`.
- Produces: `saakshya.synthetic_cme.build(issuer_label: str) -> openpyxl.Workbook`, `save_deterministic(wb, out: Path) -> None`, `WATERMARK`, `bank_industries() -> list[str]` (sorted distinct Industry values of the Holdings sheet of `build("x")`).
- Produces: `BANK_POLICY = "bank/investment_policy_scanned.pdf"` (relative to `settings.data_dir`) in `case_config.py`.

- [ ] **Step 1: Write the failing tests**

```python
def test_data_dir_config_wins(settings_tmp):  # data/cases/x/analysis.yaml present
    assert case_config_path(settings_tmp, "x") == settings_tmp.data_dir / "cases/x/analysis.yaml"

def test_storage_config_used_when_no_data_dir(settings_tmp):
    cfg = CaseAnalysisConfig(cme_issuer_label="Acme", bank_industry="Energy", offer_structure="fresh_only")
    p = write_case_config(settings_tmp, "acme", cfg)
    assert p == settings_tmp.storage_dir / "cases/acme/analysis.yaml"
    assert case_config_path(settings_tmp, "acme") == p
    assert load_case_config(p) == cfg

def test_bank_industries_lists_cme_industries():
    assert bank_industries() == ["Consumer", "Defence & Aerospace Electronics", "Energy",
                                 "Financial Services", "Healthcare", "Information Technology"]

def test_build_has_single_issuer_row_and_watermark():
    wb = build("Acme")
    assert wb["Limits"].cell(1, 1).value == "SYNTHETIC – FOR PROTOTYPE"
    assert any(r[0] == "Single issuer (Acme)" for r in wb["Limits"].iter_rows(values_only=True))
```

(Use the existing tmp-settings fixture from `backend/tests/conftest.py`; adapt the fixture name.)

- [ ] **Step 2: Run them, expect ImportError.** `python -m uv run pytest tests/test_case_config.py tests/test_synthetic_cme.py -q`
- [ ] **Step 3: Implement** the two modules (move `limits`, `build`, `save_deterministic`, `WATERMARK` from `scripts/make_synthetic_cme.py` into `saakshya/synthetic_cme.py`; the script keeps its CLI and imports them). Replace the three `data_dir / "cases" / slug / "analysis.yaml"` sites with `case_config_path(settings, slug)`; the analysis fingerprint hashes the resolved path.
- [ ] **Step 4: Run the new tests and the full suite; the replay CME for tonbo/govindah must be byte-identical** (`python ../scripts/make_synthetic_cme.py --issuer-label Tonbo --out <tmp>` then `sha256` equals the committed file's).
- [ ] **Step 5: Commit** `feat(backend): case settings in storage for UI-made cases, bank files shared, CME builder in package`.

---

### Task 2: Extraction progress callback

**Files:**
- Modify: `backend/saakshya/pipeline/extract_job.py` (`run_extraction`), `backend/saakshya/extract/llm_extract.py` (`extract_with_llm`, loop at ~412), `backend/saakshya/extract/gap_hunt.py` (`hunt_gaps`)
- Test: `backend/tests/test_extract_progress.py`

**Interfaces:**
- Produces: `Progress = Callable[[str, int, int], None]` in `saakshya/pipeline/extract_job.py`; called as `progress(phase, done, total)` with phase in `"rules" | "llm" | "gap_hunt" | "build"`.
- Produces: `run_extraction(..., progress: Progress | None = None)`; `extract_with_llm(..., progress=None)` calls it after each field group with `("llm", k, n)`; `hunt_gaps(..., progress=None)` after each item with `("gap_hunt", k, n)`.
- Produces: `class Cancelled(Exception)`; if `progress` raises `Cancelled`, `run_extraction` audits `extraction.run_failed` with detail `"cancelled"` and re-raises.

- [ ] **Step 1: Failing test** with the replay provider on the existing small fixture case used by `tests/test_extract_job.py`:

```python
def test_progress_reports_each_llm_group(...):
    calls = []
    run_extraction(session, settings, slug, "replay", progress=lambda p, d, t: calls.append((p, d, t)))
    llm = [c for c in calls if c[0] == "llm"]
    assert llm and llm[-1][1] == llm[-1][2]          # finished k == n
    assert [c[1] for c in llm] == list(range(1, llm[-1][2] + 1))

def test_cancel_from_progress_stops_and_audits(...):
    def stop(p, d, t):
        if p == "llm": raise Cancelled()
    with pytest.raises(Cancelled):
        run_extraction(session, settings, slug, "replay", progress=stop)
    assert last_event(session).action == "extraction.run_failed"
```

- [ ] **Step 2: Run, expect TypeError (unexpected keyword).**
- [ ] **Step 3: Implement**; with `progress=None` behaviour and output are unchanged.
- [ ] **Step 4: Run the new tests, then `saakshya extract tonbo --provider replay` on a scratch copy: same 117/148 via `saakshya eval extraction tonbo --include-unverified`.**
- [ ] **Step 5: Commit** `feat(extract): progress callback and cancellation`.

---

### Task 3: Pipeline job model and runner

**Files:**
- Modify: `backend/saakshya/models.py` (add `PipelineJob`), `backend/saakshya/eval/scorecard.py` (`discover_cases(settings, *, include_ungolded=False)`; cases without gold score their extraction row as INFO with value `"no answer key"`)
- Create: `backend/saakshya/pipeline/new_ipo.py`
- Test: `backend/tests/test_new_ipo_runner.py`

**Interfaces:**
- Produces model `PipelineJob(__tablename__="pipeline_jobs")`: `id` int pk; `case_slug` str; `provider` str; `bid` str; `status` str in `queued|running|succeeded|failed|cancelled|interrupted`; `stages_json` str (list of `{name, status, started_at, finished_at, detail}`); `cancel_requested` bool; `created_by` str; `created_at`, `updated_at` naive UTC.
- Produces `STAGES = ("register", "parse", "extract", "analyse", "render", "score")` — UI labels: Upload · Read and OCR · Extract and verify · Analyse · Write outputs · Score.
- Produces `NewIpoRequest` (pydantic, `extra="forbid"`): `slug` (`^[a-z0-9-]{3,40}$`), `issuer_name` (1–200), `issue_profile: IssueProfile`, `lifecycle_stage: LifecycleStage = pre_anchor`, `as_of: AwareDatetime`, `offer_structure: OfferStructure`, `bank_industry: str` (must be in `bank_industries()`), `bid: str` (via `parse_bid`, > 0), `provider: Literal["ollama", "gemini"]`.
- Produces `create_job(session, settings, req: NewIpoRequest, rhp_path: Path, actor: str) -> PipelineJob` — checks (409 `JobConflict`): no job `queued|running`; no `Case` with the slug; no `data/cases/<slug>/` folder. Writes the case config (`cme_issuer_label=issuer_name`, `industry_mapping_confirmed_by=None`), copies the RHP to `storage/cases/<slug>/rhp.pdf`, writes `storage/cases/<slug>/cme_summary.xlsx` from `synthetic_cme.build(issuer_name)`. Audits `pipeline.job_created`.
- Produces `run_job(session_factory, settings, job_id: int, provider: LLMProvider | None = None) -> None` — runs stages from the first not-`done` one; per stage audits `pipeline.stage_started` / `pipeline.stage_finished` / `pipeline.stage_failed` (detail = exception message, ≤ 500 chars); stops at the first failure (`status=failed`); checks `cancel_requested` between stages and inside extraction via `Cancelled` (`status=cancelled`). Stages call: `create_case` + `register_document` ×3 (RHP `public`; bank policy and CME `confidential`, `is_synthetic=True`); `run_ingest_job` per document (a document ending `failed` fails the stage with its error); `run_extraction(..., progress=...)` writing `detail` like `"field group 12 of 40"`; `run_analysis(bid=...)`; `render_outputs(provider_name=job.provider)`; `build_scorecard(... discover_cases(include_ungolded=True), determinism=False)` + `write_scorecard`.
- Produces `retry_job(session, job_id, actor) -> PipelineJob` (only from `failed|cancelled|interrupted`; resets that stage to `waiting`, status `queued`) and `request_cancel(session, job_id, actor)`.
- Produces `sweep_interrupted_jobs(session_factory) -> int` — `running|queued` → `interrupted`; the running stage → `failed` with detail `"interrupted by an API restart"`.

- [ ] **Step 1: Failing tests** (fake provider = the replay provider pointed at a recorded small fixture, or a stub `LLMProvider` returning no candidates; a 3-page fixture RHP from `tests/fixtures`):

```python
def test_happy_path_runs_all_stages_in_order(...):
    job = create_job(s, settings, req, rhp, "asha.analyst"); run_job(factory, settings, job.id, provider=stub)
    job = reload(job)
    assert job.status == "succeeded"
    assert [st["name"] for st in stages(job)] == list(STAGES)
    assert all(st["status"] == "done" for st in stages(job))
    assert actions(s, "pipeline.stage_finished") == list(STAGES)
    assert (settings.storage_dir / "eval/scorecard.json").is_file()

def test_second_job_while_running_conflicts(...):            # JobConflict
def test_existing_case_or_data_folder_conflicts(...):         # slug "tonbo" with data/cases/tonbo present → JobConflict, nothing written
def test_failure_stops_and_retry_resumes_from_failed_stage(...):  # provider raises on first call → extract failed; retry → only extract onward re-run
def test_cancel_between_stages_and_inside_extraction(...):
def test_sweep_marks_running_job_interrupted(...):
def test_confidential_docs_never_reach_gemini(...):           # provider named "gemini" stub records prompts; none contains CME/policy text; generate_for raises ResidencyError if attempted
def test_ungolded_case_scorecard_extraction_row_is_info(...):  # value "no answer key"
```

- [ ] **Step 2: Run, expect ImportError.**
- [ ] **Step 3: Implement** `new_ipo.py`; each stage commits its own session work; stage bookkeeping is written with a fresh session so a failing stage's rollback cannot erase it.
- [ ] **Step 4: Run new tests + full suite + ruff.**
- [ ] **Step 5: Commit** `feat(pipeline): New IPO job runner with stages, retry, cancel and restart sweep`.

---

### Task 4: Pipeline API, cases list status, Docker host Ollama

**Files:**
- Create: `backend/saakshya/api/routes_pipeline.py`
- Modify: `backend/saakshya/api/app.py` (router; `sweep_interrupted_jobs` in `_lifespan`), `backend/saakshya/api/routes_cases.py` (`GET /cases` items gain `pipeline: {job_id, status, failed_stage} | null` from the latest job for that slug), `docker-compose.yml` (api: `SAAKSHYA_OLLAMA_HOST: ${SAAKSHYA_OLLAMA_HOST:-http://host.docker.internal:11434}`, `extra_hosts: ["host.docker.internal:host-gateway"]`), `README.md` (one short "New IPO" subsection)
- Test: `backend/tests/test_pipeline_api.py`

**Interfaces (routes):**
- `GET /pipeline/providers` (read) → `[{"name": "ollama", "available": bool, "reason": str|null}, {"name": "gemini", ...}]`. Ollama: `GET {ollama_host}/api/tags` with 2 s timeout and the configured model in the tag list; Gemini: a key is set. Reason strings: `"Ollama is not reachable at <host>"`, `"model <m> is not pulled in Ollama"`, `"GEMINI_API_KEY is not set"`.
- `GET /pipeline/bank-industries` (read) → `{"industries": [...]}`.
- `POST /pipeline/runs` (run; multipart `rhp` file + `meta` JSON of `NewIpoRequest`) → 201 `{job_id, slug}`; 422 (bad meta, non-PDF by magic bytes `%PDF-`, empty file, provider unavailable) with nothing written; 409 on `JobConflict` with its message. Starts `run_job` in a `threading.Thread(daemon=True)`.
- `GET /pipeline/runs/{job_id}` (read) → `{job_id, slug, issuer_name, provider, status, stages, log, created_by, created_at}`; `log` = last 20 audit events of the case plus the job's own events, each `{at, action, detail}`; 404 unknown.
- `POST /pipeline/runs/{job_id}/cancel` and `/retry` (run) → 200 job body; retry starts a new thread; 409 when the state does not allow it.

- [ ] **Step 1: Failing tests:** viewer POST → 403; analyst with an unreachable Ollama (monkeypatched check) → 422 `"Ollama is not reachable"` and no `Case`, no file under `storage/cases`; text file as `rhp` → 422; `slug="tonbo"` → 409; happy path with the runner patched to a no-op → 201 and `GET /pipeline/runs/{id}` returns 6 stages `waiting`; `/cases` shows `pipeline.status`; API startup with a `running` job → `interrupted`.
- [ ] **Step 2: Run, expect 404s.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Full suite + ruff; `docker compose config` parses.**
- [ ] **Step 5: Commit** `feat(api): New IPO pipeline routes, case pipeline status, Docker reaches host Ollama`.

---

### Task 5: Visual system and shell (tokens, components, header, Login, Cases)

**Files:**
- Modify: `frontend/src/index.css` (tokens: `--shadow-card`, radius 12 px, `tabular-nums` utility on `.figure`, `@keyframes evidence-pulse`, `prefers-reduced-motion` guard), `frontend/src/components/StatusBadge.tsx` (pill with dot, same labels/props), `frontend/src/components/SyntheticBanner.tsx`, `frontend/src/pages/CaseLayout.tsx` (header + segmented tabs, same tab names/roles), `frontend/src/pages/LoginPage.tsx` (split screen), `frontend/src/pages/CasesPage.tsx` (case cards + "New IPO" card linking `/cases/new` for users who `can('run')`; pipeline badge `Running · Extract and verify` / `Run failed at <stage>` from `/cases` `pipeline`)
- Create: `frontend/src/components/ui/card-section.tsx` (`SectionCard({title, icon, action, children})`), `frontend/src/components/StatTile.tsx` (`StatTile({value, label, target, status})` — strings only), `frontend/src/components/SegmentBar.tsx` (`SegmentBar({segments: Array<'pass'|'fail'|'na'>, label})`, role `img` with `aria-label`)
- Test: `frontend/src/components/StatTile.test.tsx`, `SegmentBar.test.tsx`, `frontend/src/pages/CasesPage.test.tsx`

- [ ] **Step 1: Failing tests:** `SegmentBar` with `['pass','pass','fail','na','na']` has `aria-label` "2 of 5 gates passed, 1 failed, 2 not applicable"; `StatTile` renders the given strings verbatim; `CasesPage` shows "New IPO" link for an analyst and not for a viewer, and a "Run failed at Extract and verify" badge from mocked `/cases`.
- [ ] **Step 2: Run, expect failures.**
- [ ] **Step 3: Implement**; look: ink header with `Saakshya` + `साक्ष्य` in saffron, serif case title at 22–26 px, saffron 2 px underline on the active tab, mist page, white cards with soft shadow.
- [ ] **Step 4: lint + all Vitest + build; start `npm run dev` against the running API and screenshot Login, Cases, a case header (scratchpad `ui-shots/`).**
- [ ] **Step 5: Commit** `feat(frontend): visual system, header and tabs, login and case cards`.

---

### Task 6: Dashboard as a verdict page

**Files:**
- Modify: `frontend/src/pages/DashboardPage.tsx`, `frontend/src/components/ExceptionList.tsx` (grouped, collapsed groups via `<details>`; same checkboxes/dismiss), `frontend/src/components/Scorecard.tsx` (restyle), `frontend/src/pages/DashboardPage.test.tsx`

**Content (top to bottom):** verdict band (server `conclusion`, `provisional`, reason line; the `Gauge` for rule `IP/EQ/4.3.1` from `usePolicy`, else the first rule with a `utilisation_pct` in server order — no client-side comparison of percentages); proof tiles from scorecard items with ids `gate_calibration`, `working_recalc`, `traceability_quotes`, `extraction_accuracy` (use the items' `value`/`target`/`status` strings; read the real ids from `eval/checks.py`); pipeline strip (stage chips with the summary's timestamps); facts/metrics/documents as stacked bars (`SegmentBar`-style, widths = count / total of server integers); exceptions grouped; scorecard table.

- [ ] **Step 1: Failing tests:** verdict band text "BLOCKED" + "provisional" from mocked summary; four `StatTile`s with values "100.0% (99/99)", "133 formulas, 0 mismatches; …" etc. exactly as mocked; exception group "Missing field (68)" collapsed by default and expands on click; viewer sees the gauge value "Masked – DCM-only".
- [ ] **Step 2–4:** run (fail), implement, run lint/test/build; screenshot against the live API.
- [ ] **Step 5: Commit** `feat(frontend): dashboard as a verdict page`.

---

### Task 7: Fields as the hero screen

**Files:**
- Modify: `frontend/src/pages/FieldsPage.tsx`, `frontend/src/components/GateBreakdown.tsx`, `frontend/src/components/PdfPane.tsx` (saffron highlight box with glow; `evidence-pulse` once per new highlight; scroll so the box is centred), tests beside them

- [ ] **Step 1: Failing tests:** the evidence card shows the value in a `.figure` element with the provenance colour class and the tag; a `SegmentBar` with the fact's five gate results above the detailed list; list rows contain a mini `SegmentBar`; `PdfPane` highlight element has `data-pulse="true"` after a new highlight and the class is not applied when `matchMedia('(prefers-reduced-motion: reduce)')` matches; a "p. 334" chip that scrolls the pane.
- [ ] **Step 2–4:** run, implement, verify (all existing FieldsPage/PdfPane tests stay green); live screenshot with Tonbo `financial.pat` FY2026 selected.
- [ ] **Step 5: Commit** `feat(frontend): fields hero screen with gate bar and pulsing source highlight`.

---

### Task 8: IC Note as a document

**Files:**
- Modify: `frontend/src/pages/NotePage.tsx`, `frontend/src/pages/NotePage.test.tsx`

- [ ] **Step 1: Failing tests:** each numbered section renders inside an `article` with `aria-label` "IC note v<N>"; EXTRACTED/CALCULATED numbers carry an underline in their provenance colour (class name check); AI_NARRATIVE lines have the violet left rule; "[cites under-review: …]" renders as an amber chip; clicking a citation chip opens a side drawer (role `dialog`, name "Source") containing `PdfPane` at that page; Recommendation section reads "For the committee to decide" and is blank.
- [ ] **Step 2–4:** run, implement (A4-proportioned paper, serif body), verify; live screenshot.
- [ ] **Step 5: Commit** `feat(frontend): IC note as a paper document with provenance underlines and source drawer`.

---

### Task 9: Restyle the remaining screens

**Files:** `DocumentsPage.tsx`, `ConflictsPage.tsx`, `MetricsPage.tsx`, `PolicyPage.tsx`, `OutputsPage.tsx`, `AuditPage.tsx`, `components/{Gauge,LineageTree,DiffTable,CommentThread,CorrectionDialog,UploadDialog}.tsx`

- [ ] **Step 1:** No new behaviour; apply `SectionCard`, `StatusBadge`, `.figure`, serif titles. Policy rules as cards with the gauge large on `<=` rules; Outputs versions as a timeline with the workflow card on top; Audit chain result as a large badge.
- [ ] **Step 2:** lint + all Vitest + build; run the Playwright smoke against a fresh Docker stack (`docker compose down -v; docker compose up --build -d`, then `E2E_BASE_URL=http://localhost:8080 npm run e2e`) — 1 passed.
- [ ] **Step 3:** `CAPTURE_DIR=C:/Users/Acer/AppData/Local/Temp/claude/s/650976679484/scratchpad/ui-shots npm run capture` and look at every PNG.
- [ ] **Step 4: Commit** `feat(frontend): restyle documents, conflicts, metrics, policy, outputs and audit`.

---

### Task 10: New IPO page

**Files:**
- Create: `frontend/src/pages/NewIpoPage.tsx`, `frontend/src/pages/PipelineRunPage.tsx`, tests beside them
- Modify: `frontend/src/App.tsx` (routes `/cases/new` and `/runs/:jobId`, both inside `RequireAuth`, `/cases/new` declared before `/cases/:slug`), `frontend/src/lib/queries.ts` (`useProviders`, `useBankIndustries`, `useStartRun` (multipart like `useUploadDocument`), `usePipelineRun(jobId)` with `refetchInterval: 2000` while status is `queued|running`, `useCancelRun`, `useRetryRun`; keys under `qk.pipeline`)

**Behaviour:** form per the spec (drag-and-drop PDF, issuer name, slug auto-suggested from the name — lowercase, non-alphanumerics → `-`, trimmed to 40 — editable, board, lifecycle stage default "Pre anchor", cut-off default now in IST, offer structure, bank industry select with the note "Industry mapping is unconfirmed; the industry-limit rule will need review", bid as text, model radio from `useProviders` with unavailable ones disabled and their reason shown). Start disabled until valid and one provider available. On 201 navigate to `/runs/<job_id>`. Run page: stepper with the six labels, status icon, elapsed (server timestamps formatted; elapsed = now − started_at is time arithmetic, allowed), `detail`, log panel, Cancel while running, Retry when `failed|cancelled|interrupted`, "Open case" when `succeeded`. Errors from the API shown verbatim in `role="alert"`.

- [ ] **Step 1: Failing tests:** viewer sees "Starting a pipeline needs the run permission" and no form; Start disabled with no provider available and the reason visible; slug suggestion "Acme Widgets Ltd" → "acme-widgets-ltd"; invalid bid "abc" blocks Start; submit posts multipart with `meta` JSON whose `bid` is the string "10"; a 409 shows its message in an alert; run page renders six steps from a mocked job, shows "field group 12 of 40" on the running step, shows Retry on `failed` and "Open case" on `succeeded`.
- [ ] **Step 2–4:** run, implement, lint/test/build.
- [ ] **Step 5: Commit** `feat(frontend): New IPO form and live pipeline run page`.

---

### Task 11: Live end-to-end proof, docs, handoff

- [ ] **Step 1:** Ollama up (`ollama list` shows `qwen2.5:7b`). On a scratch storage copy with `SAAKSHYA_DEV=1`, start the API and `npm run dev`; as `asha.analyst` create a New IPO from `data/cases/govindah/public/rhp.pdf` with slug `govindah-live`, SME, fresh issue only, industry Consumer, bid 1, provider ollama. Watch to `succeeded` (run in background; expect 30–60 min). Record each stage's duration.
- [ ] **Step 2:** Open the new case: Fields shows values with highlights; Dashboard shows the verdict and "no answer key"; outputs v1 exists; `saakshya verify-audit --case govindah-live` ok.
- [ ] **Step 3:** Screenshots of the New IPO form, the run page mid-extract and finished, and the new case's Dashboard → `docs/demo-screens/` (new numbered files `15-…` onward); README results/limitations updated with the measured run time; CLAUDE.md Status updated (branch `saakshya-ui`, counts, the new commands/routes, the New IPO limits: one run at a time, no answer key, Docker needs host Ollama).
- [ ] **Step 4:** Full backend + frontend suites, ruff, lint, build, Playwright smoke on a fresh Docker stack.
- [ ] **Step 5: Commit** `docs: New IPO page, redesign screenshots, handoff`; then ask the user before merging to `main`.
