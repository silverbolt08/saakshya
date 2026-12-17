# Saakshya: workspace redesign and "New IPO" page (design)

Date: 2026-12-17. Status: proposed, awaiting the user's approval.

## Intent

The workspace works but reads as an admin panel. The jury judges the demo and the repo; in the
first minute a judge should see a finished product whose strongest claim — every number carries
its evidence, and no usable value is wrong — is the first thing on screen. Second, the user wants
to show that Saakshya is not limited to the two prepared cases: a person should be able to start
a brand-new IPO from the browser and watch the whole pipeline run, however long it takes.

## Goals

1. Restyle every workspace screen into one bold, consistent visual system.
2. Re-lay out the Dashboard as a verdict page that leads with proof, not with missing fields.
3. Make Fields the hero screen: the click from a number to its highlighted source line is the
   moment the demo turns on.
4. Make the IC Note read as a real document with provenance-coloured numbers.
5. Add a **New IPO** page: upload a prospectus, enter the case settings, start the full pipeline
   (parse, OCR, index, extract with a live model, analyse, render, score) and watch its progress
   live until the new case opens like any other.

## Non-goals

- No new financial logic, metrics, rules or extractors. Recall on unusual layouts stays as it is.
- No change to what any number is or how it is computed. The browser still computes no money,
  metric or percentage.
- No answer key for new cases (accuracy shows "no answer key" instead of a score).
- No multi-user job queue, cancellation UI beyond one Cancel button, or parallel runs: one
  pipeline run at a time across the app.

## Anti-goals (would be failure even if it "works")

- A redesign that breaks the provenance colours, the "Masked – DCM-only" text, the synthetic
  watermark or the "never recommends" rule.
- Visual polish that hides weak results: the BLOCKED (provisional) verdict, unverified gold and
  missing files stay plainly visible.
- A New IPO run that silently sends a confidential document to a non-local model, or silently
  falls back to replay and pretends to be a live run.
- A long run whose progress the user cannot see, or that leaves a half-made case looking finished.

## Constraints (binding, from the project)

- Provenance colours: extracted #2F5EA8, calculated #2E7D32, AI narrative #6A3FA0, exception fill
  #FFE8B0 / text #8A5A00. Palette: ink #0E2A24, saffron #E9A23B, mist #EEF3F0, jade, vermilion.
- Existing tests (77 Vitest, Playwright smoke) find elements by role and accessible name; keep
  those names, or update a test only where its intent is unchanged.
- Server is the only source of numbers and permissions; UI gating stays cosmetic.
- Residency: `generate_for` stays the only LLM entry; only public documents may reach a
  non-local model.
- Every state change goes through `append_event` (audit chain).
- No migrations: new tables mean "delete storage/ and re-seed" — acceptable.
- Ask before new npm or Python dependencies.

## Approaches considered

1. **Restyle in place (chosen for the redesign).** Keep the React + Tailwind + shadcn stack and
   every page; change tokens, layout and components. Lowest risk to the 77 tests and the demo
   smoke; all effort goes to visible quality.
2. **New UI kit / charting library.** More ready-made flash, but new dependencies, a second
   design language next to shadcn, and rework of tested components. Rejected.
3. **Separate marketing-style landing page.** Looks good in screenshots but judges use the
   workspace; it would split effort. Rejected.

For the New IPO run:

1. **Background job in the API process, progress from audit events (chosen).** A `PipelineJob`
   row records stage, status and timestamps; a worker thread runs the existing pipeline
   functions in order; the page polls a status endpoint every 2 s. No new infrastructure.
2. **External queue (Celery/RQ + Redis).** Robust, but new services for a single-node demo.
   Rejected (boring-tech).
3. **CLI only, page shows instructions.** Honest but not what the user asked for. Rejected.

## Design: visual system

- **Header:** dark ink bar, product mark "Saakshya" with the Devanagari साक्ष्य in saffron, case
  name in a large serif, the lifecycle chip, latest-output state, user menu. Tabs become a
  segmented bar with a saffron underline on the active tab (same tab names and roles).
- **Type:** serif display (Cambria stack, as today) at larger sizes for page titles and verdicts;
  Geist for UI; `font-variant-numeric: tabular-nums` on every figure.
- **Surfaces:** mist page background, white cards with soft shadow and 12 px radius, section
  headers with a small icon in a tinted circle (lucide, already installed).
- **Status:** one `StatusBadge` design used everywhere (pill, tinted fill, dot), same labels.
- **Motion:** 150–250 ms fades and rises on load; the PDF highlight pulses once when it lands;
  respects `prefers-reduced-motion`.
- **Synthetic banner:** stays, restyled as a thin saffron stripe with the same text.

## Design: Dashboard (verdict page)

Top to bottom, every value from existing endpoints (summary, policy, scorecard):

