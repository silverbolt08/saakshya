import { Link } from 'react-router-dom'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { useCase } from '@/lib/caseContext'
import type { InputLineage, MetricResult } from '@/lib/types'

/** `field:<id>@<period>` → the Fields tab at that fact; null for any other reference. */
export function fieldHref(slug: string, ref: string): string | null {
  const m = /^field:([^@]+)(?:@(.+))?$/.exec(ref)
  if (!m) return null
  const q = new URLSearchParams({ field: m[1] })
  if (m[2]) q.set('period', m[2])
  return `/cases/${encodeURIComponent(slug)}/fields?${q.toString()}`
}

function InputRow({ input }: { input: InputLineage }) {
  const kase = useCase()
  const href = fieldHref(kase.slug, input.ref)
  return (
    <li className="grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_auto_minmax(0,1fr)] items-baseline gap-3 py-1.5 text-[13px]">
      <span className="min-w-0 truncate font-mono text-xs" title={input.ref}>
        {href ? (
          <Link to={href} className="text-extracted underline-offset-2 hover:underline">
            {input.ref}
          </Link>
        ) : (
          <span className="text-ink">{input.ref}</span>
        )}
      </span>
      <span className="break-words text-ink">
        {isMasked(input.value) ? <MaskedValue /> : (input.value ?? <span className="text-slate italic">no value</span>)}
      </span>
      <StatusBadge status={input.status} />
      <span className="text-xs text-slate">{input.source ?? '—'}</span>
    </li>
  )
}

/** How a metric was computed: the formula, its Excel equivalent, the exact result and every
 * input with where it came from. All values are the server's strings. */
export function LineageTree({ metric }: { metric: MetricResult }) {
  const name = metric.label ?? metric.metric_id
  return (
    <section aria-label={`Lineage of ${name}`} className="grid gap-3 text-[13px]">
      <dl className="grid grid-cols-[7rem_1fr] gap-x-3 gap-y-1.5">
        <dt className="text-slate">Formula</dt>
        <dd>
          <code className="font-mono text-xs break-words text-ink">{metric.formula}</code>
        </dd>
        <dt className="text-slate">Excel</dt>
        <dd>
          {metric.excel_hint ? (
            <code className="font-mono text-xs text-ink">{metric.excel_hint}</code>
          ) : (
            <span className="text-slate">—</span>
          )}
        </dd>
        <dt className="text-slate">Exact result</dt>
        <dd>
          {metric.result === null ? (
            <span className="text-slate">Not computed</span>
          ) : (
            <span className="font-mono text-xs text-calculated">{metric.result}</span>
          )}
        </dd>
        {metric.cross_check && (
          <>
            <dt className="text-slate">Cross-check</dt>
            <dd className={metric.cross_check.mismatch ? 'text-exception-text' : 'text-ink'}>
              computed {metric.cross_check.computed} vs stated {metric.cross_check.extracted}
              {metric.cross_check.source && ` (${metric.cross_check.source})`}
              {metric.cross_check.note && ` – ${metric.cross_check.note}`}
            </dd>
          </>
        )}
      </dl>
      <div>
        <h4 className="mb-1 text-xs font-semibold text-slate">Inputs</h4>
        {metric.inputs.length === 0 ? (
          <p className="text-xs text-slate">
            {metric.status === 'MASKED' ? 'The inputs are DCM-only.' : 'No inputs recorded.'}
          </p>
        ) : (
          <ul className="divide-y divide-border/70">
            {metric.inputs.map((i) => (
              <InputRow key={i.ref} input={i} />
            ))}
          </ul>
        )}
      </div>
    </section>
  )
}
