# Saakshya Phase 4: Review and Prove Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A reviewer workspace that a bank risk officer could trust. It has these parts:
- **Login and access.** Local JWT login with four roles and masking of DCM-only data.
- **Review actions.** Overrides that never mutate facts, conflict resolution with a written reason, comments and exception dismissal.
- **Output workflow.** Versioned outputs with a draft → in_review → approved / changes_requested workflow and server-side maker-checker.
- **Workspace UI.** A React workspace with click-to-verify PDF highlights.
- **Proof.** A second SME IPO case and `saakshya eval all`, whose rubric scorecard covers both cases.
- **Packaging.** A one-command Docker demo on replay fixtures, CI, and a README with ADRs written for judges.

**Architecture:**
- The backend stays the single source of truth. Every new write is an append-only row plus an `append_event`. Reading the state means taking the latest row: the latest override per (field, period), and the latest transition per output version.
- Overrides are applied as a pure step between `resolve_facts` and `compute_metrics`. A "regenerate" is `run_analysis` + `render_outputs`, which gives a new analysis and a new output version.
- Masking lives in one module, `saakshya/access.py`. It is applied to every API response and to a second, masked output pack.
- The frontend is a thin client over the API. It computes no numbers and only formats the strings it receives.

**Tech Stack:**
- **Backend:** the existing Python 3.13 / FastAPI / SQLAlchemy / Typer stack. The one new package is **PyJWT**. Password hashing uses stdlib `hashlib.scrypt`.
- **Frontend:** a new top-level `frontend/` folder, following spec §11:
  - React + TypeScript + Vite + Tailwind + shadcn/ui, with TanStack Query;
  - **react-pdf** (on `pdfjs-dist`) with a bounding-box highlight overlay;
  - react-router, because the spec names no router and this is the boring default;
  - ESLint with typescript-eslint;
  - Vitest + React Testing Library on jsdom;
  - Playwright for one smoke test and the screenshot capture.
- **Ops:**
  - Docker images `python:3.13-slim` (api) and `node:22-alpine` → `nginx:alpine` (web);
  - docker compose;
  - a GitHub Actions workflow and `scripts/ci.ps1`.

**Spec:** `docs/specs/2026-12-09-saakshya-design.md`. Its §0 amendments are binding and override later sections. This phase draws mainly on §8 (reviewer workflow, versioning, audit), §9 (UI), §10 (evaluation harness), §11 (tech stack), §12 (rubric map), §13 (demo script) and §15. Roadmap: `docs/superpowers/plans/2026-12-09-saakshya-roadmap.md`, Phase 4. Phase 3 rulings and parked items: `docs/phase3-rulings.md`.

## Global Constraints

- **Running commands:**
  - Backend: run from `backend/` with `python -m uv run …`. Test with `python -m uv run pytest -q` (with `SAAKSHYA_STORAGE_DIR` unset) and lint with `python -m uv run ruff check . ../scripts`.
  - Frontend: run from `frontend/` with `npm run lint`, `npm test -- --run` and `npm run build`.
- **Branch and commits:** work on branch `saakshya-phase-4`. Every commit message ends with `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. There is no git remote, so nothing is pushed.
- **Downloads:** the user pre-authorised the downloads this build needs: npm packages, PyJWT, Playwright browsers, Docker base images, and one SME RHP. Log every downloaded **data** file (source URL, retrieved_at with offset, SHA-256, bytes) in that case's `ACQUISITION.md`. Treat a downloaded file as untrusted data: keep it in its own new folder and read it with `python -I`.
- **Audit:** every state change goes through `saakshya.audit.append_event`. That covers overrides, comments, dismissals, transitions, user sync, regenerate (through `run_analysis` / `render_outputs`) and what-if. A refused request writes no row and no event.
- **Append-only:** `FieldOverride`, `Comment` and `OutputTransition` get the same `UPDATE`/`DELETE` abort triggers as the Phase 3 tables (`models.py`, the trigger loop at the end). A fact row is never mutated by a review action.
- **Numbers and time:**
  - Amounts in API bodies and responses are decimal **strings**, never JSON floats.
  - Datetimes in responses come from `saakshya.db.iso_utc`. Datetime inputs must be timezone-aware.
  - The frontend formats strings only. It does no arithmetic on money, metrics or percentages.
- **Schema:** there are no migrations. After a schema change, delete `storage/` and re-seed. Tests build fresh DBs. The real DB at `storage/` is changed only through the CLI, and real-data checks run on a copy in the scratchpad.
- **Auth:**
  - **Secret and tokens:** HS256 JWT. The secret comes from `SAAKSHYA_JWT_SECRET` (env or `backend/.env`) and must be at least 32 bytes. The dev default `DEV_JWT_SECRET` is used **only** when `SAAKSHYA_DEV=1`; otherwise `create_app` raises. The token TTL is 480 minutes, and the claims are `sub`, `role`, `iat` and `exp`.
  - **Open routes:** only `GET /health` and `POST /auth/login` are unauthenticated.
  - **Login failures:** an unknown user and a wrong password give the same 401 body, `{"detail": "invalid credentials"}`.
- **Roles** are the existing `saakshya.domain.Role`: analyst (maker), reviewer (maker), approver (checker) and viewer. Permissions are exactly:

  | permission | analyst | reviewer | approver | viewer |
  |---|---|---|---|---|
  | `read` | ✓ | ✓ | ✓ | ✓ |
  | `run` (create case, upload, reparse, regenerate, what-if) | ✓ | ✓ | ✓ | |
  | `comment` | ✓ | ✓ | ✓ | |
  | `review` (verify, correct, reject, resolve conflict, dismiss exception) | | ✓ | ✓ | |
  | `submit` (send an output version for review) | ✓ | ✓ | ✓ | |
  | `approve` (approve or return an output version) | | | ✓ | |
- **Tiers and masking (A9):**
  - **Data tiers** are `public`, `internal` and `dcm_only`. `Confidentiality.public/internal/confidential` maps one-to-one onto them.
  - **User clearance** is derived from the role: analyst, reviewer and approver get `dcm_only`; viewer gets `internal`.
  - **DCM-only data:** every `cme:`, `proposal:` and `threshold:` value; every metric that depends on one at any depth; each rule's measure display, threshold, reasons and inputs; the analysis `bid_amount`; what-if results; confidential documents; `policy_breach` exception messages; and audit before/after for `policy.what_if` events plus any `bid_amount` key. These are masked for anyone below `dcm_only`.
  - **Masked value:** the text is exactly `Masked – DCM-only` (en dash).
  - **Rendered outputs:** each render writes a full pack (tier `dcm_only`) and a masked pack (tier `internal`). A non-DCM user can only get the masked pack.
- **Provenance colours:** the app uses the Phase 3 palette from `render/style.py`. EXTRACTED is blue `#2F5EA8`, CALCULATED green `#2E7D32` and AI_NARRATIVE violet `#6A3FA0`. EXCEPTION is amber, with fill `#FFE8B0` and text `#8A5A00`.
- **Synthetic data:** any synthetic content shown or exported carries `SYNTHETIC – FOR PROTOTYPE`. Seeded users have fictional names and name no real bank.
- **The engine never recommends.** No screen, API field or output says invest / don't invest. The policy conclusion is `CLEAR` / `BREACH` / `BLOCKED`, marked provisional while the rules are unsigned.
- **Demo provider:** Docker, CI and the eval determinism check use provider `replay` only. No live LLM is needed to run the demo.
- **Exit codes:** CLI exits are 0 ok, 1 failure and 2 input error. API errors are 401 unauthenticated, 403 forbidden, 404 unknown, 409 state conflict and 422 invalid input.

## Review Focus

1. **A bad or missing token, or a role without the permission, writes nothing.** An expired token, a forged signature, `alg: none`, and a viewer calling a write route all get 401/403. No row and no audit event is written. Test: Task 1.
2. **A viewer never sees a DCM-only number through any channel.** The channels are the metrics, policy, exceptions, audit and diff APIs, the note JSON, and every file of the masked pack. The Tonbo CME values `38`, `742`, `212` and the bid `10` must not appear, and nor may any threshold value. Tests: Task 3 (API) and Task 5 (files and diff).
3. **Maker-checker holds when the approver calls the API directly.** An approver who authored an override applied in that version's analysis, dismissed one of its exceptions, rendered it, or submitted it gets 409 on approve. So does any approval of a superseded version. Test: Task 5.
4. **A bad correction is refused with nothing written.** A quote that is not on the cited page, a value that is not in the quote, a whitespace-only reason, or a document from another case gives 422, with no `FieldOverride` and no audit event. Test: Task 4.
5. **Regenerating after an override never errors.** When the changed facts alter a narrative prompt, the replay misses and that section falls back to "AI narrative unavailable – reviewer to draft." The new version is still written, and the API returns 201, never 500. Test: Task 5.

---

## File structure

```
backend/saakshya/
  auth.py                    # Task 1: hashing, JWT, CurrentUser, require(), sync_users
  access.py                  # Task 3: tiers, clearance, dcm_metric_ids, mask_* functions
  review.py                  # Task 4: create_override, add_comment, carry_dismissals
  analyse/overrides.py       # Task 4: apply_overrides (pure)
  workflow.py                # Task 5: output_state, transition, makers
  diff.py                    # Task 5: diff_versions
  eval/checks.py             # Task 7: citation, residency, determinism, calibration, coverage
  eval/scorecard.py          # Task 7: build_scorecard, write_scorecard
  extract/rating.py          # Task 2: rating_evidence_ok
  api/routes_auth.py         # Task 1
  api/highlight.py           # Task 3: highlight_boxes
  api/routes_workspace.py    # Task 3: read endpoints
  api/routes_review.py       # Task 4
  api/routes_outputs.py      # Task 5
  api/routes_eval.py         # Task 7
config/users.yaml            # Task 1
config/eval.yaml             # Task 7
data/cases/<sme>/            # Task 6 (slug chosen in Task 6 Step 1)
frontend/                    # Tasks 8–10
docker/api.Dockerfile, docker/web.Dockerfile, docker/nginx.conf, docker/entrypoint.sh, docker-compose.yml   # Task 11
scripts/ci.ps1, scripts/demo.ps1      # Task 11
README.md, docs/adr/000N-*.md, docs/demo-script.md, docs/architecture.md   # Task 12
```

Modified: `settings.py`, `models.py`, `api/app.py`, `api/routes_cases.py`, `api/routes_documents.py`, `cli.py`, `catalog.py`, `config/field_catalog.yaml`, `analyse/{facts,metrics,policy,exceptions}.py`, `pipeline/{analyse_job,render_job}.py`, `render/{working,note,narrative}.py`, `extract/llm_extract.py`, `groundtruth_check.py`, `scripts/make_synthetic_cme.py`, `.github/workflows/ci.yml`, `data/cases/tonbo/analysis.yaml`.

