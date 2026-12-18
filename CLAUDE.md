# Saakshya — project handoff (keep this file current)

Solo entry for an AU Bank hackathon, Use Case 2: "AI-Powered IPO Note and Investment Working Automation".
The reference case is Tonbo Imaging India Ltd. Judged on the demo plus code/repo review. Problem PDF: `UC2_IPO_Note_and_Investment_Working_Automation23bab5d.pdf`.
Product: **Saakshya** (साक्ष्य, "evidence"), tagline "Every number in the IC note carries its evidence." The LLM only reads and writes; every number is deterministic and every fact cites a page.

## Key documents (read these first in a new session)
- Spec (authority): `docs/specs/2026-12-09-saakshya-design.md`
- Spec §0 (2026-12-10) holds the binding amendments from the submitted idea deck `pitch/Saakshya_Idea_Deck.pptx`, which the user wrote. It overrides the later spec sections.
- Roadmap, four phases (Ground truth → Read and verify → Compute and draft → Review and prove): `docs/superpowers/plans/2026-12-09-saakshya-roadmap.md`
- Foundation plan (done): `docs/superpowers/plans/2026-12-09-saakshya-plan-1-foundation.md`. Its ledger is `.superpowers/sdd/2026-12-09-pramaan-plan-1-foundation/progress.md` (gitignored; the folder keeps its old name).
- Phase 1 plan: `docs/superpowers/plans/2026-12-10-saakshya-phase-1-ground-truth.md`. Its ledger is `.superpowers/sdd/2026-12-10-saakshya-phase-1-ground-truth/progress.md`.
- Phase 4 plan: `docs/superpowers/plans/2026-12-11-saakshya-phase-4-review-and-prove.md`. Its ledger is `.superpowers/sdd/2026-12-11-saakshya-phase-4-review-and-prove/progress.md`.
- Judge-facing docs: `README.md`, `docs/architecture.md`, `docs/demo-script.md` (+ `docs/demo-screens/`), `docs/adr/0001–0006`, `docs/bakeoff.md`. Build rulings: `docs/phase3-rulings.md`, `docs/phase4-rulings.md`.

## How to run (Windows; uv is not on PATH, so use `python -m uv`)
```
cd backend
python -m uv run pytest -q              # 1341 passed, 1 skipped (Hindi OCR) as of 2026-12-18 (run with SAAKSHYA_STORAGE_DIR unset)
python -m uv run saakshya extract tonbo --provider replay   # offline replay of the recorded qwen2.5:7b run (~7 s)
python -m uv run saakshya eval extraction tonbo --include-unverified   # score vs gold (gold unverified)
python -m uv run saakshya groundtruth check tonbo   # Phase 1 configs + gold set
python -m uv run ruff check . ../scripts
python -m uv run saakshya seed tonbo     # needs the public files (see Status)
python -m uv run saakshya verify-audit --case tonbo
python -m uv run saakshya serve          # FastAPI on :8000, /docs; needs SAAKSHYA_DEV=1 or SAAKSHYA_JWT_SECRET (≥ 32 bytes)
python -m uv run saakshya users sync     # demo users from config/users.yaml (password <firstname>-demo-pass)
python -m uv run saakshya eval all       # rubric scorecard for every seeded case → storage/eval/scorecard.{json,md}; --no-determinism is faster
```
Frontend (from `frontend/`): `npm run lint`, `npm test -- --run` (111 tests), `npm run build`, `npm run dev` (:5173, proxies /api → :8000). Playwright: `E2E_BASE_URL=http://localhost:8080 npm run e2e` (smoke; required variable; it WRITES to that stack) and `CAPTURE_DIR=… E2E_BASE_URL=… npm run capture` (numbered PNGs).
Whole stack: `docker compose up --build` → http://localhost:8080 (seeds both cases from replay on first start, healthy ≈ 209 s with warm caches; reset with `docker compose down -v`). A blank `SAAKSHYA_JWT_SECRET` makes the entrypoint generate a random secret into the volume. `scripts/demo.ps1` (wait + print logins; `-E2E` runs the smoke), `scripts/ci.ps1` (ruff + pytest + npm ci/lint/test/build; same as `.github/workflows/ci.yml`).
Tesseract 5.4: Program Files tessdata (not writable) has eng+osd; eng, osd and hin are in C:/Users/Acer/AppData/Local/saakshya/tessdata, used via `SAAKSHYA_TESSDATA_DIR` (set it when seeding). Second OCR engine: rapidocr-onnxruntime (pip). LibreOffice is not installed.
LLM: Ollama 0.40 installed (`%LOCALAPPDATA%/Programs/Ollama/ollama.exe`, model qwen2.5:7b, ~60 s cold start, full live extract ≈ 28 min). Gemini via `GEMINI_API_KEY` in env or `backend/.env` (gitignored) — **not configured yet**. Providers: `--provider ollama|gemini|replay|none`; `--record` writes replay fixtures to data/replay/ (public docs only; private → data/replay_private, gitignored).

