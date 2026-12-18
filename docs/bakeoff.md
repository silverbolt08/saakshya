# Extraction bake-off (Tonbo Imaging RHP)

**Gold verified 2026-12-18.** The user checked both answer keys (Tonbo 148 entries, Govindah 59) and marked them verified. The sections below were written before that, against the same entries while they were still unverified, and keep their wording as a record; the entries did not change when they were verified, so those figures stand. The latest figures, scored against the verified keys, are in "Verified gold and the new Tonbo documents" at the end.

## What is being measured

- **RHP**: the Red Herring Prospectus, the company's offer document (554 pages for Tonbo). Saakshya reads it and fills about 190 fields.
- **Gold set**: the answer key, hand-built from the prospectus (148 entries) and verified by the user on 2026-12-18.

Each field gets a status:

- **usable**: the value passed all five checks (it appears on a cited page, in the right place, and so on). It goes into the note without a person looking.
- **review**: a value was found but a check was unsure, so a person must look.
- **exception**: a check failed outright; the value is flagged, not trusted.
- **missing**: nothing trustworthy was found.

Scoring per gold entry: **correct** = usable/review value equal to the key (numbers exact, in the same unit, no rounding). **wrong** = a usable or review value that differs from the key; this is the dangerous number, split into usable-wrong (a silent error) and review-wrong (a person would see it). **flagged** = exception. **missed** = missing although the key has a value. Accuracy = correct / n. Gold entries that expect "missing" or "not applicable" count as correct when the run says missing.

In the latest runs, wrong values appear only as review, so none reaches the note as usable without a human.

Command: `saakshya eval extraction tonbo --include-unverified --run <run id>` (n = 148).

## Results (against UNVERIFIED gold)

| Provider | Model | Run | Seconds | Accuracy (against UNVERIFIED gold) | Correct | Usable-wrong | Review-wrong | Flagged | Missed | n |
|---|---|---|---|---|---|---|---|---|---|---|
| none (rules only) | none | 20261210T190542Z-none | 2.2 | 75.0% | 111 | 0 | 0 | 0 | 37 | 148 |
| replay (recorded run, no network) | qwen2.5:7b | 20261210T190547Z-replay | 5.7 (replay time, not model time) | 79.7% | 118 | 0 | 8 | 0 | 22 | 148 |
| ollama (local, live, first full run) | qwen2.5:7b | 20261210T150320Z-ollama | 1707.1 | 79.7% | 118 | 2 | 6 | 0 | 22 | 148 |
| ollama (local, live, after text-value gate fix) | qwen2.5:7b | 20261210T185807Z-ollama | 222.0 * | 79.7% | 118 | 0 | 8 | 0 | 22 | 148 |
| gemini | not run | - | not run, no API key | - | - | - | - | - | - | - |

\* partial re-run: reused recorded answers and only called the model for prompts changed by catalog edits; not model time for a full run.

The replay run re-serves the recorded ollama answers, so its scores match the latest ollama run. The 2 usable-wrong values in the first run were promoters and registrar, where the field label was copied into the value ("Registrar to the Offer / Registrar KFin Technologies Limited"). They led to the text-value gate fix; afterwards the same two values land in review, not usable.

## Observations

