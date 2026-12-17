import type { Scorecard as Card, ScoreItem } from '@/lib/types'

const CHIP: Record<ScoreItem['status'], string> = {
  pass: 'bg-jade/12 text-jade ring-jade/30',
  fail: 'bg-exception-fill text-exception-text ring-exception-text/30',
  info: 'bg-mist text-slate ring-slate/25',
}
const WORD: Record<ScoreItem['status'], string> = { pass: 'Pass', fail: 'Fail', info: 'Info' }

/** The rubric scorecard `saakshya eval all` wrote, for one case. While the case's gold set is
 * unverified its extraction rows are informational and say so. */
export function Scorecard({ card, slug }: { card: Card; slug: string }) {
  const items = card.cases[slug]?.items ?? []
  const unverified = card.gold_verified[slug] === false
  if (items.length === 0)
    return <p className="text-sm text-slate">No scorecard rows for this case. Run saakshya eval all.</p>
  return (
    <div>
      {unverified && (
        <p role="note" className="mb-2 rounded-sm bg-exception-fill px-2 py-1 text-xs text-exception-text">
          <strong>UNVERIFIED GOLD</strong>: the answer key has not been hand-checked, so the extraction rows are
          provisional and are not held against their target.
        </p>
      )}
      <table className="w-full text-[13px]">
        <thead className="text-left text-xs text-slate">
          <tr>
            <th className="px-2 py-1 font-medium">Rubric</th>
            <th className="px-2 py-1 font-medium">Item</th>
            <th className="px-2 py-1 font-medium">Value</th>
            <th className="px-2 py-1 font-medium">Target</th>
            <th className="px-2 py-1 font-medium">Status</th>
          </tr>
        </thead>
        <tbody>
          {items.map((it) => {
            const gold = it.status === 'info' && unverified && it.rubric === 'Extraction accuracy'
            return (
              <tr key={it.id} className="border-t border-border align-top" title={it.detail}>
                <td className="px-2 py-1.5 text-slate">{it.rubric}</td>
                <td className="px-2 py-1.5">{it.label}</td>
                <td className="figure px-2 py-1.5">{it.value}</td>
                <td className="px-2 py-1.5 text-slate">{it.target}</td>
                <td className="px-2 py-1.5">
                  <span
                    data-score={it.status}
                    className={`inline-flex rounded-full px-2 py-px text-[11px] font-medium whitespace-nowrap ring-1 ring-inset ${CHIP[it.status]}`}
                  >
                    {gold ? 'UNVERIFIED GOLD' : WORD[it.status]}
                  </span>
                </td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="mt-1 text-xs text-slate">Hover a row for its detail.</p>
    </div>
  )
}
