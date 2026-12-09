# Tonbo public data pack: acquisition log

Purpose: record where each file under `data/cases/tonbo/public/` came from, when it was
retrieved, and its checksum, so the pack is reproducible and auditable.

| File | Manifest path | Source URL | Retrieved at (ISO 8601 with offset, e.g. 2026-10-14T18:00:00+05:30) | SHA-256 | Notes |
|------|---------------|------------|--------------------|---------|-------|
|      |               |            |                    |         |       |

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

Record RHP section keys missing after `pramaan seed tonbo` (feeds Plan 2 alias tuning):

- (none recorded yet)
