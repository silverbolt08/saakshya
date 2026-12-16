import { X } from 'lucide-react'
import { Suspense, lazy, useState } from 'react'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { useCase } from '@/lib/caseContext'
import { PROVENANCE, SYNTHETIC_BANNER } from '@/lib/provenance'
import { latestVersion, useFact, useNote, useOutputs } from '@/lib/queries'
import type { NoteLine, NoteSection, ProvenanceTag } from '@/lib/types'

// pdf.js is large: load it with the first source page, not with the app.
const PdfPane = lazy(() => import('@/components/PdfPane').then((m) => ({ default: m.PdfPane })))

const TAG_COLOUR: Record<ProvenanceTag, string> = {
  EXTRACTED: PROVENANCE.EXTRACTED,
  CALCULATED: PROVENANCE.CALCULATED,
  AI_NARRATIVE: PROVENANCE.AI_NARRATIVE,
  EXCEPTION: PROVENANCE.EXCEPTION_TEXT,
  IC: '#0E2A24',
}

/** The source a clicked chip opens: a document page, plus the fact whose highlight to draw. */
interface Source {
  documentId: number
  pageNo: number
  label: string
  fieldId: string | null
  period: string | null
}

/** "field:financial.pat@FY2026" → { fieldId, period }. */
export function parseFactRef(ref: string | null): { fieldId: string; period: string | null } | null {
  if (!ref || !ref.startsWith('field:')) return null
  const body = ref.slice('field:'.length)
  const at = body.indexOf('@')
  return at < 0 ? { fieldId: body, period: null } : { fieldId: body.slice(0, at), period: body.slice(at + 1) }
}

/** Pairs each citation with its [document, page] ref. `refs` lists, in citation order, only
 * the citations that name a document page, so a ref belongs to the next citation whose
 * "p.<n>" matches its page. Other citations (a calculation, an analysis input) get none. */
export function citationRefs(line: NoteLine): Array<{ text: string; ref: [number, number] | null }> {
  let j = 0
  return line.citations.map((text) => {
    const page = /\bp\.(\d+)\s*$/.exec(text)?.[1]
    const ref = line.refs[j]
    if (ref && page !== undefined && String(ref[1]) === page) {
      j += 1
      return { text, ref }
    }
    return { text, ref: null }
  })
}

function Line({ line, onOpen }: { line: NoteLine; onOpen: (s: Source) => void }) {
  if (line.tag === 'IC') {
    return (
      <li className="rounded-sm border border-dashed border-ink/30 px-3 py-2">
        <p className="text-xs font-semibold uppercase tracking-wide text-ink">For the Investment Committee</p>
        <p className="text-sm text-slate">{line.text}</p>
        <div className="mt-3 h-6 border-b border-ink/40" aria-label="Left blank for the committee" />
      </li>
    )
  }
  const fact = parseFactRef(line.fact_ref)
  return (
    <li
      data-exception={line.exception ? 'true' : 'false'}
      className={`rounded-sm px-2 py-1 text-sm leading-6 ${line.grey ? 'text-slate' : 'text-ink'}`}
      style={line.exception ? { background: PROVENANCE.EXCEPTION_FILL, color: PROVENANCE.EXCEPTION_TEXT } : undefined}
    >
      <span className="mr-1.5 font-mono text-[11px] font-semibold" style={{ color: TAG_COLOUR[line.tag] }}>
        [{line.tag}]
      </span>
      {line.label && <span className="font-medium">{line.label}</span>}
      {line.label && ': '}
      {isMasked(line.text) ? <MaskedValue /> : <span>{line.text}</span>}
      {line.citations.length > 0 && (
        <span className="ml-2 inline-flex flex-wrap gap-1 align-middle">
          {citationRefs(line).map(({ text, ref }, i) =>
            ref ? (
              <button
                key={`${text}-${i}`}
                type="button"
                className="rounded-full bg-tint px-2 py-px text-[11px] text-ink ring-1 ring-saffron/50 hover:bg-saffron/30"
                onClick={() =>
                  onOpen({
                    documentId: ref[0],
                    pageNo: ref[1],
                    label: text,
                    fieldId: fact?.fieldId ?? null,
                    period: fact?.period ?? null,
                  })
                }
              >
                {text}
              </button>
            ) : (
              <span key={`${text}-${i}`} className="rounded-full bg-mist px-2 py-px text-[11px] text-slate">
                {text}
              </span>
            ),
          )}
        </span>
      )}
    </li>
  )
}

