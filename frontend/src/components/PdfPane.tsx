import { useQuery } from '@tanstack/react-query'
import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { Document, Page, pdfjs } from 'react-pdf'
import { apiFetchBlob } from '@/lib/api'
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

/** The original PDF (fetched with the token, cached per document), for the whole session. */
function usePdfBlob(documentId: number) {
  return useQuery({
    queryKey: ['documents', documentId, 'file'],
    queryFn: () => apiFetchBlob(`/documents/${documentId}/file`),
    staleTime: Infinity,
    gcTime: 30 * 60 * 1000,
  })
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

/** One page of a source document with the cited words marked in saffron. */
export function PdfPane({ documentId, pageNo, page, boxes, width }: PdfPaneProps) {
  const blob = usePdfBlob(documentId)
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

  const height = w && geom ? (geom.height_pt / geom.width_pt) * w : 0
  return (
    <div ref={ref} className="w-full">
      {blob.isError ? (
        <p className="p-4 text-sm text-vermilion">
          The source file could not be opened: {(blob.error as Error).message}
        </p>
      ) : !blob.data || !w ? (
        <div
          className="flex items-center justify-center rounded-sm bg-white/70 text-sm text-slate"
          style={{ height: height || 480 }}
        >
          Opening the source document…
        </div>
      ) : (
        <Document
          file={blob.data}
          loading={<div className="rounded-sm bg-mist" style={{ height }} />}
          error={<p className="p-4 text-sm text-vermilion">This PDF could not be rendered.</p>}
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
