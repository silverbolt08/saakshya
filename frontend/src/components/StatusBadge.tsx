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
  pass: 'bg-jade/10 text-jade ring-jade/25',
  review: 'bg-tint/70 text-[#7A4E0B] ring-saffron/45',
  fail: 'bg-vermilion/10 text-vermilion ring-vermilion/25',
  neutral: 'bg-mist text-ink ring-ink/15',
  muted: 'bg-transparent text-slate ring-slate/25',
}

const DOT: Record<Tone, string> = {
  pass: 'bg-jade',
  review: 'bg-saffron',
  fail: 'bg-vermilion',
  neutral: 'bg-ink/50',
  muted: 'bg-slate/50',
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
      className={`inline-flex shrink-0 items-center gap-1.5 rounded-full px-2 py-px text-[11px] font-medium ring-1 ring-inset whitespace-nowrap ${CLASS[tone]}`}
      data-status={status}
    >
      <span aria-hidden className={`size-1.5 rounded-full ${DOT[tone]}`} />
      {text}
    </span>
  )
}
