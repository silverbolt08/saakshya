import type { Box } from './types'

export interface CssRect {
  left: number
  top: number
  width: number
  height: number
}

/** Places a highlight box (PDF points, top-left origin) over a page rendered `renderedWidthPx`
 * wide. Pure layout geometry for the overlay; no figure from the case passes through here. */
export function toCssRect(box: Box, page: { width_pt: number }, renderedWidthPx: number): CssRect {
  const scale = renderedWidthPx / page.width_pt
  return {
    left: box.x0 * scale,
    top: box.y0 * scale,
    width: (box.x1 - box.x0) * scale,
    height: (box.y1 - box.y0) * scale,
  }
}
