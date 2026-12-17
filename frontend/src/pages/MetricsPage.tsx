import { ChevronDown, ChevronRight } from 'lucide-react'
import { Fragment, useState } from 'react'
import { CommentThread } from '@/components/CommentThread'
import { LineageTree } from '@/components/LineageTree'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { useCase } from '@/lib/caseContext'
import { unitLabel } from '@/lib/format'
import { PROVENANCE } from '@/lib/provenance'
import { useMetrics } from '@/lib/queries'
import type { MetricResult } from '@/lib/types'

function Display({ m }: { m: MetricResult }) {
  if (m.status === 'MASKED' || isMasked(m.display)) return <MaskedValue />
  if (m.status === 'REFUSED') {
    return (
      <span className="grid">
        <span className="font-medium text-exception-text">{m.display ?? `N/M (${m.refusal_code ?? 'REFUSED'})`}</span>
        {m.reason && <span className="text-xs text-slate">{m.reason}</span>}
      </span>
    )
  }
  const computed = m.status === 'OK' || m.status === 'REVIEW'
  return (
    <span className="grid">
      <span style={computed ? { color: PROVENANCE.CALCULATED } : undefined} className="font-medium">
        {m.display ?? '—'}
      </span>
      {m.reason && <span className="text-xs text-slate">{m.reason}</span>}
    </span>
  )
}

export function MetricsPage() {
  const kase = useCase()
  const metrics = useMetrics(kase.slug)
  const [open, setOpen] = useState<string | null>(null)

  if (metrics.isLoading) return <p className="p-6 text-sm text-slate">Loading metrics…</p>
  if (metrics.isError)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        Metrics could not be loaded: {(metrics.error as Error).message}
      </p>
    )
  const rows = metrics.data ?? []
  if (rows.length === 0) return <p className="p-6 text-sm text-slate">No analysis yet for this case.</p>

  return (
    <div className="mx-auto max-w-7xl p-6">
      <h2 className="font-heading text-[1.6rem] text-ink">Metrics</h2>
      <p className="mb-3 text-sm text-slate">
        Every metric is computed by the engine from cited facts. Open a row to see its formula,
        the exact result and where each input came from.
      </p>
      <div className="mt-4 rounded-xl bg-white p-2 shadow-card">
      <table className="w-full text-[13px]">
        <thead className="text-left text-xs text-slate">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-3 font-medium">Metric</th>
            <th className="w-24 py-1.5 pr-3 font-medium">Period</th>
            <th className="py-1.5 pr-3 font-medium">Value</th>
            <th className="w-32 py-1.5 pr-3 font-medium">Status</th>
            <th className="w-24 py-1.5 font-medium">Unit</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((m) => {
            const key = `${m.metric_id}|${m.period ?? ''}`
            const expanded = open === key
            const name = m.label ?? m.metric_id
            return (
              <Fragment key={key}>
                <tr className="border-b border-border/70 align-top">
                  <td className="py-2 pr-3">
                    <button
                      type="button"
                      aria-expanded={expanded}
                      onClick={() => setOpen(expanded ? null : key)}
                      className="flex items-start gap-1 text-left font-medium text-ink"
                    >
                      {expanded ? (
                        <ChevronDown className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      ) : (
                        <ChevronRight className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
                      )}
                      {name}
                    </button>
                    <p className="pl-4.5 font-mono text-[11px] text-slate">{m.metric_id}</p>
                  </td>
                  <td className="py-2 pr-3 text-slate">{m.period ?? '—'}</td>
                  <td className="py-2 pr-3">
                    <Display m={m} />
                  </td>
                  <td className="py-2 pr-3">
                    <StatusBadge status={m.status} />
                  </td>
                  <td className="py-2 text-slate">{unitLabel(m.unit) || '—'}</td>
                </tr>
                {expanded && (
                  <tr className="border-b border-border/70 bg-mist/40">
                    <td colSpan={5} className="px-4 py-3">
                      <div className="grid gap-6 md:grid-cols-[minmax(0,2fr)_minmax(0,1fr)]">
                        <LineageTree metric={m} />
                        <CommentThread entityType="metric" entityId={m.metric_id} period={m.period} />
                      </div>
                    </td>
                  </tr>
                )}
              </Fragment>
            )
          })}
        </tbody>
      </table>
      </div>
    </div>
  )
}
