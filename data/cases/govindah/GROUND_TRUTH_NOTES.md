# Govindah gold set: how to verify it by hand

`ground_truth.yaml` is the answer key for the second (SME) case. Its 59 entries were pre-filled on
2026-12-14 by reading the RHP page text (`public/rhp.pdf`, dated 07-Dec-2026), independently of
the pipeline: 50 values found on a page, 5 recorded as missing (the RHP does not state them) and 4
as not applicable (no Offer for Sale). Every quote passes gates 1-2 (`saakshya groundtruth check
govindah`), but **none is verified yet** (`verified_by: null`). Only verified entries are scored.

## 1. Pages

- `page` is the PDF page (cover = 1). In the body **printed page = PDF page - 3** (PDF p.79 shows
  "76"). Pages 1-3 (two covers and the table of contents) carry no printed number.
- Tables are read row by row: in `Revenue From Operations P 6,430.39 22,461.87`, "P" is the
  annexure reference and the numbers are the columns left to right. The last number in a quote is
  the value.

## 2. Periods

| Column header | `period` |
|---|---|
| June 30, 2026 / 30-06-2026 (three months, not annualised) | `Q1FY2027` |
| March 31, 2026 / 31-03-2026 | `FY2026` |
| March 31, 2025 | `FY2025` |
| March 31, 2024 | `FY2024` |

The restated statements (pp.258-260) write dates as `30-06-2026`; the summary pages (pp.82-84) and
"Other Financial Information" (p.305) write "June 30, 2026".

## 3. Units

This RHP states amounts in **₹ lakhs** (1 lakh = 100,000; 100 lakh = 1 crore). Gold values are in
crore, so a quoted lakh figure is divided by 100: "22,461.87" lakh → `224.6187`, `scale: lakh`.
EPS, NAV and RoNW are per share / percent with `scale: none`.

## 4. Known conflicts inside the RHP (pick shown, other value noted)

- **PAT FY2026:** restated P&L p.259 and Other Financial Information p.305 say 1,222.31; the
  summary P&L p.83 says 1,221.31 (its own PBT less tax gives 1,222.31, so p.83 is a typo). Gold:
  1,222.31 (p.259).
- **PAT FY2024:** p.259 says 326.93; pp.83, 133, 305 say 326.94. Gold: p.259.
- **EPS FY2025 / FY2024:** the restated P&L (p.259) gives 16.14 / 6.59 (not adjusted for the
  bonus issue); Basis for Issue Price (p.131) and p.305 give the bonus-adjusted 8.07 / 3.30. Gold:
  the restated statement, 16.14 / 6.59. A reviewer may prefer the bonus-adjusted figures; either
  way the conflict should surface.
  Note that the p.259 series itself mixes bases: Q1FY2027 (3.79) and FY2026 (10.87) use the
  post-bonus share count (1,12,41,098 shares; share capital doubled from 562.05 to 1,124.11 lakh
  by a bonus issue in FY2026), while FY2025 (16.14) and FY2024 (6.59) use the pre-bonus count
  (e.g. 800.64 lakh / 49,60,115 weighted shares = 16.14). The four gold EPS figures are therefore
  not comparable with each other; a growth check across them would be wrong.
- **EBITDA FY2024:** p.305 says 964.17; the KPI table p.133 says 964.16. Gold: p.305.
- **NAV per share:** Basis for Issue Price p.132 gives 37.94 / 34.20 / 23.67 / 8.98; p.305 gives
  134.20 / 29.06 / 23.67 / 8.98. Net worth / shares (4,264.95 lakh / 1,12,41,098) is ₹37.94, so
  p.305's Q1 and FY2026 look wrong. Gold: p.132.
- **Promoter group pre-issue holding:** 88.21% (capital structure table p.108) vs 88.22% (p.246).
  Gold: p.108.
- **Total borrowings Q1FY2027:** Annexure ZC p.299 "Total debts (C) 4996.10"; the capitalisation
  statement p.319 prints "4,996.101"; Financial Indebtedness p.320 says "₹ 4,996.11"; risk factor
  29 (p.48) gives 4,385.72 (banks and NBFCs only). Gold: p.299.
- **Reservation share counts:** The Issue (p.79) and Capital Structure (p.101) give
  different category share counts; only the percentages (cover p.2) are standard, and none is in
  the gold set.

## 5. Missing and not applicable

- `issue.fresh_issue_size`, `issue.price_band_upper`: "[●]" in the RHP; they come with the price
  band ad, which is not in the pack.
- `financial.total_borrowings` FY2026/FY2025/FY2024: long-term (Annexure B p.271) and short-term
  borrowings are stated, but no total for the year-ends (gold never adds numbers).
- `issue.ofs_*` (4 fields): not applicable, fresh issue only (`offer_structure: fresh_only`).

## 6. Checklist

For each entry: open the page, find the quote, check the row label and the column header, check
the scale, then set `verified_by` and `verified_at` together.
