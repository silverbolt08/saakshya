# Phase 3 (Compute and draft): rulings and parked items

These are the decisions the controller made on the user's behalf while executing
`docs/superpowers/plans/2026-12-11-saakshya-phase-3-compute-and-draft.md`, which ran
subagent-driven with the user away. Each ruling states what it costs if it is wrong.
Review them, and reverse any you disagree with.

## Rulings

1. The what-if (`what_if`, `saakshya whatif`, `POST /cases/{slug}/what-if`) moved from Task 5 to Task 6, because it reads the persisted analysis. Cost if wrong: none beyond a larger Task 6.
2. A non-critical INADMISSIBLE fact is a `missing_field` exception, severity low, not a hard block. Cost if wrong: a severity mislabel.
3. `saakshya groundtruth check` resolves output_map `metric:` refs against `config/metrics.yaml` (`policy_conclusion` exempt). Cost if wrong: none.
4. `AnalysisRun` and its rows are append-only and are inserted once, complete, in one transaction. Cost if wrong: none.
5. Conflict detection does not compare Standalone-tagged candidates against non-standalone ones, because that is a basis difference, not a disagreement. Cost if wrong: a real standalone/consolidated mismatch is not flagged as a conflict (it surfaces as NON_COMPARABLE_PERIOD in metrics).
6. Decimals of different length keep the less-precise rounding rule (852.2 vs 852.18 agree), although Phase 2 strips trailing zeros. An integer beside a decimal uses the stricter tolerance. Cost if wrong: a 0.02-crore true difference could go unflagged.
7. `anchor.anchor_top5_amount` applies to mainboard IPOs only, consistent with the catalog's rule that SME cases carry no anchor fields. Cost if wrong: none.
8. IP/EQ/4.2.1 (rating) may PASS only when `rating_licence_cleared` is true. For Tonbo it is false, so the rule stays MANUAL_REVIEW. Cost if wrong: none for the demo.
9. In the Working, a rule the engine marks MANUAL_REVIEW stays text; no PASS/FAIL formula contradicts the engine. Cost if wrong: an analyst cannot toggle those rules live.
10. The narrative critic does not count period tokens (`FY2026`, `Q1FY2027`) as bare numbers. Cost if wrong: none, since they carry no value.
11. Narrative acceptance (Task 8):
    - page numbers the model put in `fact_ids` move to `source_pages`;
    - accepted sentences are kept, and a section is "ok" with at least 2 of them;
    - digits in the excerpts sent to the model are masked;
    - `fact_ids` and `source_pages` are constrained by JSON-schema enums.
    Cost if wrong: weaker sections may pass with only 2 sentences.
12. A post-acceptance filter drops leadership claims ("led by"), inference verbs ("highlighting", "contributes to"), causal phrases ("due to"), and names that are not in a cited fact. Cost if wrong: fewer accepted sentences. One sound Risks sentence was dropped this way.
13. Compliance Status is deterministic, with no LLM call. Its rating sentence says the rating covers bank facilities and that the Offer itself is unrated, and it is skipped when the rating text does not parse. Cost if wrong: none.
14. IP/EQ/4.2.3 is a sign test (restated PAT above zero in each of the 3 latest full FYs). A mixed or unknown basis becomes a reason line, not MANUAL_REVIEW. This supersedes the Task 5 basis gate. Cost if wrong: a standalone-vs-consolidated sign flip could pass, although the reason line still shows the mix.
15. CME staleness: `cme_max_age_days: 92` in `data/cases/tonbo/analysis.yaml`. Cost if wrong: a quarter-old CME is still trusted.
16. The interim loss and cross-check mismatches are `low_confidence` exceptions, severity medium, not hard blocks. Cost if wrong: the reviewer may give them less weight.

## Parked items (known, not fixed in Phase 3)

- **Task 1:** a consolidated title plus a reversed column layout tags the leading column as consolidated.
- **Tasks 2–3:** an untagged value beside a standalone one is not compared.
- **Task 4:**
  - unit algebra is not checked after `*` and `/`;
  - the RoNW method is picked by metric-id suffix;
  - ROCE uses a fallback formula, because the RHP definition needs fields the catalog lacks. It is flagged REVIEW.
- **Task 5:** `rating.rating_date` is not in the catalog.
- **Task 6:**
  - policy reasons are recomputed on load, so only a code change could alter them;
  - extraction picks a risk-factor paragraph as `rating.rating`. This is an upstream fix.
- **Task 7:** the CME sheet label comes from a hardcoded id list.
- **Task 8:**
  - the critic checks wording support, not truth, so a reviewer must still read the note;
  - the "contributing to" filter makes false drops;
  - one replay miss where a live call returned a non-JSON reply;
  - the wider direction-word lists will cause more fallbacks.
- **Task 9:** header, case and section names are not passed through `clean()`. `issuer.legal_name` is an extraction recall gap.
- **Final review:**
  - the residency `field_ok` check passes input refs that have no matching fact;
  - Offer-for-Sale `not_applicable` fields are counted as hard blocks, which needs catalog applicability;
  - there is no CLI or API for dismissing exceptions, which is planned for the Phase 4 UI.