---

### Task 1: Users, password hashing, JWT and per-route authorization

**Files:**
- Create: `backend/saakshya/auth.py`, `backend/saakshya/api/routes_auth.py` and `config/users.yaml`.
- Modify:
  - `settings.py`: add `jwt_secret: SecretStr | None = None`, `dev: bool = False` (env `SAAKSHYA_DEV`) and `jwt_ttl_minutes: int = 480`.
  - `models.py`: `User` gains `password_hash: str` and `active: bool = True`.
  - `api/app.py`: add the secret check, `sync_users` at startup and `GET /health`, and include the auth router.
  - `api/routes_cases.py` and `api/routes_documents.py`: add a permission dependency on every route.
  - `cli.py`: add the `users` sub-app.
  - `backend/pyproject.toml`: add `pyjwt` with `python -m uv add pyjwt`.
- Test: `backend/tests/test_auth.py` and `backend/tests/test_api_authz.py`. Update `tests/conftest.py` with an `api_client(settings)` fixture and a `login(client, username)` helper. Update `test_api_ingest.py` and `test_whatif.py` so they authenticate.

**Interfaces:**
- Consumes: `Settings`, `User`, `Role`, `append_event` and `get_session` (`api/app.py`).
- Produces (`saakshya/auth.py`):
  - `DEV_JWT_SECRET: str`
  - `Permission = Literal["read","run","comment","review","submit","approve"]`
  - `ROLE_PERMISSIONS: dict[Role, frozenset[Permission]]`, following the Global Constraints table
  - `hash_password(password: str) -> str`, in the format `scrypt$16384$8$1$<salt b64>$<hash b64>`
  - `verify_password(password: str, stored: str) -> bool`, which compares with `hmac.compare_digest`
  - `jwt_secret(settings) -> str`, which raises `RuntimeError("SAAKSHYA_JWT_SECRET is not set (set SAAKSHYA_DEV=1 for the dev default)")`
  - `issue_token(user: User, settings, *, now: datetime | None = None) -> str`
  - `decode_token(token: str, settings) -> dict`, with `algorithms=["HS256"]` and `exp`, `sub` and `role` required; it raises `jwt.PyJWTError`
  - `@dataclass(frozen=True) class CurrentUser`, with `username: str`, `display_name: str`, `role: Role`, the property `clearance -> Literal["internal","dcm_only"]` and `can(p: Permission) -> bool`
  - `current_user(request, session) -> CurrentUser`, a FastAPI dependency that reads `Authorization: Bearer`. It gives 401 for a missing or invalid token and for an inactive or unknown user.
  - `require(p: Permission) -> Callable[..., CurrentUser]`, a dependency that gives 403 `{"detail": "role <role> lacks permission <p>"}`
  - `sync_users(session, path: Path) -> list[str]`, which returns the usernames inserted or updated. It writes one `user.synced` event each (after: username, role, active; never the hash) and does nothing to an unchanged user.
  - API:
    - `POST /auth/login`, body `{username, password}` → `{access_token, token_type: "bearer", user: {username, display_name, role, clearance}}`
    - `GET /auth/me` → the same `user` object
    - `GET /health` → `{"ok": true}`
  - CLI: `saakshya users sync` and `saakshya users hash-password` (reads the password with `typer.prompt(hide_input=True)` and prints the hash).

