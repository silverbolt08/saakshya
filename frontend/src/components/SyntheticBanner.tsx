import { SYNTHETIC_BANNER } from '@/lib/provenance'

export function SyntheticBanner({ detail }: { detail?: string }) {
  return (
    <div
      role="note"
      className="bg-exception-fill px-6 py-1 text-center text-xs font-semibold text-exception-text"
    >
      {SYNTHETIC_BANNER}
      {detail && <span className="font-normal"> · {detail}</span>}
    </div>
  )
}
