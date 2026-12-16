import { humanise } from '@/lib/format'

type Tone = 'pass' | 'review' | 'fail' | 'neutral' | 'muted'

/** Status words from the server mapped to the deck's pill tones: jade passes, saffron needs a
 * person, vermilion says no, grey is "does not apply". */
const TONE: Record<string, Tone> = {
  OK: 'pass',
  PASS: 'pass',
  CLEAR: 'pass',
  parsed: 'pass',
  approved: 'pass',
  verified: 'pass',
  REVIEW: 'review',
  MANUAL_REVIEW: 'review',
  CONDITIONAL: 'review',
  in_review: 'review',
  pending: 'review',
  parsing: 'review',
  changes_requested: 'review',
  CONFLICT: 'fail',
  FAIL: 'fail',
  BREACH: 'fail',
  BLOCKED: 'fail',
  MISSING: 'fail',
  INADMISSIBLE: 'fail',
  failed: 'fail',
  rejected: 'fail',
  NOT_APPLICABLE: 'muted',
  REFUSED: 'review',
  MISSING_INPUT: 'fail',
  MASKED: 'muted',
  draft: 'neutral',
}

const CLASS: Record<Tone, string> = {
  pass: 'bg-jade/12 text-jade ring-jade/30',
  review: 'bg-tint text-[#7A4E0B] ring-saffron/50',
  fail: 'bg-vermilion/10 text-vermilion ring-vermilion/30',
  neutral: 'bg-mist text-ink ring-ink/15',
  muted: 'bg-transparent text-slate ring-slate/25',
}

const LABEL: Record<string, string> = {
  OK: 'OK',
  NOT_APPLICABLE: 'Not applicable',
  MANUAL_REVIEW: 'Manual review',
  MISSING_INPUT: 'Missing input',
  REFUSED: 'Not meaningful',
  MASKED: 'Masked',
}

export function StatusBadge({ status, label }: { status: string; label?: string }) {
  const tone = TONE[status] ?? 'neutral'
  const text = label ?? LABEL[status] ?? (status === status.toUpperCase() ? status.charAt(0) + status.slice(1).toLowerCase() : humanise(status))
  return (
    <span
      className={`inline-flex shrink-0 items-center rounded-full px-2 py-px text-[11px] font-medium ring-1 ring-inset whitespace-nowrap ${CLASS[tone]}`}
      data-status={status}
    >
      {text}
    </span>
  )
}
