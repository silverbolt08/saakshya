# ADR 0005: Append-only state and a hash-chained audit log

Status: accepted (Plan 1 foundation; extended in Phases 3–4)

## Context

The rubric asks that a reviewer can correct, approve, regenerate and inspect version history,
and the spec forbids overwriting extracted data when a reviewer corrects it. A bank auditor
also needs to know that the log itself was not edited after the fact.

## Decision

- Every state change goes through `backend/saakshya/audit.py::append_event`. Each event stores
  actor, action, entity, before/after JSON, reason, version and a naive-UTC timestamp, plus
  `prev_hash` and `hash = SHA-256(prev_hash + canonical JSON of the event)`. The first event
  links to a genesis hash of 64 zeros.
- `audit.py::verify_chain` re-walks the chain and reports the first broken event. It runs from
  the CLI (`saakshya verify-audit --case tonbo`), the API (`GET /cases/{slug}/audit/verify`), the
  Audit tab's "Verify integrity" button and the scorecard.
- Review data is append-only at the database level. SQLite triggers abort any `UPDATE` or
  `DELETE` on field candidates, analysis rows, exceptions and dismissals, output versions,
  `FieldOverride`, `Comment` and `OutputTransition` (`backend/saakshya/models.py`, the trigger
  loop at the end).
- Current state is "the latest row": the latest override per (field, period), the latest
  transition per output version. A correction is a new `FieldOverride`; the original candidate
  and fact are never touched. Overrides are applied as a pure step between fact resolution and
  metric computation (`analyse/overrides.py`).
- Outputs are versioned and never overwritten: `storage/outputs/<slug>/v<N>/`.
- A refused request (401, 403, 409, 422) writes no row and no event.

## Consequences

- Maker-checker can be decided from the record: `workflow.py` derives a version's makers (who
  rendered it, authored an applied override, dismissed one of its exceptions, or submitted it)
  and refuses their approval with 409.
- The version diff can name the override, its author and reason that changed each fact.
- The masked audit export for viewers blanks DCM-only before/after values, so its hashes do not
  re-verify; the file says so. The full export re-verifies.
- No migrations: a schema change means deleting `storage/` and re-seeding.

## Alternatives rejected

- **Mutable rows with an `updated_at`**: loses the original and the reason.
- **Application-level "please don't update"**: one bug and history is gone; triggers refuse.
- **External ledger or blockchain**: needless infrastructure for a single-node prototype;
  a hash chain gives the same tamper-evidence.
