import { AlertTriangle, ClipboardCheck, ListChecks, Workflow } from 'lucide-react'
import { ExceptionList } from '@/components/ExceptionList'
import { Gauge } from '@/components/Gauge'
import { Scorecard } from '@/components/Scorecard'
import { StatTile } from '@/components/StatTile'
import { StatusBadge } from '@/components/StatusBadge'
import { SectionCard } from '@/components/ui/card-section'
import { ApiError } from '@/lib/api'
import { useCase } from '@/lib/caseContext'
import { humanise, istDateTime } from '@/lib/format'
import { useCaseSummary, usePolicy, useScorecard } from '@/lib/queries'
import type { CaseSummary, PolicyReport, RuleResult, ScoreItem } from '@/lib/types'

const STEPS: Array<[keyof CaseSummary['pipeline'], string]> = [
  ['extraction_run_finished', 'Extraction finished'],
  ['analysis_finished', 'Analysis finished'],
  ['output_rendered', 'Output rendered'],
]

/** The scorecard rows shown as proof tiles, in this order (ids from backend eval/checks.py). */
const PROOF_IDS = ['gate_calibration', 'recalc', 'traceability', 'extraction'] as const

const VERDICT_TONE: Record<string, string> = {
  CLEAR: 'text-[#7FD1B2]',
  BREACH: 'text-[#FF9C8F]',
  BLOCKED: 'text-[#FF9C8F]',
}

const SEGMENT: Record<string, string> = {
  OK: 'bg-jade', PASS: 'bg-jade', parsed: 'bg-jade',
  REVIEW: 'bg-saffron', pending: 'bg-saffron', parsing: 'bg-saffron', REFUSED: 'bg-saffron',
  MISSING: 'bg-vermilion', CONFLICT: 'bg-vermilion', BLOCKED: 'bg-vermilion', MISSING_INPUT: 'bg-vermilion',
  failed: 'bg-vermilion', INADMISSIBLE: 'bg-vermilion',
}

/** The rule whose gauge leads the page: the issuer-group limit when present, else the first rule
 * the server gave a utilisation for, in server order. No percentages are compared here. */
function leadRule(report: PolicyReport): RuleResult | null {
  return (
    report.results.find((r) => r.rule_id === 'IP/EQ/4.3.1' && r.utilisation_pct != null) ??
    report.results.find((r) => r.utilisation_pct != null) ??
    null
  )
}

function VerdictBand({ slug }: { slug: string }) {
  const policy = usePolicy(slug)
  if (policy.isLoading)
    return <div className="h-36 animate-pulse rounded-xl bg-ink/90" aria-hidden />
  if (policy.error instanceof ApiError && policy.error.status === 404) return null
  if (policy.isError || !policy.data)
    return (
      <p role="alert" className="text-sm text-vermilion">
        The policy result could not be loaded: {(policy.error as Error | null)?.message}
      </p>
    )
  const p = policy.data
  const lead = leadRule(p)
  return (
    <section
      aria-label="Verdict"
      className="grid gap-6 rounded-xl bg-ink px-7 py-6 text-white shadow-card md:grid-cols-[1.3fr_1fr]"
    >
      <div>
        <p className="text-sm text-sage">Policy conclusion at the proposed bid</p>
        <p className="mt-1 flex flex-wrap items-baseline gap-x-3">
          <span className={`font-heading text-[3rem] leading-none ${VERDICT_TONE[p.conclusion] ?? ''}`}>
            {p.conclusion}
          </span>
          {p.provisional && (
            <span className="text-sm text-saffron">provisional, the policy rules are not signed off</span>
          )}
        </p>
        {p.reasons.length > 0 && (
          <ul className="mt-4 grid max-w-xl gap-1 text-[13px] text-white/80">
            {p.reasons.slice(0, 3).map((r) => (
              <li key={r}>{r}</li>
            ))}
          </ul>
        )}
        <p className="mt-4 text-xs text-sage">
          Saakshya reports whether the bid fits the policy. The investment decision stays with the committee.
        </p>
      </div>
      {lead && (
        <div className="self-center rounded-lg bg-white p-4 text-ink">
          <div className="flex items-center justify-between gap-2">
            <p className="text-[13px] font-medium">{lead.title}</p>
            <StatusBadge status={lead.status} />
          </div>
          <p className="figure text-xs text-slate">{lead.rule_id}</p>
          <div className="mt-3">
            <Gauge
              utilisationPct={lead.utilisation_pct}
              nearLimit={lead.near_limit}
              failed={lead.status === 'FAIL'}
              size="lg"
            />
          </div>
          {lead.measure_display && lead.threshold && (
            <p className="figure mt-2 text-xs text-slate">
              {lead.measure_display} against a limit of {lead.threshold}
            </p>
          )}
        </div>
      )}
    </section>
  )
}

