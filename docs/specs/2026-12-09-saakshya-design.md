# Saakshya: AI IPO Note & Investment Working Automation (Design)

*Hackathon: AU Bank, Use Case 2. Reference case: Tonbo Imaging India Ltd. Author: Shivansh (solo). Date: 2026-12-09.*

> **Saakshya** (साक्ष्य) = "evidence". Tagline: *Every number in the IC note carries its evidence.*

---

## 0. Amendments from the submitted idea deck (2026-12-10, binding)

The idea deck `pitch/Saakshya_Idea_Deck.pptx` was submitted to the hackathon, and the build now follows it. Where this section and a later section disagree, **this section wins**.

**A1 Name.** The product is **Saakshya** (साक्ष्य, "evidence"). The tagline is *"Every number in the IC note carries its evidence."* The closing line is *"Decision support, never decision making."*

**A2 Verification: five gates replace the weighted score in §7.6.** A candidate value is checked against five gates:
1. **Quote on page.** Text pages need an exact match after whitespace and punctuation normalisation (U+FFFD and curly quotes are folded). On OCR pages, loose matching is allowed for **words only**.
2. **Every number matches exactly.** Every digit, decimal point and sign in the value must appear in the quote after unit normalisation. There is no fuzzy tolerance on numbers: 852.13 never matches 852.18.
3. **Right row, right column, right unit.** The quote's row label matches the field. The column period matches the field's period. The table's unit header ("₹ in million") converts to the canonical unit.
4. **The arithmetic holds.** Validators such as totals and shares × price = amount pass, or no validator applies to the field.
5. **Independent sources agree.** The rule parser agrees with the LLM, and documents agree with each other.

**Confidence is the number of gates passed, never the model's own opinion:**

| Gates passed | Result |
|---|---|
| 5 of 5 | **usable** |
| 4 | **review** |
| 3 or fewer | **exception** |

A gate that cannot apply, for example gate 4 when no validator exists, counts as passed and is shown as "n/a". The UI lists each gate with ✓ / ✗ / n/a.

**A3 Coverage: index everything, deep-parse what matters, hunt for gaps.** Stage 2 indexes all pages of every document. Key sections get deep table parsing; these are routed by the section map. Any mandatory field still missing after extraction is **hunted** across the full page index, and is never filled in by inference.

**A4 Two-engine OCR.** Scanned pages are read by two independent OCR engines. Engine A is Tesseract. Engine B is chosen in Phase 2: a vision model or a second local OCR engine. A number on which the two engines disagree fails gate 2. The value is blocked, and the reviewer sees the page crop.

**A5 Market-data time rules.** Every changeable figure shows its retrieval time.
- A figure older than **24 hours** relative to `as_of` raises a STALE **warning**.
- A figure captured after `as_of` is **rejected** (INADMISSIBLE).

**A6 Calculations.**
- **Refusal codes.** The engine refuses rather than computes in four cases:
  - `DIV_BY_ZERO`
  - `NEGATIVE_DENOMINATOR`
  - `NON_COMPARABLE_PERIOD`
  - `UNIT_MISMATCH`
  A refused metric shows "N/M" with its reason. For example, a quarter's loss makes an annualised P/E meaningless.
- **Two methods for return on net worth.** RoNW is computed on both average and closing net worth, then matched to the method the prospectus uses.
- **Lineage.** Every metric shows its inputs with their sources, the exact unrounded result, the displayed value and the equivalent Excel formula.

**A7 Policy.**
- **Statuses:** PASS / FAIL / CONDITIONAL / MANUAL REVIEW.
- **Rules are transcribed once.** They come from the scanned policy extract, with each clause's text quoted and the policy version pinned. They carry a `signed_off_by` / `signed_off_at` pair for the policy owner, and stay unsigned in the prototype until the user signs them.
- **Two judgement calls stay with people:**
  - whether a rating rationale may be used under its licence;
  - whether an interim loss matters under the three-year profitability rule. An interim loss is flagged separately.
- **The what-if** recomputes, for every proposed bid:
  - bank holding = bid ÷ post-issue market cap;
  - industry exposure = existing + bid.

**A8 Outputs.**
- **IPO Working:** **7 tabs**, finalised in Phase 1. Every tab has live formulas, and each input cell has a source-page note.
- **IC Note draft:** **10 sections**, as listed in the problem statement. Every line is tagged Extracted, Calculated or AI narrative.
- **Exception report:** six categories, each with a severity, in `.pdf` + `.json`. **Hard blocks cannot be dismissed in bulk.** The six categories are:
  - missing fields
  - conflicting values
  - stale market data
  - unsupported calculations
  - low-confidence items
  - policy breaches
- **Audit trail:** `.csv` + `.json`, hash-chained.
- **Provenance colours** are shared by the app and every output: blue extracted, green calculated, violet AI, amber exception.

**A9 Data residency.**
- Public documents may go to a cloud or a local model.
- **The internal policy extract and the exposure summary go only to an on-premises open-weight model.** The prototype's policy rules are transcribed by hand, so no LLM reads them at all.
- Access tiers are **public / internal / DCM-only**, replacing Public / Internal / Confidential. They map one-to-one.

