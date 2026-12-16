import { Fragment, useState } from 'react'
import type { FormEvent } from 'react'
import { Gauge } from '@/components/Gauge'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { usePolicy, useWhatIf } from '@/lib/queries'
import type { PolicyReport, RuleResult } from '@/lib/types'

/** A bid in ₹ crore as the server accepts it: up to 6 digits and 2 decimals. */
export const BID_PATTERN = /^\d{1,6}(\.\d{1,2})?$/

const COMPARATOR: Record<string, string> = {
  '<=': '≤',
  '>=': '≥',
  '<': '<',
  '>': '>',
  rating_at_least: 'at least',
  all_positive: 'above zero in each year',
  monitor: 'monitor',
}

function Text({ value }: { value: string | null }) {
  if (isMasked(value)) return <MaskedValue />
  return <span>{value ?? '—'}</span>
}

export function conclusionText(r: Pick<PolicyReport, 'conclusion' | 'provisional'>): string {
  return `${r.conclusion}${r.provisional ? ' (provisional – rules not signed off)' : ''}`
}

function Banner({ report }: { report: PolicyReport }) {
  const tone =
    report.conclusion === 'CLEAR'
      ? 'border-jade bg-jade/8'
      : report.conclusion === 'BREACH'
        ? 'border-vermilion bg-vermilion/8'
        : 'border-saffron bg-tint/60'
  return (
    <div role="status" className={`rounded-md border-l-4 px-4 py-3 ${tone}`}>
      <p className="text-xs text-slate">Policy conclusion</p>
      <p className="font-heading text-2xl leading-tight text-ink">{conclusionText(report)}</p>
      {report.reasons.length > 0 && (
        <ul className="mt-2 grid gap-0.5 text-[13px] text-ink">
          {report.reasons.map((r, i) => (
            <li key={i}>{isMasked(r) ? <MaskedValue /> : r}</li>
          ))}
        </ul>
      )}
      {report.interim_loss && (
        <p className="mt-2 text-xs text-exception-text">Interim loss flagged: {report.interim_loss}</p>
      )}
      <p className="mt-2 text-xs text-slate">
        The engine reports compliance with the written policy only. The committee makes the
        decision.
      </p>
    </div>
  )
}

function Threshold({ r }: { r: RuleResult }) {
  if (isMasked(r.threshold)) return <MaskedValue />
  const word = COMPARATOR[r.comparator] ?? r.comparator
  return <span>{r.threshold === null ? word : `${word} ${r.threshold}`}</span>
}

function RuleRow({ r, whatIf }: { r: RuleResult; whatIf: RuleResult | null | undefined }) {
  return (
    <tr className="border-b border-border/70 align-top">
      <td className="py-2 pr-3">
        <p className="font-mono text-[11px] text-slate">{r.rule_id}</p>
        <p className="font-medium text-ink">{r.title}</p>
      </td>
      <td className="py-2 pr-3">
        <div className="flex flex-col items-start gap-1">
          <StatusBadge status={r.status} />
          {r.near_limit && (
            <span className="rounded-sm bg-exception-fill px-1.5 text-[11px] text-exception-text">Near limit</span>
          )}
        </div>
      </td>
      {whatIf !== undefined && (
        <td className="py-2 pr-3">
          {whatIf ? (
            <div className="flex flex-col items-start gap-1">
              <span data-testid="what-if-status">
                <StatusBadge status={whatIf.status} />
              </span>
              {whatIf.measure_display && <span className="text-xs text-slate">{whatIf.measure_display}</span>}
            </div>
          ) : (
            '—'
          )}
        </td>
      )}
      <td className="py-2 pr-3 break-words">
        <Text value={r.measure_display} />
      </td>
      <td className="py-2 pr-3">
        <Threshold r={r} />
      </td>
      <td className="py-2 pr-3">
        <Gauge utilisationPct={r.utilisation_pct} nearLimit={r.near_limit} failed={r.status === 'FAIL'} />
      </td>
      <td className="py-2 text-xs text-ink">
        <ul className="grid gap-0.5">
          {r.reasons.map((x, i) => (
            <li key={i}>{isMasked(x) ? <MaskedValue /> : x}</li>
          ))}
        </ul>
      </td>
    </tr>
  )
}

