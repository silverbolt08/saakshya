import type { Gate, GateResult } from '@/lib/types'

/** Short names of the five gates (spec §0 A2). */
export const GATE_NAMES: Record<number, string> = {
  1: 'Quote is on the page',
  2: 'Every number matches',
  3: 'Right row, column and unit',
  4: 'The arithmetic holds',
  5: 'Independent sources agree',
}

const MARK: Record<GateResult, { glyph: string; cls: string; label: string }> = {
  pass: { glyph: '✓', cls: 'bg-jade text-white', label: 'passed' },
  fail: { glyph: '✗', cls: 'bg-vermilion text-white', label: 'failed' },
  'n/a': { glyph: 'n/a', cls: 'bg-mist text-slate ring-1 ring-inset ring-slate/25', label: 'does not apply' },
}

const BANDS = ['usable', 'review', 'exception'] as const

/** The spec's confidence bands: 5 of 5 usable, 4 review, 3 or fewer exception. */
function bandOf(k: number): (typeof BANDS)[number] {
  return k >= 5 ? 'usable' : k === 4 ? 'review' : 'exception'
}

/** A gate that cannot apply counts as passed (spec §0 A2), as in verify/score.py. */
function countPassed(gates: Gate[]): number {
  return gates.filter((g) => g.result !== 'fail').length
}

interface Props {
  gates: Gate[]
  /** The server's `gates_passed`; counted from `gates` when not given (candidates). */
  gatesPassed?: number
}

export function GateBreakdown({ gates, gatesPassed }: Props) {
  const byNo = new Map(gates.map((g) => [g.gate, g]))
  const k = gatesPassed ?? countPassed(gates)
  const band = bandOf(k)
  return (
    <div>
      <ol className="divide-y divide-border rounded-md border border-border bg-white">
        {[1, 2, 3, 4, 5].map((n) => {
          const g = byNo.get(n)
          const mark = g ? MARK[g.result] : null
          return (
            <li key={n} className="grid grid-cols-[4.25rem_2.5rem_1fr] items-start gap-2 px-3 py-2">
              <span className="pt-0.5 text-xs font-semibold text-ink">{`Gate ${n}`}</span>
              <span
                className={`inline-flex h-5 min-w-7 items-center justify-center rounded-sm px-1 text-[11px] font-semibold ${mark?.cls ?? 'bg-mist text-slate'}`}
                aria-label={mark ? `Gate ${n} ${mark.label}` : `Gate ${n} not run`}
              >
                {mark?.glyph ?? '–'}
              </span>
              <span className="min-w-0 text-xs leading-5">
                <span className="block font-medium text-ink">{GATE_NAMES[n]}</span>
                {g?.detail ? (
                  <span className="block break-words text-slate">{g.detail}</span>
                ) : !g ? (
                  <span className="block text-slate">Not run for this value</span>
                ) : null}
              </span>
            </li>
          )
        })}
      </ol>
      <p className="mt-2 text-xs text-slate">
        {`Confidence = gates passed (${k}/5): `}
        {BANDS.map((b, i) => (
          <span key={b}>
            {i > 0 && ' | '}
            <span
              aria-current={b === band ? 'true' : undefined}
              className={b === band ? 'rounded-sm bg-tint px-1 font-semibold text-ink' : ''}
            >
              {b}
            </span>
          </span>
        ))}
      </p>
    </div>
  )
}