**A10 Build plan: four phases** (replaces §14; see the roadmap):
1. **Ground truth.** Map the Working and IC note to their Tonbo sources, build the gold set, and transcribe the policy rules for owner sign-off.
2. **Read and verify.** Registration, the full-page index, routed parsing, two extractors, two-engine OCR and the five gates.
3. **Compute and draft.** The Decimal engine, policy and limit rules, the conflict engine, and generators for all four outputs.
4. **Review and prove.** The reviewer workspace, maker-checker and the audit chain, tested on Tonbo and on a second SME IPO.

**Not available yet.** The organisers list a sample IPO Working, a sample IC Note and a "Detailed Data Document" as provided inputs, but we do not have them. Phase 1 therefore maps our own 7-tab and 10-section layouts to the Tonbo sources. If the samples arrive, the mapping is redone against them, and only config changes (§15, last row).

## 1. Intent and why

AU Bank's DCM team turns a ~550-page Red Herring Prospectus (RHP), an anchor allocation filing, a scanned Investment Policy and market snapshots into two artefacts by hand: an **IPO Working** (Excel) and an **Investment Committee (IC) Note** (Word). We build a decision-support tool that produces the first drafts of both, plus an **Exception Report** and an **Audit Trail**. Every fact must cite its source page. Every calculation must be deterministic. Every policy rule must be tested. A human approves everything.

**Why we win:** the rubric gives 55% to accuracy and traceability (extraction 20%, numeric 20%, traceability 15%) and another 15% to policy compliance. Most teams will build "chat with the PDF + a pretty dashboard". We build the one a bank risk officer would actually trust, and we **prove** it live:

- click any number in the IC Note and land on the highlighted line of the RHP page it came from;
- a live scorecard that grades our own output against the judges' rubric;
- run it on a second IPO (an SME issue) to show it isn't hardcoded to Tonbo. That case is pre-processed and replayed in the demo; a live run on a judge-picked RHP is a stretch goal (§14, Phase 10).

## 2. Goals, non-goals, anti-goals

**Goals (all must-have tasks 1–5 plus good-to-have task 6)**
1. Ingest the RHP, anchor file, policy extract, market snapshots and templates with full document metadata (ID, name, type, version/date, owner, confidentiality, SHA-256 checksum, ingestion timestamp).
2. Parse text and tables, with OCR for scanned pages: the policy extract and the price-band ads, including the **Hindi** Jansatta ad.
3. Extract all mandatory fields. Each value carries unit, period, source file, page/section, confidence, validation status and a verbatim source quote.
4. Apply the source hierarchy, detect cross-document conflicts and **never silently pick**. Every conflict becomes an exception that a reviewer resolves, with rationale captured.
5. Run a deterministic calculation engine with formula, inputs, unit, period and lineage for every metric. It works on unrounded values and guards against division by zero, negative denominators and non-comparable periods.
6. Run a configurable policy engine: the 7 mandatory checks plus issuer, annual and exposure limits with utilisation and headroom. Each check gets one of four statuses: PASS / FAIL / CONDITIONAL / MANUAL_REVIEW.
7. Generate the IPO Working (.xlsx with **live Excel formulas**), the IC Note (.docx + .pdf), the Exception Report and the Audit Trail from reusable templates that adapt to Mainboard and SME IPOs.
8. Reviewer workflow: comment, correct with a reason, approve and regenerate, with version history, a tamper-evident audit log and role-based access.
9. Measure ourselves against the rubric with an evaluation harness tied to a hand-verified ground truth.

**Non-goals**
- Making or executing any investment decision. IC Note recommendation fields are left for humans; the system reports only *policy eligibility*.
- Live web scraping in the demo path. Public data comes in as approved, time-stamped snapshots; a snapshot-capture script exists but is offline from the pipeline.
- Production auth/SSO, multi-tenant deployment, real AU Bank data.
- Grey-market premium (GMP) or other unofficial data as evidence.

**Anti-goals (would be a failure even if it "works")**
- Any fabricated value. A missing field must be shown as missing, never guessed.
- The LLM doing arithmetic, or a number in an output that the calc engine didn't produce.
- Silently choosing between disagreeing sources.
- A demo that depends on live internet or live LLM latency (we use record/replay, §11).
- Overwriting original extracted data when a reviewer corrects it.

## 3. Constraints

- **Solo builder**, time is sufficient but finite, so phases must leave a demoable product at every checkpoint (§14).
- **No organiser data pack.** We build our own from public files and clearly labelled synthetic internal files (§5). If organisers later provide the real pack, swapping it in must be config + file drop, with no code change.
- Previous notes and workings are format/logic references only, never factual evidence (hierarchy rank 6).
- Builder strengths: Python, FastAPI, LangGraph, RAG, React/TS, Tailwind. Limited finance background, so finance logic lives in reviewable YAML with explanations, not buried in code.
- **Two LLM providers behind one interface** (user decision):
  - **Development: local open-weight models** via Ollama. Dev machine: RTX 4070 Laptop (8 GB VRAM), 16 GB RAM, i9-13900HX, Windows 11.
  - **Submission: the Gemini API.**
  - The provider is a config switch. The pipeline, prompts and verification are identical for both. Each provider declares its capabilities (max prompt size, vision, native PDF input), and the pipeline adapts chunk sizes to them.
  - Pitch point: **"Cloud or fully on-prem, the bank's choice, with measured accuracy for both."**
  - Only public and synthetic data goes to the cloud, so no real bank data is ever sent.
