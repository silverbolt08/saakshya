import { FileText } from 'lucide-react'
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import { API_PREFIX, getToken, onUnauthorized, setToken } from '@/lib/api'
import { toCssRect } from '@/lib/pdfGeometry'
import type { Box } from '@/lib/types'

pdfjs.GlobalWorkerOptions.workerSrc = new URL(
  'pdfjs-dist/build/pdf.worker.min.mjs',
  import.meta.url,
).toString()

export interface PdfPaneProps {
  documentId: number
  pageNo: number
  /** Page size in PDF points from the API; when null the size pdf.js reports is used. */
  page: { width_pt: number; height_pt: number } | null
  boxes: Box[]
  width?: number
}

/** pdf.js options: fetch only the byte ranges a page needs (the API serves Range requests),
 * instead of downloading and parsing the whole prospectus before the first page draws. */
const PDF_OPTIONS = { disableStream: true, disableAutoFetch: true, rangeChunkSize: 262144 }

/** The source file for pdf.js: the API URL with the bearer token. Memoised per document and
 * token, so react-pdf keeps the parsed document while only the page or the boxes change. */
function usePdfSource(documentId: number) {
  const token = getToken()
  return useMemo(
    () => ({
      url: `${API_PREFIX}/documents/${documentId}/file`,
      httpHeaders: token ? { Authorization: `Bearer ${token}` } : {},
      withCredentials: false,
    }),
    [documentId, token],
  )
}

function useContainerWidth(fixed?: number) {
  const ref = useRef<HTMLDivElement>(null)
  const [measured, setMeasured] = useState(0)
  useLayoutEffect(() => {
    if (fixed || !ref.current) return
    const el = ref.current
    // Snapped to 16 px steps so a scrollbar appearing does not re-render the page in a loop.
    const ro = new ResizeObserver(([entry]) =>
      setMeasured(Math.floor(entry.contentRect.width / 16) * 16),
    )
    ro.observe(el)
    return () => ro.disconnect()
  }, [fixed])
  return { ref, width: fixed ?? measured }
}

function prefersReducedMotion(): boolean {
  return typeof window.matchMedia === 'function' && window.matchMedia('(prefers-reduced-motion: reduce)').matches
}

/** One page of a source document with the cited words marked in saffron. */
export function PdfPane({ documentId, pageNo, page, boxes, width }: PdfPaneProps) {
  const file = usePdfSource(documentId)
  const { ref, width: w } = useContainerWidth(width)
  // Keyed by document, page and width, so the marks wait for the page to draw again.
  const pageKey = `${documentId}:${pageNo}`
  const key = `${pageKey}:${w}`
  const [renderedKey, setRenderedKey] = useState<string | null>(null)
  const rendered = renderedKey === key
  const firstMark = useRef<HTMLDivElement>(null)
  const [loaded, setLoaded] = useState<{ key: string; width_pt: number; height_pt: number } | null>(null)
  const geom = page ?? (loaded?.key === pageKey ? loaded : null)

  useEffect(() => {
    if (rendered) firstMark.current?.scrollIntoView({ block: 'center', behavior: 'smooth' })
  }, [rendered, boxes])
  const calm = prefersReducedMotion()

  const height = w && geom ? (geom.height_pt / geom.width_pt) * w : 0
  return (
    <div ref={ref} className="w-full">
      <div className="sticky top-0 z-10 mb-2 flex items-center justify-between gap-2">
        <button
          type="button"
          onClick={() => firstMark.current?.scrollIntoView({ block: 'center', behavior: calm ? 'auto' : 'smooth' })}
          disabled={boxes.length === 0}
          className="inline-flex items-center gap-1.5 rounded-full bg-ink px-3 py-1 text-xs text-white shadow-card disabled:opacity-70"
          title={boxes.length ? 'Scroll to the highlighted line' : undefined}
        >
          <FileText aria-hidden className="size-3.5 text-saffron" />
          <span className="figure">p. {pageNo}</span>
        </button>
        {boxes.length > 0 && (
          <span className="rounded-full bg-white/90 px-2.5 py-0.5 text-[11px] text-slate shadow-card">
            {boxes.length === 1 ? '1 highlighted line' : `${boxes.length} highlighted lines`}
          </span>
        )}
      </div>
      {!w ? (
        <div
          className="flex items-center justify-center rounded-sm bg-white/70 text-sm text-slate"
          style={{ height: height || 480 }}
        >
          Opening the source document…
        </div>
      ) : (
        <Document
          file={file}
          options={PDF_OPTIONS}
          onLoadError={(err) => {
            // pdf.js fetches outside apiFetch: an expired token still signs the user out.
            if ((err as { status?: number }).status === 401) {
              setToken(null)
              onUnauthorized()
            }
          }}
          loading={
            <div
              className="flex items-center justify-center rounded-sm bg-white/70 text-sm text-slate"
              style={{ height: height || 480 }}
            >
              Opening the source document…
            </div>
          }
          error={
            <p className="p-4 text-sm text-vermilion">
              The source document could not be opened. Sign in again if your session has ended.
            </p>
          }
        >
          <div className="relative mx-auto bg-white shadow-[0_1px_3px_rgba(14,42,36,0.18)]" style={{ width: w }}>
            <Page
              pageNumber={pageNo}
              width={w}
              renderTextLayer={false}
              renderAnnotationLayer={false}
              onLoadSuccess={(p) => setLoaded({ key: pageKey, width_pt: p.originalWidth, height_pt: p.originalHeight })}
              onRenderSuccess={() => setRenderedKey(key)}
              loading={<div className="bg-mist" style={{ height }} />}
            />
            {rendered &&
              geom &&
              boxes.map((b, i) => {
                const r = toCssRect(b, geom, w)
                return (
                  <div
                    key={`${b.x0}-${b.y0}-${i}`}
                    ref={i === 0 ? firstMark : undefined}
                    className="evidence-mark"
                    data-testid="evidence-mark"
                    data-pulse={i === 0 && !calm ? 'true' : undefined}
                    style={{ left: r.left - 2, top: r.top - 1, width: r.width + 4, height: r.height + 2 }}
                  />
                )
              })}
          </div>
        </Document>
      )}
    </div>
  )
}
