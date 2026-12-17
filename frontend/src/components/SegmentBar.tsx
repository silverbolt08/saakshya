export type Segment = 'pass' | 'fail' | 'na'

const FILL: Record<Segment, string> = {
  pass: 'bg-jade',
  fail: 'bg-vermilion',
  na: 'bg-slate/20',
}

/** One cell per check, in order: jade passed, vermilion failed, grey does not apply. */
export function SegmentBar({ segments, label }: { segments: Segment[]; label?: string }) {
  const passed = segments.filter((s) => s === 'pass').length
  const failed = segments.filter((s) => s === 'fail').length
  const na = segments.length - passed - failed
  const name =
    label ??
    `${passed} of ${segments.length} gates passed, ${failed} failed, ${na} not applicable`
  return (
    <span role="img" aria-label={name} className="inline-flex items-center gap-[3px]">
      {segments.map((s, i) => (
        <span key={i} className={`h-2.5 w-4 rounded-[2px] ${FILL[s]}`} />
      ))}
    </span>
  )
}