function ProofTiles({ slug }: { slug: string }) {
  const card = useScorecard()
  const items = card.data?.cases[slug]?.items ?? []
  const byId = new Map(items.map((i) => [i.id, i]))
  const shown = PROOF_IDS.map((id) => byId.get(id)).filter((i): i is ScoreItem => i !== undefined)
  if (shown.length === 0) return null
  return (
    <section aria-label="Proof" className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
      {shown.map((i) => (
        <StatTile key={i.id} value={i.value} label={i.label} target={i.target} status={i.status} />
      ))}
    </section>
  )
}

/** Counts by status as one stacked bar: each width is a server count over the server total. */
function Counts({ title, counts }: { title: string; counts: Record<string, number> }) {
  const entries = Object.entries(counts)
  const total = entries.reduce((n, [, v]) => n + v, 0)
  return (
    <div className="rounded-xl bg-white p-4 shadow-card">
      <h3 className="font-heading text-[1rem] text-ink">{title}</h3>
      {entries.length === 0 ? (
        <p className="mt-1 text-xs text-slate">None yet.</p>
      ) : (
        <>
          <div aria-hidden className="mt-3 flex h-2.5 overflow-hidden rounded-full bg-mist">
            {entries.map(([k, n]) => (
              <span key={k} className={SEGMENT[k] ?? 'bg-slate/30'} style={{ width: `${(n / total) * 100}%` }} />
            ))}
          </div>
          <ul className="mt-3 grid gap-1 text-[13px]">
            {entries.map(([k, n]) => (
              <li key={k} className="flex items-center justify-between gap-2">
                <StatusBadge status={k} />
                <span className="figure">{n}</span>
              </li>
            ))}
          </ul>
        </>
      )}
    </div>
  )
}

function ScorecardPanel() {
  const { slug } = useCase()
  const card = useScorecard()
  if (card.isLoading) return <p className="text-sm text-slate">Loading the scorecard…</p>
  if (card.error instanceof ApiError && card.error.status === 404)
    return <p className="text-sm text-slate">No scorecard yet. Run saakshya eval all.</p>
  if (card.isError)
    return (
      <p role="alert" className="text-sm text-vermilion">
        The scorecard could not be loaded: {(card.error as Error).message}
      </p>
    )
  return card.data ? (
    <>
      <p className="mb-2 text-xs text-slate">Generated {istDateTime(card.data.generated_at)}</p>
      <Scorecard card={card.data} slug={slug} />
    </>
  ) : null
}

export function DashboardPage() {
  const { slug } = useCase()
  const summary = useCaseSummary(slug)
  if (summary.isLoading) return <p className="p-6 text-sm text-slate">Loading the dashboard…</p>
  if (summary.isError || !summary.data)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        The case summary could not be loaded: {(summary.error as Error | null)?.message}
      </p>
    )
  const s = summary.data
  return (
    <div className="mx-auto grid max-w-7xl gap-5 p-6">
      <VerdictBand slug={slug} />
      <ProofTiles slug={slug} />
      <section aria-label="Pipeline" className="rounded-xl bg-white px-5 py-4 shadow-card">
        <h3 className="flex items-center gap-2 font-heading text-[1rem] text-ink">
          <Workflow aria-hidden className="size-4 text-jade" /> Pipeline
        </h3>
        <ol className="mt-3 grid gap-2 text-[13px] sm:grid-cols-3">
          {STEPS.map(([key, label]) => {
            const step = s.pipeline[key]
            return (
              <li
                key={key}
                className={`rounded-lg border-l-[3px] bg-mist/70 px-3 py-2 ${step ? 'border-l-jade' : 'border-l-slate/30'}`}
              >
                <p className="text-xs text-slate">{label}</p>
                <p className="figure text-ink">{step ? istDateTime(step.ts) : 'Not run yet'}</p>
                {step && <p className="text-[11px] text-slate">audit event #{step.id}</p>}
              </li>
            )
          })}
        </ol>
      </section>
      <div className="grid gap-4 sm:grid-cols-3">
        <Counts title="Facts by status" counts={s.facts} />
        <Counts title="Metrics by status" counts={s.metrics} />
        <Counts title="Documents by parse status" counts={s.documents} />
      </div>
      <div className="grid items-start gap-5 xl:grid-cols-2">
        <SectionCard
          title="Exceptions"
          icon={<AlertTriangle />}
          action={
            <span className="text-xs text-slate">
              {s.exceptions.open_hard_blocks} open hard block{s.exceptions.open_hard_blocks === 1 ? '' : 's'}
            </span>
          }
        >
          <p className="sr-only">
            {s.exceptions.open_hard_blocks} open hard block{s.exceptions.open_hard_blocks === 1 ? '' : 's'} in
            the latest analysis.
          </p>
          <ExceptionList />
        </SectionCard>
        <SectionCard title={`Evaluation scorecard, ${humanise(slug)}`} icon={<ClipboardCheck />}>
          <ScorecardPanel />
        </SectionCard>
      </div>
      <p className="flex items-center gap-1.5 text-xs text-slate">
        <ListChecks aria-hidden className="size-3.5" /> Every figure on this page comes from the server as
        written; the browser computes none.
      </p>
    </div>
  )
}
