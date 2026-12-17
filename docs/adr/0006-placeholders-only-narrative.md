# ADR 0006: Narrative uses placeholders only, checked by a deterministic critic

Status: accepted (spec §7.10; built in Phase 3)

## Context

The IC note needs prose: an executive summary, strengths, risks, the industry. A model writing
prose will also write numbers, directions ("revenue grew"), causes ("due to") and judgements
("a strong franchise"), any of which may be false. The anti-goals forbid a number in an output
that the calculation engine did not produce.

## Decision

- The model receives a short list of allowed fact ids (verified fields and metrics from public
  documents only) and page excerpts **with their digits masked**. It must return JSON
  `{sentences: [{text, fact_ids[], source_pages[]}]}`; `fact_ids` and `source_pages` are
  JSON-schema enums, so it cannot invent an id.
- Numbers appear only as placeholders such as `{{metric:pat_margin@FY2026}}`, which the renderer
  fills from the engine.
- `backend/saakshya/render/narrative.py::critic` rejects a sentence that has:
  - no citation, a fact id that was not offered, or a page that was not supplied;
  - a bare number, or a unit word beside a placeholder;
  - a placeholder out of context, or a cited fact the sentence does not talk about;
  - a verbatim copy of the page, or an unsupported completed or absolute claim;
  - a direction word (increase, fall, ...) not licensed by the engine's own series.

  After acceptance, `post_filter` also drops causal phrases ("due to"), leadership claims
  ("led by"), inference verbs and names that are not in a cited fact.
- A rejected section is retried up to 2 times, then falls back to
  "AI narrative unavailable – reviewer to draft." Compliance Status is deterministic, with no
  model call. Recommendation is left blank for the Investment Committee.
- Every line of the note is tagged EXTRACTED (blue), CALCULATED (green) or AI NARRATIVE
  (violet); exceptions are amber.

## Consequences

- No number in the note comes from the model.
- With the local `qwen2.5:7b`, the critic accepts little. Tonbo: Executive Summary and
  Strengths pass (5 sentences, all checked); Compliance Status is deterministic; the other six
  narrative sections fall back. Govindah: Executive Summary and Valuation pass. A stronger model
  (Gemini, on public documents only) would likely pass more; it is not configured yet.
- The critic checks that wording is supported, not that it is true. A person must still read
  the note before it goes to committee.
- Any change to prompts or critic retry prompts needs a re-record (ADR 0004).

## Alternatives rejected

- **Free-text generation with a "don't invent numbers" instruction**: instructions are not
  guarantees.
- **An LLM judge as critic**: a second model's opinion is not evidence and is not reproducible.
- **No narrative at all**: the problem statement asks for IC-note sections; a clearly marked
  fallback is more honest than silence or fabrication.
