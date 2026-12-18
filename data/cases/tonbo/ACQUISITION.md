# Tonbo public data pack: acquisition log

Purpose: record where each file under `data/cases/tonbo/public/` came from, when it was
retrieved, and its checksum, so the pack is reproducible and auditable.

| File | Manifest path | Source URL | Retrieved at (ISO 8601 with offset, e.g. 2026-10-14T18:00:00+05:30) | SHA-256 | Notes |
|------|---------------|------------|--------------------|---------|-------|
| Red Herring Prospectus dated 10-Oct-2026 | `public/rhp.pdf` | https://www.sebi.gov.in/sebi_data/attachdocs/oct-2026/1791778947564.pdf | 2026-12-09T17:46:09+05:30 | 85e1fde8bb467bb48ef2ef63f771bee0992ab0f916e91a63c911a036ec6533bf | 554 pages, 8,372,803 bytes. SEBI posted it 12-Oct-2026 (Last-Modified). Same size as the issuer copy at https://tonboimaging.com/main/wp-content/uploads/2026/10/Red-Herring-Prospectus.pdf |

| Chittorgarh IPO page, Wayback capture 14-Oct-2026 23:02 UTC (15-Oct 04:32 IST) | `public/snapshots/chittorgarh_ipo_20261014230242.pdf` | https://web.archive.org/web/20261014230242/https://www.chittorgarh.com/ipo/tonbo-imaging-india-ipo/3215/ | 2026-10-14T23:02:42+00:00 (capture time; fetched 2026-12-09T18:41+05:30) | 302a93c03a02735b651a3edce85d37d6a965c50ea93817876486539fe4dd1ba2 | 15 pp. Raw capture (`id_`) printed to PDF by headless Edge with scripts off, because the replayed page errors. **Inadmissible at as_of 14-Oct 18:00 IST** (10.5 h later), kept deliberately to demo the rule. Has price band and issue size, no anchor figures. |
| Chittorgarh IPO page, Wayback capture 19-Oct-2026 08:49 UTC (14:19 IST) | `public/snapshots/chittorgarh_ipo_20261019084924.pdf` | https://web.archive.org/web/20261019084924/https://www.chittorgarh.com/ipo/tonbo-imaging-india-ipo/3215/ | 2026-10-19T08:49:24+00:00 (capture time; fetched 2026-12-09T18:41+05:30) | cd2b51dca29660d754185794c889043cd0eb525a384f8b126109422f6ab095d0 | 15 pp. Same method. Inadmissible at post_anchor; admissible if the case moves to the `bidding` stage. Has anchor ₹255.36 Cr / 36.48 lakh shares. |
| Anchor allocation intimation letter dated 14-Oct-2026 (company to BSE/NSE) | `public/anchor_intimation.pdf` | https://www.bseindia.com/downloads/UploadDocs/Notices/Attach/AnchorIntimationLetter$043bc1d8-35cb-4a88-aa42-389c8342f730.pdf (identical copy inside https://nsearchives.nseindia.com/content/ipo/ANCHOR_TONBO.zip) | 2026-12-18T16:42:00+05:30 | ff254e0d59e395055f6c7452934770ed99361447e5c5dad5409d63554f7e2142 | 7 pp, 397,585 bytes. Saved through the in-app browser (the exchanges refuse scripted downloads). 36,48,013 shares at ₹700. |
| NSE security parameters, pre-anchor (used as the NSE issue information) | `public/nse_issue_information.pdf` | https://nsearchives.nseindia.com/content/ipo/PREANCHOR_PARAMETERS_TONBO.zip (PREANCHOR_PARAMETERS_TONBO.pdf), linked from https://www.nseindia.com/market-data/issue-information?symbol=TONBO&series=EQ&type=Active | 2026-12-18T16:45:00+05:30 | 73a095e6ae2b5f511122eaedb31b11862fdd279d0b2032dd025cc70c556fb0af | 3 pp. PDF created 13-Oct-2026 12:29 IST. Price range ₹665–₹700, lot 21, issue period 15–19 Oct 2026. |
| NSE security parameters, post-anchor | `public/nse_post_anchor_parameters.pdf` | https://nsearchives.nseindia.com/content/ipo/POSTANCHOR_PARAMETERS_TONBO.zip (POSTANCHOR_PARAMETERS_TONBO.pdf), same page | 2026-12-18T16:45:00+05:30 | 57ce4638d8d3215b914e927f715c849280063d582df6fdff5040150c85af1c87 | 3 pp. PDF created 14-Oct-2026 14:45 IST, before as_of. Adds the anchor portion (36,48,013 shares). |
| Price band advertisement, Financial Express, 12-Oct-2026 | `public/price_band_ad_financial_express.pdf` | https://nsearchives.nseindia.com/content/ipo/RATIOS_TONBO.zip (TIIL_Price Band Ad_FE_12.10.2026.pdf), same page | 2026-12-18T16:46:00+05:30 | 0e7e08568f714329e307ed00a66b6937444ab4d27a01d65b14dc7d19e9a63d71 | 6 pp, image only (no text layer): read by OCR. |
| Price band advertisement, Jansatta, 12-Oct-2026 | `public/price_band_ad_jansatta.pdf` | https://nsearchives.nseindia.com/content/ipo/RATIOS_TONBO.zip (TIIL_Price Band Ad_Jansatta_12.10.2026.pdf), same page | 2026-12-18T16:46:00+05:30 | 87d5604293af255836da543dd16e5547f350af99fbbaa07301f58689488e3486 | 6 pp, image only, Hindi: read by OCR (hin). The zip also holds a Vishwavani (Kannada) ad, not used. |

