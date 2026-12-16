import { ChevronLeft } from 'lucide-react'
import { Link, NavLink, Outlet, useParams } from 'react-router-dom'
import { SyntheticBanner } from '@/components/SyntheticBanner'
import { UserMenu } from '@/components/UserMenu'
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
      <div className="flex h-svh flex-col">
        <header className="bg-ink text-white">
          <div className="flex items-center gap-6 px-5 py-2.5">
            <Link
              to="/cases"
              className="flex items-center gap-1 rounded-sm text-sm text-sage hover:text-white"
              aria-label="All cases"
            >
              <ChevronLeft className="size-4" />
              <span className="font-heading text-base text-white">Saakshya</span>
            </Link>
            <div className="min-w-0 flex-1">
              <h1 className="truncate font-heading text-lg leading-tight">{kase.issuer_name}</h1>
              <p className="text-xs text-sage">
                {humanise(kase.issue_profile)} · {humanise(kase.lifecycle_stage)} · as of{' '}
                {istDateTime(kase.as_of)}
              </p>
            </div>
            <div className="text-right text-xs leading-tight">
              <p className="text-sage">Latest output</p>
              <p className="text-sm text-white" data-testid="latest-version">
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
                  `whitespace-nowrap rounded-t-md px-3 py-2 text-sm ${
                    isActive
                      ? 'bg-white font-medium text-ink'
                      : 'text-white/75 hover:bg-white/10 hover:text-white'
                  }`
                }
              >
                {t.label}
              </NavLink>
            ))}
          </nav>
        </header>
        {synthetic && <SyntheticBanner detail="this case includes synthetic policy or exposure data" />}
        <main className="min-h-0 flex-1 overflow-auto bg-white">
          <Outlet />
        </main>
      </div>
    </CaseContext.Provider>
  )
}

export function TabPlaceholder({ title }: { title: string }) {
  return (
    <div className="p-8">
      <h2 className="font-heading text-xl text-ink">{title}</h2>
      <p className="mt-1 text-sm text-slate">This view is not built yet.</p>
    </div>
  )
}
