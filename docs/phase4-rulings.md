# Phase 4 (Review and prove): rulings and parked items

These are the decisions the controller made on the user's behalf while executing
`docs/superpowers/plans/2026-12-11-saakshya-phase-4-review-and-prove.md`, which ran
subagent-driven with the user away (standing instruction: build without approvals, merge after
the final review). Each ruling states what it costs if it is wrong. Review them, and reverse any
you disagree with.

## Rulings

1. **Pre-flight.** All 48 gaps found in the plan before Task 1 were closed with the spec as the
   authority; every proposed ruling was accepted. Cost if wrong: small extra diffs.
2. **R1 (Tasks 1, 11).** An empty or blank `SAAKSHYA_JWT_SECRET` counts as unset. Cost if wrong:
   none; a blank secret could never be valid.
3. **R2 (Task 1).** `case_service.create_case` and the registry take an `actor`, so the
   `create_case` event names the user (tested with asha.analyst); the auth-everywhere test
   excludes `/docs/oauth2-redirect`. Cost if wrong: none.
4. **R3 (Task 2).** `applies_when` covers `objects.total_proceeds_utilisation` (the 8
   not-applicable fields of a pure Offer for Sale); `test_policy_engine.py` updated for the
   required `offer_structure`. Cost if wrong: an applicability rule mislabels a field as not
   applicable.
5. **Task 2 review.** A not-applicable field that still has a candidate value becomes REVIEW with
   the reason "value found for a field not applicable to <structure>", failing loud on a config
   error instead of hiding the value. Cost if wrong: an extractor false positive on such a field
   shows as review noise.
6. **R4 (Tasks 3, 5).** `mask_analysis` works on a detached copy, never a live ORM row. Cost if
   wrong: none (a slower copy).
7. **R5 (Tasks 3, 5).** The masked Working withholds threshold cells. Cost if wrong: the masked
   Working has no live rule formulas (see parked items).
8. **R6 (Task 4).** `FactRow` gains a `quote` column (no migration: fresh DB). Cost if wrong: one
   re-seed.
9. **R7 (Task 4).** A verify or resolve override applies only while the current value still
   equals the value it replaced; otherwise the fact goes to REVIEW with a reason. Cost if wrong:
   a re-extraction can make a reviewer re-confirm a value.
10. **R8 (Tasks 4, 5).** `makers()` follows a carried dismissal back to the original dismisser.
    Cost if wrong: none; the stricter reading.
11. **R9 (Task 4).** The dismiss route returns 404 for exception ids outside the URL's case. Cost
    if wrong: none.
12. **R10 (Tasks 5, 7).** The render manifest records `recalc_internal` (the masked Working's
    recalc), and the `output.rendered` event records `seconds`. Cost if wrong: none.
13. **R11 (Task 7).** The determinism check copies the DB (SQLite backup API) and the case's
    original files into a temp dir; `ExtractionScore` gains usable/review correct counters that
    gate calibration reuses. Cost if wrong: none; the real storage is only read.
14. **R12 (Tasks 7, 11).** The Docker entrypoint does not abort when `saakshya eval all` exits 1;
    uvicorn always starts. Cost if wrong: a failed scorecard item does not stop the demo (it is
    still shown on the dashboard).
15. **R13 (Tasks 3, 8, 9).** `/cases` returns the case id; the document list has a scanned-page
    count; conflict alternatives carry highlight boxes; the upload route takes a JSON `meta` form
    field. Cost if wrong: none (small API additions).
16. **R14 (Task 9).** The server sends `utilisation_pct` as a string (measure ÷ threshold × 100,
    ROUND_HALF_UP to 0.01); the frontend does no arithmetic. Cost if wrong: none.
17. **R15 (Tasks 10, 12), corrected in Task 10.** Demo users: `config/users.yaml` has no
    `meera.reviewer`, so **meera.approver** makes the correction, regenerates and submits, and her
    own approval is refused (409); **kabir.approver** approves; vikram.reviewer is the reviewer
    persona; nina.viewer shows the masked view. Cost if wrong: none; maker-checker is shown with
    the real role table.
18. **Task 6 review.** Do the dd-mm-yyyy period-column fix, the stub-date tightening and the
    Govindah narrative recording in Phase 4, because they generalise and make the second case
    credible. Cost: about 1–1.5 h of Ollama time.
19. **Task 6 round 1.** Park the column-model change for bare-date stub columns: it is shared with
    gate 3 and risks Tonbo's zero usable-wrong. Report it honestly instead. Cost if wrong: the SME
    case shows low recall (23/59; revenue and PAT missing).
20. **Task 7.** The cross-check item scores only the method the engine chose for a method pair
    (RoNW average vs closing); the alternate method's rows are listed as "not scored". This
    matches the Phase 3 RoNW method ruling; `config/metrics.yaml` is unchanged. Cost if wrong: an
    alternate-method disagreement is not a scorecard fail (it is still visible in the detail).
21. **Task 8 review.** Use `clsx` + `tailwind-merge` instead of the shadcn `cn` helper and its
    extra dependencies (boring default). Cost if wrong: none.
