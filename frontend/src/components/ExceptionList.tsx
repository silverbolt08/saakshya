import { ChevronRight } from 'lucide-react'
import { useState } from 'react'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { humanise } from '@/lib/format'
import { PROVENANCE } from '@/lib/provenance'
import { useDismissExceptions, useExceptions } from '@/lib/queries'
import type { ExceptionItem } from '@/lib/types'

export const HARD_BLOCK_TIP = 'Hard blocks are dismissed one at a time with a reason'

/** Groups by category; a group holding a hard block comes first, and inside each group hard
 * blocks come before the rest. */
export function groupExceptions(items: ExceptionItem[]): Array<[string, ExceptionItem[]]> {
  const groups = new Map<string, ExceptionItem[]>()
  for (const e of items) groups.set(e.category, [...(groups.get(e.category) ?? []), e])
  for (const list of groups.values()) list.sort((a, b) => Number(b.hard_block) - Number(a.hard_block))
  return [...groups.entries()].sort(([ca, a], [cb, b]) => {
    const ha = a.some((e) => e.hard_block)
    const hb = b.some((e) => e.hard_block)
    return ha === hb ? ca.localeCompare(cb) : ha ? -1 : 1
  })
}

function where(e: ExceptionItem): string {
  return e.period ? `${e.entity_id} @ ${e.period}` : e.entity_id
}

/** The case's exceptions with dismissal. One open exception, or several soft ones, can be
 * dismissed with a written reason; the server refuses hard blocks in bulk as well. */
export function ExceptionList() {
  const { slug } = useCase()
  const { can } = useAuth()
  const list = useExceptions(slug)
  const dismiss = useDismissExceptions(slug)
  const [selected, setSelected] = useState<Set<number>>(new Set())
  const [reason, setReason] = useState('')
  const reviewer = can('review')

  if (list.isLoading) return <p className="text-sm text-slate">Loading the exceptions…</p>
  if (list.isError)
    return (
      <p role="alert" className="text-sm text-vermilion">
        The exceptions could not be loaded: {(list.error as Error).message}
      </p>
    )
  const items = list.data ?? []
  const byId = new Map(items.map((e) => [e.id, e]))
  const chosen = [...selected].filter((id) => byId.get(id)?.dismissal === null)
  const hardInBulk = chosen.length > 1 && chosen.some((id) => byId.get(id)?.hard_block)
  const disabled = chosen.length === 0 || reason.trim() === '' || hardInBulk || dismiss.isPending

  function toggle(id: number) {
    const next = new Set(selected)
    if (next.has(id)) next.delete(id)
    else next.add(id)
    setSelected(next)
  }

  if (items.length === 0) return <p className="text-sm text-slate">No exceptions in the latest analysis.</p>

  return (
    <div className="grid gap-2">
      {groupExceptions(items).map(([category, group]) => (
        <details key={category} className="group rounded-lg border border-border bg-white">
          <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 [&::-webkit-details-marker]:hidden">
            <ChevronRight aria-hidden className="size-4 text-slate transition-transform group-open:rotate-90" />
            <h4 className="flex-1 text-sm font-semibold text-ink">
              {humanise(category)} <span className="figure font-normal text-slate">({group.length})</span>
            </h4>
            {group.some((e) => e.hard_block && e.dismissal === null) && (
              <StatusBadge status="BLOCKED" label="Has hard blocks" />
            )}
          </summary>
          <ul className="grid gap-1 border-t border-border px-2 py-2">
            {group.map((e) => {
              const open = e.dismissal === null
              const id = `exc-${e.id}`
              return (
                <li
                  key={e.id}
                  className={`flex items-start gap-2 rounded-sm px-2 py-1.5 text-[13px] ${open ? '' : 'opacity-60'}`}
                  style={e.hard_block && open ? { background: PROVENANCE.EXCEPTION_FILL, color: PROVENANCE.EXCEPTION_TEXT } : undefined}
                >
                  {reviewer && open && (
                    <input
                      id={id}
                      type="checkbox"
                      className="mt-1"
                      checked={selected.has(e.id)}
                      onChange={() => toggle(e.id)}
                      aria-label={`Select: ${isMasked(e.message) ? where(e) : e.message}`}
                    />
                  )}
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      {e.hard_block && <StatusBadge status="BLOCKED" label="Hard block" />}
                      <StatusBadge status={e.severity === 'high' ? 'FAIL' : 'REVIEW'} label={humanise(e.severity)} />
                      <span className="font-mono text-[11px] text-slate">{where(e)}</span>
                    </div>
                    <p className="mt-0.5">{isMasked(e.message) ? <MaskedValue /> : e.message}</p>
                    {e.dismissal && (
                      <p className="text-xs text-slate">
                        {`Dismissed by ${e.dismissal.actor}: `}
                        {isMasked(e.dismissal.reason) ? <MaskedValue /> : e.dismissal.reason}
                      </p>
                    )}
                  </div>
                </li>
              )
            })}
          </ul>
        </details>
      ))}
      {reviewer && (
        <div className="grid gap-2 rounded-md border border-border p-3">
          <Label htmlFor="dismiss-reason" className="text-xs text-slate">
            Reason for dismissal
          </Label>
          <Textarea id="dismiss-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
          <div className="flex items-center gap-3">
            <span title={hardInBulk ? HARD_BLOCK_TIP : undefined}>
              <Button
                type="button"
                variant="outline"
                disabled={disabled}
                onClick={() =>
                  dismiss.mutate(
                    { ids: chosen, reason: reason.trim() },
                    {
                      onSuccess: () => {
                        setSelected(new Set())
                        setReason('')
                      },
                    },
                  )
                }
              >
                Dismiss selected ({chosen.length})
              </Button>
            </span>
            {hardInBulk && <span className="text-xs text-exception-text">{HARD_BLOCK_TIP}.</span>}
          </div>
          {dismiss.isError && (
            <p role="alert" className="text-sm text-vermilion">
              {(dismiss.error as Error).message}
            </p>
          )}
        </div>
      )}
    </div>
  )
}
