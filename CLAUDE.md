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

## How to run (Windows; uv is not on PATH, so use `python -m uv`)
```
cd backend
python -m uv run pytest -q              # 208 passed, 1 skipped (Hindi OCR) as of 2026-12-10
python -m uv run saakshya groundtruth check tonbo   # Phase 1 configs + gold set
python -m uv run ruff check . ../scripts
python -m uv run saakshya seed tonbo     # needs the public files (see Status)
python -m uv run saakshya verify-audit --case tonbo
python -m uv run saakshya serve          # FastAPI on :8000, /docs
```
Tesseract 5.4 is installed with only eng and osd; `hin` is missing. LibreOffice is not installed. LLM: Ollama locally for dev and the Gemini API for submission, behind a provider switch (later plans).

## Status (update at the end of every session)
- **Plan 1 code is DONE and merged to `main`** (ddc2eea, 2026-12-09). Every task was reviewed, the final review passed, and the fix wave was applied.
- **Plan 1 data steps are IN PROGRESS** (Task 12 Steps 5–8):
  - [x] `public/rhp.pdf` was downloaded from SEBI on 2026-12-09. It is 554 pages and is logged in `data/cases/tonbo/ACQUISITION.md`.
  - [x] `public/snapshots/`: two Chittorgarh Wayback captures, printed to PDF, with sidecars. Both are deliberately inadmissible at post_anchor; the user chose "use as inadmissible".
    - The 14-Oct 23:02 UTC capture is 10.5 h after as_of.
    - The 19-Oct capture has the anchor figures and would be admissible at the `bidding` stage.
    - Method: Wayback `id_` raw HTML, then headless Edge `--print-to-pdf` with scripts disabled. The replayed page errors.
  - [ ] `public/anchor_intimation.pdf`: the BSE/NSE announcement from about 14-Oct-2026. The exchange sites are script-rendered, so the user must fetch it in a browser.
  - [ ] `public/nse_issue_information.pdf` and `public/nse_post_anchor_parameters.pdf`: from NSE, same problem.
  - [ ] `public/price_band_ad_financial_express.pdf` and `public/price_band_ad_jansatta.pdf`: from the newspapers' online print-edition archives, about 10–12 Oct 2026. Not on the company site.
  - [ ] `public/rating_rationale.pdf`: none found at CRISIL, ICRA, CARE or India Ratings. It is optional. The RHP itself (PDF p.75, risk factor 49) says Tonbo's bank facilities are rated BBB+/Stable (long term) and A2 (short term) by Crisil Ratings Limited; the Offer itself is unrated (p.108). Whether a bank-facility rating satisfies IP/EQ/4.2.1, and whether the rationale may be used under its licence, are judgement calls for a person.
  - [ ] Install `hin.traineddata` into Tesseract's tessdata. Ask the user first, because it is a download.
  - [x] Trial section map on the real RHP (throwaway DB): `toc`, offset +5, **30/32 found**, which meets the "at least 25" target. Details are in ACQUISITION.md.
    - `mdna` was missed because the PDF's apostrophe extracts as U+FFFD. Plan 2 must normalise U+FFFD and curly punctuation.
    - `summary_of_offer_document` is genuinely absent from this RHP.
  - [ ] Run `saakshya seed tonbo` once all required files exist (the full seed refuses while any are missing).
  - [ ] Pre-fill about 80 `ground_truth.yaml` entries straight from the RHP pages, with `verified_by: null`. The user then verifies them, which takes about 2–3 hours; at least 75 must be scorable.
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
  - Work is on branch `saakshya-phase-1`, which is not merged.
- **Phase 1 (Ground truth): CODE DONE 2026-12-10** on branch `saakshya-phase-1`. It is not merged; merge only when the user says so.
  - **Done:** all five tasks reviewed, the final whole-branch review run, and its fix wave applied and verified. 208 tests pass, 1 skipped.
  - **`config/field_catalog.yaml`:** 108 fields, loaded by `saakshya/catalog.py`.
  - **Gates:** `saakshya/verify/gates.py` holds gates 1–2. They are exact, with no fuzzy match on numbers. They are hardened against cut-number, sign, dash, footnote, letter-glued and hyphenation false passes, and Phase 2 reuses them.
  - **Gold set:** `data/cases/tonbo/ground_truth.yaml` has 148 entries: 135 found (all PASS gates 1–2), 8 `not_applicable` (pure Offer for Sale: objects, fresh issue, minimum subscription) and 5 `missing`. **None is verified yet.**
  - **Policy rules:** `config/policy_rules.yaml` covers IP/EQ/4.2.1–4.2.5, 4.3.1, the limits 4.4.1 (₹25 Cr issuer), 4.4.2 (₹300 Cr annual) and 4.4.3 (₹1,000 Cr equity CME), and 5.1.1 stop-loss. Every clause_text must be a whole paragraph of the policy markdown, and the sign-off is null.
  - **`config/output_map.yaml`:** 7 Working tabs and 10 IC Note sections. Recommendation is text-only. Refs are `field:`/`metric:`/`rule:`/`cme:`/`proposal:`/`text:`.
  - **Check command:** `saakshya groundtruth check tonbo` validates all four files and prints "Metrics to define in Phase 3". Exit codes: 0 ok, 1 FAIL or config error, 2 input error.
  - **Rating finding:** Tonbo's bank facilities are rated BBB+/Stable by Crisil (RHP p.75), and the Offer itself is unrated. IP/EQ/4.2.1 carries this as a judgement call.
  - **Deferred to Phase 2:**
    - a period-completeness check;
    - FY2024 total borrowings, which conflict on RHP p.396 (956.26 vs 963.58);
    - coverage counts doc-missing rows.
- **User to-do:**
  1. Hand-verify the gold set with `data/cases/tonbo/GROUND_TRUTH_NOTES.md`. Check the row and the period column by eye, because the check cannot. At least 75 entries must be verified.
  2. Sign off the policy rules, or leave them unsigned for the prototype.
  3. Fetch the anchor, NSE and price-band files in a browser. The price band, issue size, market cap and P/E fields stay out of the gold set until the price-band ad arrives.
- **Next:** write the Phase 2 plan (Read and verify).
  - Its first task fixes the parked residual: `build_section_map` holds a stale SQLite read snapshot while it computes. Commit after loading the pages, or retry on error 517. The same task normalises U+FFFD, which is what made the MD&A section get missed.
  - Phase 2 needs a second OCR engine (spec §0 A4). Ask the user before downloading it.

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
- **Commits** end with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Work on a branch and merge to `main` only when the user says so.

## Working style the user chose
- Subagent-driven execution (superpowers:subagent-driven-development): an implementer per task, a review after each, and a final whole-branch review on the most capable model.
- Ask before every download or any other outward action.
- The user is an IIITD student, strong in agentic AI, RAG, LangGraph, FastAPI and React, with no finance background. Explain finance terms briefly.
