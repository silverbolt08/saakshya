# Saakshya architecture

The short version is in the [README](../README.md#architecture). This page has the longer
diagrams and the data-flow notes. Design authority: [the spec](specs/2026-12-09-saakshya-design.md)
(§0 amendments bind). Key decisions: [docs/adr/](adr/).

## Principles

1. **The backend is the single source of truth.** The React app computes no numbers; it formats
   the decimal strings the API sends.
2. **Append-only.** Every write is a new row plus an audit event. Reading state means taking the
   latest row (the latest override per field and period, the latest transition per version).
   SQLite triggers abort `UPDATE` and `DELETE` on the review and analysis tables.
3. **Deterministic numbers, checked evidence.** The LLM reads and writes; Decimal code computes;
   gates check every quote; YAML rules decide.
4. **Fail closed.** Residency, masking and maker-checker refuse when unsure.

## Pipeline

```mermaid
flowchart TD
    subgraph Ingest["Ingest (saakshya seed / POST /cases/{id}/documents)"]
        M["manifest.yaml: type, owner, tier, version, retrieved_at"] --> REG["ingest/registry.py: SHA-256, immutable original, audit event"]
        REG --> PARSE["parse/pdf.py: text + word boxes per page"]
        PARSE --> OCR["parse/ocr.py (Tesseract eng+hin) and parse/ocr_rapid.py (RapidOCR) on scanned pages"]
        OCR --> SEC["parse/sections.py: TOC section map, page offset"]
        SEC --> IDX["index/page_index.py: BM25 over every page"]
    end
    subgraph Extract["Extract and verify (saakshya extract)"]
        IDX --> ROUTE["route_pages: section-scoped + BM25 candidates"]
        ROUTE --> RULES["extract/rules.py + tables.py: rule extractors"]
        ROUTE --> LLMX["extract/llm_extract.py: JSON-schema value, quote, page"]
        LLMX -. "generate_for (residency guard)" .-> PROV["llm/: replay, ollama, gemini"]
        RULES --> CAND["field_candidates (append-only)"]
        LLMX --> CAND
        CAND --> GATES["verify/: gates 1-5, usable / review / exception"]
        GATES --> GAP["extract/gap_hunt.py: missing mandatory fields hunted over the full index"]
        GAP --> FV["field_values for this run"]
    end
    subgraph Analyse["Analyse (saakshya analyse / regenerate)"]
        FV --> ADM["analyse/admissibility.py: as_of, stale, inadmissible"]
        ADM --> FACTS["analyse/facts.py: source hierarchy, materiality, CONFLICT"]
        FACTS --> OVR["analyse/overrides.py: latest reviewer overrides, pure"]
        OVR --> MET["analyse/metrics.py + dsl.py: Decimal metrics, refusals, lineage"]
        CME["analyse/cme.py: synthetic CME xlsx + proposed bid"] --> MET
        MET --> POL["analyse/policy.py: rules from config/policy_rules.yaml"]
        POL --> EXC["analyse/exceptions.py: six categories, hard blocks"]
        EXC --> RUN["AnalysisRun + rows, one transaction"]
    end
    subgraph Render["Render (saakshya render / regenerate)"]
        RUN --> WORK["render/working.py: 7-tab xlsx with live formulas"]
        WORK --> RECALC["render/recalc.py: pycel recompute, refuse on mismatch"]
        RUN --> NAR["render/narrative.py: placeholders, critic, fallback"]
        NAR --> NOTE["render/note.py: IC Note docx, pdf, json"]
        RUN --> REP["render/reports.py: exception report, audit export"]
        RECALC --> VER["OutputVersion vN: full pack (dcm_only) + masked pack (internal)"]
        NOTE --> VER
        REP --> VER
    end
    VER --> EVAL["eval/: rubric scorecard (saakshya eval all)"]
```

Stage notes:

- **Ingest.** Each original is stored once, by checksum, and never changed. Cite evidence by
  `(document_id, page_no)`, never by a page row id: a re-parse replaces page rows.
- **Extract.** Two independent extractors per field. Each candidate carries a value, the unit as
  written, a period, a page and a verbatim quote. Nothing is overwritten; each run rebuilds its
  `field_values`. "Latest run" means the latest run with an `extraction.run_finished` event.
- **Verify.** Confidence = gates passed ([ADR 0002](adr/0002-five-gates-confidence.md)).
- **Analyse.** Facts are resolved with `config/source_hierarchy.yaml` (RHP rank 1, exchange
  filings, price-band ads and ratings 2, anchor 3, policy and CME 4, snapshots 5). Values that
  disagree beyond `config/materiality.yaml` become CONFLICT with no resolved value; dependent
  metrics are blocked. Any MANUAL_REVIEW rule makes the conclusion BLOCKED; otherwise any FAIL
  makes it BREACH; otherwise CLEAR. It is marked provisional whenever the rules file is not
  signed off (the repo's rules were signed off on 2026-12-18).
- **Render.** Outputs go to `storage/outputs/<slug>/v<N>/` and are never overwritten. Each render
  writes a full pack and a masked pack for viewers.

## Review loop and output workflow

```mermaid
flowchart LR
    F["Fact in latest analysis"] -->|"verify / correct / reject / resolve, with reason"| O["FieldOverride (append-only) + audit event"]
    E["Exception"] -->|"dismiss, with reason (hard blocks one at a time)"| D["ExceptionDismissal + audit event"]
    O --> G["Regenerate = run_analysis + render_outputs"]
    D --> G
    G --> V["New AnalysisRun and OutputVersion v(N+1)"]
    V --> DIFF["diff.py: facts, metrics, rules, exceptions, with the override that caused each change"]
```

```mermaid
stateDiagram-v2
    [*] --> draft: render or regenerate
    draft --> in_review: submit (analyst, reviewer, approver)
    changes_requested --> in_review: submit
    in_review --> approved: approve (approver, not a maker)
    in_review --> changes_requested: return with a reason (approver)
    approved --> [*]
```

- **Overrides never mutate a fact.** `analyse/overrides.py::apply_overrides` sits between fact
  resolution and metric computation. A verify or resolve override applies only while the current
  value still equals the value it replaced; otherwise the fact goes to REVIEW with a reason.
- **A correction must carry its own evidence.** The quote must be on the cited page of a document
  of the same case, and the value must be in the quote; otherwise 422 and nothing is written.
- **Maker-checker** (`workflow.py`). A version's makers are whoever rendered it, authored an
  override applied in its analysis, dismissed one of its exceptions (followed back through carried
  dismissals), or submitted it. A maker's approval gets 409, with the reasons spelled out. So does
  approving a superseded version.
- **Regenerate never errors on narrative.** If the corrected facts change a narrative prompt, the
  replay misses and that section falls back; the version is still written (201).

## Access and masking

- Login: `POST /auth/login` returns an HS256 JWT (480-minute TTL; claims `sub`, `role`, `iat`,
  `exp`). Only `GET /health` and `POST /auth/login` are open. An unknown user and a wrong password
  get the same 401 body. The secret comes from `SAAKSHYA_JWT_SECRET` (at least 32 bytes); the
  built-in dev secret is used only with `SAAKSHYA_DEV=1`. The Docker entrypoint generates a random
  secret into the storage volume when none is given.
- Roles and permissions (`auth.py::require`):

  | permission | analyst | reviewer | approver | viewer |
  |---|---|---|---|---|
  | read | ✓ | ✓ | ✓ | ✓ |
  | run (create case, upload, reparse, regenerate, what-if) | ✓ | ✓ | ✓ | |
  | comment | ✓ | ✓ | ✓ | |
  | review (verify, correct, reject, resolve conflict, dismiss) | | ✓ | ✓ | |
  | submit | ✓ | ✓ | ✓ | |
  | approve or return | | | ✓ | |

- Tiers: public, internal, DCM-only (= the document confidentialities public, internal,
  confidential). Analyst, reviewer and approver have DCM-only clearance; a viewer has internal.
- `access.py` masks, for anyone below DCM-only: every `cme:`, `proposal:` and `threshold:` value;
  every metric that depends on one at any depth; rule measures, thresholds, reasons and inputs;
  the bid; what-if results; confidential documents; policy-breach exception messages; and audit
  before/after values for what-if events and any bid. The masked text is exactly
  `Masked – DCM-only`. A viewer can download only the masked pack.
- Free-text comments and override reasons are not masked (a policy decision left to the bank).

## Data model (SQLite, SQLAlchemy)

| Group | Tables (append-only marked *) |
|---|---|
| Cases and documents | cases, documents, pages, section_spans |
| Extraction | field_candidates*, field_values (rebuilt per run; runs are identified by audit events) |
| Analysis | analysis_runs*, fact_rows*, metric_rows*, policy_rows*, analysis_exceptions*, exception_dismissals* |
| Review | field_overrides*, comments* |
| Outputs | output_versions*, output_transitions* |
| Governance | users, audit_events (hash-chained) |

There are no migrations: after a schema change, delete `storage/` and re-seed. The DB stores
naive UTC; the API returns UTC-aware ISO strings and requires timezone-aware inputs. Amounts are
decimal strings in every API body, never JSON floats.

## LLM layer and residency

```mermaid
flowchart LR
    X["Extractor or narrator"] --> GF["llm/base.py generate_for(provider, documents, ...)"]
    GF --> G{"every document public, or provider local?"}
    G -->|no| RE["ResidencyError: run stops"]
    G -->|yes| RP["llm/replay.py ReplayProvider"]
    RP -->|"replay: recorded answer or ReplayMiss"| OUT["JSON answer"]
    RP -->|"record: call the real model, save atomically"| IN["Ollama (local) or Gemini (cloud)"]
    IN --> OUT
```

Recordings of calls that touched a non-public document go to `data/replay_private/`
(gitignored). See [ADR 0003](adr/0003-residency-fail-closed.md) and
[ADR 0004](adr/0004-record-replay-fixtures.md).

## Deployment (demo)

```mermaid
flowchart LR
    B["Browser :8080"] --> W["web: nginx:alpine, built React app; /api proxied"]
    W --> A["api: python:3.13-slim, uvicorn :8000, Tesseract + RapidOCR"]
    A --> V[("volume saakshya-storage: saakshya.db, originals, page images, outputs, eval, .jwt-secret")]
```

On first start `docker/entrypoint.sh` syncs the users, seeds Tonbo (bid ₹10 crore, with
`--allow-missing`) and Govindah (bid ₹1 crore) from replay fixtures, renders v1 of each, runs
`saakshya eval all --no-determinism` (an exit code of 1 does not stop the start), writes a
`.demo-seeded` marker last and starts uvicorn. The web container waits for the API healthcheck.
