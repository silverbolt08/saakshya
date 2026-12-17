import { useState } from 'react'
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
    <div role="status" className={`rounded-xl border-l-4 bg-white px-5 py-4 shadow-card ${tone}`}>
      <p className="text-xs text-slate">Policy conclusion</p>
      <p className="font-heading text-[1.7rem] leading-tight text-ink">{conclusionText(report)}</p>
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

function RuleCard({ r, whatIf }: { r: RuleResult; whatIf: RuleResult | null | undefined }) {
  const limit = r.comparator === '<=' && r.utilisation_pct != null
  return (
    <article
      aria-label={r.title}
      className={`grid gap-4 rounded-xl bg-white p-5 shadow-card ${limit ? 'md:grid-cols-[minmax(0,1fr)_16rem]' : ''}`}
    >
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2">
          <p className="figure text-[11px] text-slate">{r.rule_id}</p>
          <StatusBadge status={r.status} />
          {r.near_limit && (
            <span className="rounded-full bg-exception-fill px-2 py-px text-[11px] text-exception-text">Near limit</span>
          )}
          {whatIf !== undefined && (
            <span className="ml-auto inline-flex items-center gap-1.5 text-xs text-slate">
              What-if
              {whatIf ? (
                <span data-testid="what-if-status">
                  <StatusBadge status={whatIf.status} />
                </span>
              ) : (
                '—'
              )}
              {whatIf?.measure_display && <span className="figure">{whatIf.measure_display}</span>}
            </span>
          )}
        </div>
        <h4 className="mt-1 font-heading text-[1.15rem] text-ink">{r.title}</h4>
        <dl className="mt-2 grid grid-cols-[6rem_minmax(0,1fr)] gap-x-3 gap-y-1 text-[13px]">
          <dt className="text-slate">Measure</dt>
          <dd className="figure break-words text-ink">
            <Text value={r.measure_display} />
          </dd>
          <dt className="text-slate">Threshold</dt>
          <dd className="figure text-ink">
            <Threshold r={r} />
          </dd>
        </dl>
        {r.reasons.length > 0 && (
          <ul className="mt-3 grid gap-0.5 border-t border-border/70 pt-2 text-xs text-ink/85">
            {r.reasons.map((x, i) => (
              <li key={i}>{isMasked(x) ? <MaskedValue /> : x}</li>
            ))}
          </ul>
        )}
      </div>
      {r.utilisation_pct != null && (
        <div className={limit ? 'self-center rounded-lg bg-mist/70 p-4' : ''}>
          {limit && <p className="mb-2 text-xs text-slate">Share of the limit used</p>}
          <Gauge
            utilisationPct={r.utilisation_pct}
            nearLimit={r.near_limit}
            failed={r.status === 'FAIL'}
            size={limit ? 'lg' : 'sm'}
          />
        </div>
      )}
    </article>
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
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3 rounded-xl bg-ink px-5 py-4 text-white shadow-card [&_label]:text-sage">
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
      <Button type="submit" size="sm" className="bg-saffron text-ink hover:bg-saffron/85" disabled={run.isPending}>
        {run.isPending ? 'Running…' : 'Run what-if'}
      </Button>
      <p className="max-w-md text-xs text-sage">
        Recomputes the bid-dependent limits for this amount. Nothing is saved except an audit
        event; the saved analysis does not change.
      </p>
      {error && (
        <p role="alert" className="basis-full rounded-sm bg-white px-2 py-1 text-sm text-vermilion">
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

  return (
    <div className="mx-auto grid max-w-7xl gap-5 p-6">
      <h2 className="font-heading text-[1.6rem] text-ink">Policy</h2>
      <Banner report={report} />
      {dcm && (
        <WhatIfForm onResult={(bid, r) => setWhatIf({ bid, report: r })} />
      )}
      {whatIf && (
        <p className="text-sm text-ink">
          What-if at ₹ {whatIf.bid} crore: <strong>{conclusionText(whatIf.report)}</strong>
        </p>
      )}
      {groups.map((g) => (
        <section key={g.title} aria-label={g.title} className="grid gap-3">
          <h3 className="font-heading text-[1.15rem] text-ink">{g.title}</h3>
          <div className="grid gap-3 xl:grid-cols-2">
            {g.rows.map((r) => (
              <RuleCard key={r.rule_id} r={r} whatIf={whatIf ? (byId.get(r.rule_id) ?? null) : undefined} />
            ))}
          </div>
        </section>
      ))}
    </div>
  )
}