- **Deadline: 2+ weeks.** All phases including the stretch phase are in scope.
- **Judging: demo + code/repo review.** Repo quality is scored implicitly: clean structure, README with one-command setup, tests, CI, architecture doc.

## 4. Approaches considered

| Approach | Trade-off | Verdict |
|---|---|---|
| **A. Fully agentic multi-agent system** (an LLM agent per note section, orchestrated by LangGraph) | Impressive on a slide; non-deterministic, hard to guarantee 100% numeric accuracy or reproducibility; banks distrust it | Rejected |
| **B. Pure rules/regex, no LLM** | Fully deterministic; brittle across RHPs, fails "adapts to any Mainboard/SME IPO", cannot draft narrative | Rejected |
| **C. Deterministic pipeline, LLM only for reading and writing** | LLM extracts each field with a mandatory verbatim quote and page, and code verifies the quote is really on that page. Plain code computes, YAML policy rules decide, templates render, the LLM drafts narrative only from verified facts | **Chosen** (builder's call, user delegated the "how") |

C is also the only approach that holds up across providers. A local model is not trusted alone, and neither is Gemini, but any model plus deterministic verification plus rule-based extractors for highly structured fields can hit the accuracy bar. The verification layer is what makes the provider swappable.

Approach C matches the builder's proven pattern: a deterministic engine with a thin LLM layer (Picasso), plus a critic loop with human fallback (GravityOS).

## 5. Dataset plan

Folder `data/cases/tonbo/` with three zones, each file registered with metadata and checksum.

**5.1 Public (fetched, then frozen as snapshots)**

| Item | Source | Notes |
|---|---|---|
| RHP (~554 pp, dated ~10-Oct-2026) | SEBI public issues / NSE / BSE IPO pages | Primary evidence, hierarchy rank 1 |
| Anchor allocation intimation | BSE/NSE corporate filings | ~36.48 lakh shares @ ₹700, ₹255.36 Cr, 14-Oct-2026 |
| NSE issue information, post-anchor parameters | NSE IPO page (saved as PDF + HTML with retrieval timestamp) | Rank 2 |
| Price band advertisements (Financial Express English, Jansatta Hindi, 12-Oct-2026) | Exchange "issue documents" section or e-paper | Scanned image PDFs, exercise OCR incl. Hindi |
| Rating rationale | CRA site, if one exists for Tonbo's bank facilities | If none found: the rating field is legitimately missing, which drives a MANUAL_REVIEW demo moment |
| Market snapshots | Chittorgarh, InvestorGain, NSE (subscription, listing price) | Saved as PDF + JSON with `retrieved_at`, rank 5 |

Known **real** cross-source conflicts to keep, not clean: issue size ₹852.18 Cr vs ₹852.09 Cr; final subscription 132.81x vs 135.9x; DRHP refiling date 4-Aug vs 14-Aug-2026.

**5.2 Synthetic internal (clearly watermarked "SYNTHETIC – FOR PROTOTYPE")**
- **Investment Policy extract (13 pages):** written by us around the 7 mandatory checks plus issuer, annual and CME limits, with numbered clauses (e.g. `IP/EQ/4.2.1`), a version number and an effective date. Rendered to PDF, then rasterised with slight skew and noise into an **image-only PDF**, so the OCR path is real.
- **Capital Market Exposure summary as on 30-Sep-2026:** an Excel file with existing IPO/equity holdings by issuer, group and industry, annual IPO utilisation and limit amounts.
- **Proposed investment:** a reviewer-entered input (e.g. application amount and category) captured on the case screen and stored as an audit event.
- **Output templates:** our own IPO Working .xlsx layout and IC Note .docx template, built to the section list in the problem statement, which serve as the "approved templates".

**5.3 Ground truth (for the evaluation harness)**
- `ground_truth/tonbo.yaml`: about 80 mandatory fields with value, unit, period and page. Pre-filled by AI-assisted reading, then **hand-verified by the builder against the RHP page**. Each entry records `verified_by` and `verified_at`.
- Calculation truth is derived independently: an Excel recalculation of the generated workbook must equal the engine (§10).

**5.4 Second case for generalisation:** one more recent public IPO, ideally an **SME** IPO so the Mainboard/SME switch is exercised, with RHP + anchor (if any) + snapshots. Light ground truth (about 25 fields).

## 5A. Case lifecycle stage and "as-of" time (builder's call)

An IC Note is written **before the bank applies**, so every case carries an `as_of` timestamp and a `lifecycle_stage`:

| Stage | Window (Tonbo) | Admissible evidence | Effect |
|---|---|---|---|
| `PRE_ANCHOR` | RHP filed → anchor day | RHP, price band ad, policy, CME | Anchor fields = MISSING (non-critical) |
| `POST_ANCHOR` **(default for the IC Note)** | 14-Oct-2026 evening → issue open | + anchor filing, post-anchor parameters | Rule 5 uses the **proposed application amount** |
| `BIDDING` | 15–19 Oct 2026 | + intraday subscription snapshots | Subscription fields shown with timestamps |
| `POST_LISTING` | ≥ 23 Oct 2026 | + allotment, listing/market price | Rule 5 uses **actual allotment**; rule 7 shows the live price vs the stop-loss trigger (monitoring view) |

Rules:
- Any snapshot with `retrieved_at` later than `as_of` is **inadmissible** (it lies in the future relative to the note) and is listed in the exception report, not used.
- Freshness/staleness is measured against `as_of`.
- The headline demo runs at `POST_ANCHOR`, so the main conflict is issue size (₹852.18 vs ₹852.09 Cr). The subscription conflict (132.81x vs 135.9x) appears only when the reviewer switches the case to `POST_LISTING` for the stop-loss monitoring view, which is a short extra demo beat.

## 6. Architecture

```
            ┌──────────── React UI (case workspace, PDF viewer, review) ────────────┐
            │                                                                        │
FastAPI ── Pipeline orchestrator (stages, persisted state, SSE progress)
  │   1 Ingest & register ─► 2 Parse/OCR ─► 3 Section map ─► 4 Extract ─► 5 Verify & score
  │   ─► 6 Reconcile sources ─► 7 Calculate ─► 8 Policy tests ─► 9 Narrate ─► 10 Render outputs
  │
  ├─ SQLite (SQLAlchemy): documents, pages, fields, field_candidates, overrides, metrics,
  │                       policy_results, exceptions, note_sections, outputs, audit_events, users
  ├─ File store: originals (immutable, by checksum), page images, generated outputs (versioned)
  └─ Config (YAML, versioned): field_catalog, source_hierarchy, metrics, policy_rules, templates
```

Every stage is idempotent and re-runnable from its inputs. Regeneration after a review edit re-runs stages 6–10 only.

## 7. Pipeline stages in detail

**7.1 Ingest & register (Task 1).** Upload form: file + type + source owner + confidentiality (Public / Internal / Confidential) + version/date. The server computes SHA-256, assigns a document ID and an ingestion timestamp, and stores the original immutably. Snapshots also require `retrieved_at` and `source_url`. A duplicate checksum is detected and linked, not re-ingested.

**7.2 Parse / OCR.** PyMuPDF extracts text with word-level bounding boxes per page and renders page images. A page is "scanned" if its extractable text density falls below a threshold, and then gets Tesseract OCR (`eng+hin`) with word boxes and per-word confidence. If mean OCR confidence is low, a **vision model** (Gemini, or a local VLM in on-prem mode) transcribes the page as a second opinion, and disagreement lowers the confidence. Tables: pdfplumber on the pages of the financial statements and the "Basis for Offer Price" section. Each page stores text, words + boxes, OCR flag, OCR confidence and an image path.

**7.3 Section map.** SEBI ICDR mandates a standard RHP structure, so we parse the table of contents and section headers into `section → page range` (e.g. *Summary of the Offer Document, The Offer, Capital Structure, Objects of the Offer, Basis for Offer Price, Risk Factors, Industry Overview, Our Business, Restated Financial Information, Other Financial Information, MD&A, Outstanding Litigation*). **This is what makes the tool generalise:** field definitions target sections, not Tonbo page numbers.

**7.4 Field catalog (config).** `config/field_catalog.yaml`. Each field has: `id`, label, category (issuer / issue / financial / valuation / market / risk / objects / anchor), `mandatory: critical | non_critical`, `applies_to: [mainboard, sme]`, data type, canonical unit, period rule (e.g. `FY-3..FY-1`, stub period), target sections, eligible source types and their hierarchy, extraction hints and validators.
Example fields: legal name, CIN, incorporation date, promoters, industry, issue type (fresh/OFS), price band, face value, lot size, issue size, fresh vs OFS split, selling shareholders, pre- and post-issue share capital, promoter holding pre/post, reservation split (QIB/NII/Retail/Employee), dates (open/close/allotment/listing), BRLMs, registrar, restated revenue/EBITDA/PAT/net worth/borrowings/cash for 3 FYs + stub, EPS, RoNW, NAV, peer comparison, objects of the offer, key risk factors, anchor investor list with shares and amounts, anchor lock-in, rating and outlook.

**7.5 Extraction (Task 2): two independent extractors per field.**
- **Rule extractors** for highly structured fields: cover page, price band ad, "The Offer" table, capital structure tables, anchor filing tables. These use regex/table rules keyed on the standard ICDR labels ("Price Band", "Bid Lot", "Face Value", "Total Offer Size").
- **LLM extractor** (Gemini or local, via the provider interface) for everything, including the fields rules cover. It retrieves candidate pages within the field's target sections (section scoping + BM25 over page text) and calls the model with **JSON-schema-constrained output**. The schema forces:
  `{status: found|not_found, value, unit_as_written, period, page, verbatim_quote, table_row_label?}`.
  The prompt explicitly allows `not_found`; it never asks for a guess. Related fields are batched per page group (e.g. all P&L lines from the restated statements pages). Prompt size follows the provider's declared limit: about 8k tokens locally, larger page groups on Gemini.
- Agreement between the two extractors is a confidence signal (§7.6). Every candidate is stored in `field_candidates`. Nothing is overwritten.

**7.6 Verification & confidence (the anti-hallucination core).** Deterministic checks on each candidate:
1. **Quote check:** the normalised `verbatim_quote` exists on the cited page (fuzzy ≥ 0.95 for OCR pages). If not, confidence is capped at 0.3 and an exception is raised.
2. **Value-in-quote check:** the numeric value is present in the quote after Indian-format normalisation (lakh/crore, commas, `(1,234)` negatives, ₹ million ↔ crore).
3. **Unit & period sanity:** the unit matches the page's stated unit header ("₹ in million"), and the period matches the column header.
4. **Arithmetic validators:** e.g. total income = revenue + other income; assets = liabilities + equity; anchor shares × price = anchor amount; reservation % sum to 100.
5. **Independent agreement:** the table parser's value equals the LLM's value, and/or another document gives the same value.

The confidence score is a transparent weighted sum of these checks. Its breakdown is shown in the UI ("why 0.82?"). Bands: ≥ 0.90 high, 0.70–0.90 medium (review suggested), < 0.70 low (exception). If table extraction is uncertain, the UI shows the **page image crop with a highlight box** next to the value.

**7.7 Source reconciliation (Task 3).** `config/source_hierarchy.yaml`: RHP (1) → exchange / issuer / lead-manager filings (2) → anchor filing (3) → Investment Policy (4, policy fields only) → approved public snapshots (5) → previous notes (6, never evidence). When two sources give the same field different values beyond a materiality tolerance (configurable per field, e.g. 0 for share counts, 0.05% for amounts), the field status is set to **CONFLICT** with *no resolved value*, and an exception is raised. The UI shows candidates side by side with rank, page and quote, and pre-selects the highest-rank source as a *suggestion only*. The reviewer must pick and give a rationale, and the system records `{selected_value, source, rationale, reviewer, timestamp}`. Downstream metrics that depend on an unresolved conflict are marked **BLOCKED**.

**Stale data:** each changeable market field (subscription, listing/market price, post-anchor parameters) shows its `retrieved_at` everywhere it appears. If it is older than its freshness SLA relative to the case's "as-of" time, a STALE exception is raised.

**7.8 Calculation engine (Task 4).** `config/metrics.yaml` defines each metric with: `id`, name, `formula` in a tiny safe expression DSL (`pat / revenue`), inputs (field or metric IDs), unit, period rule and guards. Evaluation uses Python `Decimal` (precision 34) on **unrounded** inputs; rounding happens only in display/rendering. Guards emit exceptions rather than numbers: division by zero, negative denominator (e.g. P/E with negative EPS gives "not meaningful"), non-comparable periods (stub vs annual growth is blocked unless the reviewer enables annualisation, which is then flagged), and unit mismatch. Each result stores `{metric, result, formula, inputs with their lineage, period, unit, exception_status}`.

Metric families:
- **Financial:** revenue/EBITDA/PAT growth & CAGR, EBITDA/PAT margins, RoE, RoCE, D/E, interest coverage, working-capital days.
- **Valuation (at upper band):** post-issue market cap, P/E, P/B, EV/EBITDA, M-cap/Sales, comparison vs RHP peers.
- **Allocation:** issue size split, fresh vs OFS, reservation amounts, lot economics.
- **Anchor:** total %, MF share, top-5 concentration, lock-in dates.
- **Exposure:** proposed allotment as % of post-issue capital, industry/group concentration, limit utilisation and headroom.

**7.9 Policy engine (Task 4).** `config/policy_rules.yaml`. Each rule has a `clause_ref`, description, inputs, threshold, comparator, `status_logic`, and the `policy_version` it belongs to. The **7 mandatory checks:**

| # | Rule | Logic |
|---|---|---|
| 1 | Issuer rating ≥ BBB− with Stable outlook | Rating missing → MANUAL_REVIEW (never assume) |
| 2 | Post-issue market cap ≥ ₹2,000 Cr | Computed metric at upper band |
| 3 | Profitable (PAT > 0) in each of the preceding 3 FYs | Restated PAT, all 3 periods required |
| 4 | Post-issue free float ≥ 10% | From post-offer shareholding pattern |
| 5 | Bank holding < 1% of post-issue capital | (existing + proposed shares) / post-issue shares |
| 6 | Industry/group allotment concentration ≤ ₹50 Cr | CME existing + proposed |
| 7 | Stop-loss 5% below acquisition price | CONDITIONAL: computes the trigger price as a monitoring obligation. If a post-listing snapshot exists, shows the current price vs the trigger |

**Limits** (also from policy + CME summary): issuer limit, annual IPO investment limit, overall capital-market exposure, each with *limit, utilised, proposed, post-proposal utilisation, headroom*.

**Gating:** if the policy document's version/effective date is uncertain (OCR confidence low, or the effective date doesn't cover the application date), or any input to a rule is low-confidence / conflicted / missing, the rule's status becomes MANUAL_REVIEW and the **overall compliance conclusion is BLOCKED** with the reasons listed. The engine never outputs "invest / don't invest".

