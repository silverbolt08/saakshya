# Extraction bake-off (Tonbo Imaging RHP)

**UNVERIFIED GOLD. The answer key has 148 entries pre-filled from the RHP and not yet hand-checked by a person. Every figure below is provisional: it measures agreement with an unverified key, not with the truth.**

## What is being measured

Saakshya reads the offer document (RHP) and fills about 190 fields. Each field gets a status:

- **usable**: the value passed all five checks (it appears on a cited page, in the right place, and so on). It goes into the note without a person looking.
- **review**: a value was found but a check was unsure, so a person must look.
- **exception**: a check failed outright; the value is flagged, not trusted.
- **missing**: nothing trustworthy was found.

Each run is scored against the gold set (the answer key). Per gold entry: **correct** = usable/review value equal to the key (numbers exact, no rounding). **wrong** = a usable or review value that differs from the key; this is the dangerous number, and it is split into usable-wrong (a silent error) and review-wrong (a person would see it). **flagged** = exception. **missed** = missing although the key has a value. Accuracy = correct / n. Gold entries that expect "missing" or "not applicable" count as correct when the run says missing.

Command: `saakshya eval extraction tonbo --include-unverified --run <run id>` (n = 148).

## Results

| Provider | Model | Seconds | Accuracy | Correct | Usable-wrong | Review-wrong | Flagged | Missed | n |
|---|---|---|---|---|---|---|---|---|---|
| none (rules only) | none | 2.2 | 75.0% | 111 | 0 | 0 | 0 | 37 | 148 |
| replay (recorded run, no network) | qwen2.5:7b | 5.7 (replay, not model time) | 79.7% | 118 | 0 | 8 | 0 | 22 | 148 |
| ollama (local, live) | qwen2.5:7b | 222.0 (latest run); 1707.1 (first full run) | 79.7% (latest run) | 118 | 0 | 8 | 0 | 22 | 148 |
| gemini | not run | not run, no API key | not run | - | - | - | - | - | - |

Runs: `20261210T190542Z-none`, `20261210T190547Z-replay`, `20261210T185807Z-ollama`. The replay run re-serves the recorded ollama answers, so its accuracy matches the latest live run; only the live ollama row has real model time. The earliest full live run (`20261210T150320Z-ollama`, 1707.1 s) scored the same 118 correct but with 2 usable-wrong and 6 review-wrong; in the later runs those 2 are review values instead of usable.

## Observations

1. Rules alone get 111 of 148 with zero wrong values. The tables in the RHP (restated financials, the offer, dates, capital structure) are regular enough that plain rules read them exactly.
2. The local 7B model adds 7 correct answers over rules (118 vs 111) and fills some fields rules leave missing (rules miss 37, the model run 22), but it also introduces 8 wrong values. All 8 are review, none usable: the checks held them back for a person.
3. The model's errors are of two kinds: text fields where it copies a whole sentence instead of the short answer (promoters, exchanges, rating), and numbers taken from the wrong row or period (contingent liabilities, cash, top-customer share). The 7B model reads such text fields poorly; this is a fact about this run, not a statement about other models.
4. 22 gold entries are still missed, mostly valuation and rating fields and some issue/issuer fields. Valuation items (price band, issue size, market cap, P/E) come from the price-band advertisement and exchange files that have not yet been added, so those are expected gaps.
5. Gemini was not run because no API key is configured. The live ollama time is wall-clock for one machine; the first full run (1707 s) was far slower than the later ones (222-231 s).
