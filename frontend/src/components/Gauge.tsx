import { MaskedValue, isMasked } from '@/components/MaskedValue'

export interface GaugeProps {
  /** The server's `utilisation_pct` decimal string (measure ÷ limit × 100), shown as given. */
  utilisationPct: string | null | undefined
  nearLimit?: boolean
  failed?: boolean
  size?: 'sm' | 'lg'
}

/** A limit's utilisation as a bar. The bar width is presentation geometry taken from the
 * server's string; no amount is computed here. */
export function Gauge({ utilisationPct, nearLimit = false, failed = false, size = 'sm' }: GaugeProps) {
  if (utilisationPct === null || utilisationPct === undefined)
    return <span className="text-xs text-slate">—</span>
  if (isMasked(utilisationPct)) return <MaskedValue />
  const shown = Number(utilisationPct)
  const width = Number.isFinite(shown) ? Math.max(0, Math.min(shown, 100)) : 0
  const tone = failed ? 'bg-vermilion' : nearLimit ? 'bg-saffron' : 'bg-jade'
  return (
    <div className="grid min-w-28 gap-0.5">
      <div
        role="meter"
        aria-label="Limit utilisation"
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={width}
        aria-valuetext={`${utilisationPct}% of the limit used`}
        className={`${size === 'lg' ? 'h-3.5' : 'h-2'} overflow-hidden rounded-full bg-mist ring-1 ring-border ring-inset`}
      >
        <div className={`h-full rounded-full ${tone}`} style={{ width: `${width}%` }} />
      </div>
      <span className={`figure ${size === 'lg' ? 'font-heading text-[1.5rem] leading-tight text-ink' : 'text-[11px] text-slate'}`}>{`${utilisationPct}%`}</span>
    </div>
  )
}
