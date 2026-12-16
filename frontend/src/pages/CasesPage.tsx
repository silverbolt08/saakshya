import { Link } from 'react-router-dom'
import { StatusBadge } from '@/components/StatusBadge'
import { UserMenu } from '@/components/UserMenu'
import { humanise, istDateTime } from '@/lib/format'
import { useCases } from '@/lib/queries'

export function CasesPage() {
  const cases = useCases()
  return (
    <div className="min-h-svh bg-mist/50">
      <header className="flex items-center justify-between bg-ink px-6 py-3">
        <p className="font-heading text-lg text-white">Saakshya</p>
        <UserMenu />
      </header>
      <main className="mx-auto max-w-5xl px-6 py-10">
        <h1 className="font-heading text-2xl text-ink">IPO cases</h1>
        <p className="mt-1 text-sm text-slate">
          Open a case to check its sources, extracted fields and drafts.
        </p>
        {cases.isLoading && <p className="mt-8 text-sm text-slate">Loading cases…</p>}
        {cases.isError && (
          <p role="alert" className="mt-8 text-sm text-vermilion">
            Cases could not be loaded: {(cases.error as Error).message}
          </p>
        )}
        {cases.data && cases.data.length === 0 && (
          <p className="mt-8 text-sm text-slate">
            No cases yet. Seed one from the command line with <code>saakshya seed &lt;slug&gt;</code>.
          </p>
        )}
        <ul className="mt-8 grid gap-3">
          {cases.data?.map((c) => (
            <li key={c.id}>
              <Link
                to={`/cases/${c.slug}`}
                className="grid grid-cols-[1fr_auto] items-center gap-4 rounded-md border border-border bg-white px-5 py-4 hover:border-ink/40"
              >
                <div>
                  <p className="font-heading text-lg text-ink">{c.issuer_name}</p>
                  <p className="mt-0.5 text-xs text-slate">
                    {humanise(c.issue_profile)} issue · {humanise(c.lifecycle_stage)} · as of{' '}
                    {istDateTime(c.as_of)}
                  </p>
                </div>
                <div className="flex items-center gap-2">
                  {c.conclusion && (
                    <StatusBadge
                      status={c.conclusion}
                      label={`Policy ${c.conclusion}${c.provisional ? ' (provisional)' : ''}`}
                    />
                  )}
                  {c.latest_version !== null && (
                    <span className="text-xs text-slate">
                      v{c.latest_version} · {humanise(c.latest_state ?? 'draft')}
                    </span>
                  )}
                </div>
              </Link>
            </li>
          ))}
        </ul>
      </main>
    </div>
  )
}
