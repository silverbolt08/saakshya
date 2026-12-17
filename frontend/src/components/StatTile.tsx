type TileStatus = 'pass' | 'fail' | 'info' | 'review'

const RULE: Record<TileStatus, string> = {
  pass: 'border-l-jade',
  fail: 'border-l-vermilion',
  review: 'border-l-saffron',
  info: 'border-l-slate/40',
}

/** A server figure with its label. Strings only: the browser never computes the value. */
export function StatTile({
  value,
  label,
  target,
  status = 'info',
}: {
  value: string
  label: string
  target?: string
  status?: TileStatus
}) {
  return (
    <div className={`rounded-lg border border-border border-l-[3px] bg-white px-4 py-3 ${RULE[status]}`}>
      <p
        className={`figure font-heading leading-tight text-ink ${value.length > 18 ? 'text-[1.05rem]' : 'text-[1.6rem]'}`}
      >
        {value}
      </p>
      <p className="mt-1 text-[13px] text-ink">{label}</p>
      {target && <p className="text-xs text-slate">Target {target}</p>}
    </div>
  )
}