function Section({ section, onOpen }: { section: NoteSection; onOpen: (s: Source) => void }) {
  return (
    <section className="border-t border-border pt-4">
      <div className="flex items-center gap-2">
        <h3 className="font-heading text-lg text-ink">{section.name}</h3>
        {section.narrative_status === 'fallback' && <StatusBadge status="REVIEW" label="Reviewer to draft" />}
      </div>
      {section.lines.length === 0 ? (
        <p className="mt-1 text-sm italic text-slate">Nothing in this section.</p>
      ) : (
        <ul className="mt-2 grid gap-1">
          {section.lines.map((l, i) => (
            <Line key={i} line={l} onOpen={onOpen} />
          ))}
        </ul>
      )}
    </section>
  )
}

/** The cited page, with the highlight of the line's fact when the fact's own citation is that
 * page. Other pages open without marks. */
function SourcePane({ source, onClose }: { source: Source; onClose: () => void }) {
  const { slug } = useCase()
  const fact = useFact(slug, source.fieldId, source.period)
  const detail = source.fieldId ? fact.data : undefined
  const sameFact = detail !== undefined && detail.field_id === source.fieldId && detail.period === source.period
  const samePage =
    sameFact &&
    detail.citation?.document_id === source.documentId &&
    detail.citation?.page_no === source.pageNo
  return (
    <aside className="flex min-h-0 flex-col border-l border-border bg-mist/50" aria-label="Source">
      <div className="flex items-center justify-between border-b border-border px-4 py-2">
        <p className="text-sm font-medium text-ink">{source.label}</p>
        <button type="button" onClick={onClose} className="rounded-sm p-1 text-slate hover:text-ink" aria-label="Close source">
          <X className="size-4" />
        </button>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-4">
        <Suspense fallback={<div className="h-96 animate-pulse rounded-sm bg-mist" />}>
          <PdfPane
            documentId={source.documentId}
            pageNo={source.pageNo}
            page={samePage ? detail.page : null}
            boxes={samePage ? detail.highlight : []}
          />
        </Suspense>
      </div>
    </aside>
  )
}

export function NotePage() {
  const { slug } = useCase()
  const outputs = useOutputs(slug)
  const latest = latestVersion(outputs.data)
  const note = useNote(slug, latest?.version ?? null)
  const [source, setSource] = useState<Source | null>(null)

  if (outputs.isLoading || note.isLoading) return <p className="p-8 text-sm text-slate">Loading the IC note…</p>
  const error = outputs.error ?? note.error
  if (error)
    return (
      <p role="alert" className="p-8 text-sm text-vermilion">
        The IC note could not be loaded: {(error as Error).message}
      </p>
    )
  if (!latest || !note.data)
    return <p className="p-8 text-sm text-slate">No output has been rendered yet. Regenerate from the Outputs tab.</p>

  const n = note.data
  return (
    <div className={`grid h-full min-h-0 ${source ? 'grid-cols-[minmax(0,1fr)_minmax(0,0.9fr)]' : 'grid-cols-1'}`}>
      <div className="min-h-0 overflow-y-auto">
        <article className="mx-auto max-w-4xl px-8 py-6">
          {n.synthetic && (
            <p
              role="note"
              className="mb-3 rounded-sm px-2 py-1 text-center text-xs font-semibold"
              style={{ background: PROVENANCE.EXCEPTION_FILL, color: PROVENANCE.EXCEPTION_TEXT }}
            >
              {n.banner ?? SYNTHETIC_BANNER}
            </p>
          )}
          <p className="text-xs text-slate">{n.header}</p>
          <h2 className="mt-1 font-heading text-2xl text-ink">IC Note · v{n.version}</h2>
          <p className="mt-2 inline-block rounded-sm bg-mist px-2 py-1 text-sm text-ink" data-testid="note-conclusion">
            {n.conclusion_line}
          </p>
          <p className="mt-2 text-xs text-slate">
            Click a page chip to open its source. The engine reports compliance with the written policy only; the
            committee makes the decision.
          </p>
          <div className="mt-6 grid gap-6">
            {n.sections.map((s) => (
              <Section key={s.name} section={s} onOpen={setSource} />
            ))}
          </div>
        </article>
      </div>
      {source && <SourcePane source={source} onClose={() => setSource(null)} />}
    </div>
  )
}
