import { ExceptionList } from '@/components/ExceptionList'
import { Scorecard } from '@/components/Scorecard'
import { StatusBadge } from '@/components/StatusBadge'
import { ApiError } from '@/lib/api'
import { useCase } from '@/lib/caseContext'
import { humanise, istDateTime } from '@/lib/format'
import { useCaseSummary, useScorecard } from '@/lib/queries'
import type { CaseSummary } from '@/lib/types'

const STEPS: Array<[keyof CaseSummary['pipeline'], string]> = [
  ['extraction_run_finished', 'Extraction finished'],
  ['analysis_finished', 'Analysis finished'],
  ['output_rendered', 'Output rendered'],
]

function Counts({ title, counts }: { title: string; counts: Record<string, number> }) {
  const entries = Object.entries(counts)
  return (
    <div className="rounded-md border border-border p-4">
      <h3 className="text-sm font-semibold text-ink">{title}</h3>
      {entries.length === 0 ? (
        <p className="mt-1 text-xs text-slate">None yet.</p>
      ) : (
        <ul className="mt-2 grid gap-1 text-[13px]">
          {entries.map(([k, n]) => (
            <li key={k} className="flex items-center justify-between gap-2">
              <StatusBadge status={k} />
              <span className="font-mono">{n}</span>
            </li>
          ))}
        </ul>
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
    <div className="grid gap-5 p-6">
      <div>
        <h2 className="font-heading text-xl text-ink">Dashboard</h2>
        <p className="text-sm text-slate">
          {s.exceptions.open_hard_blocks} open hard block{s.exceptions.open_hard_blocks === 1 ? '' : 's'} in the latest
          analysis.
        </p>
      </div>
      <section className="rounded-md border border-border p-4" aria-label="Pipeline">
        <h3 className="text-sm font-semibold text-ink">Pipeline</h3>
        <ol className="mt-2 grid gap-2 text-[13px] sm:grid-cols-3">
          {STEPS.map(([key, label]) => {
            const step = s.pipeline[key]
            return (
              <li key={key} className="rounded-sm bg-mist/60 px-3 py-2">
                <p className="text-xs text-slate">{label}</p>
                <p className="text-ink">{step ? istDateTime(step.ts) : 'Not run yet'}</p>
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
      <div className="grid gap-5 xl:grid-cols-2">
        <section className="rounded-md border border-border p-4" aria-label="Exceptions">
          <h3 className="mb-2 text-sm font-semibold text-ink">Exceptions</h3>
          <ExceptionList />
        </section>
        <section className="rounded-md border border-border p-4" aria-label="Scorecard">
          <h3 className="mb-2 text-sm font-semibold text-ink">Evaluation scorecard · {humanise(slug)}</h3>
          <ScorecardPanel />
        </section>
      </div>
    </div>
  )
}
