import { FilePlus2 } from 'lucide-react'
import { Link } from 'react-router-dom'
import { StatusBadge } from '@/components/StatusBadge'
import { UserMenu } from '@/components/UserMenu'
import { Wordmark } from '@/components/Wordmark'
import { useAuth } from '@/lib/auth'
import { humanise, istDateTime } from '@/lib/format'
import { stageLabel } from '@/lib/pipeline'
import { useCases } from '@/lib/queries'
import type { CaseListItem } from '@/lib/types'

function PipelineBadge({ p }: { p: NonNullable<CaseListItem['pipeline']> }) {
  if (p.status === 'succeeded') return null
  if (p.status === 'queued' || p.status === 'running')
    return <StatusBadge status="parsing" label="Pipeline running" />
  const word = p.status === 'failed' ? 'Run failed' : p.status === 'cancelled' ? 'Run cancelled' : 'Run interrupted'
  return (
    <StatusBadge
      status="failed"
      label={p.failed_stage ? `${word} at ${stageLabel(p.failed_stage)}` : word}
    />
  )
}

function CaseCard({ c }: { c: CaseListItem }) {
  const p = c.pipeline ?? null
  const unfinished = p !== null && p.status !== 'succeeded'
  return (
    <Link
      to={unfinished ? `/runs/${p.job_id}` : `/cases/${c.slug}`}
      className="group flex h-full flex-col rounded-xl bg-white p-5 shadow-card ring-1 ring-transparent transition hover:ring-ink/20"
    >
      <div className="flex items-start justify-between gap-3">
        <p className="font-heading text-[1.2rem] leading-snug text-ink">{c.issuer_name}</p>
        {c.issue_profile === 'sme' && <StatusBadge status="draft" label="SME" />}
      </div>
      <p className="mt-1 text-xs text-slate">
        {humanise(c.lifecycle_stage)}, as of {istDateTime(c.as_of)}
      </p>
      <div className="mt-auto flex flex-wrap items-center gap-2 pt-6">
        {p && <PipelineBadge p={p} />}
        {c.conclusion && (
          <StatusBadge
            status={c.conclusion}
            label={`Policy ${c.conclusion}${c.provisional ? ' (provisional)' : ''}`}
          />
        )}
        {c.latest_version !== null && (
          <span className="figure ml-auto text-xs text-slate">
            v{c.latest_version} · {humanise(c.latest_state ?? 'draft')}
          </span>
        )}
      </div>
    </Link>
  )
}

export function CasesPage() {
  const cases = useCases()
  const { can } = useAuth()
  return (
    <div className="min-h-svh bg-mist">
      <header className="flex items-center justify-between bg-ink px-6 py-3">
        <Wordmark />
        <UserMenu />
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">
        <h1 className="font-heading text-[1.9rem] text-ink">IPO cases</h1>
        <p className="mt-1 max-w-xl text-sm text-slate">
          Open a case to check its sources, extracted fields and drafts.
          {can('run') && ' Start a new one from a prospectus PDF.'}
        </p>
        {cases.isLoading && <p className="mt-8 text-sm text-slate">Loading cases…</p>}
        {cases.isError && (
          <p role="alert" className="mt-8 text-sm text-vermilion">
            Cases could not be loaded: {(cases.error as Error).message}
          </p>
        )}
        <ul className="mt-8 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {cases.data?.map((c) => (
            <li key={c.id}>
              <CaseCard c={c} />
            </li>
          ))}
          {can('run') && (
            <li>
              <Link
                to="/cases/new"
                className="flex h-full min-h-36 flex-col items-start justify-between rounded-xl border-2 border-dashed border-ink/20 p-5 text-ink transition hover:border-saffron hover:bg-white/60"
              >
                <FilePlus2 aria-hidden className="size-6 text-saffron" />
                <span>
                  <span className="block font-heading text-[1.2rem]">New IPO</span>
                  <span className="text-xs text-slate">
                    Upload a prospectus and run the whole pipeline on it
                  </span>
                </span>
              </Link>
            </li>
          )}
        </ul>
        {cases.data && cases.data.length === 0 && !can('run') && (
          <p className="mt-8 text-sm text-slate">
            No cases yet. Someone with run permission can start one from a prospectus.
          </p>
        )}
      </main>
    </div>
  )
}
