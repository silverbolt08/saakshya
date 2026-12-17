import { Scale } from 'lucide-react'
import { Suspense, lazy, useState } from 'react'
import { CorrectionDialog } from '@/components/CorrectionDialog'
import { isMasked } from '@/components/MaskedValue'
import { ValueNode } from '@/components/ValueNode'
import { Button } from '@/components/ui/button'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { citeLabel } from '@/lib/format'
import { PROVENANCE, REGENERATE_NOTE } from '@/lib/provenance'
import { useConflicts } from '@/lib/queries'
import type { Alternative, Fact } from '@/lib/types'

// pdf.js is large: load it with the first thumbnail, not with the app.
const PdfPane = lazy(() => import('@/components/PdfPane').then((m) => ({ default: m.PdfPane })))

function AlternativeCard({ fact, alt }: { fact: Fact; alt: Alternative }) {
  const suggested = alt.candidate_id === fact.suggested_candidate_id
  return (
    <li className="grid w-[336px] shrink-0 content-start gap-2 rounded-md bg-white p-2 ring-1 ring-border">
      <div className="flex items-baseline justify-between gap-2 px-1">
        <span
          className="text-lg font-semibold"
          style={isMasked(alt.value) ? undefined : { color: PROVENANCE.EXTRACTED }}
        >
          <ValueNode value={alt.value} unit={fact.unit} empty="No value" />
        </span>
        <span className="text-xs text-slate">{alt.rank !== null ? `Source rank ${alt.rank}` : 'Unranked'}</span>
      </div>
      <p className="flex flex-wrap items-center gap-2 px-1 text-xs text-slate">
        <span className="rounded-full bg-mist px-2 py-px text-ink">{citeLabel(alt.doc_label, alt.page_no)}</span>
        {suggested && (
          <span className="rounded-sm bg-tint px-1.5 py-px text-[#7A4E0B]">Suggested – suggestion only</span>
        )}
      </p>
      {alt.quote && (
        <blockquote className="border-l-2 border-saffron px-2 text-xs leading-relaxed text-ink/85">
          {alt.quote}
        </blockquote>
      )}
      {alt.page_no !== null ? (
        <div className="overflow-hidden rounded-sm bg-mist/60">
          <Suspense fallback={<div className="h-[414px] w-[320px] animate-pulse bg-mist" />}>
            <PdfPane documentId={alt.document_id} pageNo={alt.page_no} page={null} boxes={alt.highlight} width={320} />
          </Suspense>
        </div>
      ) : (
        <p className="px-1 text-xs text-slate">No page to show.</p>
      )}
    </li>
  )
}

function ConflictCard({ fact, onResolve }: { fact: Fact; onResolve?: () => void }) {
  const titleId = `conflict-${fact.field_id}-${fact.period ?? 'none'}`
  return (
    <article aria-labelledby={titleId} className="rounded-xl border-t-4 border-t-vermilion bg-white p-5 shadow-card">
      <header className="mb-3 flex items-start justify-between gap-4">
        <div>
          <h2 id={titleId} className="font-heading text-lg leading-snug text-ink">
            {fact.label}
            {fact.period && <span className="ml-2 text-sm font-normal text-slate">{fact.period}</span>}
          </h2>
          <p className="font-mono text-[11px] text-slate">{fact.field_id}</p>
          {fact.reasons.map((r, i) => (
            <p key={i} className="mt-1 text-xs text-exception-text">
              {r}
            </p>
          ))}
        </div>
        {onResolve && (
          <Button size="sm" onClick={onResolve}>
            <Scale aria-hidden="true" /> Resolve
          </Button>
        )}
      </header>
      <ul className="flex gap-3 overflow-x-auto pb-1">
        {fact.alternatives.map((a) => (
          <AlternativeCard key={a.candidate_id} fact={fact} alt={a} />
        ))}
      </ul>
    </article>
  )
}

export function ConflictsPage() {
  const kase = useCase()
  const { can } = useAuth()
  const conflicts = useConflicts(kase.slug)
  const [resolving, setResolving] = useState<Fact | null>(null)
  const [saved, setSaved] = useState(false)

  if (conflicts.isLoading) return <p className="p-6 text-sm text-slate">Loading conflicts…</p>
  if (conflicts.isError)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        Conflicts could not be loaded: {(conflicts.error as Error).message}
      </p>
    )
  const facts = conflicts.data ?? []
  return (
    <div className="mx-auto grid max-w-7xl gap-5 p-6">
      <div>
        <h2 className="font-heading text-[1.6rem] text-ink">Conflicts</h2>
        <p className="text-sm text-slate">
          Sources that disagree on a value. Each alternative shows the line it was read from. A
          reviewer chooses one with a written reason; the ranking is a suggestion only.
        </p>
      </div>
      {saved && (
        <p role="status" className="rounded-md bg-tint px-3 py-2 text-sm text-ink">
          Resolution recorded. {REGENERATE_NOTE}
        </p>
      )}
      {facts.length === 0 && (
        <div className="flex items-start gap-4 rounded-xl bg-white p-6 shadow-card">
          <span aria-hidden className="mt-1 size-3 shrink-0 rounded-full bg-jade ring-4 ring-jade/15" />
          <div>
            <p className="font-heading text-[1.15rem] text-ink">No field has conflicting sources.</p>
            <p className="mt-1 max-w-xl text-sm text-slate">
              Every field read from more than one place agreed within its tolerance. When sources disagree, each
              alternative appears here beside the page it came from.
            </p>
          </div>
        </div>
      )}
      {facts.map((f) => (
        <ConflictCard
          key={`${f.field_id}|${f.period ?? ''}`}
          fact={f}
          onResolve={can('review') ? () => setResolving(f) : undefined}
        />
      ))}
      {resolving && (
        <CorrectionDialog
          fact={resolving}
          mode="resolve"
          onSaved={() => setSaved(true)}
          onDone={() => setResolving(null)}
        />
      )}
    </div>
  )
}
