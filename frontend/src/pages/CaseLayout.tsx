import { ChevronLeft } from 'lucide-react'
import { Link, NavLink, Outlet, useParams } from 'react-router-dom'
import { SyntheticBanner } from '@/components/SyntheticBanner'
import { UserMenu } from '@/components/UserMenu'
import { Wordmark } from '@/components/Wordmark'
import { CaseContext } from '@/lib/caseContext'
import { humanise, istDateTime } from '@/lib/format'
import { useCases, useDocuments } from '@/lib/queries'
import { CASE_TABS } from './tabs'

export function CaseLayout() {
  const { slug = '' } = useParams()
  const cases = useCases()
  const kase = cases.data?.find((c) => c.slug === slug) ?? null
  const docs = useDocuments(kase?.id ?? 0)
  const synthetic = kase !== null && (docs.data ?? []).some((d) => d.is_synthetic)

  if (cases.isLoading) return <p className="p-8 text-sm text-slate">Loading case…</p>
  if (cases.isError)
    return (
      <p role="alert" className="p-8 text-sm text-vermilion">
        The case could not be loaded: {(cases.error as Error).message}
      </p>
    )
  if (!kase)
    return (
      <div className="p-8 text-sm">
        <p className="text-ink">There is no case called “{slug}”.</p>
        <Link to="/cases" className="mt-2 inline-block text-jade underline">
          Back to all cases
        </Link>
      </div>
    )

  return (
    <CaseContext.Provider value={kase}>
      <div className="flex h-svh flex-col bg-mist">
        <header className="bg-ink text-white">
          <div className="flex items-center gap-5 px-5 pt-3 pb-2">
            <Link
              to="/cases"
              className="flex items-center gap-1 rounded-sm text-sage hover:text-white"
              aria-label="All cases"
            >
              <ChevronLeft className="size-4" />
              <Wordmark />
            </Link>
            <span aria-hidden className="h-8 w-px bg-white/15" />
            <div className="min-w-0 flex-1">
              <h1 className="truncate font-heading text-[1.5rem] leading-tight">{kase.issuer_name}</h1>
              <p className="text-xs text-sage">
                {humanise(kase.issue_profile)} issue, {humanise(kase.lifecycle_stage).toLowerCase()},
                as of {istDateTime(kase.as_of)}
              </p>
            </div>
            <div className="hidden text-right text-xs leading-tight sm:block">
              <p className="text-sage">Latest output</p>
              <p className="figure text-sm text-white" data-testid="latest-version">
                {kase.latest_version === null
                  ? 'None yet'
                  : `v${kase.latest_version} · ${humanise(kase.latest_state ?? 'draft')}`}
              </p>
            </div>
            <UserMenu />
          </div>
          <nav aria-label="Case sections" className="flex gap-1 overflow-x-auto px-3">
            {CASE_TABS.map((t) => (
              <NavLink
                key={t.path}
                to={t.path}
                className={({ isActive }) =>
                  `relative whitespace-nowrap px-3 pt-1.5 pb-2.5 text-sm transition-colors ${
                    isActive
                      ? 'font-medium text-white after:absolute after:inset-x-3 after:bottom-0 after:h-0.5 after:rounded-full after:bg-saffron'
                      : 'text-white/65 hover:text-white'
                  }`
                }
              >
                {t.label}
              </NavLink>
            ))}
          </nav>
        </header>
        {synthetic && <SyntheticBanner detail="this case includes synthetic policy or exposure data" />}
        <main className="min-h-0 flex-1 overflow-auto bg-mist">
          {/* Keyed by case, so no page state (a what-if result, a selection) survives a switch. */}
          <Outlet key={slug} />
        </main>
      </div>
    </CaseContext.Provider>
  )
}