**7.10 Narrative (Task 5).** Most of each IC Note section is **template text filled with verified facts and metrics**, so it is deterministic. The LLM writes only the qualitative paragraphs: business overview, strengths, risks, industry, and anchor commentary. For each paragraph it receives a short list of **fact IDs** (verified fields and metrics) plus the relevant page excerpts with page numbers, and must return JSON `{sentences: [{text, fact_ids[], source_pages[]}]}`.

Rules:
- Every sentence must cite at least one fact ID or source page.
- Numbers must be **placeholders** (`{{metric:pe_upper}}`) that the renderer fills from the engine.

A deterministic **critic** (the GravityOS pattern) rejects:
- any sentence with a bare number;
- any sentence citing a page whose text doesn't support it (keyword overlap below a threshold);
- any sentence without a citation.

A paragraph that is rejected is regenerated up to 2 times, then falls back to a plain fact-list paragraph marked "AI narrative unavailable – reviewer to draft". Each section is stored as `{section, verified_facts, calculated_facts, narrative, sources, reviewer_status}`.

**7.11 Output rendering (Task 5).**
- **IPO Working (.xlsx, openpyxl):** sheets *Summary · Issue · Extracted Data · Financials · Ratios · Valuation · Peers · Anchor · Limits & Exposure · Policy Tests · Exceptions · Sources · Audit*. Calculated cells contain **real Excel formulas** referencing input cells, generated from the same DSL. Colour legend: blue = extracted fact, black = formula, purple = AI narrative, grey = N/A. Each extracted cell has a comment with source/page/confidence. N/A fields read "Not available – [reason]" without breaking the formulas.
- **IC Note (.docx via docxtpl → .pdf via LibreOffice headless):** Executive Summary, Company & Industry Profile, Issue Details, Financial Analysis, Strengths, Risks, Valuation, Anchor Assessment, Compliance Status, Recommendation fields (blank, for the IC). Inline tags mark each item as `[EXTRACTED]`, `[CALCULATED]` or `[AI NARRATIVE]`, and footnote citations read "RHP p.234". Section blocks are conditional on `issue_profile` (Mainboard/SME, anchor present or not, fresh issue/OFS).
- **Exception Report (.xlsx + .pdf):** missing fields (critical/non-critical), conflicts, stale data, unsupported calculations, low-confidence items, policy breaches; each with severity, status and resolution.
- **Audit Trail export (.xlsx/.csv):** source file, page/section, original value, revised value, reviewer, rationale, timestamp, version.

