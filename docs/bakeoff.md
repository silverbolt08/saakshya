# Extraction bake-off (Tonbo Imaging RHP)

**UNVERIFIED GOLD. The answer key has 148 entries pre-filled from the RHP and not yet hand-checked by a person. Every figure below is provisional: it measures agreement with an unverified key, not with the truth.**

## What is being measured

- **RHP**: the Red Herring Prospectus, the company's offer document (554 pages for Tonbo). Saakshya reads it and fills about 190 fields.
- **Gold set**: the answer key, hand-built from the prospectus (148 entries), awaiting the user's own check. Until then it is unverified.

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
