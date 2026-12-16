import type { ReactNode } from 'react'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { humanise } from '@/lib/format'
import type { VersionDiff } from '@/lib/types'

const ABSENT = 'Not in this version'

function Val({ value }: { value: string | null | undefined }) {
  if (isMasked(value)) return <MaskedValue />
  if (value === null || value === undefined) return <span className="text-slate italic">—</span>
  return <span className="font-mono text-[12px]">{value}</span>
}

function Side({ side }: { side: { status: string; value: string | null } | null }) {
  if (side === null) return <span className="text-slate italic">{ABSENT}</span>
  return (
    <span className="inline-flex items-center gap-1.5">
      <Val value={side.value} />
      <StatusBadge status={side.status} />
    </span>
  )
}

function Block({ title, empty, children }: { title: string; empty: boolean; children: ReactNode }) {
  return (
    <section className="mt-4">
      <h4 className="text-sm font-semibold text-ink">{title}</h4>
      {empty ? <p className="mt-1 text-xs text-slate">No change.</p> : children}
    </section>
  )
}

const TH = 'px-2 py-1 text-left text-xs font-medium text-slate'
const TD = 'border-t border-border px-2 py-1 align-top text-[13px]'

/** What changed between two output versions, as the server computed it. Every value is the
 * server's string; nothing is compared or computed here. */
export function DiffTable({ diff }: { diff: VersionDiff }) {
  const causes = new Map(diff.causes.map((c) => [c.id, c]))
  const c = diff.conclusion
  return (
    <div data-testid="diff">
      <p className="text-sm text-ink">
        v{diff.from} → v{diff.to}
        <span className="ml-2 text-xs text-slate">
          analysis {diff.analyses.before} → {diff.analyses.after}
        </span>
      </p>
      <p className="mt-1 text-sm" data-testid="diff-conclusion">
        Policy screen:{' '}
        {c.before ? c.before.conclusion : '—'} → {c.after ? c.after.conclusion : '—'}
        {c.after?.provisional && <span className="text-xs text-slate"> (provisional – rules not signed off)</span>}
      </p>
      <p className="mt-1 text-sm">
        Proposed bid: <Val value={diff.bid.before} /> → <Val value={diff.bid.after} />
      </p>

      <Block title="Facts" empty={diff.facts.length === 0}>
        <table className="mt-1 w-full" aria-label="Changed facts">
          <thead>
            <tr>
              <th className={TH}>Field</th>
              <th className={TH}>Period</th>
              <th className={TH}>Before</th>
              <th className={TH}>After</th>
              <th className={TH}>Cause</th>
            </tr>
          </thead>
          <tbody>
            {diff.facts.map((f) => {
              const cause = f.cause === null ? undefined : causes.get(f.cause)
              return (
                <tr key={`${f.field_id}@${f.period ?? ''}`}>
                  <td className={`${TD} font-mono text-[12px]`}>{f.field_id}</td>
                  <td className={TD}>{f.period ?? '—'}</td>
                  <td className={TD}>
                    <Side side={f.before} />
                  </td>
                  <td className={TD}>
                    <Side side={f.after} />
                  </td>
                  <td className={TD}>
                    {cause ? (
                      <span>
                        Override #{cause.id} ({humanise(cause.action)}) by <strong>{cause.actor}</strong>:{' '}
                        {isMasked(cause.reason) ? <MaskedValue /> : <q>{cause.reason}</q>}
                      </span>
                    ) : (
                      <span className="text-xs text-slate">Re-extraction or analysis input</span>
                    )}
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
      </Block>

      <Block title={`Corrections first applied in v${diff.to}`} empty={diff.causes.length === 0}>
        <ul className="mt-1 grid gap-1 text-[13px]" aria-label="Corrections applied">
          {diff.causes.map((o) => (
            <li key={o.id}>
              #{o.id} {humanise(o.action)} <span className="font-mono text-[12px]">{o.field_id}</span>
              {o.period && ` @ ${o.period}`} by <strong>{o.actor}</strong>:{' '}
              {isMasked(o.reason) ? <MaskedValue /> : <q>{o.reason}</q>}
            </li>
          ))}
        </ul>
      </Block>

      <Block title="Metrics" empty={diff.metrics.length === 0}>
        <table className="mt-1 w-full">
          <thead>
            <tr>
              <th className={TH}>Metric</th>
              <th className={TH}>Period</th>
              <th className={TH}>Before</th>
              <th className={TH}>After</th>
            </tr>
          </thead>
          <tbody>
            {diff.metrics.map((m) => (
              <tr key={`${m.metric_id}@${m.period ?? ''}`}>
                <td className={`${TD} font-mono text-[12px]`}>{m.metric_id}</td>
                <td className={TD}>{m.period ?? '—'}</td>
                <td className={TD}>{m.before === null ? <span className="text-slate italic">{ABSENT}</span> : <Val value={m.before} />}</td>
                <td className={TD}>{m.after === null ? <span className="text-slate italic">{ABSENT}</span> : <Val value={m.after} />}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Block>

      <Block title="Policy rules" empty={diff.rules.length === 0}>
        <table className="mt-1 w-full">
          <thead>
            <tr>
              <th className={TH}>Rule</th>
              <th className={TH}>Before</th>
              <th className={TH}>After</th>
            </tr>
          </thead>
          <tbody>
            {diff.rules.map((r) => (
              <tr key={r.rule_id}>
                <td className={`${TD} font-mono text-[12px]`}>{r.rule_id}</td>
                {[r.before, r.after].map((s, i) => (
                  <td key={i} className={TD}>
                    {s === null ? (
                      <span className="text-slate italic">{ABSENT}</span>
                    ) : (
                      <span className="inline-flex items-center gap-1.5">
                        <StatusBadge status={s.status} />
                        <Val value={s.measure} />
                      </span>
                    )}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </Block>

      <Block title="Exceptions" empty={diff.exceptions.added.length === 0 && diff.exceptions.removed.length === 0}>
        <ul className="mt-1 grid gap-1 text-[13px]">
          {diff.exceptions.added.map((e, i) => (
            <li key={`a${i}`}>
              <span className="mr-1 font-semibold text-vermilion">Added</span>
              {e.hard_block && <StatusBadge status="BLOCKED" label="Hard block" />}{' '}
              {isMasked(e.message) ? <MaskedValue /> : e.message}
            </li>
          ))}
          {diff.exceptions.removed.map((e, i) => (
            <li key={`r${i}`}>
              <span className="mr-1 font-semibold text-jade">Removed</span>
              {isMasked(e.message) ? <MaskedValue /> : e.message}
            </li>
          ))}
        </ul>
      </Block>
    </div>
  )
}