1. Rules alone get 111 of 148 with zero wrong values. The tables in the RHP (restated financials, the offer, dates, capital structure) are regular enough that plain rules read them exactly.
2. The local 7B model adds 7 correct answers over rules (118 vs 111) and fills some fields rules leave missing (rules miss 37, the model run 22), but it also introduces 8 wrong values. After the gate fix all 8 are review, none usable.
3. The wrong values are of three kinds. (a) Sentence copied instead of the short answer: promoters, registrar, listing exchanges and rating (the "rating" value is a risk-factor sentence about downgrades, not BBB+). (b) Numbers from the wrong row or period: contingent liabilities (78.934 vs gold 68.712), cash and equivalents (7.14 vs 16.179), top-customer concentration (98.17 vs 77.83), all FY2026. (c) issue_type: the model says "100% Book Built Offer" and gold says "Offer for Sale". These are different things (pricing method vs the kind of offer), so this may be a wording question for the user's gold check rather than a pure model error.
4. The 22 misses, in the latest ollama run: issuer legal name, industry, business description and employee count; QIB, NII and retail reservation percentages and the BRLMs; the three industry P/E figures (highest, lowest, average); rating agency and rating outlook; and for other periods contingent liabilities (Q1FY2027, FY2025, FY2024), cash and equivalents (Q1FY2027, FY2024), debt/equity (Q1FY2027) and top-customer concentration (Q1FY2027, FY2025, FY2024). Price band, issue size, market cap and P/E are not in the gold set at all yet, since they need the price-band advertisement.
5. Gemini was not run because no API key is configured. The live ollama time depends on one machine; the 222.0 s figure is for a partial re-run (see the footnote), so only the 1707.1 s first run reflects a full live pass.

## SME case: Govindah Nutrition Limited (BSE SME)

**UNVERIFIED GOLD (59 entries: 50 found, 5 missing, 4 not applicable), pre-filled 2026-12-14 from the RHP dated 07-Dec-2026 (432 pages, ₹ lakhs), not hand-checked.** The case shows how far the pipeline, built and tuned on Tonbo, carries to a second, differently written prospectus. Command: `saakshya eval extraction govindah --include-unverified --run <run id>`.

| Provider | Model | Run | Seconds | Accuracy | Correct | Usable-wrong | Review-wrong | Flagged | Missed | n |
|---|---|---|---|---|---|---|---|---|---|---|
| none (rules only), before fix round 1 | none | 20261214T152341Z-none | 1.1 | 20.3% | 12 | 0 | 0 | 0 | 47 | 59 |
| ollama (local, live, recorded), before fix round 1 | qwen2.5:7b | 20261214T152605Z-ollama | 2916.2 | 39.0% | 23 | 0 | 4 | 0 | 32 | 59 |
| replay, before fix round 1 | qwen2.5:7b | 20261214T161505Z-replay | 3.8 | 39.0% | 23 | 0 | 4 | 0 | 32 | 59 |
| none (rules only), after fix round 1 | none | 20261214T162842Z-none | 1.4 | 20.3% | 12 | 0 | 0 | 0 | 47 | 59 |
| ollama (local, live, re-recorded), after fix round 1 | qwen2.5:7b | 20261214T162853Z-ollama | 698.0 * | 39.0% | 23 | 0 | 4 | 0 | 32 | 59 |
| replay, after fix round 1 | qwen2.5:7b | 20261214T164042Z-replay | 4.1 | 39.0% | 23 | 0 | 4 | 0 | 32 | 59 |
| none (rules only), after fix round 2 | none | 20261217T221214Z-none | 2.2 | 20.3% | 12 | 0 | 0 | 0 | 47 | 59 |
| ollama (local, live, changed prompts re-recorded), after fix round 2 | qwen2.5:7b | 20261217T215229Z-ollama | 1024.0 † | 33.9% | 20 | 0 | 4 | 0 | 35 | 59 |

† record mode answers unchanged prompts from the existing fixtures and calls the model only for prompts that changed, so the time is not a full live run.

**Fix round 2** (2026-12-18, from the second live run on the Mehta Hitech RHP) strips list markers from row labels ("I. ", "IX. ", "(a) "), lets a page keep its unit when the only other rupee parenthetical is a face value ("(Face value INR 10 per share)"), and adds catalog `row_labels` read only by the rule extractors and gate 3 ("Profit for the period/year"). On Mehta Hitech the rules now read 11 financial fields instead of 2. Tonbo is unchanged (rules only 111, replay 117). On Govindah the rules still read nothing new (reason (1) below stands), but some pages now have a unit, which changes the page header the model is shown; the model answered those changed prompts differently: RoNW FY2024–FY2026 (3 values that matched the gold, all at review) became not found and two valuation text fields appeared at review. Net 23 → 20 correct, usable-wrong still 0. We did not re-run calls to get a better draw.

