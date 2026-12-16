import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { withUnit } from '@/lib/format'
import type { Unit } from '@/lib/types'

/** A value as text: the masked marker, the empty-state words, or the server's string with its
 * unit word. A unit is never put around the masked marker. */
export function ValueNode({ value, unit, empty }: { value: string | null; unit: Unit; empty: string }) {
  if (isMasked(value)) return <MaskedValue />
  if (value === null) return <span className="text-slate italic">{empty}</span>
  return <span>{withUnit(value, unit)}</span>
}
