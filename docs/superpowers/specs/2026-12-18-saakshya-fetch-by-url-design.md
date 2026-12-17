# Add a document by URL — short design (2026-12-18)

**Why.** For a new IPO the public evidence (exchange filings, price-band ads, rating rationale) lives
on public sites. Today a user must download each PDF and upload it. Fetching by link saves that
step and records where each document came from. Without these documents several policy rules stay
at MANUAL_REVIEW (price band, post-issue holding, rating).

**Approved in conversation:** fetch primary documents directly; no Wayback lookup in the New IPO
flow (a snapshot URL from web.archive.org can still be pasted as a market snapshot).

## Behaviour

- Documents page → Add document → "From a link": URL, document type (public types only: RHP,
  exchange filing, price-band ad, rating rationale, anchor filing, market snapshot), source owner,
  publication date (required except for a snapshot), version label. Confidentiality is always
  Public: anything fetched from the open web is public.
- `POST /cases/{case_id}/documents/fetch` (needs `run`), JSON `{url, meta}`. The server fetches,
  checks, registers and parses exactly like an upload, and appends a `document.fetched` audit
  event with the requested URL, the final URL after redirects, bytes, SHA-256 and fetch time.
- `source_url` = the final URL actually served. `retrieved_at` is set to the fetch time **only for
  a market snapshot** (it means "the page said this at that moment" and the cut-off rule applies
  to it). A primary document is judged by its publication date; its ingestion time records the
  fetch. Admissibility code is unchanged.

## Guardrails (the server fetching URLs is a classic SSRF risk)

- `https` only; host must equal or be a subdomain of an entry in `config/fetch_allowlist.yaml`
  (sebi.gov.in, bseindia.com, nseindia.com, the four rating agencies, web.archive.org). The bank
  edits that file to add, for example, a lead manager's site.
- Every address the host resolves to must be global (no private, loopback, link-local, reserved
  or multicast address). Redirects are followed by hand, at most 3, and each hop is re-checked.
- 30 s timeout, 100 MB cap (streamed), body must start with `%PDF-` (the ingest parses PDFs).
- Generic User-Agent; nothing about the user or the case is sent.
- Errors come back as 422 with a plain reason; nothing is registered on failure.

## Not in scope

HTML pages (print to PDF first), a URL field on the New IPO form, automatic discovery of documents,
and DNS-rebinding defence beyond the resolve-time check (noted as a limitation).

## Approaches considered

1. **Server fetch with allowlist (chosen):** provenance recorded by the server; works in Docker.
2. Browser fetch then upload: CORS blocks most of these sites, and the server could not vouch for
   the source URL.
3. Headless-browser scraping of NSE/BSE: script-rendered sites that block bots; terms-of-use risk.
