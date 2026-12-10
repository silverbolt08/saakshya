# Tonbo gold set: how to verify it by hand

`ground_truth.yaml` is the answer key that every accuracy number for Saakshya is measured against.
Its 148 entries were pre-filled by reading the RHP (`public/rhp.pdf`, dated 10-Oct-2026): 135 values
found on a page, plus 13 entries that record a field as not applicable or not disclosed (section 6).
Every quote passes the automatic checks (gates 1-2), but **none is verified yet**. Only entries you verify
are scored, so a wrong entry is worse than a missing one: if you are not sure, leave it unverified
and say so.

## 1. Open the right page

- Open `data/cases/tonbo/public/rhp.pdf` in any PDF viewer and use its **page box** (the PDF page
  number, counting the cover as 1). The `page` in the YAML is always this PDF page.
- The number printed at the top of each RHP page is different: in the main body
  **printed page = PDF page - 5** (PDF p.89 shows "84"). The cover pages (PDF 1-5) carry no printed
  number. The checklist below gives both.
- Search the page (Ctrl+F) for a few words of the `quote`. Line breaks in the PDF do not matter.
  Tables are read row by row: in a quote like `Total Assets 7,828.65 7,824.98 7,263.58`, the
  numbers are the columns from left to right.

## 2. Column order and periods

Every financial table used here has the same four columns, left to right:

| Column header in the RHP | `period` in the YAML |
|---|---|
| Three months ended June 30, 2026 (not a full year) | `Q1FY2027` |
| Year ended March 31, 2026 | `FY2026` |
| Year ended March 31, 2025 | `FY2025` |
| Year ended March 31, 2024 | `FY2024` |

Indian companies' financial year runs April to March, so "FY2026" is April 2025 to March 2026.
For a table entry, the quote runs up to and including the number for that period, so **the last
number in the quote is the value**. `period: null` means a single fact, not a yearly figure.

**Important:** the automatic check proves only that the quote is on the page and that the number is
in the quote. It cannot tell whether the number came from the right row or the right period
column. Check the row label and the column header by eye for every table entry.

## 3. Unit and scale

- `unit` is what the value means: `INR_crore` (rupees, in crore; 1 crore = 10,000,000 rupees),
  `INR_per_share` (rupees for one share), `shares`, `percent`, `ratio`, `count`, `date`
  (YYYY-MM-DD) or `text`.
- `scale` is how the number is **written on the page**: `million` for a table headed
  "₹ in million" / "All amounts are in Million of Indian Rupees", `none` if it is written in full.
- All money is stored in crore, converted exactly with no rounding:
  value = number on page x scale / 10,000,000.

**Worked example.** PDF p.334 (printed 329), Restated Consolidated Statement of Profit and Loss,
"All amounts are in Million of Indian Rupees". Row: `Revenue from Operations 28 360.08 3,626.48`.
The `28` is a note number, not a value. For FY2026 the number is 3,626.48 (million), so
3,626.48 x 1,000,000 / 10,000,000 = **362.648** crore, which is the YAML value with
`scale: million`. A quick rule: for a "₹ million" number, move the decimal point one place left.

- Negative numbers are written in brackets in the RHP: `(177.37)` is -177.37, so the YAML value is
  negative (e.g. Q1FY2027 profit after tax `-17.737`).

## 4. Mark an entry verified

When the page shows the value for the right field and period, edit that entry:

```yaml
  verified_by: <your name>
  verified_at: 2026-12-11      # the date you checked it, YYYY-MM-DD
```

Set both together (the loader rejects one without the other). If the value is wrong, fix `value`
and `quote` together, then rerun from `backend/`:

```
python -m uv run saakshya groundtruth check tonbo
```

Every row must still say PASS. Tick the box in the checklist below as you go.

## 5. Things to look at carefully

- **Cash and cash equivalents** (p.432): uses the balance-sheet figure (note 10: 71.40 / 161.79 /
  1,009.72 / 856.74 ₹ million). The cash-flow statement (p.337) shows a different "cash and cash
  equivalents at the end of the period" (287.74 / 386.32 / 1,019.24 / 1,156.73) because it also
  counts other bank balances. Decide which one the note should use.
- **Capex** (p.336) is stored negative, as printed in the cash-flow statement (a cash outflow).
- **Contingent liabilities** (p.384) are the bank guarantees only; two small GST disputes
  (₹5.78m and ₹2.54m) are listed separately as "not provided for".
- **Reserves and surplus** uses "Other Equity" from the balance sheet (p.332).
- **Total borrowings FY2024** is left out: p.396 shows 956.26 (after an Ind AS adjustment) and
  the same page also shows 963.58 in the Borrowings row for that date.
