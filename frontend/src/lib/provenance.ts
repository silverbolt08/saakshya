/** The Phase 3 provenance palette (backend render/style.py). */
export const PROVENANCE = {
  EXTRACTED: '#2F5EA8',
  CALCULATED: '#2E7D32',
  AI_NARRATIVE: '#6A3FA0',
  EXCEPTION_FILL: '#FFE8B0',
  EXCEPTION_TEXT: '#8A5A00',
  /** Lines left for the Investment Committee: the deck's ink, not a provenance colour. */
  IC: '#0E2A24',
} as const

/** Exact strings the backend and the outputs use. */
export const MASKED_TEXT = 'Masked – DCM-only'
export const SYNTHETIC_BANNER = 'SYNTHETIC – FOR PROTOTYPE'

/** Shown after a review action: overrides apply at the next analysis and render. */
export const REGENERATE_NOTE = 'Regenerate to apply corrections to the outputs.'
