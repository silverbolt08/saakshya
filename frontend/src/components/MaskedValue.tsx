import { Lock } from 'lucide-react'
import { MASKED_TEXT } from '@/lib/provenance'

/** The one way the workspace shows a value the user's clearance does not cover. */
export function MaskedValue({ className = '' }: { className?: string }) {
  return (
    <span
      className={`inline-flex items-center gap-1 rounded-sm bg-mist px-1.5 py-0.5 text-xs text-slate ${className}`}
      title="Visible to the DCM desk only"
    >
      <Lock className="size-3" aria-hidden="true" />
      {MASKED_TEXT}
    </span>
  )
}

export function isMasked(value: string | null | undefined): boolean {
  return value === MASKED_TEXT
}
