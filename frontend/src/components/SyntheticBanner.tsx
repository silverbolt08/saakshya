import { SYNTHETIC_BANNER } from '@/lib/provenance'

export function SyntheticBanner({ detail }: { detail?: string }) {
  return (
    <div
      role="note"
      className="border-b border-saffron/40 bg-exception-fill px-6 py-1 text-center text-xs font-semibold tracking-wide text-exception-text"
    >
      {SYNTHETIC_BANNER}
      {detail && <span className="font-normal"> · {detail}</span>}
    </div>
  )
}
