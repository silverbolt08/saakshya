# ADR 0003: Data residency is enforced in code and fails closed

Status: accepted (spec amendment A9; built in Phase 2)

## Context

A case mixes public documents (the RHP, exchange filings) with bank-internal ones (the
Investment Policy extract, the Capital Market Exposure summary). The bank may choose a cloud
model (Gemini) for speed or a local open-weight model (Ollama) for privacy. Internal data must
never reach a non-local model, whatever the configuration, and a mistake must stop the run, not
leak quietly.

## Decision

- Every document carries a confidentiality: `public`, `internal` or `confidential` (shown as the
  tiers public / internal / DCM-only).
- Extractors never call a provider directly. They call
  `backend/saakshya/llm/base.py::generate_for(provider, documents, ...)`, which calls
  `guard(provider, document)` for **every** document behind the prompt.
- `guard` refuses anything that is not exactly `public` when the provider is not local:
  internal, confidential, `None` and unknown values all raise `ResidencyError`. Fail closed.
- `generate_for` also marks a call `sensitive` when any document is not public, so the replay
  cache writes its recording to `data/replay_private/` (gitignored), never to the committed
  `data/replay/` (ADR 0004).
- The policy rules are transcribed by hand into `config/policy_rules.yaml`; no LLM reads the
  policy at all. The narrative only receives facts from public documents
  (`render/narrative.py::allowed_facts`).
- The eval harness checks residency on every run (`eval/checks.py::residency_item`): non-public
  documents are refused by a non-local provider; the 185 committed replay recordings contain no
  synthetic marker, no policy clause id and no CME number as a string value; no DCM-derived fact
  is offered to a narrative prompt.

## Consequences

- Scorecard "Data governance" row: 3/3 checks PASS on both cases.
- A field routed to a confidential document makes a Gemini run abort with `ResidencyError`
  rather than skip it; a per-group skip or a local fallback is future work (Phase 2 open item).
- The demo, CI and Docker run on provider `replay`, so they need no model and no key.

## Alternatives rejected

- **A config flag "don't send internal docs"**: one wrong flag leaks; code must refuse.
- **Redacting internal documents before sending**: redaction is lossy and easy to get wrong.
- **Allow-listing confidential types** instead of requiring `public`: an unknown or missing
  value would pass. Requiring the one safe value is the fail-closed form.
