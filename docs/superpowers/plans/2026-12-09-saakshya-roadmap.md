# Saakshya Roadmap (four phases, from the submitted idea deck)

> **For agentic workers:** this is the index of the whole build. Run each phase with superpowers:subagent-driven-development or superpowers:executing-plans. A phase's detailed plan is written when the phase before it finishes, because it depends on facts that phase discovers.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Its §0 amendments (2026-12-10) are binding and override later sections.
**Deck:** `pitch/Saakshya_Idea_Deck.pptx` (slide 11 is this roadmap).

---

## Done before the phases

**Foundation** (plan: `2026-12-09-saakshya-plan-1-foundation.md`), merged 2026-12-09. It delivers:
- the document registry with checksum and metadata;
- PyMuPDF parsing and Tesseract OCR;
- the RHP section map, which found 30/32 sections on the real RHP;
- the hash-chained audit log;
- the synthetic policy and CME files;
- the ground-truth file format and loader;
- the case/document API.

## Phases

| # | Phase | Demoable checkpoint | Spec |
|---|---|---|---|
| 1 | **Ground truth** | Four configs exist, and `saakshya groundtruth check tonbo` validates them and prints coverage. The four configs: `field_catalog.yaml` (the mandatory fields), `ground_truth.yaml` (gold values with page and quote, ≥ 75 scorable after the user verifies), `policy_rules.yaml` (clauses quoted, version pinned, awaiting sign-off), and `output_map.yaml` (every Working cell and IC Note section → field/metric → source). | §0 A7, A8, A10; §5.3; §7.4 |
| 2 | **Read and verify** | `saakshya extract tonbo` builds the full-page index and routes deep parsing. It runs the rule extractor and the LLM extractor (Gemini / Ollama / replay), two-engine OCR, the five gates and the gap hunt. It then prints accuracy against the gold set for each provider. | §0 A2–A4; §7.2–7.6; §11 |
| 3 | **Compute and draft** | `saakshya analyse tonbo` plus `saakshya render tonbo`. The first produces conflicts, time rules, metrics with lineage and refusal codes, and the policy checks plus limits with gating and the what-if. The second writes the 7-tab Working (live formulas, recalculation verified), the 10-section IC Note, the exception report and the audit export as v1. | §0 A5–A8; §7.7–7.11 |
| 4 | **Review and prove** | The reviewer workspace UI includes click-to-verify highlights, the conflict resolver, corrections that create versions, maker-checker and a verifiable audit chain. A rubric scorecard runs on Tonbo and a second SME IPO. Also: the docker demo on replay fixtures, CI, README, and a backup video. | §8–§10, §12–§13 |

### Phase 1: Ground truth (task outline)
1. `config/field_catalog.yaml` plus a loader/validator. Each field has:
   - id, label, category, unit;
   - a period rule;
   - mandatory: critical | non_critical;
   - applies_to;
   - target sections;
   - eligible doc types.
   The fields cover the problem statement's categories: issuer, issue, financial, valuation, market, risk, objects and anchor. The catalog is the single list that the gold set, extraction and outputs share.
2. `ground_truth.yaml` pre-filled from the real RHP pages, with page and verbatim quote, and `verified_by: null`. A checker confirms that each quote is on its page and each value is in its quote, which reuses gates 1–2 as a library. **The user then verifies by hand (about 2–3 h).**
3. `config/policy_rules.yaml`. It is transcribed from the synthetic policy extract and covers the 7 checks plus the issuer, annual and CME limits. Each rule has:
   - the clause text quoted;
   - the policy version pinned;
   - statuses and gating;
   - `signed_off_by: null`.
4. `config/output_map.yaml`. It maps the 7 Working tabs and 10 IC Note sections, and each row or line, to the field or metric IDs and their source sections. A validator checks that every ID it references exists.
5. Pending user inputs:
   - the anchor, NSE and price-band files, fetched in a browser;
   - `hin.traineddata`, after asking first;
   - the second OCR engine, after asking first.

### Phase 2: Read and verify (task outline)
1. Fix the parked residual: `build_section_map` holds a stale read snapshot. Also normalise U+FFFD and curly punctuation (the MD&A miss).
2. Full-page index (BM25 over every page) plus routing of deep parsing by section.
3. Canonical units and the Indian-number normaliser.
4. The `LLMProvider` interface plus Replay, Ollama and Gemini providers. Internal documents are hard-routed to local only (A9).
5. Rule extractors for structured fields, plus a JSON-schema LLM extractor that allows `not_found`.
6. Two-engine OCR on scanned pages.
7. The five gates as pure functions, plus gate-count confidence and the `field_candidates` / `field_values` tables.
8. Gap hunt for missing mandatory fields across the full index.
9. Accuracy against the gold set for each provider (the bake-off).

### Phase 3: Compute and draft (task outline)
1. Admissibility and the time rules (24 h STALE warning, post-`as_of` rejected).
2. Conflict engine with per-field materiality: CONFLICT, no silent pick, dependent values BLOCKED.
3. Exceptions table in six categories; hard blocks cannot be bulk-dismissed.
4. Safe expression DSL with Decimal evaluation, `config/metrics.yaml`, refusal codes, lineage, and both RoNW methods.
5. Policy engine with gating to a BLOCKED conclusion, plus the audited what-if bid input.
6. Generators: the 7-tab Working with live formulas and recalculation verified, the 10-section IC Note in docx and pdf (placeholders, a critic, the provenance tags), the exception report in pdf and json, and the audit trail in csv and json. Outputs are versioned v1, v2 and so on.

### Phase 4: Review and prove (task outline)
1. Roles and JWT, with tiers public / internal / DCM-only and masking.
2. Overrides that create versions, conflict resolution with a written reason, comments, the output state machine and maker-checker.
3. React workspace: the case dashboard, click-to-verify on the PDF highlight, the gate breakdown, the conflict resolver, metric lineage, the policy page with the what-if, the IC Note view, version diffs and the audit chain check.
4. A second SME IPO case, the eval harness and the in-app rubric scorecard.
5. Docker demo on replay fixtures, CI, README with ADRs, and a backup video.

---

## Contracts every phase relies on

- **Field IDs** are `<category>.<snake_name>`, with category ∈ `issuer, issue, financial, valuation, market, risk, objects, anchor, rating`. The period is a separate attribute.
- **Periods** are `FY2024`, `FY2025`, `FY2026`, stub periods like `Q1FY2027`, or `null`.
- **Units** are `INR_crore`, `INR_per_share`, `shares`, `percent`, `ratio`, `count`, `date` or `text`. Amounts are stored as decimal strings.
- **Pages** are 1-based PDF page numbers. The printed page number is stored separately.
- **Every state change** goes through `saakshya.audit.append_event(...)`.