- **Credit rating** (p.75, Risk Factors, risk factor 49): Tonbo's bank facilities are rated
  BBB+/Stable (long term) and A2 (short term) by Crisil Ratings Limited, so Tonbo is **not**
  unrated (an earlier assumption said it was). This rating is of the company's bank loans. The
  shares in the Offer have no rating: p.108 says none is required for an Offer for Sale. The gold
  set records `rating.rating` = BBB+, `rating.rating_outlook` = Stable and `rating.rating_agency` =
  Crisil Ratings Limited. The short-term A2 has no field.
- **Top customer concentration** (p.29, Risk Factors) is the share of revenue from operations
  that came from the **top 10** customers in each period (98.17 / 77.83 / 95.49 / 84.50 %). The
  same table also has the largest, top-5 and top-20 rows. Make sure you read the "Top 10" row.
- **Promoter holding pre-issue** (p.129) is 18.57% for "Promoters and Promoter Group" together;
  the promoters alone hold 17.43% (p.323).
- **Allotment date** (p.478) is the "Finalisation of Basis of Allotment" date (on or about).

## 6. Entries with no value (`not_applicable` and `missing`)

These entries have `value`, `page` and `quote` set to null and a `reason` instead. To verify one,
open the page named in the reason and confirm that it says what the reason claims.

- `not_applicable`: the field does not apply to this IPO. Tonbo's IPO is a **pure Offer for
  Sale**: existing shareholders sell their shares, the company issues no new shares and receives
  no money (p.139). So the fields about a fresh issue and about how proceeds are used (the
  `objects.*` fields) do not apply. Minimum subscription is also stated as not applicable (p.481).
- `missing`: the field applies, but the RHP never states it and no other document will. These are
  the total litigation count and amount (the summary tables on pp.62-63 and p.456 give counts per
  category and party but no grand total, and only matters against the Company carry an amount), and the
  debt-to-equity ratio for FY2026, FY2025 and FY2024 (only the 30-Jun-2026 ratio is stated, on
  p.449).

The checklist in section 8 lists these entries with page "-".

## 7. Not in this file yet (pending documents)

These come from documents we do not have yet, so they have no entry:

- Price band ad / exchange filing: `issue.price_band_lower`, `issue.price_band_upper`,
  `issue.bid_lot`, `issue.total_issue_size_at_upper`, `issue.ofs_size`,
  `issue.market_capitalisation_at_upper`, `issue.employee_discount`,
  the four `valuation.issuer_pe_*` fields, `valuation.price_to_nav` (the RHP prints "[●]" for all of these).
- Anchor filing: `anchor.anchor_portion_shares`, `anchor.anchor_price`, `anchor.anchor_amount`,
  `anchor.anchor_investor_count`, `anchor.anchor_mf_share`, `anchor.lock_in_50pct_date`,
  `anchor.lock_in_remaining_date`.
- Prospectus / allotment: `issuer.promoter_group_holding_post_issue`.
- Market snapshots: `market.subscription_total`, `market.subscription_qib`,
  `market.subscription_nii`, `market.subscription_retail`, `market.gmp`, `market.listing_price`,
  `market.listing_gain_pct`.

## 8. Checklist (ordered by PDF page)

