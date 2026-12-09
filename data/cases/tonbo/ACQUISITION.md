# Tonbo public data pack: acquisition log

Purpose: record where each file under `data/cases/tonbo/public/` came from, when it was
retrieved, and its checksum, so the pack is reproducible and auditable.

| File | Manifest path | Source URL | Retrieved at (IST) | SHA-256 | Notes |
|------|---------------|------------|--------------------|---------|-------|
|      |               |            |                    |         |       |

## Snapshot provenance

`market_snapshot` provenance (`retrieved_at`, `source_url`) goes in a sidecar
`<file>.meta.yaml` next to each PDF, NOT in `manifest.yaml`. Snapshots fail closed
(registration is refused) without a sidecar.

```yaml
# public/nse_issue_information.pdf.meta.yaml
retrieved_at: 2026-10-14T18:00:00+05:30
source_url: https://...
```

## Section map results

Record RHP section keys missing after `pramaan seed tonbo` (feeds Plan 2 alias tuning):

- (none recorded yet)