## 8. Reviewer workflow, versioning, audit (Task 6)

- **Field states:** Extracted → Verified | Corrected | Rejected | Conflict-Resolved. A correction creates an `override` record (value + reason + reviewer); the original candidate is untouched.
- **Output states:** Draft → In Review → Changes Requested → Approved. "Regenerate" produces a new output version (v1, v2, …) and keeps all old ones; a **diff view** shows what changed between versions and which reviewer action caused it.
- **Comments** on fields, metrics, policy results and note sections.
- **Audit log:** append-only `audit_events` with `{actor, action, entity, before, after, reason, version, timestamp, prev_hash, hash}`. The SHA-256 hash chain makes it **tamper-evident**, and a "Verify integrity" button re-walks the chain.
- **Roles (seeded users, JWT):** Analyst (runs pipeline, edits), Reviewer (verifies/corrects/resolves), Approver (approves outputs), Viewer (read-only). **Maker-checker:** the user who corrected a value cannot approve the output it feeds.
- **Confidentiality:** documents are tagged Public/Internal/Confidential. Viewer sees Confidential values masked (CME amounts, policy thresholds). A "prototype redaction" pass removes non-required personal data (e.g. individual shareholder names below a threshold) from outputs.

## 9. The UI (React)

```
┌ Case: Tonbo Imaging (Mainboard, OFS) ───── as-of 14-Oct-2026 18:00 ── v3 · In Review ┐
│ [Documents] [Fields] [Conflicts 3] [Metrics] [Policy] [IC Note] [Outputs] [Audit]    │
├──────────────────────────────────────────┬────────────────────────────────────────────┤
│ Field: Restated PAT FY26                 │  RHP p.312  (Restated Statement of P&L)    │
│ Value: ₹ 92.41 Cr   [CALC from ₹ mn]     │  ┌──────────────────────────────────────┐  │
│ Period: FY2026   Unit: ₹ crore           │  │ ...  Profit for the year  924.1 ...  │  │
│ Confidence 0.96  ▸ why                   │  │      ▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔▔ (highlight)│  │
│ Status: Verified by Reviewer             │  └──────────────────────────────────────┘  │
│ [Correct] [Comment] [Reject]             │  quote ✓ on page · value ✓ · sum-check ✓   │
└──────────────────────────────────────────┴────────────────────────────────────────────┘
```
*(Values above are illustrative layout only.)*