| Done | PDF page | Printed page | field_id | period | value | unit | scale |
|---|---|---|---|---|---|---|---|
| [ ] | 6 | 1 | issuer.registered_office | - | No.3 Chikkayellappa Tower-II, 1st C Main, ... | text | none |
| [ ] | 7 | 2 | issuer.promoters | - | Ankit Kumar, Arvind Kondangi Lakshmikumar ... | text | none |
| [ ] | 10 | 5 | issue.brlms | - | JM Financial Limited and IIFL Capital Serv... | text | none |
| [ ] | 15 | 10 | issuer.listing_exchanges | - | BSE and NSE | text | none |
| [ ] | 29 | 24 | risk.top_customer_concentration | FY2024 | 84.50 | percent | none |
| [ ] | 29 | 24 | risk.top_customer_concentration | FY2025 | 95.49 | percent | none |
| [ ] | 29 | 24 | risk.top_customer_concentration | FY2026 | 77.83 | percent | none |
| [ ] | 29 | 24 | risk.top_customer_concentration | Q1FY2027 | 98.17 | percent | none |
| [ ] | 75 | 70 | rating.rating | - | BBB+ | text | none |
| [ ] | 75 | 70 | rating.rating_agency | - | Crisil Ratings Limited | text | none |
| [ ] | 75 | 70 | rating.rating_outlook | - | Stable | text | none |
| [ ] | 89 | 84 | issue.employee_reservation | - | 14000 | shares | none |
| [ ] | 89 | 84 | issue.issue_type | - | Offer for Sale | text | none |
| [ ] | 89 | 84 | issue.ofs_shares | - | 12174046 | shares | none |
| [ ] | 101 | 96 | issuer.cin | - | U26700KA2003PLC033043 | text | none |
| [ ] | 105 | 100 | issue.registrar | - | KFin Technologies Limited | text | none |
| [ ] | 111 | 106 | issue.post_issue_share_capital | - | 57282100 | shares | none |
| [ ] | 111 | 106 | issue.post_issue_share_capital_value | - | 11.45642 | INR_crore | none |
| [ ] | 111 | 106 | issue.pre_issue_share_capital | - | 57282100 | shares | none |
| [ ] | 111 | 106 | issue.pre_issue_share_capital_value | - | 11.45642 | INR_crore | none |
| [ ] | 129 | 124 | issuer.promoter_group_holding_pre_issue | - | 18.57 | percent | none |
| [ ] | 143 | 138 | issue.face_value | - | 2 | INR_per_share | none |
| [ ] | 144 | 139 | valuation.industry_pe_average | - | 81.62 | ratio | none |
| [ ] | 144 | 139 | valuation.industry_pe_highest | - | 117.74 | ratio | none |
| [ ] | 144 | 139 | valuation.industry_pe_lowest | - | 45.70 | ratio | none |
| [ ] | 251 | 246 | issuer.business_description | - | We design, develop and manufacture sensing... | text | none |
| [ ] | 251 | 246 | issuer.industry | - | defence electronics | text | none |
| [ ] | 281 | 276 | issuer.employee_count | - | 339 | count | none |
| [ ] | 295 | 290 | issuer.incorporation_date | - | 2003-12-18 | date | none |
| [ ] | 295 | 290 | issuer.legal_name | - | Tonbo Imaging India Limited | text | none |
| [ ] | 332 | 327 | financial.inventories | FY2024 | 111.686 | INR_crore | million |
| [ ] | 332 | 327 | financial.inventories | FY2025 | 111.144 | INR_crore | million |
| [ ] | 332 | 327 | financial.inventories | FY2026 | 219.485 | INR_crore | million |
| [ ] | 332 | 327 | financial.inventories | Q1FY2027 | 319.633 | INR_crore | million |
| [ ] | 332 | 327 | financial.reserves_and_surplus | FY2024 | 168.987 | INR_crore | million |
| [ ] | 332 | 327 | financial.reserves_and_surplus | FY2025 | 489.405 | INR_crore | million |
| [ ] | 332 | 327 | financial.reserves_and_surplus | FY2026 | 541.703 | INR_crore | million |
| [ ] | 332 | 327 | financial.reserves_and_surplus | Q1FY2027 | 527.081 | INR_crore | million |
| [ ] | 332 | 327 | financial.total_assets | FY2024 | 574.681 | INR_crore | million |
| [ ] | 332 | 327 | financial.total_assets | FY2025 | 726.358 | INR_crore | million |
| [ ] | 332 | 327 | financial.total_assets | FY2026 | 782.498 | INR_crore | million |
| [ ] | 332 | 327 | financial.total_assets | Q1FY2027 | 782.865 | INR_crore | million |
| [ ] | 332 | 327 | financial.trade_receivables | FY2024 | 93.643 | INR_crore | million |
| [ ] | 332 | 327 | financial.trade_receivables | FY2025 | 210.312 | INR_crore | million |
| [ ] | 332 | 327 | financial.trade_receivables | FY2026 | 211.663 | INR_crore | million |
| [ ] | 332 | 327 | financial.trade_receivables | Q1FY2027 | 96.853 | INR_crore | million |
| [ ] | 334 | 329 | financial.depreciation | FY2024 | 13.395 | INR_crore | million |
| [ ] | 334 | 329 | financial.depreciation | FY2025 | 26.591 | INR_crore | million |
| [ ] | 334 | 329 | financial.depreciation | FY2026 | 31.335 | INR_crore | million |
| [ ] | 334 | 329 | financial.depreciation | Q1FY2027 | 8.391 | INR_crore | million |
| [ ] | 334 | 329 | financial.finance_costs | FY2024 | 7.681 | INR_crore | million |
| [ ] | 334 | 329 | financial.finance_costs | FY2025 | 17.742 | INR_crore | million |
| [ ] | 334 | 329 | financial.finance_costs | FY2026 | 10.616 | INR_crore | million |
| [ ] | 334 | 329 | financial.finance_costs | Q1FY2027 | 3.636 | INR_crore | million |
| [ ] | 334 | 329 | financial.pat | FY2024 | 68.543 | INR_crore | million |
| [ ] | 334 | 329 | financial.pat | FY2025 | 72.757 | INR_crore | million |
| [ ] | 334 | 329 | financial.pat | FY2026 | 50.88 | INR_crore | million |
| [ ] | 334 | 329 | financial.pat | Q1FY2027 | -17.737 | INR_crore | million |
| [ ] | 334 | 329 | financial.revenue_from_operations | FY2024 | 428.189 | INR_crore | million |
| [ ] | 334 | 329 | financial.revenue_from_operations | FY2025 | 469.08 | INR_crore | million |
| [ ] | 334 | 329 | financial.revenue_from_operations | FY2026 | 362.648 | INR_crore | million |
| [ ] | 334 | 329 | financial.revenue_from_operations | Q1FY2027 | 36.008 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_expenses | FY2024 | 336.941 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_expenses | FY2025 | 374.349 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_expenses | FY2026 | 299.98 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_expenses | Q1FY2027 | 61.072 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_income | FY2024 | 431.896 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_income | FY2025 | 474.39 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_income | FY2026 | 369.939 | INR_crore | million |
| [ ] | 334 | 329 | financial.total_income | Q1FY2027 | 37.324 | INR_crore | million |
| [ ] | 335 | 330 | financial.eps_basic | FY2024 | 62.61 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_basic | FY2025 | 13.38 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_basic | FY2026 | 9.19 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_basic | Q1FY2027 | -3.2 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_diluted | FY2024 | 13.63 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_diluted | FY2025 | 12.7 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_diluted | FY2026 | 8.88 | INR_per_share | none |
| [ ] | 335 | 330 | financial.eps_diluted | Q1FY2027 | -3.2 | INR_per_share | none |
| [ ] | 336 | 331 | financial.capex | FY2024 | -2.685 | INR_crore | million |
| [ ] | 336 | 331 | financial.capex | FY2025 | -21.61 | INR_crore | million |
| [ ] | 336 | 331 | financial.capex | FY2026 | -4.788 | INR_crore | million |
| [ ] | 336 | 331 | financial.capex | Q1FY2027 | -0.863 | INR_crore | million |
| [ ] | 336 | 331 | financial.cash_from_operations | FY2024 | 78.333 | INR_crore | million |
| [ ] | 336 | 331 | financial.cash_from_operations | FY2025 | -136.119 | INR_crore | million |
| [ ] | 336 | 331 | financial.cash_from_operations | FY2026 | -63.216 | INR_crore | million |
| [ ] | 336 | 331 | financial.cash_from_operations | Q1FY2027 | -14.683 | INR_crore | million |
| [ ] | 384 | 379 | financial.contingent_liabilities | FY2024 | 42.677 | INR_crore | million |
| [ ] | 384 | 379 | financial.contingent_liabilities | FY2025 | 46.86 | INR_crore | million |
| [ ] | 384 | 379 | financial.contingent_liabilities | FY2026 | 68.712 | INR_crore | million |
| [ ] | 384 | 379 | financial.contingent_liabilities | Q1FY2027 | 78.934 | INR_crore | million |
| [ ] | 396 | 391 | financial.total_borrowings | FY2025 | 78.135 | INR_crore | million |
| [ ] | 396 | 391 | financial.total_borrowings | FY2026 | 116.064 | INR_crore | million |
| [ ] | 409 | 404 | financial.ebitda | FY2024 | 112.324 | INR_crore | million |
| [ ] | 409 | 404 | financial.ebitda | FY2025 | 139.064 | INR_crore | million |
| [ ] | 409 | 404 | financial.ebitda | FY2026 | 104.618 | INR_crore | million |
| [ ] | 409 | 404 | financial.ebitda | Q1FY2027 | -13.037 | INR_crore | million |
| [ ] | 409 | 404 | financial.nav_per_share | FY2024 | 45.77 | INR_per_share | none |
| [ ] | 409 | 404 | financial.nav_per_share | FY2025 | 85.57 | INR_per_share | none |
| [ ] | 409 | 404 | financial.nav_per_share | FY2026 | 96.57 | INR_per_share | none |
| [ ] | 409 | 404 | financial.nav_per_share | Q1FY2027 | 94.01 | INR_per_share | none |
| [ ] | 409 | 404 | financial.net_worth | FY2024 | 230.13 | INR_crore | million |
| [ ] | 409 | 404 | financial.net_worth | FY2025 | 490.138 | INR_crore | million |
| [ ] | 409 | 404 | financial.net_worth | FY2026 | 553.159 | INR_crore | million |
| [ ] | 409 | 404 | financial.net_worth | Q1FY2027 | 538.537 | INR_crore | million |
| [ ] | 409 | 404 | financial.ronw | FY2024 | 52.72 | percent | none |
| [ ] | 409 | 404 | financial.ronw | FY2025 | 20.2 | percent | none |
| [ ] | 409 | 404 | financial.ronw | FY2026 | 9.75 | percent | none |
| [ ] | 409 | 404 | financial.ronw | Q1FY2027 | -3.25 | percent | none |
| [ ] | 417 | 412 | financial.roce | FY2024 | 67.76 | percent | none |
| [ ] | 417 | 412 | financial.roce | FY2025 | 27.41 | percent | none |
| [ ] | 417 | 412 | financial.roce | FY2026 | 14.54 | percent | none |
| [ ] | 417 | 412 | financial.roce | Q1FY2027 | -4.31 | percent | none |
| [ ] | 432 | 427 | financial.cash_and_equivalents | FY2024 | 85.674 | INR_crore | million |
| [ ] | 432 | 427 | financial.cash_and_equivalents | FY2025 | 100.972 | INR_crore | million |
| [ ] | 432 | 427 | financial.cash_and_equivalents | FY2026 | 16.179 | INR_crore | million |
| [ ] | 432 | 427 | financial.cash_and_equivalents | Q1FY2027 | 7.14 | INR_crore | million |
| [ ] | 432 | 427 | financial.ebitda_margin | FY2024 | 26.23 | percent | none |
| [ ] | 432 | 427 | financial.ebitda_margin | FY2025 | 29.65 | percent | none |
| [ ] | 432 | 427 | financial.ebitda_margin | FY2026 | 28.85 | percent | none |
| [ ] | 432 | 427 | financial.ebitda_margin | Q1FY2027 | -36.21 | percent | none |
| [ ] | 432 | 427 | financial.pat_margin | FY2024 | 15.87 | percent | none |
| [ ] | 432 | 427 | financial.pat_margin | FY2025 | 15.34 | percent | none |
| [ ] | 432 | 427 | financial.pat_margin | FY2026 | 13.75 | percent | none |
| [ ] | 432 | 427 | financial.pat_margin | Q1FY2027 | -47.52 | percent | none |
| [ ] | 449 | 444 | financial.debt_equity | Q1FY2027 | 0.24 | ratio | none |
| [ ] | 449 | 444 | financial.total_borrowings | Q1FY2027 | 129.716 | INR_crore | million |
| [ ] | 478 | 473 | issue.allotment_date | - | 2026-10-21 | date | none |
| [ ] | 478 | 473 | issue.anchor_bid_date | - | 2026-10-14 | date | none |
| [ ] | 478 | 473 | issue.bid_close_date | - | 2026-10-19 | date | none |
| [ ] | 478 | 473 | issue.bid_open_date | - | 2026-10-15 | date | none |
| [ ] | 478 | 473 | issue.listing_date | - | 2026-10-23 | date | none |
| [ ] | 483 | 478 | issue.nii_reservation_pct | - | 15 | percent | none |
| [ ] | 483 | 478 | issue.qib_reservation_pct | - | 50 | percent | none |
| [ ] | 483 | 478 | issue.retail_reservation_pct | - | 35 | percent | none |
| [ ] | 483 | 478 | issue.total_issue_shares | - | 12174046 | shares | none |
| [ ] | - | - | financial.debt_equity | FY2024 | (missing) | ratio | - |
| [ ] | - | - | financial.debt_equity | FY2025 | (missing) | ratio | - |
| [ ] | - | - | financial.debt_equity | FY2026 | (missing) | ratio | - |
| [ ] | - | - | issue.fresh_issue_shares | - | (not_applicable) | shares | - |
| [ ] | - | - | issue.fresh_issue_size | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | issue.minimum_subscription | - | (not_applicable) | percent | - |
| [ ] | - | - | objects.capex_amount | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | objects.debt_repayment_amount | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | objects.general_corporate_purposes | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | objects.total_proceeds_utilisation | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | objects.working_capital_amount | - | (not_applicable) | INR_crore | - |
| [ ] | - | - | risk.litigation_amount | - | (missing) | INR_crore | - |
| [ ] | - | - | risk.outstanding_litigation_count | - | (missing) | count | - |
