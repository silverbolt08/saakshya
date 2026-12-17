import { X } from 'lucide-react'
import { Suspense, lazy, useCallback, useEffect, useRef, useState } from 'react'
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
  IC: PROVENANCE.IC,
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

/** Pairs each citation with its [document, page] ref by index: the server sends `refs`
 * parallel to `citations`, null where a citation names no page. A note whose lists differ in
 * length (rendered before refs were parallel) gets no clickable chip rather than a guess. */
export function citationRefs(line: NoteLine): Array<{ text: string; ref: [number, number] | null }> {
  const parallel = line.refs.length === line.citations.length
  return line.citations.map((text, i) => ({ text, ref: parallel ? (line.refs[i] ?? null) : null }))
}

/** "… [cites under-review: a, b]" → the text before it and the ids under review. */
export function splitUnderReview(text: string): { text: string; reviews: string[] } {
  const m = /\s*\[cites under-review: ([^\]]+)\]\s*$/.exec(text)
  if (!m) return { text, reviews: [] }
  return { text: text.slice(0, m.index), reviews: m[1].split(',').map((r) => r.trim()).filter(Boolean) }
}

const FIGURE_CLASS: Partial<Record<ProvenanceTag, string>> = {
  EXTRACTED: 'prov-extracted',
  CALCULATED: 'prov-calculated',
}

function Line({ line, onOpen }: { line: NoteLine; onOpen: (s: Source) => void }) {
  if (line.tag === 'IC') {
    return (
      <li className="mt-1 rounded-lg border border-dashed border-ink/30 px-4 py-3">
        <p className="font-heading text-[1.05rem] text-ink">For the committee to decide</p>
        <p className="text-[13px] text-slate">{line.text}</p>
        <div className="mt-6 h-px bg-ink/30" aria-label="Left blank for the committee" />
        <div className="mt-6 h-px bg-ink/30" aria-hidden />
      </li>
    )
  }
  const fact = parseFactRef(line.fact_ref)
  const { text, reviews } = splitUnderReview(line.text)
  const narrative = line.tag === 'AI_NARRATIVE'
  return (
    <li
      data-exception={line.exception ? 'true' : 'false'}
      className={`grid grid-cols-[6.5rem_minmax(0,1fr)] gap-3 py-1 font-heading text-[15px] leading-7 ${
        line.grey ? 'text-slate' : 'text-ink'
      } ${narrative ? 'border-l-2 border-l-narrative pl-3 -ml-[14px]' : ''} ${
        line.exception ? 'rounded-sm bg-exception-fill/70 px-2' : ''
      }`}
      style={line.exception ? { color: PROVENANCE.EXCEPTION_TEXT } : undefined}
    >
      <span
        className="pt-1 font-sans text-[10px] font-semibold tracking-wide"
        style={{ color: TAG_COLOUR[line.tag] }}
      >
        [{line.tag}]
      </span>
      <span>
        {line.label && <span className="font-sans text-[13px] font-medium text-ink/80">{line.label}</span>}
        {line.label && <span className="font-sans text-[13px] text-ink/60">: </span>}
        {isMasked(text) ? (
          <MaskedValue />
        ) : (
          <span className={`figure ${FIGURE_CLASS[line.tag] ?? ''}`}>{text}</span>
        )}
        {reviews.map((r) => (
          <span
            key={r}
            className="ml-2 inline-flex rounded-full bg-exception-fill px-2 py-px align-middle font-sans text-[11px] text-exception-text ring-1 ring-exception-text/30"
          >
            {`Under review: ${r}`}
          </span>
        ))}
        {line.citations.length > 0 && (
          <span className="ml-2 inline-flex flex-wrap gap-1 align-middle font-sans">
            {citationRefs(line).map(({ text: cite, ref }, i) =>
              ref ? (
                <button
                  key={`${cite}-${i}`}
                  type="button"
                  className="rounded-full bg-tint px-2 py-px text-[11px] text-ink ring-1 ring-saffron/50 hover:bg-saffron/30"
                  onClick={() =>
                    onOpen({
                      documentId: ref[0],
                      pageNo: ref[1],
                      label: cite,
                      fieldId: fact?.fieldId ?? null,
                      period: fact?.period ?? null,
                    })
                  }
                >
                  {cite}
                </button>
              ) : (
                <span key={`${cite}-${i}`} className="rounded-full bg-mist px-2 py-px text-[11px] text-slate">
                  {cite}
                </span>
              ),
            )}
          </span>
        )}
      </span>
    </li>
  )
}