No Wayback capture of Chittorgarh, InvestorGain, NSE or IPOWatch pages exists before as_of (CDX checked 2026-12-09).

## Snapshot provenance

`market_snapshot` provenance (`retrieved_at`, `source_url`) goes in a sidecar
`<file>.meta.yaml` next to each PDF, NOT in `manifest.yaml`. Snapshots fail closed
(registration is refused) without a sidecar. `retrieved_at` must be ISO 8601 with an
offset (e.g. `2026-10-14T18:00:00+05:30`); a timestamp without an offset is rejected.
`nse_issue_information.pdf` is registered as an `exchange_filing` (rank 2), so it needs
no sidecar.

```yaml
# public/snapshots/<file>.pdf.meta.yaml
retrieved_at: 2026-10-14T18:00:00+05:30
source_url: https://...
```

## Section map results

Record RHP section keys missing after `saakshya seed tonbo` (feeds Plan 2 alias tuning):

Trial run on 2026-12-09 (throwaway DB; `build_section_map` on the real RHP):
- Parse took 36 s for 554 pages; 3 pages (4, 319, 448) had no text layer and were OCR'd.
- The method was `toc`, the offset was +5 (PDF page = printed page + 5), and 30 of 32 keys were found. The TOC is on PDF page 5.
- **Missing: `mdna`.** This is a real miss and must be fixed in Plan 2.
  - The heading on PDF p.410 / printed 405 reads `MANAGEMENT�S DISCUSSION AND ANALYSIS…`: the PDF's apostrophe extracts as U+FFFD.
  - The "SECTION II � RISK FACTORS" headers have the same problem with their dash.
  - Fix: `_norm` should drop or fold U+FFFD and the curly quotes and dashes before matching.
  - Because MD&A was missed, `other_financial_information` (409–448) currently swallows it. MD&A should start at p.410.
- **Missing: `summary_of_offer_document`.** This looks genuinely absent from this RHP: the TOC has no such entry and no heading was found on pp.6–40. Missing is the correct outcome, and nothing was invented.
- Group-level items:
  - `risk_factors`, `introduction`, `our_group_companies` and `other_regulatory_disclosures` exist only as "SECTION n – …" group lines. The TOC rule skips those, so header scan found them. Their pages are correct.
  - `restated_financial_information` starts at p.327, the SECTION V divider, whose same page also carries "RESTATED CONSOLIDATED FINANCIAL STATEMENTS". That start is acceptable.
  - `introduction` (89–100) overlaps `the_offer` (89).
- `detect_printed_page_numbers` reads cover-page years as page numbers (PDF p.1 → 2025, p.3 → 2026). The mode-based offset is unaffected, but stray values are stored in `printed_page_no`.
