import { Check, Copy } from 'lucide-react'
import { useState } from 'react'
import { MaskedValue } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { FetchDialog } from '@/components/FetchDialog'
import { DOC_TYPE_LABELS, UploadDialog } from '@/components/UploadDialog'
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from '@/components/ui/table'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { humanise, istDateTime } from '@/lib/format'
import { useDocuments } from '@/lib/queries'
import type { DocumentItem } from '@/lib/types'

function Sha({ sha }: { sha: string }) {
  const [copied, setCopied] = useState(false)
  return (
    <span className="inline-flex items-center gap-1 font-mono text-xs">
      <span title={sha}>{sha.slice(0, 12)}</span>
      <button
        type="button"
        className="rounded-sm p-1 text-slate hover:bg-mist hover:text-ink"
        aria-label="Copy full SHA-256"
        onClick={() => {
          void navigator.clipboard?.writeText(sha).then(() => {
            setCopied(true)
            setTimeout(() => setCopied(false), 1500)
          })
        }}
      >
        {copied ? <Check className="size-3.5 text-jade" /> : <Copy className="size-3.5" />}
      </button>
    </span>
  )
}

function ParseCell({ d }: { d: DocumentItem }) {
  if (d.duplicate_of !== null)
    return <span className="text-xs text-slate">Duplicate of #{d.duplicate_of}</span>
  return (
    <span className="inline-flex items-center gap-1.5" title={d.parse_error ?? undefined}>
      <StatusBadge status={d.parse_status} />
    </span>
  )
}

const CONF_LABEL: Record<string, string> = {
  public: 'Public',
  internal: 'Internal',
  confidential: 'DCM-only',
}

export function DocumentsPage() {
  const kase = useCase()
  const { can } = useAuth()
  const docs = useDocuments(kase.id)

  return (
    <div className="mx-auto max-w-7xl px-6 py-6">
      <div className="flex items-end justify-between gap-4">
        <div>
          <h2 className="font-heading text-[1.6rem] text-ink">Source documents</h2>
          <p className="mt-0.5 text-sm text-slate">
            The registry of every file this case reads, with its checksum and when it was captured.
            Rank 1 is the most authoritative source.
          </p>
        </div>
        {can('run') && (
          <div className="flex gap-2">
            <FetchDialog caseId={kase.id} />
            <UploadDialog caseId={kase.id} />
          </div>
        )}
      </div>

      {docs.isLoading && <p className="mt-6 text-sm text-slate">Loading documents…</p>}
      {docs.isError && (
        <p role="alert" className="mt-6 text-sm text-vermilion">
          Documents could not be loaded: {(docs.error as Error).message}
        </p>
      )}
      {docs.data && docs.data.length === 0 && (
        <p className="mt-6 text-sm text-slate">No documents yet. Upload the RHP to start.</p>
      )}
      {docs.data && docs.data.length > 0 && (
        <div className="mt-5 overflow-x-auto rounded-xl bg-white p-2 shadow-card">
          <Table className="text-[13px]">
            <TableHeader className="bg-mist">
              <TableRow>
                <TableHead>File</TableHead>
                <TableHead>Type</TableHead>
                <TableHead className="text-right">Rank</TableHead>
                <TableHead>Confidentiality</TableHead>
                <TableHead>SHA-256</TableHead>
                <TableHead>Ingested</TableHead>
                <TableHead>Retrieved</TableHead>
                <TableHead className="text-right">Pages</TableHead>
                <TableHead className="text-right">Scanned</TableHead>
                <TableHead>Parse</TableHead>
              </TableRow>
            </TableHeader>
            <TableBody>
              {docs.data.map((d) => (
                <TableRow key={d.id} data-masked={d.masked || undefined}>
                  <TableCell className="max-w-64">
                    <p className="truncate font-medium text-ink" title={d.file_name}>
                      {d.file_name}
                    </p>
                    <p className="text-xs text-slate">
                      {d.source_owner}
                      {d.version_label && ` · ${d.version_label}`}
                      {d.is_synthetic && (
                        <span className="ml-1.5 rounded-sm bg-exception-fill px-1 text-[10px] font-semibold text-exception-text">
                          Synthetic
                        </span>
                      )}
                    </p>
                  </TableCell>
                  <TableCell>{DOC_TYPE_LABELS[d.doc_type] ?? humanise(d.doc_type)}</TableCell>
                  <TableCell className="text-right">{d.hierarchy_rank ?? '—'}</TableCell>
                  <TableCell>{CONF_LABEL[d.confidentiality] ?? d.confidentiality}</TableCell>
                  <TableCell>{d.masked || !d.sha256 ? <MaskedValue /> : <Sha sha={d.sha256} />}</TableCell>
                  <TableCell className="whitespace-nowrap">{istDateTime(d.ingested_at)}</TableCell>
                  <TableCell className="whitespace-nowrap">
                    {d.retrieved_at ? istDateTime(d.retrieved_at) : '—'}
                    {d.masked ? null : d.source_url ? (
                      <a
                        href={d.source_url}
                        target="_blank"
                        rel="noreferrer noopener"
                        className="block text-xs text-jade underline"
                      >
                        Source link
                      </a>
                    ) : null}
                  </TableCell>
                  <TableCell className="text-right">{d.page_count ?? '—'}</TableCell>
                  <TableCell className="text-right">
                    {d.scanned_page_count > 0 ? (
                      <span className="font-medium text-exception-text">{d.scanned_page_count}</span>
                    ) : (
                      <span className="text-slate">0</span>
                    )}
                  </TableCell>
                  <TableCell>
                    <ParseCell d={d} />
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </div>
      )}
    </div>
  )
}
