import type { Gate, GateResult } from '@/lib/types'
import { SegmentBar } from './SegmentBar'
import type { Segment } from './SegmentBar'
import { StatusBadge } from './StatusBadge'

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

/** The five gates in order as bar segments; a gate not run shows as "does not apply". */
export function gateSegments(gates: Gate[]): Segment[] {
  const byNo = new Map(gates.map((g) => [g.gate, g.result]))
  return [1, 2, 3, 4, 5].map((n) => {
    const r = byNo.get(n)
    return r === 'pass' ? 'pass' : r === 'fail' ? 'fail' : 'na'
  })
}

/** A gate that cannot apply counts as passed (spec §0 A2), as in verify/score.py. */
function countPassed(gates: Gate[]): number {
  return gates.filter((g) => g.result !== 'fail').length
}

interface Props {
  gates: Gate[]
  /** The server's `gates_passed`; counted from `gates` when not given (candidates). */
  gatesPassed?: number
  /** The server's status for the value (OK, REVIEW, …); the band is never re-derived here. */
  status?: string
}

export function GateBreakdown({ gates, gatesPassed, status }: Props) {
  const byNo = new Map(gates.map((g) => [g.gate, g]))
  const k = gatesPassed ?? countPassed(gates)
  return (
    <div>
      <div className="mb-2 flex items-center gap-3">
        <SegmentBar segments={gateSegments(gates)} />
        <span className="figure text-xs text-slate">{k}/5</span>
      </div>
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
      <p className="mt-2 flex items-center gap-1.5 text-xs text-slate">
        {`Confidence = gates passed (${k}/5)`}
        {status && (
          <>
            {': '}
            <StatusBadge status={status} />
          </>
        )}
      </p>
    </div>
  )
}
