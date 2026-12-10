# Saakshya Roadmap (all plans)

> **For agentic workers:** this is the index of the whole build. Each plan below is executed on its own with superpowers:subagent-driven-development or superpowers:executing-plans. Only Plan 1 is written in full detail now. Each later plan is written in full **when the previous one finishes**, because it depends on facts that plan discovers: the real RHP's structure, the model bake-off winner, the shape of the extraction output.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md` (approved 2026-12-09)

**Why split:** the spec covers seven subsystems. Each plan ends in working, tested software and a demoable checkpoint, so the project is never in a "nothing works yet" state.

---

## Plans

| # | Plan | Demoable checkpoint | Spec sections |
|---|---|---|---|
| 1 | **Foundation, data pack & ingestion** (detailed: `2026-12-09-saakshya-plan-1-foundation.md`) | `saakshya seed tonbo` registers every document with checksum and metadata, parses and OCRs the scanned files, builds the RHP section map, and serves pages over the API. Synthetic policy and exposure summary exist. Ground-truth file exists | §5, §5A, §6, §7.1–7.3, §8 (audit core) |
| 2 | **Extraction & verification** | `saakshya extract tonbo` fills about 80 fields with quote, page and confidence, and prints accuracy vs ground truth for each provider (Gemini, Ollama, replay) | §7.4–7.6, §11 (LLM), bake-off |
| 3 | **Reconciliation, calculations & policy** | `saakshya analyse tonbo` lists conflicts, stale or inadmissible data, every metric with its lineage, and the 7 checks plus limits with statuses and gating | §5A, §7.7–7.9 |
| 4 | **Narrative & outputs** | `saakshya render tonbo` writes the Excel Working (live formulas, recalc-verified), the IC Note .docx/.pdf, the Exception Report and the Audit export as version v1 | §7.10–7.11 |
| 5 | **Review workflow & governance (API)** | Scripted API test: correct a value with a reason, resolve a conflict, regenerate to v2, see the diff, have maker-checker block self-approval, approve, verify the audit chain | §8 |
| 6 | **Frontend** | The full UI from spec §9, with click-to-source PDF highlights, and a Playwright E2E run of the review loop | §9, §13 |
| 7 | **Eval, generalisation & ship** | Rubric scorecard in the app for Tonbo and an SME case; docker one-command demo on replay fixtures; CI green; README, ADRs, pitch deck, backup video. Stretch: live run on an unseen RHP | §10, §12–§15, Phase 10 |

### Plan 2: Extraction & verification (task outline)
1. Canonical units & Indian-number normaliser (`lakh`, `crore`, `₹ in million`, bracket negatives).
2. `config/field_catalog.yaml` (about 80 fields) + catalog loader/validator.
3. `LLMProvider` interface + `ReplayProvider` (request-hash cache) + `OllamaProvider` + `GeminiProvider`.
4. Section-scoped BM25 retrieval over pages.
5. Rule extractors (cover page, The Offer, capital structure, price-band ad, anchor filing).
6. LLM extractor with JSON-schema output, batched per page group.
7. Verification checks (quote on page, value in quote, unit/period header, arithmetic validators).
8. Confidence scorer with explainable breakdown; `field_candidates` / `field_values` tables.
9. OCR second-opinion pass (vision model) for low-confidence scanned pages.
10. Model bake-off script + results table.

### Plan 3: Reconciliation, calculations & policy (task outline)
1. Admissibility by `as_of` / lifecycle stage; freshness SLA → STALE / INADMISSIBLE exceptions.
2. Conflict detection with materiality tolerance per field → CONFLICT status, no silent pick.
3. `exceptions` table + exception generators (missing critical/non-critical, low confidence).
4. Safe expression DSL (parse → AST → Decimal evaluation, no `eval`).
5. `config/metrics.yaml` + metric engine with guards (÷0, negative denominator, non-comparable period, unit mismatch) and lineage.
6. Proposed-investment input (reviewer-entered, audited).
7. `config/policy_rules.yaml` (7 mandatory checks + issuer / annual / CME limits) + policy engine + gating → BLOCKED conclusion.

### Plan 4: Narrative & outputs (task outline)
1. Note-section builder (verified facts + calculated facts per section, conditional on Mainboard/SME, anchor present, fresh issue/OFS).
2. Narrative generator (JSON sentences with fact IDs) + deterministic critic + fallback.
3. Excel Working renderer (sheets, live formulas from the DSL, colour legend, cell comments, hyperlinks).
4. LibreOffice headless recalculation check (engine == Excel, cell by cell).
5. IC Note .docx (docxtpl) + .pdf conversion, with citation footnotes and EXTRACTED/CALCULATED/AI NARRATIVE tags.
6. Exception Report + Audit Trail export.
7. `output_artifacts` versioning (v1, v2…) with an inputs hash.

### Plan 5: Review workflow & governance (task outline)
1. Users, roles (Analyst / Reviewer / Approver / Viewer), JWT auth.
2. Overrides (correct / verify / reject a field) that never mutate candidates.
3. Conflict resolution endpoint (value + source + rationale).
4. Comments on any entity.
5. Output state machine (Draft → In Review → Changes Requested → Approved) + maker-checker.
6. Regenerate (re-runs stages 6–10) + version diff.
7. Confidentiality masking + prototype redaction.

### Plan 6: Frontend (task outline)
Vite + React + TS + Tailwind + shadcn scaffold → API client → case dashboard → documents registry → PDF viewer with bounding-box highlight → fields split view → conflict resolver → metrics lineage → policy page with gauges and gating banner → IC Note view with click-to-source → outputs, versions and diff → audit log with integrity check → design pass with the frontend-design skill → Playwright E2E.

### Plan 7: Eval, generalisation & ship (task outline)
Eval harness + scorecard (API + UI) → second case (an SME IPO: data pack + ~25-field ground truth) → final Gemini run recorded to replay fixtures → docker-compose + `scripts/demo.ps1` → GitHub Actions CI → `docs/architecture.md` + ADRs → pitch deck → backup video → stretch: live unseen-RHP run.

---

## Contracts fixed in Plan 1 that every later plan relies on

- **Field IDs:** `<category>.<snake_name>`, with category ∈ `issuer, issue, financial, valuation, market, risk, objects, anchor, rating`. The period is a separate attribute, never part of the ID.
- **Period labels:** `FY2024`, `FY2025`, `FY2026` (Indian FY, Apr–Mar), stub periods like `Q1FY2027`, or `null` for point-in-time facts.
- **Canonical units:** `INR_crore`, `INR_per_share`, `shares`, `percent`, `ratio`, `count`, `date`, `text`. Amounts are stored as decimal **strings** (never floats).
- **Page numbers:** 1-based PDF page index everywhere. The printed page number is stored separately when known.
- **Every state change goes through** `saakshya.audit.append_event(...)`.

## Suggested schedule (solo, ~16 working days + buffer)

| Days | Work |
|---|---|
| 1–2 | Plan 1 + collect the public files + hand-verify ground truth (user) |
| 3–5 | Plan 2 |
| 6–7 | Plan 3 |
| 8–9 | Plan 4 |
| 10–11 | Plan 5 |
| 12–14 | Plan 6 |
| 15–16 | Plan 7 |
| buffer | Stretch goal, rehearsals |