## Status (update at the end of every session)
- **Plan 1 code is DONE and merged to `main`** (ddc2eea, 2026-12-09). Every task was reviewed, the final review passed, and the fix wave was applied.
- **Plan 1 data steps are IN PROGRESS** (Task 12 Steps 5–8):
  - [x] `public/rhp.pdf` was downloaded from SEBI on 2026-12-09. It is 554 pages and is logged in `data/cases/tonbo/ACQUISITION.md`.
  - [x] `public/snapshots/`: two Chittorgarh Wayback captures, printed to PDF, with sidecars. Both are deliberately inadmissible at post_anchor; the user chose "use as inadmissible".
    - The 14-Oct 23:02 UTC capture is 10.5 h after as_of.
    - The 19-Oct capture has the anchor figures and would be admissible at the `bidding` stage.
    - Method: Wayback `id_` raw HTML, then headless Edge `--print-to-pdf` with scripts disabled. The replayed page errors.
  - [x] `public/anchor_intimation.pdf` (BSE anchor allocation letter, 14-Oct-2026), fetched 2026-12-18 in the in-app browser.
  - [x] `public/nse_issue_information.pdf` and `public/nse_post_anchor_parameters.pdf` (NSE PRE/POSTANCHOR_PARAMETERS_TONBO.pdf), fetched 2026-12-18.
  - [x] `public/price_band_ad_financial_express.pdf` and `public/price_band_ad_jansatta.pdf` (from NSE's RATIOS_TONBO.zip, 12-Oct-2026, image-only scans read by OCR), fetched 2026-12-18. Sources and hashes in ACQUISITION.md.
  - [ ] `public/rating_rationale.pdf`: none found at CRISIL, ICRA, CARE or India Ratings. It is optional. The RHP itself (PDF p.75, risk factor 49) says Tonbo's bank facilities are rated BBB+/Stable (long term) and A2 (short term) by Crisil Ratings Limited; the Offer itself is unrated (p.108). Whether a bank-facility rating satisfies IP/EQ/4.2.1, and whether the rationale may be used under its licence, are judgement calls for a person.
  - [x] `hin.traineddata` installed 2026-12-10 (user approved) into the user tessdata folder above.
  - [x] Trial section map on the real RHP (throwaway DB): `toc`, offset +5, **30/32 found**, which meets the "at least 25" target. Details are in ACQUISITION.md.
    - `mdna` was missed because the PDF's apostrophe extracts as U+FFFD. Plan 2 must normalise U+FFFD and curly punctuation.
    - `summary_of_offer_document` is genuinely absent from this RHP.
  - [x] `saakshya seed tonbo` (full) registers 10 documents; only the optional rating rationale is missing.
  - [x] Gold set pre-filled (148 entries) and verified by the user on 2026-12-18.
- **Idea deck:**
  - The submitted deck is `pitch/Saakshya_Idea_Deck.pptx`, 12 slides. The user made it, and it is now the roadmap.
  - `pitch/Pramaan_Idea_Deck.pptx` and `pitch/build_deck.js` are the earlier 10-slide draft, kept for reference. Its visual direction is in `pitch/VISUAL_DIRECTION.md`.
  - Rebuild from `pitch/build_deck.js`:
    1. `cd pitch && npm install`.
    2. From the repo root, run `node pitch/build_deck.js` with these variables set:
       - `NODE_PATH=C:/AU_Hackathon/pitch/node_modules`
       - `PPTX_SKILL_DIR=<the pptx skill folder>`, needed for `apply_theme.js`.
  - Draft QA renders came from PowerPoint COM export, because LibreOffice is not installed. The skill's `validate.py` cannot load its schemas here (path too long), so ignore its errors.
- **2026-12-10: renamed to Saakshya.**
  - The package is `backend/saakshya`, the CLI is `saakshya`, the env prefix is `SAAKSHYA_` and the DB is `storage/saakshya.db`. Delete any old `storage/` and re-seed.
  - The rename landed on `main` with the Phase 1 merge.
- **Phase 1 (Ground truth): DONE and merged to `main` 2026-12-10** (merge a301f38; the branch `saakshya-phase-1` is kept).
  - **Done:** all five tasks reviewed, the final whole-branch review run, and its fix wave applied and verified. 208 tests pass, 1 skipped.
  - **`config/field_catalog.yaml`:** 108 fields, loaded by `saakshya/catalog.py`.
  - **Gates:** `saakshya/verify/gates.py` holds gates 1–2. They are exact, with no fuzzy match on numbers. They are hardened against cut-number, sign, dash, footnote, letter-glued and hyphenation false passes, and Phase 2 reuses them.
  - **Gold set:** `data/cases/tonbo/ground_truth.yaml` has 148 entries: 135 found (all PASS gates 1–2), 8 `not_applicable` (pure Offer for Sale: objects, fresh issue, minimum subscription) and 5 `missing`. **None is verified yet.**
  - **Policy rules:** `config/policy_rules.yaml` covers IP/EQ/4.2.1–4.2.5, 4.3.1, the limits 4.4.1 (₹25 Cr issuer), 4.4.2 (₹300 Cr annual) and 4.4.3 (₹1,000 Cr equity CME), and 5.1.1 stop-loss. Every clause_text must be a whole paragraph of the policy markdown, and the sign-off is null.
  - **`config/output_map.yaml`:** 7 Working tabs and 10 IC Note sections. Recommendation is text-only. Refs are `field:`/`metric:`/`rule:`/`cme:`/`proposal:`/`text:`.
  - **Check command:** `saakshya groundtruth check tonbo` validates all four files and prints "Metrics: 32 defined" (resolves output_map metric refs against config/metrics.yaml). Exit codes: 0 ok, 1 FAIL or config error, 2 input error.
  - **Rating finding:** Tonbo's bank facilities are rated BBB+/Stable by Crisil (RHP p.75), and the Offer itself is unrated. IP/EQ/4.2.1 carries this as a judgement call.
  - **Deferred to Phase 2:**
    - a period-completeness check;
    - FY2024 total borrowings, which conflict on RHP p.396 (956.26 vs 963.58);
    - coverage counts doc-missing rows.
- **User to-do:** consolidated in the Phase 4 entry below.
- **Phase 2 (Read and verify): DONE and merged to `main` 2026-12-11** (merge eb02256; the branch `saakshya-phase-2` is kept). Plan `docs/superpowers/plans/2026-12-10-saakshya-phase-2-read-and-verify.md`; ledger `.superpowers/sdd/2026-12-10-saakshya-phase-2-read-and-verify/progress.md`.
  - **Built:** parse fixes (31/32 sections, mdna found); RapidOCR second engine; BM25 index over every page + `route_pages` → `RouteResult(pages, missing_sections)`; LLM layer `saakshya/llm` — always call `generate_for(provider, documents, …)` (fail-closed residency: only public docs to a non-local model); rule extractors + table geometry `saakshya/extract/{tables,rules}.py`; LLM extractor; gates 3–5 + scoring `saakshya/verify/{gates_345,score}.py`; gap hunt, quote re-anchoring, `saakshya extract`; `saakshya eval extraction`; `docs/bakeoff.md`.
  - **Results (UNVERIFIED gold, n=148):** rules only 111 correct / 0 wrong; rules + qwen2.5:7b 118 correct, 0 usable-wrong, 8 review-wrong, 22 missed (docs/bakeoff.md, per run id). The first live run had 2 usable-wrong text values (label copied into the value) → fixed by a gate-3 text rule. After the final-review fix wave (date row check, stricter table end) the replay gives 116 correct, 0 usable-wrong, 8 review-wrong, 24 missed; 95 usable / 18 review / 75 missing. Lost recall: incorporation_date (quote 237 chars > 200 cap) and ROCE p.417 (values outside column spans) — easy Phase 3 wins.
  - **Key rulings:** gate 5 counts agreement only from a different extractor AND a different (document, page); a model's row_label counts only if on the cited page and never binds pre/post; pre/post-issue fields need their own qualifier in the quote; Standalone columns accepted only beside Consolidated ones and tagged `basis="standalone"` (Phase 3: flag NON_COMPARABLE_PERIOD); text values compared to gold with `same_text_value` (punctuation-insensitive).
  - **Phase 3 must know:** "latest run" = latest run_id with an `extraction.run_finished` audit event; FieldValue rows are rebuilt per run (key overrides by run/field/period, not id); the 7B model loops on ~1 in 6 calls and misreads scale; THE OFFER prompts change whenever catalog aliases change (re-record).
- **Phase 2 final review (opus) open items for Phase 3:** (1) `FieldValue.basis` is NULL for consolidated columns without their own heading — NULL means unknown; build a case-level period→basis map before any cross-period growth check (first Phase 3 task); (2) admissibility is not applied: values from post-as_of snapshots can be usable; (3) gate 5 n/a = unconfirmed, not confirmed; (4) a field routed to a confidential doc makes Gemini runs abort (ResidencyError) — needs a local provider or per-group skip.
- **Phase 3 (Compute and draft): DONE and merged to `main` 2026-12-11** (branch `saakshya-phase-3` kept). Plan `docs/superpowers/plans/2026-12-11-saakshya-phase-3-compute-and-draft.md`. **Every ruling and parked item is in `docs/phase3-rulings.md` — read it.**
  - **Pipeline:** `saakshya extract tonbo --provider replay` → `saakshya analyse tonbo --bid 10` → `saakshya whatif tonbo --bid 15` → `saakshya render tonbo --provider replay` → `saakshya verify-audit --case tonbo`. API: `POST /cases/{slug}/what-if`.
  - **Modules:** `saakshya/analyse/` (admissibility, facts, materiality/conflicts, dsl, metrics [32 in config/metrics.yaml], cme, policy, exceptions); `saakshya/pipeline/{analyse_job,render_job}.py`; `saakshya/render/` (working + recalc via pycel, narrative + critic, note docx/pdf, reports, style). Outputs go to `storage/outputs/<slug>/v<N>/` (append-only `OutputVersion`; never overwritten; recalc mismatch refuses).
  - **Tonbo results (bid 10):** 4.3.1 PASS near-limit (38+10=48 ≤ 50, headroom 2); bid 15 → FAIL (53). 4.2.3 PASS (sign test; basis mix + Q1FY2027 interim loss −17.74 Cr as reasons). 4.2.1/4.2.2/4.2.4/4.2.5 MANUAL_REVIEW (rating text unparsed, price band and promoter post-issue holding missing). 5.1.1 CONDITIONAL. Conclusion BLOCKED (provisional, rules unsigned). 30 hard-block exceptions. Working recalc 133 formulas, 0 mismatches; Excel (COM) opens it with 0 errors.
  - **Narrative (qwen2.5:7b, replay fixtures in data/replay/ollama):** ok for Executive Summary and Strengths only (5 sentences, all checked true); Compliance Status is deterministic; 6 sections fall back to "AI narrative unavailable – reviewer to draft." The critic is strict by design (placeholders only, no direction/causal/evaluative claims unless verified). **Any prompt or critic change that alters retry prompts needs a re-record (~25 min Ollama).** Gemini would likely do better (RHP is public) once `GEMINI_API_KEY` is set.
  - **Extraction unchanged:** replay 117/148 correct, usable-wrong 0 (99 usable / 15 review / 75 missing).
- **Phase 4 (Review and prove): DONE and merged to `main` 2026-12-17** (branch `saakshya-phase-4` kept). Final step done natively (no subagents, at the user's request): Docker hardening (non-root api user uid 10001, clean re-seed after an interrupted first start, nginx security headers, uv pinned 0.13.13); stack rebuilt, Playwright smoke passed against it, `scripts/ci.ps1` exit 0. An old volume from a root-run stack needs `docker compose down -v` once. Plan and ledger in Key documents. **Every ruling and parked item is in `docs/phase4-rulings.md` — read it.**
  - **Tests:** backend 1250 passed, 1 skipped; frontend 77 (Vitest); Playwright smoke 1 passed against the Docker stack. `scripts/ci.ps1` exits 0.
  - **Backend added:** `auth.py` (scrypt + HS256 JWT, 4 roles, `require()`), `access.py` (tiers public/internal/dcm_only, masking `Masked – DCM-only`, masked output pack), `review.py` + `analyse/overrides.py` (append-only overrides, comments, dismissals), `workflow.py` (draft → in_review → approved / changes_requested; server-side maker-checker, 409), `diff.py`, `eval/{checks,scorecard}.py`, `extract/rating.py`; routes `api/routes_{auth,workspace,review,outputs,eval}.py`; `config/users.yaml` (5 fictional users), `config/eval.yaml`.
  - **Frontend:** `frontend/` (React + TS + Vite + Tailwind + TanStack Query + react-pdf with range loading): Dashboard (scorecard, exceptions), Documents, Fields (gates + PDF highlight + correction), Conflicts, Metrics (lineage), Policy (gauges + what-if), IC Note (click-to-source), Outputs (regenerate, workflow, diff, downloads), Audit (verify, export). Computes no numbers.
  - **Second case `govindah`** (Govindah Nutrition, BSE SME, 432 pp, fresh issue only, ₹ lakhs): gold 59 entries (UNVERIFIED); replay 20/59 correct (23 before fix round 2, see docs/bakeoff.md), usable-wrong 0, 4 review-wrong, 35 missed. Low recall: a bare-date stub column breaks SME row parsing (parked: column model shared with gate 3). Policy BLOCKED (bid ₹1 Cr). Section map 31/32.
  - **Scorecard (`saakshya eval all`):** tonbo 12 pass / 1 info / 0 fail; govindah 11 pass / 2 info / 0 fail. Extraction rows are INFO while gold is unverified (tonbo 117/148 = 79.1%, govindah 20/59 = 33.9%). Recalc 0 mismatches in both tiers; traceability 100%; determinism identical.
  - **Tonbo now:** rating.rating MISSING (4.2.1 MANUAL_REVIEW "no rating"); 26 hard blocks (was 30: not-applicable OFS fields no longer block). Utilisation at bid 10: 4.3.1 96.00%, 4.4.1 40.00, 4.4.2 74.00, 4.4.3 75.20.
  - **Demo (R15):** meera.approver corrects, regenerates, submits; her approval gets 409 (maker-checker); kabir.approver approves; nina.viewer sees masks. No real CONFLICT exists in either case — never fabricate one. Present the correction as `risk.top_customer_concentration` FY2026 98.17 → 77.83 (RHP p.29); see `docs/demo-script.md`.
- **UI redesign + New IPO page: DONE on branch `saakshya-ui` (2026-12-18), NOT merged to `main`** (merge only when the user says). Built natively (no subagents). Spec `docs/superpowers/specs/2026-12-17-saakshya-ui-redesign-and-new-ipo-design.md`, plan `docs/superpowers/plans/2026-12-17-saakshya-ui-redesign-and-new-ipo.md`, ledger `.superpowers/sdd/2026-12-17-saakshya-ui-redesign-and-new-ipo/progress.md` (rulings + deferred minors; final review was a self-review).
  - **Look:** ink #0E2A24 / saffron #E9A23B / mist palette, Cambria headings, saffron "evidence marker"; Dashboard is a verdict page; Fields has a gate bar and pulsing PDF highlight; IC note is a paper document with provenance underlines and a Source drawer (dialog). The browser still computes no amounts.
  - **New IPO:** `/cases/new` (form; needs `run`) and `/runs/:jobId` (live stepper, log, Cancel/Retry/Open case). Backend `saakshya/pipeline/new_ipo.py` (PipelineJob, one run at a time on a daemon thread, stages register→parse→extract→analyse→render→score, interrupted jobs swept at startup) and `api/routes_pipeline.py` (`GET /pipeline/providers`, `GET /pipeline/bank-industries`, `GET/POST /pipeline/runs`, `GET /pipeline/runs/{id}`, `POST …/cancel`, `POST …/retry`). Case files go to `storage/cases/<slug>/` with the synthetic bank policy and a generated CME. Docker reaches host Ollama via `SAAKSHYA_OLLAMA_HOST` (default host.docker.internal:11434).
  - **Live proof:** Govindah RHP as `govindah-live` with qwen2.5:7b (scratch storage) succeeded in ~60 min (extract 50 min 55 s, render 6 min 36 s); 4 usable / 30 review / 147 missing; verify-audit ok (35 events). Screens `docs/demo-screens/15–19`.
  - **Limits:** one run at a time (409 otherwise); a new case has no answer key ("no answer key" rows); industry mapping unconfirmed → industry-limit rule needs review; Ollama must be running on the host (it is not auto-started).
  - **Add from a link (2026-12-18):** `POST /cases/{id}/documents/fetch` + `saakshya/ingest/fetch.py` + `config/fetch_allowlist.yaml`; Documents page button "Add from a link". https only, allowlisted host (or subdomain), every resolved address public, ≤3 redirects each re-checked, 30 s, 100 MB, body must be a PDF; audit event `document.fetched`. `retrieved_at` only for market snapshots; primary documents need `doc_date`. Design: `docs/superpowers/specs/2026-12-18-saakshya-fetch-by-url-design.md`. Tests mock DNS and HTTP (no real network). **Real fetches tried 2026-12-18 (scratch storage):** SEBI works (Anjali LabTech and Mehta Hitech abridged prospectuses, parsed, admissible, chain ok); BSE → 403 and NSE archive → ReadTimeout (bot protection; we do not spoof a browser). Abridged prospectuses show the price band as [●].
  - **Start from a link (2026-12-18):** `POST /pipeline/runs` takes the `rhp` file OR an `rhp_url` form field (exactly one; 422 "either"); the link is fetched under the same allowlist guardrails, kept as `storage/cases/<slug>/rhp_source.json` and in the `pipeline.job_created` audit event, and the registered RHP's `source_url` is the final URL. New IPO form has a "…or a link to it" field.
  - **Run page:** finished stages say what they produced ("3 documents read, 610 pages", "16 usable, 49 to review, 124 missing", "policy conclusion at ₹ 10 crore: BLOCKED", "scorecard: P pass, I info, F fail"); the log keeps the newest event in view.
  - **Fixed minors:** two starts at once → one job + 409 (was a 500 "database is locked"); a slug with any earlier pipeline job is refused (retry it instead); failure details keep only file names of server paths; BID_PATTERN lives in `lib/format.ts`.
  - **Second live run:** Mehta Hitech RHP (SEBI, 610 pp, 1 Dec 2026) as `mehta-hitech-live` (scratch storage, qwen2.5:7b): succeeded in 53 min 46 s (extract 48 min 46 s, render 2 min 37 s); 16 usable / 49 review / 124 missing; EBITDA FY2026 ₹19.893 Cr checked against RHP p.220; verify-audit ok (35 events).
  - **Rule-reading fixes from that run:** `clean_label` strips list markers ("I. ", "IX. ", "(a) "); `unit_scale` ignores a face-value / per-share parenthetical; catalog `row_labels` (rule extractors + gate 3 only, never prompts or routing — guarded by a test) add "Profit for the period/year" etc. Mehta rule-found fields 2 → 11. Tonbo replay unchanged (117/148). Govindah: the unit fix changes some page headers the model sees, so its changed prompts were re-recorded with qwen2.5:7b (record mode only calls the model on a miss); replay 23 → 20/59 (RoNW ×3 lost, usable-wrong 0) — honest variance, documented in docs/bakeoff.md fix round 2.
  - **Tests:** backend 1336 passed, 1 skipped; frontend 111 (Vitest); Playwright smoke 1 passed on a fresh Docker stack (2026-12-18, after fix round 2; stack scorecard tonbo 11 pass / 1 info, govindah 10 pass / 2 info, 0 fail).
- **Verified gold, signed policy, Tonbo documents (2026-12-18, commit d480247 on `saakshya-ui`):**
  - The user verified both answer keys (every entry `verified_by: silverbolt08`, `verified_at: 2026-12-18`) and signed off `config/policy_rules.yaml`; conclusions are no longer "provisional". Tests pin the signed/verified state (an unsigned copy still gives provisional).
  - The user ruled that viewers see comments and override reasons as written; masks apply to DCM-only values (`docs/phase4-rulings.md`).
  - Tonbo's five missing public files were fetched in the in-app browser (BSE anchor letter; NSE pre/post-anchor security parameters; FE and Jansatta price-band ads from NSE's RATIOS_TONBO.zip). Hashes and URLs in `data/cases/tonbo/ACQUISITION.md`; manifest has their doc_date/source_url.
  - Parser: `looks_scanned` in `saakshya/parse/pdf.py` also treats a text layer that is mostly control/private-use characters (glyph codes, as in the ads) as scanned, so it is OCR'd.
  - Rule `price_range` (exchange filing or price-band ad only, never the RHP): Tonbo band ₹665–700 usable → IP/EQ/4.2.2 PASS (market cap 4,009.75 ≥ 2,000) and 4.2.5 PASS (0.25%). 4.2.1 (no rating) and 4.2.4 (promoter post-issue holding not read) stay MANUAL_REVIEW; conclusion BLOCKED.
  - Prompts label documents by their number within the case (`_case_numbers` in `extract/llm_extract.py`), and answers map back (`cited_as` keeps the number written). Recordings no longer depend on seed order. Tonbo's ids were already 1–10 (fixtures unchanged); Govindah re-recorded in full (74 min).
  - Residency check (b) compares CME numbers only with answers of INR_crore fields (Tonbo's 38 anchor investors = synthetic CME holding 38). Viewer-mask test sweep skips ISO timestamps (microseconds made it flaky).
  - **Results (replay, verified gold):** Tonbo 116/148 (78.4%), usable-wrong 0, usable 101 / review 13 / missing 75; Govindah 22/59 (37.3%), usable-wrong 0. Scorecard: tonbo 12 pass / 1 fail (extraction); govindah 10 pass / 1 info / 2 fail (extraction; completeness 8/9 — every Risks line rests on a value under review). Docker stack (no determinism row) matches; `eval all` exits 1 and the entrypoint tolerates it.
  - No real cross-document CONFLICT even with the new documents. Demo correction (`risk.top_customer_concentration` FY2026 98.17, review) unchanged.
  - Old Govindah recordings keyed on database ids remain in `data/replay/ollama/` (never matched; public pages only).
  - **Tests:** backend 1341 passed, 1 skipped; frontend 111; Playwright smoke 1 passed on a fresh Docker stack (2026-12-18).
- **2026-12-18: merged and published.** `saakshya-ui` fast-forwarded into `main` (b6446d0) at the user's request; public GitHub repo https://github.com/silverbolt08/saakshya (remote `origin`) holds `main` and every phase branch. `storage.old-pre-phase3/` (old local DB, untracked) was not uploaded.
- **User to-do (current, consolidated):**
  1. Record the backup demo video by following `docs/demo-script.md` on a fresh stack (the PNGs in `docs/demo-screens/` are the fallback; screens predate the signed policy and new Tonbo documents). The user will do this when everything else is done.
  2. Optional, also deferred by the user: put `GEMINI_API_KEY=...` in `backend/.env` for the Gemini bake-off row and likely better narrative.
  3. The real repo `storage/` is on an old schema (predates the Phase 3–4 tables): delete it and re-seed (`saakshya users sync`, then seed/extract/analyse/render per case), or just use Docker.

## Conventions (binding)
- **Field and value formats:**
  - Field IDs look like `<category>.<snake_name>`.
  - Periods are `FY2026`, `Q1FY2027` or null.
  - Units are `saakshya.domain.Unit` (INR_crore, INR_per_share, shares, percent, ratio, count, date, text).
  - Amounts are decimal strings or `Decimal`, never floats.
  - PDF pages are 1-based. `Page.words_json` is in PDF points with a top-left origin.
- **State and time:**
  - Every state change goes through `saakshya.audit.append_event`, a hash chain checked by `verify_chain`.
  - The DB stores naive UTC. The API outputs UTC-aware ISO (`iso_utc`). Inputs must be timezone-aware.
- **Storage:** paths in the DB are relative to `settings.storage_dir`. Cite by `(document_id, page_no)`, never by `Page.id`, because a re-parse replaces page rows.
- **Source hierarchy:** `config/source_hierarchy.yaml` is the single source of truth: rhp 1, exchange filings, price-band ads and ratings 2, anchor 3, policy and CME 4, snapshots 5, previous notes 6, templates never.
- **Synthetic data:** it is fictional, names no real bank, and is watermarked "SYNTHETIC – FOR PROTOTYPE" on every page or sheet.
  - The CME xlsx header is on row 2; row 1 is the watermark.
  - Demo moment: proposing ₹15 Cr makes IP/EQ/4.3.1 FAIL (38 + 15 > 50); ₹10 Cr makes it PASS with ₹2 Cr headroom.
- **Schema changes:** there are no migrations. Delete `storage/` and re-seed.
- **Commits** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on a branch and merge to `main` only when the user says so; push to `origin` only when the user asks.

## Working style the user chose
- **From 2026-12-17: do NOT use subagent-driven development.** The user asked for work to be done directly in the session (no implementer/reviewer subagents). Phases 1–4 were built subagent-driven; their ledgers are under `.superpowers/sdd/`.
- Ask before every download or any other outward action.
- The user is an IIITD student, strong in agentic AI, RAG, LangGraph, FastAPI and React, with no finance background. Explain finance terms briefly.
