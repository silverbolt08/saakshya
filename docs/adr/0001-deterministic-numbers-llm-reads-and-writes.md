# ADR 0001: Every number is deterministic; the LLM only reads and writes

Status: accepted (Phase 3, 2026-12-11)

## Context

An IC note is a credit document. The rubric gives 20% to numerical accuracy with a target of
100% for formula-driven calculations. Language models make arithmetic, rounding and unit errors
(in our own runs the local 7B model misread scale on some answers), and they cannot show how a
number was produced. A bank reviewer must be able to recompute any figure in the note.

## Decision

- The LLM has two jobs only: **read** (return a value with a verbatim quote and a page) and
  **write** (draft narrative sentences with placeholders, see ADR 0006). It never computes.
- Every metric is defined in `config/metrics.yaml` as a formula in a tiny expression language,
  parsed by a hand-written recursive-descent parser in `backend/saakshya/analyse/dsl.py`
  (no `eval`, no `ast`). References are typed: `field:`, `metric:`, `cme:`, `proposal:`,
  `threshold:`.
- `backend/saakshya/analyse/metrics.py::compute_metrics` evaluates them with Python `Decimal`
  at precision 34 on **unrounded** inputs. Rounding happens only when a value is displayed.
- The evaluator **refuses** instead of returning a misleading number: division by zero, a
  negative denominator, adding different units, or mixing consolidated and standalone figures
  (`dsl.Refusal`). A refused metric shows "N/M" with its reason.
- The same parse tree renders to an Excel formula (`dsl.to_excel`), so the IPO Working holds
  live formulas, and `render/recalc.py` recomputes every formula cell with pycel and refuses to
  publish a version on any mismatch.

## Consequences

- Tonbo Working: 133 formulas recomputed, 0 mismatches; the masked (viewer) Working: 116
  formulas, 0 mismatches. Govindah: 40 formulas, 0 mismatches (`saakshya eval all`).
- Every metric carries its lineage: inputs with their source pages, the exact result, the
  displayed value and the Excel formula.
- Adding a metric is a YAML change, reviewable by a finance person without reading Python.
- The DSL is small on purpose: unit algebra after `*` and `/` is not checked (parked in
  `docs/phase3-rulings.md`).

## Alternatives rejected

- **Let the model compute** (or "check its own maths"): not reproducible, not auditable.
- **Python `eval` or `ast` on formulas**: an injection surface for config files.
- **Floats**: binary rounding drift; amounts are decimal strings end to end, also in the API.
- **A spreadsheet as the engine**: no refusal codes, hard to unit-test, hard to diff.