function Section({ section, index, onOpen }: { section: NoteSection; index: number; onOpen: (s: Source) => void }) {
  return (
    <section className="break-inside-avoid">
      <div className="flex items-baseline gap-3 border-b border-ink/15 pb-1.5">
        <span className="figure font-heading text-[1rem] text-saffron" aria-hidden>
          {index}
        </span>
        <h3 className="flex-1 font-heading text-[1.2rem] text-ink">{section.name}</h3>
        {section.narrative_status === 'fallback' && <StatusBadge status="REVIEW" label="Reviewer to draft" />}
      </div>
      {section.lines.length === 0 ? (
        <p className="mt-2 font-heading text-[15px] italic text-slate">Nothing in this section.</p>
      ) : (
        <ul className="mt-2 grid gap-0.5">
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
  const close = useRef<HTMLButtonElement>(null)
  useEffect(() => {
    close.current?.focus()
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose()
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])
  return (
    <aside
      role="dialog"
      aria-modal="false"
      aria-labelledby="source-title"
      className="flex min-h-0 flex-col border-l border-border bg-[#DCE5E0] shadow-[-12px_0_30px_-20px_rgba(14,42,36,0.4)]"
    >
      <div className="flex items-center justify-between gap-3 bg-ink px-4 py-2.5 text-white">
        <div className="min-w-0">
          <h2 id="source-title" className="font-heading text-[1rem]">
            Source
          </h2>
          <p className="truncate text-xs text-sage">{source.label}</p>
        </div>
        <button
          ref={close}
          type="button"
          onClick={onClose}
          className="rounded-sm p-1 text-sage hover:text-white"
          aria-label="Close source"
        >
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
  const closeSource = useCallback(() => setSource(null), [])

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
      <div className="min-h-0 overflow-y-auto bg-mist px-6 py-8">
        <p className="mx-auto mb-3 max-w-[52rem] text-xs text-slate">
          Click a page chip to open its source beside the note. Saakshya reports compliance with the written policy
          only; the committee makes the decision.
        </p>
        <article
          aria-label={`IC note v${n.version}`}
          className="mx-auto min-h-[73.5rem] max-w-[52rem] bg-white px-14 py-12 shadow-[0_1px_2px_rgba(14,42,36,0.08),0_24px_48px_-24px_rgba(14,42,36,0.35)]"
        >
          {n.synthetic && (
            <p
              role="note"
              className="mb-6 rounded-sm px-2 py-1 text-center text-xs font-semibold"
              style={{ background: PROVENANCE.EXCEPTION_FILL, color: PROVENANCE.EXCEPTION_TEXT }}
            >
              {n.banner ?? SYNTHETIC_BANNER}
            </p>
          )}
          <header className="border-b-2 border-ink pb-4">
            <p className="text-xs text-slate">{n.header}</p>
            <h2 className="mt-2 font-heading text-[2rem] leading-tight text-ink">Investment Committee note</h2>
            <p className="font-heading text-[1.1rem] text-ink/80">
              {n.case_name}, version {n.version}
            </p>
            <p
              className="mt-3 inline-block rounded-sm bg-mist px-2.5 py-1 font-heading text-[15px] text-ink"
              data-testid="note-conclusion"
            >
              {n.conclusion_line}
            </p>
          </header>
          <div className="mt-8 grid gap-8">
            {n.sections.map((s, i) => (
              <Section key={s.name} section={s} index={i + 1} onOpen={setSource} />
            ))}
          </div>
          <footer className="mt-12 flex justify-between border-t border-ink/15 pt-3 text-[11px] text-slate">
            <span>Prepared by Saakshya. Every figure cites its page.</span>
            <span className="flex gap-3">
              <span style={{ color: PROVENANCE.EXTRACTED }}>Extracted</span>
              <span style={{ color: PROVENANCE.CALCULATED }}>Calculated</span>
              <span style={{ color: PROVENANCE.AI_NARRATIVE }}>AI narrative</span>
            </span>
          </footer>
        </article>
      </div>
      {source && <SourcePane source={source} onClose={closeSource} />}
    </div>
  )
}