Screens: **Case dashboard** (pipeline progress, counts by status, rubric scorecard) · **Documents** (registry with checksums, timestamps, OCR flags) · **Fields** (filterable grid, split view with PDF highlight) · **Conflicts** (side-by-side resolver) · **Metrics** (formula + lineage tree) · **Policy** (7 checks + limits with gauges for utilisation/headroom, gating banner) · **IC Note** (rendered note, click any fact to open its source) · **Outputs** (versions, downloads, diff) · **Audit** (log + verify integrity + export).

## 10. Evaluation harness (our secret weapon for judging)

`saakshya eval --case tonbo` produces a scorecard mapped one-to-one to the rubric:

| Rubric item | How we measure |
|---|---|
| Extraction accuracy ≥ 95% | Mandatory fields vs hand-verified ground truth (exact for counts/dates, tolerance for amounts after unit normalisation) |
| Numerical accuracy 100% | (a) engine vs independent recalculation of the generated workbook (LibreOffice headless recalc); (b) unit tests of every metric on hand-computed fixtures |
| Traceability 100% | Share of material facts in outputs with a source + page whose quote verifies |
| Policy compliance | All applicable rules evaluated; every breach/uncertainty has an exception |
| Completeness ≥ 90% | IC Note sections populated / required |
| Productivity ≥ 60% | Measured wall-clock upload → full first draft, vs a stated manual baseline (assumption documented; organisers can substitute theirs) |
| Usability/auditability | Scripted E2E test: correct → approve → regenerate → version diff → audit export |