22. **Task 9.** Do not fabricate a CONFLICT fact in either real case. Neither case has one in the
    evidence held; the demo script says so and shows the correction flow instead. Cost if wrong:
    the conflict resolver is not shown live (it is covered by mocked tests only).
23. **Task 11.** Accept the implementer's deviation: when `SAAKSHYA_JWT_SECRET` is blank, the
    entrypoint generates a random 64-hex secret into the storage volume (`.jwt-secret`, umask 077)
    instead of running with `SAAKSHYA_DEV=1`. Stricter than the plan; the README documents it.
    Cost if wrong: tokens stop working if the volume's secret file is lost (log in again).
24. **Task 12.** The Task 10 screenshots were captured to the scratchpad; Task 12 copies the 14
    PNGs into `docs/demo-screens/` (about 2 MB) and commits them, because the demo script and the
    README link to them and they are the backup-video fallback. Cost if wrong: 2 MB of binary in
    the repo.

## Parked items (known, not fixed in Phase 4)

- **Task 1:**
  - no API-level expired-token test (the unit test covers expiry);
  - `users sync` does not deactivate users removed from `users.yaml`;
  - a password-only change writes an opaque audit event;
  - the DCM clearance check on the what-if route is untested.
- **Task 2:** the rating evidence check reads only the quote, not its page sentence. Tonbo's gold
  quote for the rating lacks the agency name, and `GRADE_RE` rejects "BBB+ by Crisil".
- **Task 3:**
  - fact detail re-scores every candidate per request (1.0–2.5 s);
  - `list_cases` has an N+1 query;
  - fact reasons could echo hidden-document values (unreachable now);
  - no RED run was recorded for `test_highlight`;
  - `mask_audit_event` masks a hidden document's sha256 and file name only in `after`;
  - empty `dcm_metrics` / `hidden_doc_ids` defaults fail open for other callers.
- **Task 4:**
  - `replaced_value` is masked by its cited document only;
  - **free-text comments and override reasons are shown to viewers as written**. The user
    confirmed this on 2026-12-18: viewers see comments; the masks apply to values from
    DCM-only documents, not to what reviewers write;
  - a correction's scale is unchecked (a 10× risk, the same as gate 2);
  - correcting a NOT_APPLICABLE field is allowed;
  - a soft dismissal with a blank reason returns 201.
- **Task 5:**
  - the analysis author (who chose the bid) is not counted as a maker;
  - no DB-level guard against two concurrent approvals;
  - `mask_hidden_documents` is partial (exceptions and policy inputs);
  - note `cite_refs` are keyed on text, and a multi-period `fact_ref` lacks `@period`;
  - a render error during regenerate returns 409 after the new analysis is already written (the analysis stays);
  - output versions from before Task 5 have no tiers and return 404 (re-seed);
  - the masked audit export's hashes do not re-verify (the file says so).
- **Task 6:**
  - two side-by-side quarter-end body dates can read as FY columns (low risk);
  - `_stated_stub` minor;
  - **bare-date stub columns break SME row parsing** (the column model; see ruling 19);
  - the IC Note output map keeps an "Anchor Assessment" section for SME cases, which falls back.
- **Task 7:**
  - gold counts as verified only when every entry is verified (later: score the verified subset
    once at least 75 are);
  - determinism normalisation also applies to content (`exception <n>` ids);
  - the determinism check is not run in the CI suite.
- **Task 8:**
  - a stale panel during `keepPreviousData` (use `isPlaceholderData` to dim);
  - `PdfPane` 401 handling is untested;
  - the backend fact-detail latency above.
- **Task 9:** Gauge and LineageTree have no own tests; ROUND_HALF_UP is untested; policy rules
  are reloaded on every GET; the what-if measure is repeated.
- **Task 10:**
  - `GET /outputs` has no `makers` field, so the Approve button cannot warn a maker in advance
    (the server's 409 is the signal);
  - no eval test with a null ref; the masked render test is weaker with `[None]`;
  - **the scripted correction re-enters `risk.top_customer_concentration` FY2026 = 98.17**, which
    the (unverified) gold set says is the Q1FY2027 value; FY2026 is 77.83 on the same row of RHP
    p.29. The smoke only exercises the mechanics; the demo script tells the presenter to enter
    77.83 (checked: `create_override` accepts it with the quote
    "Top 10 customers 353.48 98.17 2,822.25 77.83").
- **Task 11 (for the final fix wave):**
  - clear `storage/` except `.jwt-secret` before a re-seed (a stray v2 was seen);
  - run the containers as a non-root user;
  - nginx security headers and `X-Forwarded-Proto`;
  - pin the `uv` version;
  - `.dockerignore` should also exclude `**/.env.*`;
  - a comment in `demo.ps1` on where the passwords come from;
  - confirm `.gitignore` needs no change.
- **Environment:** the real repo `storage/` predates the Phase 3–4 tables. Delete it and re-seed,
  or use Docker, before demoing outside Docker.
