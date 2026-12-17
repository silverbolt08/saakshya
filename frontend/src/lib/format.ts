// Display formatting. Strings only: values are shown as the server sent them, with a unit
// word attached. No arithmetic, rounding or re-scaling happens here.
import type { Unit } from './types'

const UNIT_WORD: Record<Unit, string> = {
  INR_crore: 'crore',
  INR_per_share: 'per share',
  shares: 'shares',
  percent: '%',
  ratio: '×',
  count: '',
  date: '',
  text: '',
}

export function unitLabel(unit: Unit): string {
  return unit === 'INR_crore' ? '₹ crore' : unit === 'INR_per_share' ? '₹ per share' : UNIT_WORD[unit]
}

/** "₹ 92.41 crore", "₹ 425 per share", "38.20%", "1.4×", or the value alone for text,
 * dates and counts. The value string itself is never changed. */
export function withUnit(value: string, unit: Unit): string {
  switch (unit) {
    case 'INR_crore':
    case 'INR_per_share':
      return `₹ ${value} ${UNIT_WORD[unit]}`
    case 'percent':
    case 'ratio':
      return `${value}${UNIT_WORD[unit]}`
    case 'shares':
      return `${value} shares`
    default:
      return value
  }
}

const IST = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hour12: false,
})
const IST_DATE = new Intl.DateTimeFormat('en-IN', {
  timeZone: 'Asia/Kolkata',
  day: '2-digit',
  month: 'short',
  year: 'numeric',
})

/** A server UTC ISO timestamp shown in IST, e.g. "14 Oct 2026, 18:00 IST". */
export function istDateTime(iso: string | null | undefined): string {
  if (!iso) return '—'
  return `${IST.format(new Date(iso))} IST`
}

export function istDate(iso: string | null | undefined): string {
  if (!iso) return '—'
  return IST_DATE.format(new Date(iso))
}

export function humanise(code: string): string {
  const s = code.replace(/_/g, ' ')
  return s.charAt(0).toUpperCase() + s.slice(1)
}

/** "RHP p.312", the citation chip text. */
export function citeLabel(docLabel: string | null, pageNo: number | null): string {
  return `${docLabel ?? 'Document'}${pageNo !== null ? ` p.${pageNo}` : ''}`
}

/** A bid in ₹ crore as the server accepts it: up to 6 digits and 2 decimals, ASCII only.
 * Validation only; the browser never computes with it. */
export const BID_PATTERN = /^\d{1,6}(\.\d{1,2})?$/