The scorecard is shown in the app and on a pitch slide, for both Tonbo and the second case.

## 11. Tech stack

- **Backend:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy 2 + SQLite (WAL); Postgres-ready but not needed.
- **Documents:** PyMuPDF, pdfplumber, Tesseract (`eng+hin`) via pytesseract, Pillow.
- **LLM:** a small `LLMProvider` interface with two backends; the model is config, not code.
  - **`GeminiProvider` (submission):** official Google Gen AI Python SDK, structured output via response schema, vision for the OCR second opinion, API key from env.
  - **`OllamaProvider` (development / on-prem mode):** Ollama running natively on Windows with the GPU, JSON-schema output via `format`, a text model plus a small VLM.
  - Generation is pinned to temperature 0 (plus a fixed seed where supported) for reproducibility.
  - **Phase 2 includes a model bake-off:** Gemini models and 2–3 local open-weight models, each scored on the Tonbo ground truth for accuracy and seconds per field. The results table goes in the README and on a pitch slide, which proves the provider-switch claim with numbers.
  - **Record/replay cache** keyed by request hash: the demo, CI and judges' local runs work deterministically without an API key or a GPU, and a live run is optional.
  - Time budget: a full Tonbo first draft in about 10 minutes or less on either provider.
- **Retrieval:** section map + BM25 (rank-bm25). A local embedding model is added only if measured recall is insufficient.
- **Optional parser:** evaluate Docling (local, open-source layout + table model) against pdfplumber on the financial-statement pages, and keep whichever scores better.
- **Outputs:** openpyxl, docxtpl, LibreOffice headless (docx→pdf, workbook recalculation for verification).
- **Frontend:** React + TypeScript + Vite + Tailwind + shadcn/ui, TanStack Query, react-pdf (pdf.js) with bounding-box highlight overlay.
- **Ops and repo quality (code is reviewed):**
  - docker-compose for api + web + LibreOffice. In on-prem mode Ollama runs on the host, reached via `host.docker.internal`.
  - One command (`make demo` / `scripts/demo.ps1`) seeds the Tonbo case from replay fixtures, so judges can run it **without an API key or a GPU**. Setting `GEMINI_API_KEY` enables live runs.
  - pytest for unit, metric and policy tests; Playwright for the E2E review loop.
  - GitHub Actions CI running all tests on replay fixtures.
  - `docs/architecture.md` with diagrams, plus ADRs for the key calls (local LLM, deterministic engine, source hierarchy).

## 12. Standout features → rubric map

| Feature | Rubric area |
|---|---|
| Verbatim-quote verification + explainable confidence | Extraction 20%, Traceability 15% |
| Click-to-source PDF highlight in the app **and** hyperlinks in Excel/Word | Traceability 15% |
| Decimal engine + Excel live formulas + independent recalc reconciliation | Numerical 20% |
| Policy-as-code with clause refs, gating/BLOCKED conclusion | Policy 15% |
| Real cross-source conflicts + stale-data detection | Policy/Exceptions, Usability |
| Hindi OCR of the Jansatta ad | Extraction (scanned inputs) |
| Rubric-mapped live scorecard on 2 cases (incl. SME) | All; proves generalisation |
| Hash-chained audit, maker-checker, masking | Usability & auditability 10% |
| Record/replay deterministic demo | Demo reliability |
| Provider-switchable AI: Gemini or fully on-prem local models, with measured accuracy for both | Bank-grade data governance story; differentiator vs single-provider teams |
| Two independent extractors (rules + local LLM) with agreement scoring | Extraction 20% |

