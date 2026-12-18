# Saakshya demo script (about 7 minutes)

This follows the beats of the design spec (§13), adjusted to what the build really does.
Every number quoted below was measured on the replay demo stack; nothing here is staged.

## Before you start

1. `docker compose up --build` from the repo root (first start seeds both cases, about 3.5
   minutes with warm image caches). Or run `scripts/demo.ps1`, which waits and prints the logins.
2. Open http://localhost:8080. Use a **fresh** stack for a clean run: the review loop writes an
   override, a new version and approvals. Reset with `docker compose down -v`.
3. Logins (synthetic, local demo only): `meera.approver` / `meera-demo-pass`,
   `kabir.approver` / `kabir-demo-pass`, `nina.viewer` / `nina-demo-pass`
   (all five are in the [README](../README.md#demo-logins)).

Version numbers: a fresh Docker stack starts each case at **v1**, so the regenerate below makes
**v2**. The screenshots were captured on a working copy that already had v1–v3, so they show v4.

| # | Beat | Time |
|---|---|---|
| 1 | Hook | 0:30 |
| 2 | Ingest: the document registry | 0:40 |
| 3 | Fields: a number and its evidence | 0:50 |
| 4 | Conflict, then a correction | 0:50 |
| 5 | Policy: MANUAL_REVIEW → BLOCKED, and the what-if | 1:00 |
| 6 | IC Note and the Excel Working | 0:50 |
| 7 | Review loop: regenerate, diff, maker-checker, approve, audit | 1:20 |
| 8 | Scorecard on both cases, and the viewer's masked view | 0:45 |
| 9 | Close | 0:15 |

---

## 1. Hook (0:30)

- **Say:** "A 554-page prospectus becomes a first-draft IC note and Excel working, and every
  number in it is proven against its page." Live, a full local-model run on Tonbo takes about
  28 minutes; the demo replays the recorded run, so the pipeline finishes in about 11 seconds.
- **Do:** sign in as `meera.approver` → the case list → **Tonbo Imaging India Limited**.
- **See:** two cases (Tonbo, mainboard; Govindah Nutrition, BSE SME). The yellow
  "SYNTHETIC – FOR PROTOTYPE" band: the policy and exposure data are fictional.
- Screens: [01-login](demo-screens/01-login.png), [02-cases](demo-screens/02-cases.png).

## 2. Ingest (0:40)

- **Do:** tab **Documents**.
- **See:** each document with its source rank, confidentiality tier, SHA-256, ingestion and
  retrieval times, page and scanned-page counts, and parse status. The investment policy extract
  is an image-only scan (marked Synthetic), read by two OCR engines. The two Chittorgarh
  snapshots were retrieved after the case's as-of time (14 Oct 2026, 18:00 IST, in the header),
  so the engine treats them as **inadmissible** evidence.
- **Say:** "Public files may go to a cloud model; internal ones never leave the machine. That is
  enforced in code and fails closed."
- No screenshot in the captured set; this tab is static.

## 3. Fields (0:50)

- **Do:** tab **Fields** → type `financial.pat` in "Filter by name" → row **FY2026**.
- **See:** the value, its unit and period, the five gates with ✓ / ✗ / n/a and a reason each,
  and on the right the RHP page with the quoted line highlighted.
- **Say:** "Confidence is the number of checks passed, never the model's opinion. Five of five
  is usable; four goes to a person; three or fewer is an exception."
- Screen: [04-fields-pat-highlight](demo-screens/04-fields-pat-highlight.png). The first open
  of the 554-page PDF takes about 3 seconds.

## 4. Conflict, then a correction (0:50)

- **Do:** tab **Conflicts**.
- **See:** an empty list. **Neither case has a real cross-document conflict.** Tonbo's pack now
  holds the anchor allocation letter, both NSE security-parameter sheets and the two price-band
  ads, and none of what was read from them disagrees with the RHP (the NSE sheets give the same
  ₹665–700 band). We do not fabricate one. The resolver (side-by-side candidates, a required
  rationale, audited) is covered by tests only.
- **Do instead, the correction flow:** **Fields** → filter `top_customer` → row **FY2026**.
  It shows **98.17** in **Review**.
- **Say:** "The extractor took 98.17 from the June 2026 quarter column. The FY2026 figure on the same row
  is 77.83. The gates did not let it through as usable."
- **Do:** **Correct** → Value `77.83`; Document RHP, Page `29`; Quote from the page
  `Top 10 customers 353.48 98.17 2,822.25 77.83`; Reason (required), e.g. "98.17 is the June
  2026 quarter column; FY2026 is 77.83 on the same row." → **Save correction**.
- **See:** "Regenerate to apply corrections". The original candidate is untouched; the
  correction is a new append-only row plus an audit event. A quote that is not on the page, a
  value not in the quote, or a blank reason is refused with nothing written.
- Screens: [05-conflicts](demo-screens/05-conflicts.png),
  [06-correction-dialog](demo-screens/06-correction-dialog.png),
  [07-correction-saved](demo-screens/07-correction-saved.png).
- Note: the automated capture (`npm run capture`) re-enters the existing value 98.17 with its
  own quote, because it only exercises the mechanics. Use 77.83 when presenting.

## 5. Policy (1:00)

- **Do:** tab **Policy**.
- **See:** the banner **BLOCKED**. The rules are signed off, so the conclusion is no longer
  marked provisional.
  - IP/EQ/4.2.1 rating: **Manual review**. The RHP says Tonbo's bank facilities are rated by
    Crisil, but the Offer itself is unrated and no rating rationale is in the pack; whether that
    satisfies the rule is a person's call.
  - IP/EQ/4.2.2 size: **Pass**. Market capitalisation at the ₹700 cap is ₹4,009.75 crore
    against the ₹2,000 crore floor. The price band comes from NSE's security-parameters sheet
    (page 1, "Price Range Rs. 665 to Rs. 700 per Equity Share").
  - IP/EQ/4.2.5 holding: **Pass** (0.25% of post-issue equity at a ₹10 crore bid, under 1%).
  - IP/EQ/4.2.4 free float: **Manual review**, because the promoters' post-issue holding is
    not read yet.
  - IP/EQ/4.2.3 profitability: **Pass**, with the Q1FY2027 interim loss of −17.74 crore flagged.
  - IP/EQ/4.3.1 industry exposure: **Pass, near limit**: 38 existing + 10 proposed = 48 against
    50; gauge at 96.00%, headroom 2. Limits 4.4.1–4.4.3 pass (40.00%, 74.00%, 75.20%).
  - IP/EQ/5.1.1 stop-loss: **Conditional** (a monitoring obligation).
- **Say:** "Any manual review blocks the conclusion. The engine never says invest or don't
  invest; it reports compliance with the written policy."
- **Do:** Proposed bid `15` → **Run what-if**.
- **See:** a "What-if at ₹ 15 crore" column: 4.3.1 turns **Fail** at 53 (> 50). The saved
  analysis is unchanged; only an audit event is written.
- No screenshot of this beat in the captured set.

## 6. IC Note and the Excel Working (0:50)

- **Do:** tab **IC Note** → line "Profit after tax (FY2026)" → click its **RHP p.…** chip.
- **See:** the source pane opens on the RHP page with the line highlighted. Every line is
  tagged EXTRACTED (blue), CALCULATED (green) or AI NARRATIVE (violet); exceptions are amber.
  Most narrative sections read "AI narrative unavailable – reviewer to draft": the local 7B
  model's sentences mostly failed the critic, and we show the fallback rather than unchecked
  prose. Recommendation is blank, for the committee.
- **Do:** tab **Outputs** → `IPO_Working_v1.xlsx` → open in Excel.
- **See:** live formulas, the colour legend, a source-page comment on each input cell. Every
  formula was recomputed independently before release (133 formulas, 0 mismatches).
- Screen: [10-note-click-to-source](demo-screens/10-note-click-to-source.png).

## 7. Review loop (1:20)

- **Do:** **Outputs** → **Regenerate** (bid left blank = same as last).
- **See:** "v2 rendered from analysis …", state **Draft**. Earlier versions are kept.
- **Do:** **Submit** in the Review workflow card → **In review**. Then **Approve**, still as
  meera.approver.
- **See:** refused (HTTP 409), shown verbatim, e.g. "meera.approver cannot approve v2: they
  rendered this version; authored an override applied in its analysis; submitted it (maker:
  render, override, submit)". Maker-checker is enforced by the server, not the browser.
- **Do:** **Compare** v1 → v2.
- **See:** the corrected fact with its cause: "Override #… (correct) by meera.approver" and her
  reason, plus the exception it closed.
- **Do:** sign out → sign in as `kabir.approver` → Tonbo → **Outputs** → **Approve**.
- **See:** v2 reads **Approved**.
- **Do:** tab **Audit** → **Verify integrity**.
- **See:** "Chain OK — N events checked". Every action above is in the hash-chained log.
- Screens: [08-outputs-regenerated](demo-screens/08-outputs-regenerated.png),
  [09-approve-refused-maker-checker](demo-screens/09-approve-refused-maker-checker.png),
  [11-outputs-diff](demo-screens/11-outputs-diff.png),
  [12-approved-by-checker](demo-screens/12-approved-by-checker.png),
  [13-audit-chain-ok](demo-screens/13-audit-chain-ok.png).

## 8. Scorecard on both cases, and masking (0:45)

- **Do:** **Dashboard** of Tonbo, then back → Govindah Nutrition → **Dashboard**.
- **See:** the rubric scorecard. Tonbo: 12 pass, 1 fail. Govindah: 10 pass, 1 info, 2 fail.
  The answer keys are hand-verified, so extraction is scored against the 95% target and fails
  on both (Tonbo 78.4%, 116/148; Govindah 37.3%, 22/59). Govindah's note also has one section
  (Risks) whose every line rests on a value still under review. In both, no wrong value was
  ever marked usable.
- **Say:** "The scorecard grades us against our own targets and shows where we fall short.
  The second case is an SME issue written differently. Recall drops, but nothing wrong slips
  through as usable, and it says so."
- The Docker stack builds its scorecard with `--no-determinism` to start faster, so it lacks
  the "two replay runs are identical" row; `saakshya eval all` adds it.
- **Do:** sign out → `nina.viewer` → Tonbo → **Policy**.
- **See:** statuses only; every measure, threshold, utilisation and reason reads
  "Masked – DCM-only". No what-if form.
- Screens: [03-dashboard](demo-screens/03-dashboard.png),
  [14-viewer-policy-masked](demo-screens/14-viewer-policy-masked.png).

## 9. Close (0:15)

- **Say:** "Every number in the IC note carries its evidence. Decision support, never decision
  making."

---

## Backup video (user to-do)

A recorded backup video is required by the spec and is **not recorded yet**. Record the screen
while following this script on a fresh stack. Until then, the fallback is the PNG sequence in
[`docs/demo-screens/`](demo-screens/), produced by the Playwright capture:

```
cd frontend
CAPTURE_DIR=../docs/demo-screens E2E_BASE_URL=http://localhost:8080 npm run capture
```

(PowerShell: `$env:CAPTURE_DIR='../docs/demo-screens'; $env:E2E_BASE_URL='http://localhost:8080'; npm run capture`.)
The capture writes to the stack it points at; use a fresh one (`docker compose down -v`).