function WhatIfForm({ onResult }: { onResult: (bid: string, r: PolicyReport) => void }) {
  const kase = useCase()
  const run = useWhatIf(kase.slug)
  const [bid, setBid] = useState('')
  const [invalid, setInvalid] = useState(false)

  function submit(e: FormEvent) {
    e.preventDefault()
    const value = bid.trim()
    if (!BID_PATTERN.test(value)) {
      setInvalid(true)
      return
    }
    setInvalid(false)
    run.mutate(value, { onSuccess: (r) => onResult(value, r) })
  }

  const error = invalid
    ? 'Enter the bid as a decimal amount in ₹ crore, such as 15 or 12.5 (up to 6 digits and 2 decimals).'
    : run.error instanceof ApiError
      ? run.error.detail
      : run.error?.message
  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 rounded-md bg-mist/60 px-4 py-3">
      <div className="grid gap-1">
        <Label htmlFor="wi-bid" className="text-xs text-slate">
          Proposed bid (₹ crore)
        </Label>
        <Input
          id="wi-bid"
          inputMode="decimal"
          className="h-8 w-36 bg-white"
          value={bid}
          aria-invalid={invalid || undefined}
          onChange={(e) => setBid(e.target.value)}
        />
      </div>
      <Button type="submit" size="sm" disabled={run.isPending}>
        {run.isPending ? 'Running…' : 'Run what-if'}
      </Button>
      <p className="max-w-md text-xs text-slate">
        Recomputes the bid-dependent limits for this amount. Nothing is saved except an audit
        event; the saved analysis does not change.
      </p>
      {error && (
        <p role="alert" className="basis-full text-sm text-vermilion">
          {error}
        </p>
      )}
    </form>
  )
}

export function PolicyPage() {
  const kase = useCase()
  const { user, can } = useAuth()
  const policy = usePolicy(kase.slug)
  const [whatIf, setWhatIf] = useState<{ bid: string; report: PolicyReport } | null>(null)
  const dcm = user?.clearance === 'dcm_only' && can('run')

  if (policy.isLoading) return <p className="p-6 text-sm text-slate">Loading the policy checks…</p>
  if (policy.isError)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        The policy checks could not be loaded: {(policy.error as Error).message}
      </p>
    )
  const report = policy.data
  if (!report) return null
  const byId = new Map((whatIf?.report.results ?? []).map((r) => [r.rule_id, r]))
  const groups: { title: string; rows: RuleResult[] }[] = [
    { title: 'Checks', rows: report.results.filter((r) => r.kind !== 'limit') },
    { title: 'Limits', rows: report.results.filter((r) => r.kind === 'limit') },
  ].filter((g) => g.rows.length > 0)
  const cols = whatIf ? 7 : 6

  return (
    <div className="grid gap-4 p-6">
      <h2 className="font-heading text-xl text-ink">Policy</h2>
      <Banner report={report} />
      {dcm && (
        <WhatIfForm onResult={(bid, r) => setWhatIf({ bid, report: r })} />
      )}
      {whatIf && (
        <p className="text-sm text-ink">
          What-if at ₹ {whatIf.bid} crore: <strong>{conclusionText(whatIf.report)}</strong>
        </p>
      )}
      <table className="w-full text-[13px]">
        <thead className="text-left text-xs text-slate">
          <tr className="border-b border-border">
            <th className="py-1.5 pr-3 font-medium">Rule</th>
            <th className="w-28 py-1.5 pr-3 font-medium">Status</th>
            {whatIf && <th className="w-32 py-1.5 pr-3 font-medium">{`What-if at ₹ ${whatIf.bid} crore`}</th>}
            <th className="py-1.5 pr-3 font-medium">Measure</th>
            <th className="w-32 py-1.5 pr-3 font-medium">Threshold</th>
            <th className="w-36 py-1.5 pr-3 font-medium">Utilisation</th>
            <th className="py-1.5 font-medium">Reasons</th>
          </tr>
        </thead>
        <tbody>
          {groups.map((g) => (
            <Fragment key={g.title}>
              <tr>
                <th colSpan={cols} scope="colgroup" className="bg-mist/60 px-2 py-1 text-left text-xs font-semibold text-ink">
                  {g.title}
                </th>
              </tr>
              {g.rows.map((r) => (
                <RuleRow key={r.rule_id} r={r} whatIf={whatIf ? (byId.get(r.rule_id) ?? null) : undefined} />
              ))}
            </Fragment>
          ))}
        </tbody>
      </table>
    </div>
  )
}