`config/users.yaml` (synthetic users, fictional names; the passwords are demo-only and are listed in the README's "Demo logins" table in Task 12):
```yaml
# SYNTHETIC – FOR PROTOTYPE. Fictional DCM-desk users for the local demo; no real bank or person.
users:
  - {username: asha.analyst,    display_name: "Asha Rao (Analyst)",      role: analyst,  password_hash: "<scrypt of asha-demo-pass>"}
  - {username: vikram.reviewer, display_name: "Vikram Sen (Reviewer)",   role: reviewer, password_hash: "<scrypt of vikram-demo-pass>"}
  - {username: meera.approver,  display_name: "Meera Pillai (Approver)", role: approver, password_hash: "<scrypt of meera-demo-pass>"}
  - {username: kabir.approver,  display_name: "Kabir Das (Approver)",    role: approver, password_hash: "<scrypt of kabir-demo-pass>"}
  - {username: nina.viewer,     display_name: "Nina Thomas (Viewer)",    role: viewer,   password_hash: "<scrypt of nina-demo-pass>"}
```
Generate each hash with `saakshya users hash-password` and paste it in. Keep the plaintext pattern `<firstname>-demo-pass` only in the README and in the tests' helper.

- [ ] **Step 1: Write the failing unit tests** (`test_auth.py`):
  - `test_hash_roundtrip_and_salted`: hashing twice gives different strings; both verify; a wrong password fails.
  - `test_token_roundtrip`: `decode_token(issue_token(u))["sub"] == u.username` and `["role"] == "reviewer"`.
  - `test_expired_token_rejected`: `issue_token(..., now=utc - 481 min)` → `decode_token` raises.
  - `test_alg_none_and_wrong_secret_rejected`: a token signed with another 32-byte secret, and an unsigned `alg: none` token, both raise.
  - `test_no_secret_without_dev_flag`: `Settings(jwt_secret=None, dev=False)` → `create_app` raises `RuntimeError`; with `dev=True` it starts.
  - `test_short_secret_rejected`: a 16-byte secret → `RuntimeError`.
  - `test_sync_users_inserts_then_noop`: the first sync returns 5 names and writes 5 `user.synced` events; the second returns `[]` and writes 0 events; no event JSON contains `scrypt$`.
  - `test_permissions_table`: `ROLE_PERMISSIONS` equals the Global Constraints table exactly.
- [ ] **Step 2: Run to verify they fail.** Run `python -m uv run pytest tests/test_auth.py -q`. Expected: FAIL (ImportError).
- [ ] **Step 3: Implement `auth.py`, the settings, the `User` columns and the `users` CLI.** `sync_users` validates the YAML with a pydantic model (`extra="forbid"`; the role is a `Role`).
- [ ] **Step 4: Write the failing API tests** (`test_api_authz.py`). Use `api_client` with `Settings(dev=True, …)` and the synced `config/users.yaml`.
  - `test_health_and_login_open`: `/health` gives 200 with no token; a good login gives 200 and a token.
  - `test_login_failure_same_body`: an unknown user and a wrong password both give 401 `{"detail": "invalid credentials"}`.
  - `test_every_route_requires_auth`: iterate over `app.routes` (excluding `/health`, `/auth/login`, `/docs`, `/openapi.json` and `/redoc`); calling each with no token → 401. This test then guards every route added in later tasks.
  - `test_viewer_cannot_write`: viewer → `POST /cases` gives 403, `POST /cases/{slug}/what-if` gives 403, and the audit event count is unchanged.
  - `test_analyst_can_create_case`: 201, and the `case.created` event's actor is `asha.analyst`.
  - `test_inactive_user_token_rejected`: set `active=False` after login → 401.
- [ ] **Step 5: Implement.**
  - `create_app` calls `jwt_secret(settings)` first, then `sync_users(config_dir/"users.yaml")` in the lifespan, when the file exists.
  - Every existing route gets `Depends(require(...))`: reads use `read`; create case, upload, reparse and what-if use `run`.
  - Pass `actor=user.username` wherever a route writes; the what-if currently passes `"api"`.
  - What-if also requires `user.clearance == "dcm_only"`, otherwise 403.
- [ ] **Step 6: Run the full suite and ruff.** Expected: all pass, including the updated Phase 1–3 API tests.
- [ ] **Step 7: Commit** with `feat(auth): seeded users, scrypt hashes, HS256 JWT and per-route permissions`.

---

### Task 2: Hardening: not-applicable fields, rating evidence, fail-closed residency and clean()

This closes four items parked in `docs/phase3-rulings.md`:
- Offer-for-Sale `not_applicable` fields are counted as hard blocks;
- `rating.rating` picks a risk-factor paragraph;
- `field_ok` passes refs that have no fact;
- header, case and section names are not passed through `clean()`.

**Files:**
- Create: `backend/saakshya/extract/rating.py`.
- Modify:
  - `catalog.py`: add `FieldSpec.applies_when: list[OfferStructure] | None = None`, where `OfferStructure = Literal["fresh_only","ofs_only","fresh_and_ofs"]`. None means always.
  - `config/field_catalog.yaml`: `applies_when: [fresh_only, fresh_and_ofs]` on `objects.debt_repayment_amount`, `objects.capex_amount`, `objects.working_capital_amount`, `objects.general_corporate_purposes`, `issue.fresh_issue_size`, `issue.fresh_issue_shares` and `issue.minimum_subscription`; and `applies_when: [ofs_only, fresh_and_ofs]` on every OFS-only field (the selling-shareholder and OFS-size fields; list them in the report).
  - `analyse/policy.py`: `CaseAnalysisConfig.offer_structure: OfferStructure`, required.
  - `data/cases/tonbo/analysis.yaml`: add `offer_structure: ofs_only`.
  - `analyse/facts.py`: `FactStatus` gains `"NOT_APPLICABLE"`, and `resolve_facts` takes `offer_structure: OfferStructure | None = None`.
  - `analyse/metrics.py`: a NOT_APPLICABLE input → MISSING_INPUT, with the reason "<ref> not applicable".
  - `analyse/exceptions.py`: NOT_APPLICABLE produces no exception.
  - `pipeline/analyse_job.py`: pass `case_cfg.offer_structure` through.
  - `groundtruth_check.py`: run the consistency check below.
  - `extract/llm_extract.py`: apply the rating check where a found item becomes a `FieldCandidate` (`_candidate`). Confirm that the gap hunt builds its candidates through `_candidate` too; if it does not, apply the same check there.
  - `render/narrative.py`: `field_ok` fails closed.
  - `render/note.py`: pass every string through `clean()`.
  - `render/working.py` and `render/note.py`: give a NOT_APPLICABLE fact the text `Not applicable – <reason>`, grey `808080`, and not an exception.
- Test: `test_facts.py`, `test_exceptions.py`, `test_groundtruth_check.py`, a new `test_rating_evidence.py`, `test_narrative.py` and `test_note.py`.

**Interfaces:**
- Produces:
  - `catalog.OfferStructure`
  - `FieldSpec.applies_when`
  - `extract/rating.py: rating_evidence_ok(value: str, quote: str) -> bool`. It is True only when both hold:
    - the value contains a grade token matching `(AAA|AA|A|BBB|BB|B|C|D)(\+|-|−)?` (as `analyse.policy.rating_grade` parses it);
    - the same grade appears in the quote, in the same sentence as an agency name from `("CRISIL","Crisil","ICRA","CARE","India Ratings","IND","Acuité","Acuite","Brickwork","Infomerics")`.
  - `Fact.status` may be `"NOT_APPLICABLE"`, and its `reasons` holds `"not applicable to <offer_structure>"`.

- [ ] **Step 1: Write the failing tests.**
  - `test_ofs_fields_not_applicable`: with `offer_structure="ofs_only"`, `objects.capex_amount` with no candidates → NOT_APPLICABLE, not MISSING. With `fresh_and_ofs` → MISSING.
  - `test_not_applicable_is_not_an_exception`: `build_exceptions` over a NOT_APPLICABLE critical fact gives no item.
  - `test_metric_with_not_applicable_input_is_missing_input`.
  - `test_groundtruth_not_applicable_matches_catalog`: the check reports `CONFIG problem` for a gold `not_applicable` entry whose field has `applies_when: None`. It also reports one for a `found` entry whose field the case's `offer_structure` excludes. Tonbo's real files give no such problem.
  - `test_rating_evidence`:
    - True for `("CRISIL BBB+/Stable", "…rated CRISIL BBB+/Stable by Crisil Ratings Limited…")`;
    - False for a risk-factor sentence with no grade;
    - False when the grade and the agency are in different sentences;
    - False for the value `"Stable"`.
  - `test_rating_without_evidence_stored_not_found`: a FakeProvider item for `rating.rating` whose quote is the Tonbo risk-factor paragraph is stored as `status="not_found"` with `error="no rating grade beside an agency name"`.
  - `test_field_ok_fails_closed`: a metric whose `field:` input has no fact is absent from `allowed_facts(..., documents=…)`.
  - `test_clean_applied_to_names`: a case name containing `\x07` and a section name containing `\x0b` → the docx and the PDF text contain neither character, and the rest of the name is intact.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the edits listed under Files.
- [ ] **Step 4: Run on real data** (a copy of `storage/` in the scratchpad): `saakshya extract tonbo --provider replay`, `saakshya analyse tonbo --bid 10`, `saakshya eval extraction tonbo --include-unverified`.
  - **Expected:** usable-wrong stays 0.
  - The 7 OFS fields from the gold set are NOT_APPLICABLE and are no longer hard blocks. Report the hard-block count before (30) and after.
  - `rating.rating` is MISSING, or carries a grade.
- [ ] **Step 5: Run the full suite and ruff, then commit** with `fix: not-applicable fields by offer structure, rating evidence, fail-closed residency, clean names`.

---

### Task 3: Workspace read API, gate details on facts, highlights and masking

**Files:**
- Create: `backend/saakshya/access.py`, `backend/saakshya/api/highlight.py` and `backend/saakshya/api/routes_workspace.py`.
- Modify:
  - `analyse/facts.py`: `Fact.gates: tuple[dict, ...] = ()`, each `{"gate": int, "result": "pass"|"fail"|"n/a", "detail": str}`, filled from the chosen `Scored.results`.
  - `models.FactRow`: add `gates_json`.
  - `pipeline/analyse_job.py`: `_fact_row` and `load_analysis` round-trip `gates`.
  - `analyse/metrics.py`: `MetricStatus` gains `"MASKED"`.
  - `api/routes_documents.py`: tier checks on documents.
  - `api/app.py`: include the router.
- Test: `backend/tests/test_access.py`, `backend/tests/test_highlight.py` and `backend/tests/test_workspace_api.py`.

**Interfaces:**
- Consumes: `CurrentUser`/`require` (Task 1), `load_analysis`, `latest_analysis`, `LoadedAnalysis`, `load_metrics`, `verify_chain`, `quote_on_page`, `normalise_text` and `doc_label`.
- Produces:
  - `access.py`:
    - `Tier = Literal["public","internal","dcm_only"]`
    - `MASKED_TEXT = "Masked – DCM-only"`
    - `doc_tier(doc: Document) -> Tier`
    - `can_see(clearance, tier) -> bool`
    - `dcm_metric_ids(specs: list[MetricSpec]) -> frozenset[str]`: the metrics with a `cme:`, `proposal:` or `threshold:` ref at any depth
    - `mask_analysis(analysis: LoadedAnalysis, specs, clearance) -> LoadedAnalysis`: a new object, with the input untouched. For a non-DCM clearance:
      - each DCM metric gets `status="MASKED"`, `result=None`, `display=MASKED_TEXT`, `inputs=()`, `reason=None` and `cross_check=None`;
      - each rule keeps `rule_id`, `title` and `status`, while `measure_display`, `threshold` and `reasons` become `MASKED_TEXT`, and `inputs` becomes `()`;
      - `run.bid_amount` becomes None;
      - every `policy_breach` exception message becomes `"<entity_id> <status word> – details masked (DCM-only)"`, and so does every exception whose entity is a DCM metric;
      - `policy.reasons` becomes `(MASKED_TEXT,)`.
      - A `dcm_only` clearance returns the input unchanged.
    - `mask_audit_event(d: dict, clearance) -> dict`
  - `api/highlight.py`:
    - `Box = TypedDict("Box", {"x0": float, "y0": float, "x1": float, "y1": float})`
    - `highlight_boxes(words: list[dict], quote: str) -> list[Box]`. Tokens are normalised with `normalise_text` and lowercased. The function finds the first contiguous run of page words equal to the whole quote's tokens; if there is none, it takes the longest run of at least 3 tokens. It returns one box per text line, the union of that line's word boxes; words share a line when their `y0` values are within 2 pt. Coordinates are PDF points with a top-left origin.
  - `routes_workspace.py`, all `read` routes. Every analysis-backed payload passes through `mask_analysis` for the caller's clearance.
    - `GET /cases` → `[{slug, issuer_name, issue_profile, lifecycle_stage, as_of, latest_analysis_id, conclusion, provisional, latest_version, latest_state}]`. `latest_state` is None until Task 5 adds the workflow.
    - `GET /cases/{slug}/summary` → the case fields plus:
      - `documents` counts by parse status;
      - `facts` counts by status;
      - `metrics` counts by status;
      - `exceptions`, counts by category × severity and the open hard blocks;
      - `pipeline`, the last `extraction.run_finished`, `analysis.finished` and `output.rendered` event times and ids.
    - `GET /cases/{slug}/facts?status=&category=` → a list of `{field_id, label, category, period, status, value, unit, basis, gates, gates_passed, citation: {document_id, page_no, doc_label, quote} | null, alternatives, suggested_candidate_id, reasons, stale, retrieved_at}`.
    - `GET /cases/{slug}/facts/{field_id}?period=` → that item plus:
      - `page: {width_pt, height_pt, printed_page_no}`;
      - `highlight: [Box]`;
      - `candidates`: every candidate for that (field, period) in the analysis's extraction run, as `{id, extractor, value, document_id, page_no, quote, status, gates}`.
    - `GET /cases/{slug}/metrics` → MetricResults as JSON. Decimals are strings; each `inputs` item carries `ref`, `value`, `status` and `source`.
    - `GET /cases/{slug}/policy` → `report_to_dict` of the masked report.
    - `GET /cases/{slug}/exceptions` → each item `{id, category, severity, hard_block, entity_type, entity_id, period, message, dismissal}`.
    - `GET /cases/{slug}/audit?limit=100&offset=0` → events (iso_utc) after `mask_audit_event`.
    - `GET /cases/{slug}/audit/verify` → `{ok, checked, first_bad_event_id}`.
    - Documents: `GET /documents/{id}/file`, `/pages/{n}` and `/pages/{n}/image` give 403 when `not can_see(clearance, doc_tier(doc))`. `GET /cases/{case_id}/documents` lists every document, but marks the hidden ones `{"masked": true}` and omits their `source_url` and `storage` fields.

- [ ] **Step 1: Write the failing tests.**
  - `test_highlight_exact_run`: words `"Profit for the year 924.1"` on one line → one box spanning those words. A quote broken across two lines → two boxes.
  - `test_highlight_none_when_absent` → `[]`.
  - `test_dcm_metric_ids`: from the real `config/metrics.yaml`, the set contains `bank_holding_pct`, `industry_headroom`, `stop_loss_level` and `issuer_exposure_after_bid`, and does not contain `ebitda_margin` or `market_cap_at_upper`.
  - `test_mask_analysis_viewer`: for a Tonbo-like analysis at bid 10, the JSON dump of the masked object contains none of `"38"`, `"48"`, `"742"`, `"212"`, `"10"` as the bid, or `"50"` as a threshold. Rule statuses are kept, and the input object is unchanged.
  - `test_mask_analysis_dcm_identity`.
  - `test_fact_gates_roundtrip`: `run_analysis` then `load_analysis` keeps the 5 gate dicts.
  - API (`test_workspace_api.py`, on a DB fixture with one analysis):
    - `test_viewer_policy_masked_reviewer_full`: the viewer's `/policy` holds `MASKED_TEXT` and no CME number; the reviewer's holds `"38 + 10"` in a 4.3.1 reason.
    - `test_viewer_audit_masks_what_if`: after a what-if, the viewer's `/audit` shows that event's `after` as `{"masked": "DCM-only"}`, and `/audit/verify` still gives `ok: true`.
    - `test_viewer_cannot_open_confidential_doc`: the CME and policy documents give 403 on `/file` and on `/pages/1` for the viewer, and 200 for the reviewer.
    - `test_fact_detail_has_highlight_and_candidates`.
    - `test_amounts_are_strings`: walk the JSON of `/metrics` and `/facts`; no value is a JSON float.
    - `test_unknown_case_404`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the full suite and ruff, then commit** with `feat(api): workspace read API with gate details, highlights and DCM-only masking`.

---

### Task 4: Overrides, conflict resolution, comments and exception dismissal

**Files:**
- Create: `backend/saakshya/review.py`, `backend/saakshya/analyse/overrides.py` and `backend/saakshya/api/routes_review.py`.
- Modify:
  - `models.py`: add `FieldOverride` and `Comment`, both append-only, plus the `FactRow` columns `override_id` and `review_state`.
  - `analyse/facts.py`: `Fact` gains `override_id: int | None = None` and `review_state: ReviewState = "extracted"`.
  - `pipeline/analyse_job.py`: apply the overrides and carry the dismissals.
  - `api/app.py`: include the router.
- Test: `backend/tests/test_overrides.py`, `backend/tests/test_review_api.py` and `backend/tests/test_comments.py`.

**Interfaces:**
- Consumes: `quote_on_page`, `value_in_quote` and `Scale` (`verify/gates.py`); `latest_analysis` and `load_analysis`; `dismiss_exceptions` and `BulkDismissError`; `require`.
- Produces:
  - `ReviewState = Literal["extracted","verified","corrected","rejected","conflict_resolved"]`
  - `OverrideAction = Literal["verify","correct","reject","resolve"]`
  - `FieldOverride` columns: `id`, `case_id`, `field_id`, `period`, `action`, `value`, `unit`, `scale`, `replaced_value`, `replaced_status`, `chosen_candidate_id`, `document_id`, `page_no`, `quote`, `reason` (non-blank, CHECK `length(trim(reason)) > 0`), `actor`, `based_on_analysis_id`, `created_at`.
  - `Comment` columns: `id`, `case_id`, `entity_type` (CHECK in `field|metric|rule|note_section|exception|output`), `entity_id`, `period`, `body` (non-blank), `actor` and `created_at`.
  - `review.create_override(session, case_slug, *, field_id, period, action, actor, reason, value=None, scale="none", candidate_id=None, document_id=None, page_no=None, quote=None, settings=None) -> FieldOverride`. It writes one `field.override` event, with `before={value, status}`, `after={action, value, citation}` and the reason. The caller commits. It raises `LookupError` (unknown case, field or period → 404) or `ValueError` (→ 422). The validation, in order:
    1. The reason is non-blank after `strip()`.
    2. The field is in the catalog for the case profile, and (field, period) exists in the latest analysis's facts.
    3. **verify:** the fact is OK or REVIEW.
    4. **correct:** `value`, `document_id`, `page_no` and `quote` are all given; the document belongs to the case; the page exists; `quote_on_page(quote, page.text, ocr=page.is_scanned)`; and `value_in_quote(value, unit, quote, scale)`.
    5. **resolve:** the fact is CONFLICT, and either `candidate_id` is one of its alternatives, or the value plus a citation passes the `correct` checks.
    6. **reject:** no other inputs are needed.
  - `review.add_comment(session, case_slug, *, entity_type, entity_id, period, body, actor) -> Comment`, which writes a `comment.added` event.
  - `analyse/overrides.py: apply_overrides(facts: list[Fact], overrides: list[FieldOverride], candidates: dict[int, FieldCandidate]) -> list[Fact]`. This is pure. The latest override (by id) per (field, period) wins. The results:
    - **verify** → status OK, value kept, `review_state="verified"`.
    - **correct** → status OK, value / document / page / quote from the override, `review_state="corrected"`.
    - **reject** → status MISSING, value None, `review_state="rejected"`.
    - **resolve** → status OK, with the value and citation from the chosen candidate or from the override, and `review_state="conflict_resolved"`.
    - Every override sets `override_id` and appends the reason `"<action> by <actor>: <reason>"`.
  - `review.carry_dismissals(session, new_analysis_id) -> int`. For each exception of the new analysis whose `(category, entity_type, entity_id, period, message)` equals a dismissed exception of the case's previous analysis, it writes a dismissal with `actor="system"` and the reason `"carried from exception <old id>: <old reason>"`, plus one `exception.dismissed` event. It returns the count.
  - API:
    - `POST /cases/{slug}/overrides` (`review`), with body `{field_id, period, action, reason, value?, scale?, candidate_id?, document_id?, page_no?, quote?}` → 201 and the override JSON.
    - `GET /cases/{slug}/overrides` (`read`).
    - `POST /cases/{slug}/comments` (`comment`) → 201.
    - `GET /cases/{slug}/comments?entity_type=&entity_id=` (`read`).
    - `POST /cases/{slug}/exceptions/dismiss` (`review`), with body `{exception_ids: [int], reason}` → 201. `BulkDismissError` gives 409; any other `ValueError` gives 422.
  - `run_analysis` loads the case's overrides once, and calls `apply_overrides` after `resolve_facts` and `apply_basis_map` and before the metrics. `analysis.finished.after` gains `overrides_applied: [ids]`. After the rows are inserted, it calls `carry_dismissals` in the same transaction.

- [ ] **Step 1: Write the failing unit tests** (`test_overrides.py`):
  - `test_correct_never_mutates_fact_rows`: correct a fact, then re-analyse. The old analysis's FactRow is unchanged; the new one has the corrected value, `review_state="corrected"` and `override_id`. An `UPDATE` on `field_overrides` raises.
  - `test_correct_requires_quote_on_page`: a quote that is not on the page → ValueError, zero overrides and zero events.
  - `test_correct_requires_value_in_quote`: the value `852.19` with a quote holding `852.18` → ValueError.
  - `test_blank_reason_refused`: `"   "` → ValueError. The DB CHECK also refuses a direct insert.
  - `test_resolve_picks_alternative`: the Tonbo-like issue-size CONFLICT (852.18 RHP vs 852.09 filing). Resolving with the filing candidate's id → the fact is OK at 852.09, citing the filing page, with `conflict_resolved`. The dependent metrics are no longer BLOCKED.
  - `test_resolve_requires_conflict`: resolving an OK fact → ValueError.
  - `test_resolve_rejects_foreign_candidate`: a candidate id that is not among the alternatives → ValueError.
  - `test_reject_makes_missing_and_raises_exception`: rejecting a critical field → MISSING, plus a `missing_field` hard block in the new analysis.
  - `test_latest_override_wins`.
  - `test_carry_dismissals`: dismiss a soft exception, re-analyse with no change → it is dismissed again by `system`, citing the old id. Change the message (a different value) → it is not carried.
  - `test_comment_append_only_and_audited`.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement** the models, `review.py`, `overrides.py` and the `run_analysis` hook.
- [ ] **Step 4: Write the failing API tests** (`test_review_api.py`):
  - `test_analyst_cannot_override` → 403.
  - `test_reviewer_override_201_and_actor`.
  - `test_bad_correction_422_nothing_written`: covers each refusal in Review Focus 4, including a document from another case. The override count and the event count are unchanged.
  - `test_dismiss_bulk_with_hard_block_409`.
  - `test_dismiss_single_hard_block_needs_reason_422`.
  - `test_viewer_cannot_comment` → 403.
- [ ] **Step 5: Implement the routes.** Run the full suite and ruff.
- [ ] **Step 6: Commit** with `feat(review): append-only overrides, conflict resolution, comments and dismissal API`.

---

### Task 5: Output workflow, maker-checker, masked packs, note JSON and version diff

**Files:**
- Create: `backend/saakshya/workflow.py`, `backend/saakshya/diff.py` and `backend/saakshya/api/routes_outputs.py`.
- Modify:
  - `models.py`: add `OutputTransition`, append-only.
  - `pipeline/render_job.py`: write the masked pack, the note JSON and tiers in the manifest.
  - `render/working.py` and `render/note.py`: handle the `MASKED` status as text, and give `NoteLine` structured refs.
  - `api/routes_workspace.py`: fill `latest_state`.
  - `api/app.py`: include the router.
- Test: `backend/tests/test_workflow.py`, `backend/tests/test_diff.py`, `backend/tests/test_masked_render.py` and `backend/tests/test_outputs_api.py`.

**Interfaces:**
- Consumes: `render_outputs`, `run_analysis`, `load_analysis`, `mask_analysis`, `MASKED_TEXT`, `FieldOverride`, `ExceptionDismissal`, `OutputVersion` and `require`.
- Produces:
  - `OutputState = Literal["draft","in_review","changes_requested","approved"]`
  - `OutputTransition` columns: `id`, `output_version_id`, `action` (`submit|return|approve`), `from_state`, `to_state`, `actor`, `reason`, `created_at`.
  - `workflow.output_state(session, output_version_id) -> OutputState`: the `to_state` of the latest transition, or `"draft"`.
  - `workflow.makers(session, ov: OutputVersion) -> set[str]`: the actor of `output.rendered` for that version, the actors of every `FieldOverride` whose id is in that analysis's `overrides_applied`, the actors of every non-`system` dismissal of that analysis's exceptions, and the actors of every `submit` on that version.
  - `workflow.transition(session, case_slug, version: int, action, *, user: CurrentUser, reason: str | None) -> OutputTransition`. It writes `output.<action>` with before/after states and the reason. The allowed moves:

    | action | from | to | who | extra |
    |---|---|---|---|---|
    | submit | draft, changes_requested | in_review | `submit` | |
    | return | in_review | changes_requested | `approve` | reason required |
    | approve | in_review | approved | `approve` | `user.username ∉ makers(ov)` |

    Errors:
    - A move from the wrong state → `StateError` (409).
    - A version that is not the latest for the case → `StateError("superseded by v<N>")` (409).
    - A maker who approves → `MakerCheckerError` (409), naming which kind of maker the user is.
    - A permission failure → 403, from the route.
  - `diff.diff_versions(session, case_slug, a: int, b: int, *, clearance) -> dict`, with:
    - `facts`: `[{field_id, period, before: {status, value}, after: {status, value}, cause}]`;
    - `metrics`: `[{metric_id, period, before: display, after: display}]`;
    - `rules`: `[{rule_id, before, after}]`;
    - `conclusion: {before, after}`;
    - `exceptions: {added, removed}`, matched by `(category, entity_type, entity_id, period)`;
    - `bid: {before, after}`;
    - `causes`: the overrides applied in b but not in a, as `{id, action, field_id, period, actor, reason}`.

    A fact's `cause` is the override id that changed it, or None. Both analyses go through `mask_analysis` before the comparison.
  - `NoteLine` gains `refs: tuple[tuple[int, int], ...]`, the `(document_id, page_no)` per citation, and `fact_ref: str | None`, which is `"field:<id>@<period>"` for an EXTRACTED line (no `@` part when the period is null) and None otherwise. `build_note` fills both from facts.
  - `render_outputs` additionally:
    - writes `IC_Note_v<N>.json` (the Note as JSON: sections, lines with tag, label, text, citations, refs, exception);
    - writes the whole pack again under `v<N>/internal/`, built from `mask_analysis(analysis, specs, "internal")`, with Working recalc verified (0 mismatches) and with audit exports masked through `mask_audit_event`;
    - adds `"tiers": {"dcm_only": [names], "internal": ["internal/<name>", …]}` to `manifest.json`.

    Narratives are drafted once, from the full analysis. The masked note re-fills placeholders from the masked analysis, so a DCM metric placeholder fills as `Masked – DCM-only`.
  - API:
    - `GET /cases/{slug}/outputs` (`read`) → `[{version, analysis_id, provider, created_at, state, files: [visible names]}]`.
    - `POST /cases/{slug}/regenerate` (`run`), with body `{bid_amount?: str}`. It calls `run_analysis` (the latest finished extraction; the bid is the given one, else the latest analysis's bid), then `render_outputs(provider_name=settings.render_provider)`, and returns 201 `{version, analysis_id}`. Add `Settings.render_provider: str = "replay"`.
    - `POST /cases/{slug}/outputs/{version}/transitions` (`submit`, or `approve` for return/approve), with body `{action, reason?}` → 201.
    - `GET /cases/{slug}/outputs/{version}/transitions` (`read`).
    - `GET /cases/{slug}/outputs/{version}/files/{name}` (`read`). This serves `v<N>/<name>` to `dcm_only` users and `v<N>/internal/<name>` to everyone else. A `?tier=internal` parameter lets a DCM user fetch the masked file. Any name not listed in the manifest gives 404, which also blocks path traversal.
    - `GET /cases/{slug}/outputs/{version}/note` (`read`) → the note JSON for the caller's tier.
    - `GET /cases/{slug}/diff?from=&to=` (`read`).

- [ ] **Step 1: Write the failing workflow tests** (`test_workflow.py`, on a fixture with v1 rendered by `vikram.reviewer`):
  - `test_happy_path`: submit (vikram) → approve (kabir) → approved. There are 2 transitions, 2 events and `verify_chain` ok.
  - `test_return_needs_reason_then_resubmit`.
  - `test_wrong_state_409`: approving a draft.
  - `test_maker_cannot_approve_override_author`: meera makes an override → regenerate v2 (rendered by vikram) → vikram submits → meera approves → `MakerCheckerError` naming "override". kabir approves → ok.
  - `test_submitter_cannot_approve`: meera submits v1 → meera approves → MakerCheckerError.
  - `test_superseded_version_refused`: rendering v2 → approving v1 gives 409 "superseded by v2".
  - `test_transition_rows_append_only`.
- [ ] **Step 2: Write the failing render, diff and API tests.**
  - `test_masked_pack_has_no_dcm_numbers`: render at bid 10. Every file under `v1/internal/` (xlsx cell values via openpyxl, docx text, PDF text via PyMuPDF, json) contains no `"742"`, no `"212"`, no CME `"38"` and no bid `"10"` in an amount cell, while the full pack does. Masked Working recalc: 0 mismatches.
  - `test_note_json_refs`: every EXTRACTED line has `refs` with `len == len(citations)` and a `fact_ref`, and each ref's (document, page) exists.
  - `test_diff_after_override`: correct a value → v2. `diff_versions(1, 2)` lists that fact with `cause == override.id`, the changed metrics, and `causes` holding the override. A viewer's diff masks the DCM metrics.
  - `test_regenerate_replay_miss_falls_back` (Review Focus 5): a ReplayProvider over an empty replay dir → 201; the manifest narrative statuses are `fallback`; and `output.rendered` is written.
  - `test_file_download_by_tier`: the viewer gets the internal variant, which has no `742`; the reviewer gets the full one; `name=../../saakshya.db` → 404.
  - `test_viewer_cannot_regenerate_or_submit` → 403.
- [ ] **Step 3: Run to verify they fail.**
- [ ] **Step 4: Implement.** `render_outputs` stays all-or-nothing: if the masked pack fails, nothing is written (same temp-folder rule as Phase 3).
- [ ] **Step 5: Run on real data** (scratchpad copy):
  1. extract replay;
  2. analyse at bid 10;
  3. render;
  4. correct one REVIEW fact as a reviewer through `create_override` (a real page and quote);
  5. regenerate;
  6. diff v1 → v2.

  Report the diff, the masked-pack recalc and the listings of both folders.
- [ ] **Step 6: Run the full suite and ruff, then commit** with `feat(workflow): output states with maker-checker, masked output packs, note JSON and version diff`.

---

### Task 6: The second case, an SME IPO

**Files:**
- Create: `data/cases/<sme>/` with:
  - `manifest.yaml`;
  - `analysis.yaml`;
  - `ACQUISITION.md`;
  - `ground_truth.yaml`;
  - `GROUND_TRUTH_NOTES.md`;
  - `public/rhp.pdf`;
  - `synthetic/investment_policy_scanned.pdf`, a copy of Tonbo's;
  - `synthetic/cme_summary_<as_on>.xlsx`.
- Also: the new replay fixtures under `data/replay/ollama/`; the section in `docs/bakeoff.md`; `scripts/make_synthetic_cme.py` (add `--issuer-label` and `--out`); and `backend/tests/test_sme_case.py`.

**Interfaces:**
- Consumes: `saakshya seed`, `saakshya extract`, `saakshya analyse`, `saakshya render`, `saakshya groundtruth check`, `saakshya eval extraction` and `OfferStructure` (Task 2).
- Produces:
  - the case slug `<sme>`, the issuer's first word in lowercase (for example `acme`), which Task 7's case discovery and Task 12's docs use;
  - the case's `issue_profile: sme`.

- [ ] **Step 1: Choose the issue and log it.**
  - **Criteria, in order:**
    1. listed on NSE Emerge or BSE SME;
    2. RHP dated 2026, latest first;
    3. the RHP PDF downloads with a plain HTTPS GET (curl) from the exchange archive, the issuer's site or a BRLM's site;
    4. it has a text layer, not scanned;
    5. it has a fresh-issue component, so the objects fields are exercised;
    6. at most 450 pages.
  - Download it into a new, empty scratchpad folder, check that it opens with PyMuPDF (run under `python -I`), then copy it to `public/rhp.pdf`.
  - Record in `ACQUISITION.md` the same columns as Tonbo's: source URL, retrieved_at with offset, SHA-256, bytes and pages. Add two lines on why this issue was chosen, and name the rejected candidates.
- [ ] **Step 2: Write the case files.**
  - **`manifest.yaml`:** the issuer's legal name; `issue_profile: sme`; `lifecycle_stage: pre_anchor`; and `as_of` set to 18:00 IST on the day before the issue opens. The documents are the RHP (public, rank 1) and the two synthetic files (confidential, `is_synthetic: true`).
  - **`analysis.yaml`:**
    - `offer_structure` as the RHP's "The Offer" section states it;
    - `cme_issuer_label` set to the issuer's short name;
    - `bank_industry` set to an industry label that exists in the CME, or a new industry row added by the generator;
    - `industry_mapping_confirmed_by: null` (honest: unconfirmed, so 4.3.1 is MANUAL_REVIEW);
    - `rating_licence_cleared: false`.
  - **The CME:** generate `synthetic/cme_summary_<as_on>.xlsx` with `scripts/make_synthetic_cme.py --issuer-label <Short> --out …`. It is the same synthetic bank and holdings, plus a "Single issuer (<Short>)" limits row with 0 utilised, watermarked. Tonbo's file must stay byte-identical; check its SHA-256 before and after.
- [ ] **Step 3: Pre-fill the gold set (about 40 entries)** from the RHP pages by reading the page text, independently of the pipeline, as spec §15 prescribes. Use the same schema as Tonbo, with `verified_by: null`.
  - **Coverage:** the issuer basics; the offer (face value, lot size, issue shares, fresh/OFS split); capital structure pre/post; the promoter holding pre/post; restated revenue, EBITDA, PAT, net worth and borrowings for 3 FYs plus the stub if present; EPS; RoNW; NAV; the BRLM; the registrar.
  - Include `not_applicable` entries only where the catalog's `applies_when` excludes the field for this `offer_structure`.
  - **Run:** `saakshya groundtruth check <sme>`. Expected: exit 0, every `found` entry PASS.
- [ ] **Step 4: Seed and extract.** On a scratchpad copy of `storage/`, with `SAAKSHYA_TESSDATA_DIR` set:
  1. `saakshya seed <sme>`;
  2. `saakshya extract <sme> --provider none` (rules only);
  3. `saakshya extract <sme> --provider ollama --record` (live, local);
  4. `saakshya extract <sme> --provider replay`.
  - **Expected:** the replay counts equal the recorded run's counts.
  - Then run `analyse <sme> --bid 1` (an SME-sized bid, ₹1 Cr) and `render <sme> --provider replay`.
- [ ] **Step 5: Report honestly.** Add an "SME case" section to `docs/bakeoff.md` with:
  - `eval extraction <sme> --include-unverified` for rules-only and for rules + qwen2.5:7b: correct, usable-wrong, review-wrong and missed;
  - the section-map hits;
  - the policy result. For example, 4.2.2 is expected to FAIL, because an SME's market cap is far below ₹2,000 Cr; state the real outcome.
  - Every usable-wrong value is a defect. Fix it at its cause (rules or gates) if it generalises; otherwise list it.
- [ ] **Step 6: Write `test_sme_case.py`.** It skips when `data/cases/<sme>/public/rhp.pdf` is absent. Tests:
  - `test_sme_gold_loads_and_has_40ish_entries`: between 30 and 60 entries, with a found count of at least 25;
  - `test_sme_catalog_has_no_anchor_fields_for_profile`;
  - `test_sme_manifest_profile_sme`.
- [ ] **Step 7: Run the full suite and ruff, then commit** the case folder, the fixtures, the generator change and the docs, with `data: second case (SME IPO) with gold set, synthetic CME and recorded replay`.

---

### Task 7: Eval harness and the rubric scorecard (`saakshya eval all`)

**Files:**
- Create: `backend/saakshya/eval/checks.py`, `backend/saakshya/eval/scorecard.py`, `backend/saakshya/api/routes_eval.py` and `config/eval.yaml`.
- Modify: `cli.py` (`eval all`) and `api/app.py`.
- Test: `backend/tests/test_eval_checks.py`, `backend/tests/test_scorecard.py` and `backend/tests/test_eval_api.py`.

**Interfaces:**
- Consumes:
  - `score_extraction`, `latest_finished_run` and `run_seconds` (`eval/extraction.py`);
  - `load_ground_truth`, `latest_analysis`, `load_analysis` and `quote_on_page`;
  - `generate_for`, `ResidencyError` and `render.narrative.allowed_facts`;
  - `verify_chain`;
  - `workflow.makers`, `output_state` and `OutputTransition`;
  - `run_extraction`, `run_analysis` and `render_outputs`.
- Produces (`checks.py`, each returning `ScoreItem`):
  - `@dataclass ScoreItem`, with `id: str`, `rubric: str`, `label: str`, `value: str`, `target: str`, `status: Literal["pass","fail","info"]` and `detail: str`.
  - `extraction_item(score: ExtractionScore, *, verified: bool)`: the target is ≥ 95%. `status` is `"info"` while the gold is unverified, and the label then says `UNVERIFIED GOLD`.
  - `gate_calibration_item(session, slug, gold)`: the share of `usable` values that are correct. The target is 100%, meaning usable-wrong is 0. The detail adds the correct rate for `review` values.
  - `recalc_item(manifest: dict)`: mismatches = 0 for both tiers.
  - `cross_check_item(analysis)`: OK metrics whose `cross_check` matches, out of those that have one.
  - `citation_item(session, analysis)`: every OK, REVIEW or overridden fact with a citation has `quote_on_page(quote, page.text, ocr=page.is_scanned)`. The target is 100%; failures are listed.
  - `traceability_item(note_json, session)`: the share of EXTRACTED note lines whose every ref resolves to a page holding its fact's quote. The target is 100%.
  - `policy_coverage_item(analysis, rules, profile)`: every applicable rule has a status, and every FAIL or MANUAL_REVIEW has a matching exception.
  - `completeness_item(note_json, omap)`: populated sections out of 10. A section counts when it has at least one non-IC line that is not an exception; Recommendation is excluded from both sides. The target is ≥ 90%.
  - `productivity_item(session, slug, cfg)`: pipeline seconds are the latest finished extraction's `run_seconds` plus the analysis and render durations from their audit events. The value is `(baseline − pipeline) / baseline`, the target ≥ 60%, and the detail names the provider of the timed run.
  - `residency_item(session, slug, settings)`, which passes when all three hold:
    - (a) for every non-public document of the case, `generate_for` with a FakeProvider whose `capabilities.local=False` raises `ResidencyError`;
    - (b) no file under `settings.replay_dir` contains `"SYNTHETIC"`, `"IP/EQ/"` or any CME limit or holding number of the case as a JSON string value;
    - (c) `allowed_facts` for every note section, with documents given, holds no `cme:`, `proposal:` or `threshold:`-derived metric.
  - `audit_item(session, case_id)`: `verify_chain` is ok.
  - `maker_checker_item(session, case_id)`: no `approve` transition's actor is in `makers(ov)`. The value counts the approved versions checked.
  - `determinism_item(settings, slug)`, which runs on a temporary copy of the DB file only, with `storage_dir` set to a temp dir:
    1. extract replay → analyse (same bid) → render replay, done twice;
    2. compare `content_fingerprint(v_a)` with `content_fingerprint(v_b)`.

    `content_fingerprint(version_dir) -> str` is the SHA-256 over the Working's cell values of every sheet, the note JSON lines, and the exception JSON items. Before hashing, replace the analysis id, `v<N>` tokens and ISO timestamps with `<ID>`, `<V>` and `<TS>`.
- Produces (`scorecard.py`):
  - `build_scorecard(session, settings, slugs: list[str], *, determinism: bool = True) -> dict`, with `{generated_at, gold_verified: {slug: bool}, cases: {slug: {items: [ScoreItem as dict]}}}`;
  - `write_scorecard(card, out_dir) -> tuple[Path, Path]`, which writes `scorecard.json` and `scorecard.md` (one table per case: rubric, item, value, target, status);
  - `discover_cases(settings) -> list[str]`: the slugs under `data/cases/` that have a `ground_truth.yaml` and are seeded in the DB.
  - CLI: `saakshya eval all [--out DIR] [--no-determinism]`. The default out is `storage/eval/`. It exits 1 when any `fail` item exists; `info` does not fail.
  - API: `GET /eval/scorecard` (`read`) → the stored `scorecard.json`, or 404 `"no scorecard yet; run saakshya eval all"`.

`config/eval.yaml`:
```yaml
# Targets from spec §10. The manual baseline is an assumption (two analyst-days to draft the
# Working and the IC note by hand); the organisers can substitute their own figure.
targets: {extraction_accuracy_pct: "95", completeness_pct: "90", productivity_pct: "60",
          traceability_pct: "100", citation_validity_pct: "100", recalc_mismatches: "0"}
manual_baseline_hours: "16"
```

- [ ] **Step 1: Write the failing check tests** (`test_eval_checks.py`), on DB fixtures:
  - `test_citation_item_flags_bad_quote`: one fact whose quote is not on its page → fail, naming it.
  - `test_residency_item_detects_leak`: a replay file containing `"IP/EQ/4.3.1"` → fail. Clean files → pass. A Fake non-local provider must raise for the CME document.
  - `test_determinism_fingerprint_ignores_ids_and_times`: two version folders that differ only in analysis id, version and timestamps give equal fingerprints. Changing one Working value changes the fingerprint.
  - `test_completeness_excludes_recommendation`.
  - `test_policy_coverage_needs_exception_per_manual_review`.
  - `test_maker_checker_item_fails_on_seeded_violation`: insert an approve transition by a maker directly through the model, bypassing `transition`, as a tamper test → fail.
  - `test_extraction_item_info_when_unverified`.
  - `test_productivity_math`: baseline 16 h, pipeline 0.5 h → `96.88%`, pass.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement `checks.py`, `scorecard.py`, the CLI and the API.**
- [ ] **Step 4: Write and pass the scorecard and API tests:** `test_scorecard_json_and_md_written`, `test_eval_all_exit_codes` (via `CliRunner`), and `test_eval_api_404_then_200`.
- [ ] **Step 5: Run on real data.** On the scratchpad copy holding both cases, run `saakshya eval all`.
  - Put `scorecard.md` in the report.
  - **Expected:** determinism pass, residency pass, audit pass, recalc 0, citation validity 100%, and extraction `info` (unverified gold).
  - Any `fail` is either fixed at its cause or explained in the report.
- [ ] **Step 6: Run the full suite and ruff, then commit** with `feat(eval): eval all with rubric scorecard (json, md, API) across both cases`.

---

### Task 8: Frontend foundation: login, case shell, Documents and Fields with the click-to-verify PDF

**Files:**
- Create the `frontend/` folder:
  - project files: `package.json`, `vite.config.ts` (dev proxy `/api` → `http://127.0.0.1:8000` with the `/api` prefix stripped), `tsconfig*.json`, `eslint.config.js`, `index.html`, `components.json` (shadcn) and the Tailwind setup;
  - `src/main.tsx` and `src/App.tsx` (routes);
  - `src/lib/api.ts`, `src/lib/auth.tsx`, `src/lib/types.ts`, `src/lib/provenance.ts` and `src/lib/pdfGeometry.ts`;
  - pages: `src/pages/LoginPage.tsx`, `CasesPage.tsx`, `CaseLayout.tsx`, `DocumentsPage.tsx` and `FieldsPage.tsx`;
  - components: `src/components/PdfPane.tsx`, `GateBreakdown.tsx`, `StatusBadge.tsx`, `MaskedValue.tsx` and `UploadDialog.tsx`;
  - tests: `src/**/*.test.ts(x)` and `src/test/setup.ts`.
- Install with `npm create vite@latest` (react-ts template), then `npm i react-router-dom @tanstack/react-query react-pdf` and `npm i -D vitest @testing-library/react @testing-library/user-event @testing-library/jest-dom jsdom eslint typescript-eslint @eslint/js eslint-plugin-react-hooks tailwindcss @tailwindcss/vite`. Add the shadcn/ui components as they are used (button, input, table, tabs, dialog, badge, select, textarea, tooltip). Add `frontend/node_modules/` and `frontend/dist/` to `.gitignore`.
- Scripts: `dev`, `build` (`tsc -b && vite build`), `lint` (`eslint .`), `test` (`vitest`) and `preview`.

**Interfaces:**
- Consumes: Task 1 auth (`/auth/login`, `/auth/me`), Task 3 read API (`/cases`, `/cases/{slug}/summary`, `/facts`, `/facts/{id}`, `/cases/{case_id}/documents`, `/documents/{id}/file`), and upload (`POST /cases/{case_id}/documents`, existing).
- Produces:
  - `api.ts`:
    - `apiFetch<T>(path: string, init?: RequestInit): Promise<T>`, which prefixes `/api`, adds the `Authorization` header from `getToken()`, throws `ApiError {status, detail}` on a non-2xx response, and on 401 clears the token and calls `onUnauthorized()`;
    - `getToken()` and `setToken(t | null)`, kept in `sessionStorage` under `saakshya.token`.
  - `auth.tsx`: `AuthProvider`, `useAuth(): {user: User | null, login(username, password), logout(), can(p: Permission): boolean}`. `ROLE_PERMISSIONS` mirrors the backend table; it hides controls, while the server still enforces them.
  - `types.ts`: TS types mirroring the Task 3/4/5/7 JSON (`Fact`, `Gate`, `Citation`, `Box`, `MetricResult`, `RuleResult`, `ExceptionItem`, `AuditEvent`, `OutputVersion`, `Transition`, `NoteJson`, `VersionDiff`, `Scorecard`). Every amount is `string`.
  - `provenance.ts`: `PROVENANCE = {EXTRACTED:"#2F5EA8", CALCULATED:"#2E7D32", AI_NARRATIVE:"#6A3FA0", EXCEPTION_FILL:"#FFE8B0", EXCEPTION_TEXT:"#8A5A00"}`.
  - `pdfGeometry.ts`: `toCssRect(box: Box, page: {width_pt: number}, renderedWidthPx: number): {left, top, width, height}`. The scale is `renderedWidthPx / width_pt`, and the y axis is not flipped (the boxes are top-left origin).
  - `PdfPane` props: `{documentId: number, pageNo: number, page: {width_pt, height_pt}, boxes: Box[], width?: number}`. It renders one page with react-pdf (`<Document file={blobUrl}><Page pageNumber width/></Document>`) and absolutely positioned amber highlight rects over it. The PDF is fetched through `apiFetch` as a blob, so the token is sent. Configure the pdf.js worker with `pdfjs.GlobalWorkerOptions.workerSrc = new URL('pdfjs-dist/build/pdf.worker.min.mjs', import.meta.url).toString()`.
  - `GateBreakdown` props: `{gates: Gate[]}`. It renders five rows, `Gate N  ✓ | ✗ | n/a  detail`, and the line "Confidence = gates passed (k/5): usable | review | exception".
  - Routes:
    - `/login`;
    - `/cases`;
    - `/cases/:slug` with tabs `Dashboard · Documents · Fields · Conflicts · Metrics · Policy · IC Note · Outputs · Audit`. Tasks 9–10 fill the tabs this task leaves as placeholders.
  - The case header bar shows: issuer name, profile, as-of (IST), latest `v<N> · <state>`, the SYNTHETIC banner when any document is synthetic, and the user's name and role.
  - **Documents tab:** a registry table with file, type, rank, confidentiality, SHA-256 (first 12 characters plus a copy button), ingested_at, retrieved_at, pages, scanned pages and parse status. Masked rows show `MaskedValue`. `UploadDialog` is visible only with `run`; it posts multipart to the existing upload route with file, doc_type, source_owner, confidentiality, version_label, doc_date, and retrieved_at/source_url when the type is `market_snapshot`.
  - **Fields tab:** a filterable grid (status and category selects, plus a text filter on the label) beside a split view. Selecting a row fetches the fact detail and shows the value with its unit, period, basis, stale flag, `GateBreakdown`, the citation (`RHP p.N`), and the candidate list. The `PdfPane` opens at the cited page with the highlight.

- [ ] **Step 1: Scaffold and check the toolchain.** Run `npm run lint`, `npm test -- --run` (with one trivial test) and `npm run build`. Expected: all succeed.
- [ ] **Step 2: Write the failing tests.**
  - `pdfGeometry.test.ts`: `toCssRect({x0:72,y0:100,x1:144,y1:112}, {width_pt:612}, 1224)` → `{left:144, top:200, width:144, height:24}`.
  - `api.test.ts`:
    - the Bearer header is added;
    - a 401 clears the token and calls `onUnauthorized`;
    - a 422 throws an `ApiError` with its detail;
    - a JSON response with a number where a string amount is expected is passed through untouched; the client never parses numbers.
  - `LoginPage.test.tsx`: a failed login shows "Invalid username or password"; success navigates to `/cases`.
  - `GateBreakdown.test.tsx`: 5 rows, and "n/a" for an n/a gate.
  - `FieldsPage.test.tsx` (mock `apiFetch` with `vi.mock`; stub `PdfPane`): filtering by `CONFLICT` shows only conflict rows; clicking a row renders the gates and calls `PdfPane` with the cited page and boxes.
  - `DocumentsPage.test.tsx`: the viewer sees no Upload button and masked rows show "Masked – DCM-only"; the analyst sees Upload.
- [ ] **Step 3: Run to verify they fail.**
- [ ] **Step 4: Implement.** Apply the frontend-design skill (spec §16) for a restrained, bank-grade look, using the provenance colours for the value tags.
- [ ] **Step 5: Run `npm run lint && npm test -- --run && npm run build`.** Expected: all pass with 0 lint errors.
- [ ] **Step 6: Manual check.** Use the scratchpad copy of `storage/`. Run `saakshya serve` with `SAAKSHYA_DEV=1` and `npm run dev`. Log in as `vikram.reviewer`, open Tonbo → Fields → restated PAT FY2026, and confirm the highlight sits on the RHP line. Put a screenshot path in the report.
- [ ] **Step 7: Commit** with `feat(frontend): Vite React workspace with login, documents and click-to-verify fields`.

---

### Task 9: Frontend review screens: Conflicts, corrections and comments, Metrics lineage, Policy with what-if

**Files:**
- Create:
  - pages: `frontend/src/pages/ConflictsPage.tsx`, `MetricsPage.tsx` and `PolicyPage.tsx`;
  - components: `frontend/src/components/CorrectionDialog.tsx`, `CommentThread.tsx`, `LineageTree.tsx` and `Gauge.tsx`;
  - tests next to each file.
- Modify: `FieldsPage.tsx`, to add the Verify / Correct / Reject actions and the comments.

**Interfaces:**
- Consumes:
  - `POST /cases/{slug}/overrides`
  - `GET/POST /cases/{slug}/comments`
  - `/metrics`, `/policy`
  - `POST /cases/{slug}/what-if`
  - `/facts?status=CONFLICT`
  - `apiFetch`, `useAuth().can`, `PdfPane` and `GateBreakdown` (Task 8)
- Produces:
  - `CorrectionDialog` props: `{fact: Fact, mode: "correct"|"resolve"|"verify"|"reject", onDone(): void}`.
    - **correct:** fields for value, scale (none / lakh / million / crore), document, page and quote, plus a reason textarea.
    - **resolve:** a radio per alternative (value, document, page, rank, "suggested" on `suggested_candidate_id`) or "enter a value", which shows the correct fields; plus the reason.
    - **verify / reject:** the reason only.
    - Submit is disabled while the reason is blank after trimming. A server 422 detail is shown inline.
  - **Conflicts page:** one card per CONFLICT fact, with the alternatives side by side. Each alternative shows its value, document label, page, rank and a PDF thumbnail with its highlight (`PdfPane` width 320), and the suggestion is marked "suggestion only". "Resolve" opens `CorrectionDialog` in resolve mode and requires the `review` permission.
  - `CommentThread` props: `{entityType, entityId, period?}`. It lists the comments with actor and time (IST display) and posts when the user has `comment`.
  - **Metrics page:** a table of metric, period, display, status and unit. A refused metric shows `N/M (<CODE>)` with its reason; a masked one shows `MaskedValue`. Expanding a row shows `LineageTree`: the formula, the `excel_hint`, the exact unrounded `result` string, and the inputs, each with value, status and source. A `field:` input links to the Fields tab at that fact.
  - **Policy page:**
    - a banner showing the conclusion, `provisional` and the reasons, with no recommendation wording;
    - the 7 checks plus the limits as rows, with status, measure, threshold, reasons and a near-limit badge;
    - for limit rules, a `Gauge` for utilisation against the limit (inputs are strings; the bar width is `Number(utilised)/Number(limit)` for **display only**);
    - a what-if form (bid in ₹ Cr, decimal-string validated `^\d{1,6}(\.\d{1,2})?$`), visible only to DCM users, which posts `/what-if` and shows the returned statuses beside the saved ones.

- [ ] **Step 1: Write the failing tests.**
  - `CorrectionDialog.test.tsx`: a blank reason disables submit; in resolve mode the suggested alternative is labelled and nothing is pre-selected; a 422 detail is displayed.
  - `ConflictsPage.test.tsx`: two alternatives render with their ranks; a viewer sees no Resolve button.
  - `MetricsPage.test.tsx`: a refused metric shows `N/M (NEGATIVE_DENOMINATOR)`; the lineage shows `excel_hint` and the input sources.
  - `PolicyPage.test.tsx`:
    - the banner shows `BLOCKED (provisional – rules not signed off)`;
    - a bid of `15` posts `{bid_amount: "15"}` as a string and shows 4.3.1 FAIL from the mocked response;
    - `abc` is refused client-side;
    - the viewer has no what-if form, and the masked values show `MaskedValue`;
    - no rendered text matches `/invest|recommend/i`.
  - `CommentThread.test.tsx`: a viewer gets a read-only thread.
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.** After a successful override, invalidate the TanStack queries `["facts", slug]` and `["summary", slug]`. Show the note "Regenerate to apply corrections to the outputs."
- [ ] **Step 4: Run `npm run lint && npm test -- --run && npm run build`.**
- [ ] **Step 5: Commit** with `feat(frontend): conflict resolver, corrections and comments, metric lineage, policy with what-if`.

---

### Task 10: Frontend IC Note, Outputs with workflow and diff, Audit, Dashboard with scorecard; Playwright

**Files:**
- Create:
  - pages: `frontend/src/pages/NotePage.tsx`, `OutputsPage.tsx`, `AuditPage.tsx` and `DashboardPage.tsx`;
  - components: `frontend/src/components/DiffTable.tsx`, `Scorecard.tsx` and `ExceptionList.tsx`;
  - tests next to each file;
  - Playwright: `frontend/playwright.config.ts`, `frontend/e2e/smoke.spec.ts` and `frontend/e2e/capture.spec.ts`.
- Install with `npm i -D @playwright/test`, then `npx playwright install chromium` (pre-authorised).
- Add the scripts `e2e` (`playwright test e2e/smoke.spec.ts`) and `capture` (`playwright test e2e/capture.spec.ts`).

**Interfaces:**
- Consumes:
  - `/outputs`, `/outputs/{v}/note`, `/outputs/{v}/transitions`, `/outputs/{v}/files/{name}`, `/diff`, `/regenerate`
  - `/audit`, `/audit/verify`
  - `/summary`, `/exceptions`, `/exceptions/dismiss`
  - `/eval/scorecard`
- Produces:
  - **IC Note page:** the latest version's note JSON. The 10 sections are in order. Each line shows its tag as a coloured prefix (`[EXTRACTED]` and so on) and its citations as chips. Clicking a chip opens a side `PdfPane` at that ref's (document, page), with the highlight boxes from `GET /facts/{field_id}?period=`, parsed from the line's `fact_ref`. Lines flagged `exception` show on the amber fill, and IC lines show as blank lines labelled "For the Investment Committee".
  - **Outputs page:**
    - a version list (version, created, provider, state badge, analysis id) with downloads, using the tier-aware file route;
    - the buttons Regenerate (`run`; an optional bid input), Submit (`submit`), Return (`approve`; reason required) and Approve (`approve`). Each is shown by permission and state. A 409 maker-checker detail is shown verbatim in an alert;
    - "Compare" picks two versions → `DiffTable`, listing the changed facts with the cause override (actor, reason), the changed metrics and rules, the conclusion and the exceptions added/removed.
  - **Audit page:** a paged event table (time IST, actor, action, entity, reason), with expandable before/after JSON. "Verify integrity" calls `/audit/verify` and shows `Chain OK — N events checked` or `Broken at event #id`. Export links point to the latest version's `Audit_v<N>.csv` and `.json`.
  - **Dashboard page:**
    - pipeline step times from `summary.pipeline`;
    - counts by fact status;
    - an exceptions panel (`ExceptionList`), grouped by category with hard blocks first. Dismissing one requires a reason; multi-select dismiss is disabled whenever a hard block is selected, with the tooltip "Hard blocks are dismissed one at a time with a reason";
    - the `Scorecard` for this case: rubric, item, value, target, and a status chip (pass green, fail amber, info grey), with "UNVERIFIED GOLD" shown when it applies.
  - `smoke.spec.ts`. It assumes a running stack at `E2E_BASE_URL` (default `http://localhost:8080`) seeded with Tonbo v1. Steps:
    1. log in as `vikram.reviewer`;
    2. Fields → open `financial.pat` FY2026 → the highlight rect is visible;
    3. Conflicts → if any, resolve one with a reason; otherwise correct one REVIEW field with its own quote;
    4. Outputs → Regenerate → v(N+1) appears → Submit;
    5. log out and log in as `meera.approver` → Approve → state approved;
    6. Audit → Verify → "Chain OK";
    7. log in as `nina.viewer` → Policy shows "Masked – DCM-only".
  - `capture.spec.ts`: the same path, saving a full-page screenshot per demo-script step to `docs/demo-screens/NN-<step>.png`.

- [ ] **Step 1: Write the failing component tests.**
  - `NotePage.test.tsx`: 10 section headings in order; clicking a citation chip opens `PdfPane` with that ref; no text matches `/\binvest in\b|recommend subscribing/i`.
  - `OutputsPage.test.tsx`: Approve is hidden for the analyst; a 409 detail "maker-checker: meera.approver authored override 12" is shown; Return without a reason is disabled.
  - `DiffTable.test.tsx`: renders the cause actor and reason.
  - `AuditPage.test.tsx`: shows "Chain OK — 42 events checked".
  - `ExceptionList.test.tsx`: selecting a hard block plus another disables bulk dismiss.
  - `Scorecard.test.tsx`: the info status shows "UNVERIFIED GOLD".
- [ ] **Step 2: Run to verify they fail.**
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run `npm run lint && npm test -- --run && npm run build`.**
- [ ] **Step 5: Run Playwright locally** against `saakshya serve` plus `npm run preview` with the proxy, on the scratchpad copy, with `E2E_BASE_URL` set accordingly. Run `npm run e2e`. Expected: 1 passed. Then run `npm run capture` and commit the PNGs.
- [ ] **Step 6: Commit** with `feat(frontend): IC note click-to-source, outputs workflow and diff, audit verify, dashboard scorecard, Playwright smoke`.

---

### Task 11: Docker demo on replay fixtures, CI and the local CI script

**Files:**
- Create:
  - `docker/api.Dockerfile`: `python:3.13-slim`; apt `tesseract-ocr tesseract-ocr-hin`; `pip install uv`; `uv sync --frozen --no-dev`; copy `backend/`, `config/` and `data/`.
  - `docker/web.Dockerfile`: a `node:22-alpine` build stage (`npm ci && npm run build`), then `nginx:alpine` serving `dist/`.
  - `docker/nginx.conf`: SPA fallback to `index.html`; `location /api/ { proxy_pass http://api:8000/; }`.
  - `docker/entrypoint.sh`.
  - `docker-compose.yml`.
  - `scripts/ci.ps1` and `scripts/demo.ps1`.
- Modify: `.github/workflows/ci.yml` and `.gitignore`.

**Interfaces:**
- Consumes: the CLI commands `seed`, `extract`, `analyse`, `render`, `users sync`, `eval all` and `serve`.
- Produces:
  - **`docker/entrypoint.sh`**, idempotent. When `/app/storage/saakshya.db` is absent, it runs, for `tonbo` and the SME slug:
    1. `saakshya users sync`;
    2. `saakshya seed <slug> --allow-missing`;
    3. `saakshya extract <slug> --provider replay`;
    4. `saakshya analyse <slug> --bid <10 for tonbo, 1 for the SME>`;
    5. `saakshya render <slug> --provider replay`;

    then `saakshya eval all --no-determinism`. In every case it finishes with `exec uvicorn "saakshya.api.app:create_app" --factory --host 0.0.0.0 --port 8000`.
  - **`docker-compose.yml`:**
    - service `api`: built from `docker/api.Dockerfile`; volume `saakshya-storage:/app/storage`; environment `SAAKSHYA_DEV: "1"`, `SAAKSHYA_LLM_PROVIDER: replay`, `SAAKSHYA_RENDER_PROVIDER: replay` and `SAAKSHYA_JWT_SECRET: ${SAAKSHYA_JWT_SECRET:-}`; healthcheck `GET /health`;
    - service `web`: built from `docker/web.Dockerfile`; port `8080:80`; `depends_on: api (healthy)`.
    - No Ollama service and no API key.
  - **`scripts/ci.ps1`**, which stops at the first failure with a non-zero exit, runs:
    1. `cd backend; python -m uv run ruff check . ../scripts; python -m uv run pytest -q`;
    2. `cd frontend; npm ci; npm run lint; npm test -- --run; npm run build`.
  - **`scripts/demo.ps1`:** `docker compose up --build -d`, then it polls `http://localhost:8080/api/health` and prints the URL and the demo logins table.
  - **`.github/workflows/ci.yml`:** keep the existing backend job (windows + ubuntu, Tesseract, uv sync, ruff, pytest), and add `uv run ruff check . ../scripts`. Add a `frontend` job on ubuntu: `actions/setup-node@v4` with node 22 → `npm ci` → `npm run lint` → `npm test -- --run` → `npm run build` (working-directory `frontend`). Playwright is not in CI, because it needs the seeded stack; it is run by `scripts/demo.ps1` plus `npm run e2e`, and the README says so.

- [ ] **Step 1: Write `scripts/ci.ps1` and run it.** Expected: exit 0.
- [ ] **Step 2: Write the Dockerfiles, nginx.conf, entrypoint and compose file.** Run `docker compose build`. Expected: both images build.
- [ ] **Step 3: Run `docker compose up -d`** and wait for the api health check.
  - **Expected:** both cases are seeded; the Tonbo replay extraction gives the same `counts_by_status` as on Windows; and v1 exists for both cases.
  - If the Linux Tesseract output of Tonbo's 3 OCR pages changes prompts so that replay misses, report the count difference. A missed call becomes a candidate error, not a crash.
- [ ] **Step 4: Run Playwright against the container:** `E2E_BASE_URL=http://localhost:8080 npm run e2e`. Expected: 1 passed.
- [ ] **Step 5: Validate the workflow file.** `python -I -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml'))"` → no error. Confirm the job steps match `scripts/ci.ps1` step for step.
- [ ] **Step 6: Commit** with `build: docker compose demo on replay fixtures, CI workflow and local CI script`.

---

### Task 12: README for judges, ADRs, demo script and phase wrap-up

**Files:**
- Create:
  - `docs/adr/0001-deterministic-numbers-llm-reads-and-writes.md`
  - `docs/adr/0002-five-gates-confidence.md`
  - `docs/adr/0003-residency-fail-closed.md`
  - `docs/adr/0004-record-replay-fixtures.md`
  - `docs/adr/0005-append-only-audit-hash-chain.md`
  - `docs/adr/0006-placeholders-only-narrative.md`
  - `docs/demo-script.md`
  - `docs/architecture.md`
  - `docs/phase4-rulings.md`
- Modify: `README.md` (rewrite) and `CLAUDE.md` (Status).

**Interfaces:**
- Consumes: the Task 7 `scorecard.md` (real numbers) and the Task 10 `docs/demo-screens/*.png`.
- Produces documentation only.

- [ ] **Step 1: Write the ADRs.** Each uses the template Context / Decision / Consequences / Alternatives rejected, at most 60 lines, and cites the code path that enforces it:
  - 0001: `analyse/dsl.py` and `analyse/metrics.py`;
  - 0002: `verify/gates.py` and `verify/gates_345.py`;
  - 0003: `llm/base.py::guard` / `generate_for`;
  - 0004: `llm/replay.py`;
  - 0005: `audit.py`;
  - 0006: `render/narrative.py::critic`.
- [ ] **Step 2: Write `docs/demo-script.md`.** It follows the spec §13 beats in order, at about 7 minutes. Each beat gives the exact click path in the UI, or the command; the expected on-screen result; and the matching screenshot `docs/demo-screens/NN-*.png`. The beats:
  - **Conflict:** a real CONFLICT if the case has one, otherwise the correction flow.
  - **Policy:** the MANUAL_REVIEW → BLOCKED story; the what-if at 15 vs 10.
  - **Review loop:** the reviewer corrects → regenerate v2 → diff → approve as `meera.approver` → the maker-checker refusal shown with the approver who made the override → audit verify.
  - **Scorecard:** both cases.
  - **Close:** "Decision support, never decision making."
  - End with a "Backup video (user to-do)" note: record the screen while following this script. The PNG sequence is the fallback.
- [ ] **Step 3: Rewrite `README.md`** for judges, with these sections:
  1. what it is, and the tagline;
  2. why (the rubric weights from spec §1);
  3. a 5-minute quickstart: `docker compose up --build`, open `http://localhost:8080`, and the **Demo logins** table (the 5 synthetic users and their demo passwords, marked local-demo only);
  4. a mermaid architecture diagram of the stages from spec §6 plus the review loop;
  5. the demo script link;
  6. an honest results table, copied from `scorecard.md` and `docs/bakeoff.md`, saying that the gold sets are unverified and that some Tonbo public files are missing;
  7. how to run it without Docker;
  8. the repo map;
  9. limitations, such as an unsigned policy, a 7B model with narrative fallbacks, no Gemini row yet, no live LLM in the demo, and synthetic bank data;
  10. ADR links.

  `docs/architecture.md` holds the longer diagram and the data-flow notes.
- [ ] **Step 4: Write `docs/phase4-rulings.md`** with every ruling the controller made during this phase and its cost if wrong, in the Phase 3 format. Update `CLAUDE.md` Status with Phase 4 done, the commands, the test counts and the user to-dos (record the backup video, verify both gold sets, set `GEMINI_API_KEY`, and fetch the missing Tonbo files).
- [ ] **Step 5: Verify.**
  - Every relative link in the README and docs resolves: run a small `python -I` check over the markdown links.
  - `scripts/ci.ps1` exits 0.
- [ ] **Step 6: Commit** with `docs: judge-facing README, ADRs, demo script and Phase 4 wrap-up`.

---

## Acceptance for the phase

These figures are against unverified gold sets and the current files.

- **Tests and lint:** `scripts/ci.ps1` exits 0, which covers ruff, pytest, frontend lint, the Vitest tests and the build. The workflow file mirrors it.
- **Auth:** every route except `/health` and `/auth/login` gives 401 without a token, and a viewer gets 403 on every write.
- **Masking:** a viewer's API responses and masked output files contain no Tonbo CME value (`38`, `212`, `742`), no bid and no threshold.
- **Review loop:**
  - A correction or resolution creates a `FieldOverride` and leaves every existing `FactRow` untouched.
  - Regenerate writes v(N+1), and the diff names the override as the cause.
  - The override's author and the submitter cannot approve. A second approver can.
  - Every step is audited, and `verify-audit` is ok.
- **Tonbo after Task 2:** no `not_applicable` OFS field is a hard block, and usable-wrong stays 0.
- **SME case:** seeded and extracted (rules + qwen2.5:7b recorded; the replay reproduces it), analysed and rendered, with about 40 gold entries passing `groundtruth check` and its numbers reported in `docs/bakeoff.md`.
- **Scorecard:** `saakshya eval all` writes `scorecard.json` and `.md` for both cases, with recalc 0 mismatches, citation validity 100%, residency pass, audit pass and determinism pass. Extraction accuracy is shown as `info` (UNVERIFIED GOLD). The scorecard appears on the Dashboard.
- **Docker:** `docker compose up --build` serves the workspace at `http://localhost:8080` with both cases ready, using replay only.
- **Playwright:** the smoke test passes against the container, and `docs/demo-screens/` holds the capture sequence.
- **Docs:** the README, the 6 ADRs, `docs/demo-script.md` and `docs/phase4-rulings.md` exist. The backup video stays a user to-do.
