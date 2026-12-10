# Saakshya — project handoff (keep this file current)

Solo entry for an AU Bank hackathon, Use Case 2: "AI-Powered IPO Note and Investment Working Automation".
The reference case is Tonbo Imaging India Ltd. Judged on the demo plus code/repo review. Problem PDF: `UC2_IPO_Note_and_Investment_Working_Automation23bab5d.pdf`.
Product: **Saakshya** (साक्ष्य, "evidence"), tagline "Every number in the IC note carries its evidence." The LLM only reads and writes; every number is deterministic and every fact cites a page.

## Key documents (read these first in a new session)
- Spec (authority): `docs/specs/2026-12-09-saakshya-design.md`
- Roadmap, Plans 1–7, with a schedule of about 16 days: `docs/superpowers/plans/2026-12-09-saakshya-roadmap.md`
- Plan 1 (Foundation): `docs/superpowers/plans/2026-12-09-saakshya-plan-1-foundation.md`
- Plan 1 execution ledger, with rulings and deferred minors (gitignored scratch): `.superpowers/sdd/2026-12-09-saakshya-plan-1-foundation/progress.md`

## How to run (Windows; uv is not on PATH, so use `python -m uv`)
```
cd backend
python -m uv run pytest -q              # 119 passed, 1 skipped (Hindi OCR) as of 2026-12-09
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
  - [ ] `public/rating_rationale.pdf`: none found at CRISIL, ICRA, CARE or India Ratings. It is optional, so the case can treat Tonbo as unrated, which matters for rule IP/EQ/4.2.1.
  - [ ] Install `hin.traineddata` into Tesseract's tessdata. Ask the user first, because it is a download.
  - [x] Trial section map on the real RHP (throwaway DB): `toc`, offset +5, **30/32 found**, which meets the "at least 25" target. Details are in ACQUISITION.md.
    - `mdna` was missed because the PDF's apostrophe extracts as U+FFFD. Plan 2 must normalise U+FFFD and curly punctuation.
    - `summary_of_offer_document` is genuinely absent from this RHP.
  - [ ] Run `saakshya seed tonbo` once all required files exist (the full seed refuses while any are missing).
  - [ ] Pre-fill about 80 `ground_truth.yaml` entries straight from the RHP pages, with `verified_by: null`. The user then verifies them, which takes about 2–3 hours; at least 75 must be scorable.
- **Idea deck (submitted separately), DONE 2026-12-09:** `pitch/Saakshya_Idea_Deck.pptx` (+ `.pdf`), 10 slides. The visual direction is in `pitch/VISUAL_DIRECTION.md`: evergreen ink, a saffron highlight and citation chips.
  - Rebuild from `pitch/build_deck.js`:
    1. `cd pitch && npm install`.
    2. From the repo root, run `node pitch/build_deck.js` with these variables set:
       - `NODE_PATH=C:/AU_Hackathon/pitch/node_modules`
       - `PPTX_SKILL_DIR=<the pptx skill folder>`, needed for `apply_theme.js`.
  - QA renders come from PowerPoint COM export, because LibreOffice is not installed. The skill's `validate.py` cannot load its schemas here (path too long), so ignore its errors.
- **Next:** write Plan 2 (Extraction & verification) in detail from the real section map and the ground-truth field list.
  - Its first task fixes the parked residual: `build_section_map` holds a stale SQLite read snapshot while it computes. Commit after loading the pages, or retry on error 517.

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
