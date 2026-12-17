import { ChevronDown, ChevronRight, ShieldCheck } from 'lucide-react'
import { Fragment, useState } from 'react'
import { FileDownload } from '@/components/FileDownload'
import { Button } from '@/components/ui/button'
import { useCase } from '@/lib/caseContext'
import { istDateTime } from '@/lib/format'
import { latestVersion, useAudit, useAuditVerify, useOutputs } from '@/lib/queries'
import type { AuditEvent } from '@/lib/types'

const PAGE = 50

function Json({ title, value }: { title: string; value: unknown }) {
  return (
    <div className="min-w-0">
      <p className="text-xs font-medium text-slate">{title}</p>
      <pre className="mt-1 max-h-64 overflow-auto rounded-sm bg-white p-2 font-mono text-[11px] leading-4 text-ink ring-1 ring-border">
        {value === null || value === undefined ? '—' : JSON.stringify(value, null, 2)}
      </pre>
    </div>
  )
}

function EventRow({ e }: { e: AuditEvent }) {
  const [open, setOpen] = useState(false)
  return (
    <Fragment>
      <tr className="border-t border-border align-top">
        <td className="px-2 py-1.5">
          <button
            type="button"
            onClick={() => setOpen(!open)}
            aria-expanded={open}
            aria-label={`${open ? 'Hide' : 'Show'} details of event ${e.id}`}
            className="rounded-sm p-0.5 text-slate hover:text-ink"
          >
            {open ? <ChevronDown className="size-4" /> : <ChevronRight className="size-4" />}
          </button>
        </td>
        <td className="px-2 py-1.5 text-slate">#{e.id}</td>
        <td className="px-2 py-1.5 whitespace-nowrap">{istDateTime(e.ts)}</td>
        <td className="px-2 py-1.5">{e.actor}</td>
        <td className="px-2 py-1.5 font-mono text-[12px]">{e.action}</td>
        <td className="px-2 py-1.5 break-all">
          <span className="text-slate">{e.entity_type}</span> {e.entity_id}
        </td>
        <td className="px-2 py-1.5">{e.reason ?? <span className="text-slate">—</span>}</td>
      </tr>
      {open && (
        <tr className="bg-mist/60">
          <td />
          <td colSpan={6} className="px-2 py-2">
            <div className="grid grid-cols-2 gap-3">
              <Json title="Before" value={e.before} />
              <Json title="After" value={e.after} />
            </div>
            <p className="mt-2 break-all font-mono text-[10px] text-slate">
              prev {e.prev_hash} · hash {e.hash}
            </p>
          </td>
        </tr>
      )}
    </Fragment>
  )
}

export function AuditPage() {
  const { slug } = useCase()
  const [offset, setOffset] = useState(0)
  const events = useAudit(slug, offset, PAGE)
  const verify = useAuditVerify(slug)
  const outputs = useOutputs(slug)
  const latest = latestVersion(outputs.data)
  const exports = latest ? latest.files.filter((f) => /^Audit_v\d+\.(csv|json)$/.test(f)) : []
  const rows = events.data ?? []

  return (
    <div className="mx-auto grid max-w-7xl gap-5 p-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h2 className="font-heading text-[1.6rem] text-ink">Audit</h2>
          <p className="text-sm text-slate">
            Every state change, hash-chained. Each event’s hash covers the one before it.
          </p>
        </div>
        <div className="grid justify-items-end gap-2">
          <Button type="button" onClick={() => verify.mutate()} disabled={verify.isPending}>
            <ShieldCheck aria-hidden="true" />
            Verify integrity
          </Button>
          {verify.data && (
            <p
              role="status"
              className={`inline-flex items-center gap-2 rounded-full px-4 py-1.5 font-heading text-[1.05rem] text-white shadow-card ${
                verify.data.ok ? 'bg-jade' : 'bg-vermilion'
              }`}
            >
              {verify.data.ok
                ? `Chain OK — ${verify.data.checked} events checked`
                : `Broken at event #${verify.data.first_bad_event_id}`}
            </p>
          )}
          {verify.isError && (
            <p role="alert" className="text-sm text-vermilion">
              {(verify.error as Error).message}
            </p>
          )}
        </div>
      </div>
      {latest && exports.length > 0 && (
        <div className="flex items-center gap-2 text-sm">
          <span className="text-slate">Exports of v{latest.version}:</span>
          <FileDownload version={latest.version} names={exports} />
        </div>
      )}
      {events.isError ? (
        <p role="alert" className="text-sm text-vermilion">
          The audit log could not be loaded: {(events.error as Error).message}
        </p>
      ) : events.isLoading ? (
        <p className="text-sm text-slate">Loading the audit log…</p>
      ) : (
        <div className="rounded-xl bg-white p-2 shadow-card">
        <table className="w-full table-fixed text-[13px]">
          <thead className="text-left text-xs text-slate">
            <tr>
              <th className="w-8" />
              <th className="w-14 px-2 py-1.5 font-medium">#</th>
              <th className="w-44 px-2 py-1.5 font-medium">Time (IST)</th>
              <th className="w-36 px-2 py-1.5 font-medium">Actor</th>
              <th className="w-48 px-2 py-1.5 font-medium">Action</th>
              <th className="px-2 py-1.5 font-medium">Entity</th>
              <th className="px-2 py-1.5 font-medium">Reason</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((e) => (
              <EventRow key={e.id} e={e} />
            ))}
            {rows.length === 0 && (
              <tr>
                <td colSpan={7} className="px-2 py-3 text-slate">
                  No events on this page.
                </td>
              </tr>
            )}
          </tbody>
        </table>
        </div>
      )}
      <div className="flex items-center gap-2">
        <Button type="button" variant="outline" size="sm" disabled={offset === 0} onClick={() => setOffset(Math.max(0, offset - PAGE))}>
          Previous
        </Button>
        <Button type="button" variant="outline" size="sm" disabled={rows.length < PAGE} onClick={() => setOffset(offset + PAGE)}>
          Next
        </Button>
        <span className="text-xs text-slate">
          {rows.length > 0 ? `Events #${rows[0].id}–#${rows[rows.length - 1].id}` : ''}
        </span>
      </div>
    </div>
  )
}