## 13. Demo script (~7 min)

1. **Hook (30s):** "A 554-page prospectus becomes an IC note in N minutes, and every number is proven."
2. **Ingest (45s):** show the document registry: checksums, scanned flags, snapshot timestamps.
3. **Fields (60s):** open restated PAT, see the highlighted RHP line, the confidence breakdown, the unit conversion.
4. **Conflict (60s):** issue size ₹852.18 vs ₹852.09 Cr. The resolver shows both sources with rank; pick a value, enter a rationale, see it audited.
5. **Policy (60s):** the 7 checks. The rating is missing, so MANUAL_REVIEW, so the conclusion is BLOCKED. Show utilisation/headroom gauges.
6. **IC Note + Excel (60s):** click a fact in the note and jump to its source. Open the .xlsx: live formulas, colour legend, cell comments.
7. **Review loop (45s):** correct a value as Reviewer, regenerate to v2, show the diff, then Approver approves. Maker-checker blocks self-approval. Verify the audit hash chain.
8. **Generalisation + scorecard (45s):** the SME case is already processed; show both scorecards against the rubric.
9. **Close (15s):** "Decision support, never decision making."

A recorded backup video of the full demo is mandatory.

## 14. Build phases (solo, priority-ordered; each ends demoable)

| Phase | Scope | Priority |
|---|---|---|
| 0 | Data pack: fetch public files, write + "scan" synthetic policy, CME summary, templates; ground truth for Tonbo | P0 |
| 1 | Repo skeleton, ingestion registry, parse/OCR, section map, PDF viewer with highlights | P0 |
| 2 | Field catalog, extraction, verification, confidence; vertical slice of ~15 fields end-to-end | P0 |
| 3 | Calc engine + policy engine with full YAML configs and unit tests | P0 |
| 4 | Output rendering: xlsx with formulas, IC Note docx/pdf, exception report, audit export | P0 |
| 5 | Reconciliation + conflicts UI, reviewer workflow, overrides, versions, diff | P0 |
| 6 | Full field catalog (~80 fields), narrative generation with guards | P0 |
| 7 | Evaluation harness + in-app scorecard | P1 |
| 8 | Second case (SME), RBAC + masking, hash-chained audit, maker-checker | P1 |
| 9 | Polish: UI design pass, pitch deck, backup video, README | P0 (last) |
| 10 | Live run on an unseen RHP: robust section mapping fallbacks, time budget, graceful partial output | P2 (stretch) |

## 15. Risks and mitigations

| Risk | Mitigation |
|---|---|
| RHP or price-band ad not downloadable | Try SEBI/NSE/BSE/registrar/BRLM sites; fall back to the RHP addendum or DRHP for structure and flag it in the document registry |
| Restated financial tables extract messily | Page-scoped LLM table extraction + arithmetic validators + table-parser agreement + page-crop display |
| OCR of the Hindi scan is weak | Vision-model second opinion; low confidence becomes an exception (that is itself a feature) |
| Model misses or garbles fields (either provider) | Rule extractors for structured fields, page-scoped prompts, quote verification, model bake-off on ground truth; anything unverified becomes an exception, never a silent value |
| Local and Gemini outputs drift apart over development | The bake-off and eval harness run on both providers in CI-like fashion (replay fixtures recorded per provider); prompts are shared, not forked |
| Gemini rate limits or outage during submission | Record/replay of the final run; retries with backoff; local provider as fallback |
| 8 GB VRAM (local mode): text + vision models can't both stay loaded | Run OCR second opinions as a separate pass before extraction; Ollama swaps models between passes |
| Live inference too slow for a live demo | Record/replay for the demo; live run shown only for a short slice (one section) |
| Synthetic policy looks implausible | Model clauses on typical bank equity investment policies; keep thresholds exactly as given in the problem statement; watermark it |
| Ground-truth effort, and circular grading | Pre-fill at dev time by a method **independent of the pipeline** (a frontier assistant reading the public RHP during development; the RHP is public, so this doesn't break the on-prem rule for the product), then the builder verifies each value by hand against its page (~2–3 hours). Start early in Phase 0 |
| Organisers release the real data pack late | All case-specific inputs are config + files. If their "Detailed Data Document" defines the mandatory field list, it replaces ours in `field_catalog.yaml`, and the ground truth is re-checked for the delta only. Their sample Working/IC Note replace our templates (layout mapping is config). Synthetic assets are kept deliberately lean so little work is thrown away |

## 16. Left to the builder

Exact final field list beyond the categories above · YAML schema details · OCR/confidence threshold tuning · BM25 parameters · UI visual design (to be done with the frontend-design skill) · exact Excel layout · the choice of the second (SME) case · which Gemini and local models win the bake-off (decided by measurement on ground truth).