\* the re-record sent the same prompts as the first run (no fixture changed), so part of the time is the model answering from a warm cache; not comparable with the 2916 s first run.

**Fix round 1** taught the table reader numeric column dates (`30-06-2026`, `31/03/2025`, `30.06.2026`; quarter ends only, same "as at"/"three months" rules) and made the stub choice ignore a later date in a notes paragraph. The restated annexures (pp.258-260, 271, 299) now have FY2026/FY2025/FY2024 columns, but **the numbers did not move**: on those pages every row still fails to match, for three reasons the column fix does not touch. (1) The June 30 stub column is headed by a bare date (or "For the year ended on 30-06-2026"), which is rightly not a period; the column is dropped, and its number ends up inside the row label ("Revenue From Operations P 6,430.39"), so no label matches. (2) Labels carry enumeration and annexure references ("(a) cost of material consumed r", "5 total expenditure"). (3) The restated P&L page has no page scale: "(Previous year: Rs. 10)" is a rupee parenthetical that is not a unit, so `unit_scale` refuses the page. Revenue and PAT stay missing until (1)-(3) are addressed; (1) is the main one and touches gate 3's shared column model.

"Correct" includes the 9 entries that expect missing / not applicable (rules only: 3 of the 50 found values right; rules + model: 14). Status counts, both model runs: usable 4, review 35, missing 142 (of 181 field-periods); the replay equals the recorded run.

**Section map:** 31 / 32 found (method `toc`, offset +3). Before this task it was 21 / 32: the section aliases only knew "Offer" wording, and a fresh-issue-only RHP says THE ISSUE, OBJECTS OF THE ISSUE, BASIS FOR ISSUE PRICE, TERMS OF THE ISSUE, ISSUE STRUCTURE, ISSUE PROCEDURE, OUR PROMOTER AND PROMOTER GROUP. Aliases added; Tonbo's map is unchanged. `summary_of_offer_document` is genuinely absent.

**Policy (bid ₹1 Cr, analysis 20261214T161523Z-analysis):** 4.4.1 PASS (1 ≤ 25), 4.4.2 PASS (213 ≤ 300), 4.4.3 PASS (743 ≤ 1,000); 4.3.1 MANUAL_REVIEW (measure 156 against the CME "Consumer" row, but the industry mapping is unconfirmed, as configured); 4.2.1 MANUAL_REVIEW (no rating: the Issue is unrated); **4.2.2 MANUAL_REVIEW, not FAIL**: the market-cap test needs the price band, which this RHP leaves as "[●]" and the price-band ad is not in the pack, so the engine refuses to guess (an SME at this size would fail it once the band is known); 4.2.3 MANUAL_REVIEW (PAT missing for all three years: neither rules nor model read it); 4.2.4 / 4.2.5 MANUAL_REVIEW (inputs missing); 5.1.1 CONDITIONAL. Conclusion BLOCKED (provisional, rules unsigned), 63 hard blocks. Render: Working recalc 40 formulas, 0 mismatches. Narratives recorded with qwen2.5:7b (`render govindah --provider ollama --record`): Executive Summary and Valuation pass the critic; Company & Industry Profile, Issue Details, Financial Analysis, Strengths, Risks and Anchor Assessment fall back to "AI narrative unavailable – reviewer to draft." (few usable facts to write from); Compliance Status is deterministic. `render --provider replay` reproduces the recorded note section for section.

**Wrong values (all review, none usable):**
1. `financial.ebitda` FY2026 = 6.9564 (gold 20.8746): the model put the June-quarter figure from p.305 under FY2026. The table's first column says "June 30, 2026" with no "three months" / "as at", which the column reader rightly treats as ambiguous, so gate 3 could not confirm the column and held it for review. FY2025 and FY2024 are right (also review).
2. `issue.brlms`: the whole address block copied as the value (review: gate 3 dirty-text check).
3. `issue.issue_type`: "Fresh Issue of upto 40,49,600 Equity Shares aggregating up to ₹ [●] lakhs" vs gold "Fresh Issue" (sentence instead of the short answer).
4. `issue.fresh_issue_size` = 40496 crore: the share count 40,49,600 read as a ₹ amount; the RHP gives the size only as "[●]". Review.

