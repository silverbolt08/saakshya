# ADR 0002: Confidence is the number of verification gates passed

Status: accepted (spec amendment A2, 2026-12-10; built in Phases 1–2)

## Context

The spec's first draft used a weighted confidence score (0.82, "why?"). Weights are arbitrary
and hard to defend to a risk officer, and a model's self-reported confidence means nothing.
What a reviewer wants to know is: which concrete check failed?

## Decision

Every candidate value from any extractor (rule parser or LLM) goes through five deterministic
gates. Confidence is the count of gates passed:

| Gate | Check | Code |
|---|---|---|
| 1 | The verbatim quote is on the cited page (exact after whitespace/punctuation folding; words-only loose match on OCR pages) | `backend/saakshya/verify/gates.py::quote_on_page`, `verify/score.py::gate1` |
| 2 | Every digit, decimal point and sign of the value is in the quote after unit normalisation. No fuzzy match on numbers; on scanned pages both OCR engines must read the same number | `verify/gates.py::value_in_quote`, `ocr_engines_agree`, `verify/score.py::gate2` |
| 3 | Right row, right period column, right unit (the table's "₹ in million" header converts) | `backend/saakshya/verify/gates_345.py::gate3` |
| 4 | The arithmetic holds (totals, shares × price = amount) | `verify/gates_345.py::gate4`, `config/validators.yaml` |
| 5 | An independent source agrees: a different extractor **and** a different (document, page) | `verify/gates_345.py::gate5` |

5 of 5 = **usable**, 4 = **review**, 3 or fewer = **exception**. A gate that cannot apply
(no validator) shows "n/a" and counts as passed. The UI lists each gate with its reason.

## Consequences

- On Tonbo (against the UNVERIFIED gold set) no wrong value reaches "usable": usable-wrong is
  0 of 99 usable values; every wrong value lands in review, where a person sees it.
- Gates 1–2 are hardened against cut numbers, sign, dash, footnote, letter-glued and hyphenation
  false passes (Phase 1). They are reused by the eval harness to re-check every citation.
- Strict gates cost recall: on the SME case (Govindah) 35 of the model's 39 values stop at
  review because gate 3 cannot place them in a period column (see `docs/bakeoff.md`).
- "n/a counts as passed" means a field with no validator and no second source can be usable on
  gates 1–3 alone; gate 5 n/a is shown as unconfirmed, not confirmed.

## Alternatives rejected

- **Weighted score**: arbitrary weights, explains nothing.
- **LLM self-confidence or log-probs**: not evidence; not comparable across providers.
- **Fuzzy numeric match** (852.13 ≈ 852.18): exactly the error the bank cannot accept.
