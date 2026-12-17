import { AlertTriangle, Check, FileText, PencilLine, Scale, X } from 'lucide-react'
import { Suspense, lazy, useMemo, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { CommentThread } from '@/components/CommentThread'
import { CorrectionDialog } from '@/components/CorrectionDialog'
import type { CorrectionMode } from '@/components/CorrectionDialog'
import { GateBreakdown } from '@/components/GateBreakdown'
import { isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { ValueNode } from '@/components/ValueNode'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { citeLabel, humanise, istDateTime } from '@/lib/format'
import { PROVENANCE, REGENERATE_NOTE } from '@/lib/provenance'
import { useFact, useFacts } from '@/lib/queries'
import type { Box, Fact, FactDetail, FactStatus, Gate, ReviewState } from '@/lib/types'

// pdf.js is large: load it with the first source page, not with the app.
const PdfPane = lazy(() => import('@/components/PdfPane').then((m) => ({ default: m.PdfPane })))

const STATUSES: FactStatus[] = ['OK', 'REVIEW', 'CONFLICT', 'MISSING', 'INADMISSIBLE', 'NOT_APPLICABLE']

const EMPTY_VALUE: Partial<Record<FactStatus, string>> = {
  MISSING: 'Not found in the admissible sources',
  CONFLICT: 'Sources disagree – see the alternatives',
  NOT_APPLICABLE: 'Not applicable to this offer',
  INADMISSIBLE: 'Only in sources not admissible at the as-of date',
}

function ValueText({ fact }: { fact: Fact }) {
  return <ValueNode value={fact.value} unit={fact.unit} empty={EMPTY_VALUE[fact.status] ?? 'No value'} />
}

/** Where the shown value comes from. A reviewer's correction or conflict choice is not an
 * extraction, so it gets its own neutral tag instead of the EXTRACTED blue. */
const REVIEWED: Partial<Record<ReviewState, string>> = {
  corrected: 'Reviewer-corrected',
  conflict_resolved: 'Reviewer-resolved',
}
const REVIEWED_COLOUR = '#0E2A24'

function valueTag(fact: Fact): { label: string; colour: string } | null {
  if (fact.value === null || isMasked(fact.value)) return null
  const reviewed = REVIEWED[fact.review_state]
  return reviewed
    ? { label: reviewed, colour: REVIEWED_COLOUR }
    : { label: 'Extracted', colour: PROVENANCE.EXTRACTED }
}

function GateMarks({ gates }: { gates: Gate[] }) {
  if (gates.length === 0) return <span className="text-slate">—</span>
  return (
    <span className="inline-flex gap-0.5" aria-label="Gate results">
      {[...gates]
        .sort((a, b) => a.gate - b.gate)
        .map((g) => (
          <span
            key={g.gate}
            title={`Gate ${g.gate}: ${g.result}`}
            className={`inline-block h-3 w-2 rounded-[1px] ${
              g.result === 'pass' ? 'bg-jade' : g.result === 'fail' ? 'bg-vermilion' : 'bg-sage/50'
            }`}
          />
        ))}
    </span>
  )
}

type Source =
  | { kind: 'cited' }
  | { kind: 'alt'; documentId: number; pageNo: number; boxes: Box[]; label: string }

// --- list ---------------------------------------------------------------------------------------

function FactsGrid({
  facts,
  selected,
  onSelect,
}: {
  facts: Fact[]
  selected: { field: string; period: string | null } | null
  onSelect: (f: Fact) => void
}) {
  const [status, setStatus] = useState<string>('')
  const [category, setCategory] = useState<string>('')
  const [text, setText] = useState('')
  const categories = useMemo(() => [...new Set(facts.map((f) => f.category))].sort(), [facts])
  const needle = text.trim().toLowerCase()
  const shown = facts.filter(
    (f) =>
      (!status || f.status === status) &&
      (!category || f.category === category) &&
      (!needle || f.label.toLowerCase().includes(needle) || f.field_id.toLowerCase().includes(needle)),
  )

  return (
    <div className="flex min-h-0 flex-col border-r border-border">
      <div className="grid grid-cols-[auto_auto_1fr] items-end gap-2 border-b border-border bg-mist/60 px-4 py-3">
        <div className="grid gap-1">
          <Label htmlFor="f-status" className="text-xs text-slate">
            Status
          </Label>
          <NativeSelect id="f-status" size="sm" value={status} onChange={(e) => setStatus(e.target.value)}>
            <NativeSelectOption value="">All</NativeSelectOption>
            {STATUSES.map((s) => (
              <NativeSelectOption key={s} value={s}>
                {s === 'NOT_APPLICABLE' ? 'Not applicable' : s === 'OK' ? 'OK' : humanise(s.toLowerCase())}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="grid gap-1">
          <Label htmlFor="f-category" className="text-xs text-slate">
            Category
          </Label>
          <NativeSelect id="f-category" size="sm" value={category} onChange={(e) => setCategory(e.target.value)}>
            <NativeSelectOption value="">All</NativeSelectOption>
            {categories.map((c) => (
              <NativeSelectOption key={c} value={c}>
                {humanise(c)}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="grid gap-1">
          <Label htmlFor="f-text" className="text-xs text-slate">
            Field
          </Label>
          <Input
            id="f-text"
            className="h-7 bg-white"
            placeholder="Filter by name"
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
        </div>
      </div>
      <p className="px-4 py-1.5 text-xs text-slate" aria-live="polite">
        Showing {shown.length} of {facts.length} fields
      </p>
      <div className="min-h-0 flex-1 overflow-y-auto">
        <table className="w-full table-fixed text-[13px]">
          <thead className="sticky top-0 z-10 bg-white text-left text-xs text-slate shadow-[0_1px_0_var(--border)]">
            <tr>
              <th className="w-[36%] px-4 py-1.5 font-medium">Field</th>
              <th className="w-[4.75rem] px-2 py-1.5 font-medium">Period</th>
              <th className="px-2 py-1.5 font-medium">Value</th>
              <th className="w-12 px-2 py-1.5 font-medium">Gates</th>
              <th className="w-[5.75rem] px-3 py-1.5 font-medium">Status</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((f) => {
              const active = selected?.field === f.field_id && selected.period === f.period
              return (
                <tr
                  key={`${f.field_id}|${f.period ?? ''}`}
                  aria-selected={active}
                  onClick={() => onSelect(f)}
                  className={`cursor-pointer border-b border-border/70 align-top ${
                    active ? 'bg-tint/70' : 'hover:bg-mist/70'
                  }`}
                >
                  <td className="px-4 py-2">
                    <button
                      type="button"
                      className="text-left font-medium text-ink"
                      onClick={(e) => {
                        e.stopPropagation()
                        onSelect(f)
                      }}
                    >
                      {f.label}
                    </button>
                    <p className="truncate font-mono text-[11px] text-slate" title={f.field_id}>
                      {f.field_id}
                    </p>
                  </td>
                  <td className="px-2 py-2 whitespace-nowrap text-slate">{f.period ?? '—'}</td>
                  <td
                    className="px-2 py-2 break-words"
                    style={valueTag(f) ? { color: valueTag(f)?.colour } : undefined}
                  >
                    <span className="line-clamp-2">
                      <ValueText fact={f} />
                    </span>
                  </td>
                  <td className="px-2 py-2">
                    <GateMarks gates={f.gates} />
                  </td>
                  <td className="px-3 py-2">
                    <StatusBadge status={f.status} />
                  </td>
                </tr>
              )
            })}
          </tbody>
        </table>
        {shown.length === 0 && (
          <p className="px-4 py-6 text-sm text-slate">No field matches these filters.</p>
        )}
      </div>
    </div>
  )
}

// --- detail -------------------------------------------------------------------------------------

function Meta({ term, children }: { term: string; children: React.ReactNode }) {
  return (
    <div className="grid grid-cols-[6rem_1fr] gap-2 py-1 text-[13px]">
      <dt className="text-slate">{term}</dt>
      <dd className="text-ink">{children}</dd>
    </div>
  )
}

function ReviewActions({ fact, onAction }: { fact: Fact; onAction: (m: CorrectionMode) => void }) {
  const verifiable = (fact.status === 'OK' || fact.status === 'REVIEW') && fact.value !== null
  return (
    <div className="mt-3 flex flex-wrap gap-1.5" aria-label="Review actions" role="group">
      {fact.status === 'CONFLICT' ? (
        <Button size="sm" onClick={() => onAction('resolve')}>
          <Scale aria-hidden="true" /> Resolve
        </Button>
      ) : (
        <Button size="sm" variant="outline" disabled={!verifiable} onClick={() => onAction('verify')}>
          <Check aria-hidden="true" /> Verify
        </Button>
      )}
      <Button size="sm" variant="outline" onClick={() => onAction('correct')}>
        <PencilLine aria-hidden="true" /> Correct
      </Button>
      <Button size="sm" variant="outline" onClick={() => onAction('reject')}>
        <X aria-hidden="true" /> Reject
      </Button>
    </div>
  )
}

function FactPanel({
  fact,
  source,
  onSource,
  saved,
  onAction,
}: {
  fact: FactDetail
  source: Source
  onSource: (s: Source) => void
  saved: boolean
  onAction?: (m: CorrectionMode) => void
}) {
  const cite = fact.citation
  const tag = valueTag(fact)
  return (
    <div className="min-h-0 overflow-y-auto border-r border-border px-5 py-4">
      <p className="font-mono text-[11px] text-slate">{fact.field_id}</p>
      <h2 className="font-heading text-xl leading-snug text-ink">{fact.label}</h2>

      <div
        className="mt-3 rounded-md border-l-4 bg-mist/60 px-3 py-2.5"
        style={{ borderColor: tag?.colour ?? '#8DB5A5' }}
      >
        <p className="text-[1.35rem] leading-tight font-semibold" style={tag ? { color: tag.colour } : undefined}>
          <ValueText fact={fact} />
        </p>
        <p className="mt-1 flex flex-wrap items-center gap-2 text-xs text-slate">
          {tag && (
            <span style={{ color: tag.colour }} className="font-medium">
              {tag.label}
            </span>
          )}
          <StatusBadge status={fact.status} />
          {fact.review_state !== 'extracted' && <StatusBadge status={fact.review_state} />}
        </p>
      </div>

      {onAction && <ReviewActions fact={fact} onAction={onAction} />}
      {saved && (
        <p role="status" className="mt-2 rounded-md bg-tint px-3 py-1.5 text-xs text-ink">
          Review recorded. {REGENERATE_NOTE}
        </p>
      )}

      <dl className="mt-3">
        <Meta term="Period">{fact.period ?? 'None'}</Meta>
        <Meta term="Basis">{fact.basis ? humanise(fact.basis) : 'Not stated'}</Meta>
        <Meta term="Captured">
          {istDateTime(fact.retrieved_at)}
          {fact.stale && (
            <span className="ml-2 inline-flex items-center gap-1 rounded-sm bg-exception-fill px-1.5 text-xs text-exception-text">
              <AlertTriangle className="size-3" aria-hidden="true" /> Stale
            </span>
          )}
        </Meta>
      </dl>

      {fact.reasons.length > 0 && (
        <ul className="mt-2 space-y-1 rounded-md bg-exception-fill/70 px-3 py-2 text-xs text-exception-text">
          {fact.reasons.map((r, i) => (
            <li key={i}>{r}</li>
          ))}
        </ul>
      )}

      <h3 className="mt-5 mb-2 text-sm font-semibold text-ink">Five-gate check</h3>
      <GateBreakdown gates={fact.gates} gatesPassed={fact.gates_passed} status={fact.status} />

      {cite && (
        <>
          <h3 className="mt-5 mb-2 text-sm font-semibold text-ink">Source</h3>
          <button
            type="button"
            onClick={() => onSource({ kind: 'cited' })}
            className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs text-ink ring-1 ring-inset ${
              source.kind === 'cited' ? 'bg-tint ring-saffron' : 'bg-white ring-border hover:bg-tint/60'
            }`}
          >
            <FileText className="size-3.5" aria-hidden="true" />
            {citeLabel(cite.doc_label, cite.page_no)}
          </button>
          {fact.page?.printed_page_no && (
            <span className="ml-2 text-xs text-slate">printed page {fact.page.printed_page_no}</span>
          )}
          {cite.quote && (
            <blockquote className="mt-2 border-l-2 border-saffron pl-3 text-[13px] leading-relaxed text-ink/85">
              {cite.quote}
            </blockquote>
          )}
        </>
      )}

      {fact.alternatives.length > 0 && (
        <>
          <h3 className="mt-5 mb-2 text-sm font-semibold text-ink">Alternatives</h3>
          <ul className="space-y-1.5">
            {fact.alternatives.map((a) => {
              const on = source.kind === 'alt' && source.label === `alt-${a.candidate_id}`
              return (
                <li key={a.candidate_id}>
                  <button
                    type="button"
                    disabled={a.page_no === null}
                    onClick={() =>
                      a.page_no !== null &&
                      onSource({
                        kind: 'alt',
                        documentId: a.document_id,
                        pageNo: a.page_no,
                        boxes: a.highlight,
                        label: `alt-${a.candidate_id}`,
                      })
                    }
                    className={`flex w-full items-baseline justify-between gap-3 rounded-md px-2.5 py-1.5 text-left text-[13px] ring-1 ring-inset ${
                      on ? 'bg-tint ring-saffron' : 'ring-border hover:bg-mist'
                    }`}
                  >
                    <span
                      style={isMasked(a.value) ? undefined : { color: PROVENANCE.EXTRACTED }}
                      className="font-medium"
                    >
                      <ValueNode value={a.value} unit={fact.unit} empty="No value" />
                    </span>
                    <span className="text-xs text-slate">
                      {a.page_no !== null ? `p.${a.page_no}` : 'no page'}
                      {a.rank !== null && ` · rank ${a.rank}`}
                    </span>
                  </button>
                </li>
              )
            })}
          </ul>
        </>
      )}

      {fact.candidates.length > 0 && (
        <>
          <h3 className="mt-5 mb-2 text-sm font-semibold text-ink">Candidates</h3>
          <table className="w-full text-xs">
            <thead className="text-left text-slate">
              <tr>
                <th className="py-1 font-medium">Extractor</th>
                <th className="py-1 font-medium">Value</th>
                <th className="py-1 font-medium">Page</th>
                <th className="py-1 font-medium">Gates</th>
              </tr>
            </thead>
            <tbody>
              {fact.candidates.map((c) => (
                <tr key={c.id} className="border-t border-border/70 align-top">
                  <td className="py-1.5 pr-2">
                    {humanise(c.extractor)}
                    {c.id === fact.suggested_candidate_id && (
                      <span className="ml-1 text-[10px] text-jade">suggested</span>
                    )}
                  </td>
                  <td className="py-1.5 pr-2 break-words">
                    <ValueNode value={c.value} unit={fact.unit} empty={humanise(c.status)} />
                  </td>
                  <td className="py-1.5 pr-2 text-slate">{c.page_no ?? '—'}</td>
                  <td className="py-1.5">
                    <GateMarks gates={c.gates} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <div className="mt-6">
        <CommentThread entityType="field" entityId={fact.field_id} period={fact.period} />
      </div>
    </div>
  )
}

function SourcePane({ fact, source }: { fact: FactDetail; source: Source }) {
  const cite = fact.citation
  if (source.kind === 'alt') {
    return (
      <PdfPane documentId={source.documentId} pageNo={source.pageNo} page={null} boxes={source.boxes} />
    )
  }
  if (!cite || cite.page_no === null) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-center text-sm text-slate">
        {isMasked(fact.value)
          ? 'The source of this value is DCM-only.'
          : 'This field has no cited page to show.'}
      </div>
    )
  }
  return (
    <PdfPane documentId={cite.document_id} pageNo={cite.page_no} page={fact.page} boxes={fact.highlight} />
  )
}

// --- page ---------------------------------------------------------------------------------------

export function FieldsPage() {
  const kase = useCase()
  const facts = useFacts(kase.slug)
  const [params, setParams] = useSearchParams()
  const field = params.get('field')
  const period = params.has('period') ? params.get('period') : null
  const selected = field ? { field, period } : null
  const detail = useFact(kase.slug, field, period)
  const { can } = useAuth()
  const [action, setAction] = useState<CorrectionMode | null>(null)
  const [savedKey, setSavedKey] = useState<string | null>(null)
  // The alternative being viewed belongs to one selection; any other selection (a row click,
  // back/forward, a link) shows the cited page again.
  const selKey = `${field ?? ''}|${period ?? ''}`
  const [picked, setPicked] = useState<{ key: string; source: Source }>({ key: '', source: { kind: 'cited' } })
  const source: Source = picked.key === selKey ? picked.source : { kind: 'cited' }
  const setSource = (s: Source) => setPicked({ key: selKey, source: s })

  function select(f: Fact) {
    const next = new URLSearchParams(params)
    next.set('field', f.field_id)
    if (f.period === null) next.delete('period')
    else next.set('period', f.period)
    setParams(next, { replace: true })
  }

  if (facts.isLoading) return <p className="p-6 text-sm text-slate">Loading fields…</p>
  if (facts.isError)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        Fields could not be loaded: {(facts.error as Error).message}
      </p>
    )
  if (!facts.data || facts.data.length === 0)
    return (
      <p className="p-6 text-sm text-slate">
        No analysis yet. Run <code>saakshya extract</code> and <code>saakshya analyse</code> for
        this case.
      </p>
    )

  return (
    <div className="grid h-full min-h-0 grid-cols-[minmax(27rem,1fr)_minmax(0,1.85fr)]">
      <FactsGrid facts={facts.data} selected={selected} onSelect={select} />
      {!selected ? (
        <div className="flex items-center justify-center bg-mist/40 p-10 text-center text-sm text-slate">
          <p className="max-w-xs">
            Select a field to see its five-gate check and the line it was read from on the source
            page.
          </p>
        </div>
      ) : (
        <section
          aria-label="Evidence"
          aria-busy={detail.isFetching && detail.isPlaceholderData}
          className={`grid min-h-0 grid-cols-[20rem_minmax(0,1fr)] transition-opacity ${
            detail.isPlaceholderData ? 'opacity-50' : ''
          }`}
        >
          {detail.isLoading && <p className="p-6 text-sm text-slate">Loading evidence…</p>}
          {detail.isError && (
            <p role="alert" className="p-6 text-sm text-vermilion">
              The field could not be loaded: {(detail.error as Error).message}
            </p>
          )}
          {detail.data && (
            <>
              <FactPanel
                fact={detail.data}
                source={source}
                onSource={setSource}
                saved={savedKey === selKey}
                onAction={can('review') && !detail.isPlaceholderData ? setAction : undefined}
              />
              <div className="min-h-0 overflow-y-auto bg-mist/50 p-4 [scrollbar-gutter:stable]">
                <Suspense fallback={<div className="h-96 animate-pulse rounded-sm bg-mist" />}>
                  <SourcePane fact={detail.data} source={source} />
                </Suspense>
              </div>
            </>
          )}
          {action && detail.data && !detail.isPlaceholderData && (
            <CorrectionDialog
              fact={detail.data}
              mode={action}
              onSaved={() => setSavedKey(selKey)}
              onDone={() => setAction(null)}
            />
          )}
        </section>
      )}
    </div>
  )
}