**Why recall is low (the honest finding):**
- The rule extractors were written against Tonbo's wording. On this RHP they find only the bid dates and the face value (after two small fixes in this task: "Bid / Issue Opens On:" and "₹ 10/- each"). The capital-structure, offer-table and restated-table rules do not fire: the restated statements write column dates as `30-06-2026` (not recognised as a period column), the capital structure says "Share Capital prior to the Issue ... having face value", and the share counts use Indian grouping in a different table shape. Widening them is real work, not a tweak, so it is listed, not done.
- 35 of the model's 39 values stop at review because gate 3 cannot place them in a period column for the same reason (most are correct: net worth, RoNW, inventories, reserves).
- The period list was wrong before a fix in this task: `case_periods` chose the stub from as_of alone (Q2FY2027 for as_of 10-Dec), but this RHP's latest results are June 30 (an RHP may carry results up to six months old). The stub is now the latest eligible quarter the restated statements actually print (Q1FY2027 here; Tonbo unchanged).

## Verified gold and the new Tonbo documents (2026-12-18)

Both answer keys were marked verified by the user on 2026-12-18, so the scorecard now scores
extraction against the 95% target (FAIL on both cases) instead of showing it as INFO.

**Tonbo gained five public documents** (fetched in a browser; sources and hashes in
`data/cases/tonbo/ACQUISITION.md`): the BSE anchor allocation letter, NSE's pre- and post-anchor
security-parameter sheets, and the Financial Express and Jansatta price-band ads. Three changes
came with them:

- **OCR for glyph-code text layers.** The two ads are image-only scans whose text layer is raw
  glyph codes (`\x01\x02…`, no character map). The parser counted that as text and skipped OCR;
  a page whose text is mostly control or private-use characters now counts as scanned
  (`saakshya/parse/pdf.py`, `looks_scanned`). Each ad now reads as about 84,000 characters of
  English or Hindi.
- **Price band from the exchange sheet.** A new rule extractor, `price_range`, reads "Price
  Range Rs. 665 to Rs. 700 per Equity Share" from an exchange filing or price-band ad (never the
  RHP, which prints [●]). Tonbo's band is now usable at ₹665 / ₹700 from both NSE sheets, so
  IP/EQ/4.2.2 (size) and 4.2.5 (holding) pass instead of waiting for a person.
- **Prompts number documents within the case.** A prompt used to label pages with the database
  id of their document, so adding documents to Tonbo shifted every Govindah id and broke its
  recordings. Prompts now say DOCUMENT 1, 2, 3… within the case, and the answer maps back to the
  real id. Tonbo's ids were already 1–10, so its recordings stand; Govindah was re-recorded in
  full with `qwen2.5:7b` (74 min 12 s).

| Case | Run | Correct | Usable-wrong | Review-wrong | Missed | n | Status counts |
|---|---|---|---|---|---|---|---|
| Tonbo | replay `20261218T120648Z` | **116** (78.4%) | **0** | 6 | 26 | 148 | usable 101, review 13, missing 75 |
| Govindah | replay `20261218T132200Z` | **22** (37.3%) | **0** | 5 | 32 | 59 | usable 5, review 37, missing 139 (record run) |

Tonbo moved 117 → 116: the new pages changed what some prompts contain (new routed pages for
anchor and issue fields), and the model's answers moved with them; `anchor.anchor_amount`
(₹255.36 crore, review) and the price band are new. Govindah moved 20 → 22 on a full
re-record: this is the model's run-to-run variance on changed prompt text, not a fix aimed at
Govindah. Usable-wrong stays 0 on both.

Recordings that only the old document ids used are left in `data/replay/ollama/`; they are
never matched and hold public pages only.