1. **Verdict band:** policy conclusion in large type (e.g. "BLOCKED · provisional — rules
   unsigned"), with the reason line from the server; beside it the Gauge for the tightest limit
   rule (server `utilisation_pct`). Masked for viewers as today.
2. **Proof tiles (3–4):** big number + label + target, from the scorecard rows: usable values
   correct ("99 / 99 usable correct · 0 wrong"), Working recalc ("133 formulas · 0 mismatches"),
   traceability ("100 % of cited quotes found"), and extraction vs UNVERIFIED gold shown as INFO
   with its badge. Strings come from the server; the UI does no division.
3. **Pipeline strip:** the stages (Ingest → Parse/OCR → Index → Extract → Verify → Resolve →
   Calculate → Policy → Narrate → Render) as connected chips with their finish times where the
   summary has them.
4. **Facts / metrics / documents:** compact horizontal stacked bars of counts (widths are count
   ratios of server integers, the same allowance as the Gauge; no money involved).
5. **Exceptions:** grouped by kind with counts and severity; each group collapsed until clicked;
   hard blocks listed first. Same dismiss behaviour.
6. **Scorecard:** full table below, restyled.

## Design: Fields (hero screen)

- Three panes as today (list · evidence card · PDF), with a resizable PDF pane.
- Evidence card: field name in serif, value in a large figure with its provenance colour and tag,
  the five gates as a 5-segment bar (pass/fail/n.a. by server data) above the detailed list.
- PDF: the cited quote's box drawn in saffron with a soft glow and one pulse; the page scrolls to
  centre it; a small "p. 334" chip on the card links to it.
- List rows: status pill, mini 5-segment gate bar, value truncated with a tooltip.

## Design: IC Note

- A centred paper page (A4 proportions, subtle shadow), serif body, section numbers.
- Numbers underlined in their provenance colour; AI-narrative sentences with a violet left rule;
  "[cites under-review]" markers shown as amber chips; click opens the source in a side drawer
  with the PDF highlight.
- Recommendation section stays blank-for-committee, labelled.

## Design: other screens

Documents, Conflicts, Metrics, Policy, Outputs, Audit, Login and Cases get the same system:
cards, pills, tabular figures, serif titles. Login becomes a split screen (ink panel with the
tagline, form on mist). The Cases page shows each case as a card (issuer, board, as-of, latest
verdict, latest output state) plus a **New IPO** card.

## Design: New IPO page

### What the user sees

Route `/cases/new`, reachable from the Cases page (for roles with `run`).

1. **Form** (one page):
   - Prospectus PDF (RHP) — required; drag-and-drop; shows file name and size.
   - Issuer name, short case id (slug, suggested from the name, editable, validated
     `^[a-z0-9-]{3,40}$`), board (Mainboard / SME), analysis cut-off (date-time, default now, IST).
   - Offer structure: Fresh issue only / Offer for sale only / Both.
   - Bank industry bucket: a select of the industries in the bank's CME summary (read by the
     server from the CME file), plus "not confirmed" note that the mapping is unconfirmed
     (`industry_mapping_confirmed_by: null`, so 4.3.1 is MANUAL_REVIEW, as for Govindah).
   - Proposed bid (₹ crore, decimal string).
   - Model: the providers the server reports as available (Ollama if reachable, Gemini if a key
     is set). If none is available the Start button is disabled with the reason; replay is not
     offered (no recording exists for a new prospectus).
   - A line stating the expected time ("about 30–60 minutes with the local model") and that the
     bank's synthetic policy and CME are attached automatically.
2. **Run view** after Start (same URL with the job id; survives reload):
   - A vertical stepper of stages: Upload · Parse and OCR · Section map and index · Extract
     (with "field group k of n" and elapsed time) · Verify · Analyse · Render · Score.
   - Each stage: waiting / running (spinner, elapsed) / done (duration) / failed (the error
     message from the server).
   - A live log panel of the last ~20 audit-event lines for this case.
   - Cancel button (stops after the current LLM call; the case stays, marked as cancelled).
   - On success: "Open case" button to the new case's Dashboard; the case also appears on the
     Cases page.

### Rules

- One pipeline job at a time; a second Start gets 409 with "a pipeline run is in progress for
  <slug>".
- The RHP is registered `public`; the bank's synthetic policy PDF and CME are registered
  `confidential` from the shared bank files. Residency is unchanged: the confidential documents
  never reach Gemini (fail-closed `generate_for`).
- The CME for a new case is generated with the issuer's label (single-issuer limit row with 0
  utilised), as `make_synthetic_cme.py --issuer-label` already does, stored under the case's
  storage folder and watermarked.
- Case settings are written to `storage/cases/<slug>/analysis.yaml`; the config loader looks in
  `data/cases/<slug>/` first, then `storage/cases/<slug>/`.
- A failed stage stops the job; the case shows on the Cases page with a "run failed at <stage>"
  badge and a Retry button that resumes from the failed stage.
- The job survives a browser reload but not an API restart: on API start, any job still
  "running" is marked "interrupted" with a Retry button.
- Every stage start/finish/failure is an audit event (`pipeline.stage_started` etc.).
- Docker: the API container reaches the host's Ollama through `SAAKSHYA_OLLAMA_HOST`
  (default `http://host.docker.internal:11434` in compose); if unreachable, the page says so.

### API (new)

- `GET /pipeline/providers` → `[{name, available, reason}]` (read).
- `GET /pipeline/bank-industries` → industries from the bank CME (read).
- `POST /pipeline/runs` (multipart: `rhp` file + JSON `meta`) → 201 `{job_id, slug}` (run);
  422 on bad input with nothing written; 409 when a job is running or the slug exists.
- `GET /pipeline/runs/{job_id}` → `{slug, status, stages:[{name, status, started_at,
  finished_at, detail}], log:[...]}` (read).
- `POST /pipeline/runs/{job_id}/cancel`, `POST /pipeline/runs/{job_id}/retry` (run).

## Testing

- Backend: unit tests for the job runner with a fake provider (stage order, failure stops,
  retry resumes, cancel, one-at-a-time 409, interrupted on restart, residency with a gemini
  fake, audit events), and the routes (permissions, 422 writes nothing).
- Frontend: Vitest for the New IPO form (validation, disabled Start without a provider) and the
  run view (stage states from mocked polling); existing 77 tests kept green.
- Live check: run one real new IPO end to end with Ollama (Govindah's RHP under a new slug is
  enough to prove the path; ~30–50 min), then screenshots of every redesigned screen.

## Left to the builder

Exact spacing, icon choices, animation curves, component splits, how the stage progress for
"Extract" is derived from existing extraction audit events, and polling interval tuning.
