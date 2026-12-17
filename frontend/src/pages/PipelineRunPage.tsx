import { Check, ChevronLeft, Circle, Loader2, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { Link, useParams } from 'react-router-dom'
import { StatusBadge } from '@/components/StatusBadge'
import { UserMenu } from '@/components/UserMenu'
import { Wordmark } from '@/components/Wordmark'
import { Button } from '@/components/ui/button'
import { ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { humanise, istDateTime } from '@/lib/format'
import { stageLabel } from '@/lib/pipeline'
import { useCancelRun, usePipelineRun, useRetryRun } from '@/lib/queries'
import type { PipelineStage, PipelineStatus } from '@/lib/types'

const RUN_BADGE: Record<PipelineStatus, [string, string]> = {
  queued: ['pending', 'Queued'],
  running: ['parsing', 'Running'],
  succeeded: ['OK', 'Succeeded'],
  failed: ['failed', 'Failed'],
  cancelled: ['MISSING', 'Cancelled'],
  interrupted: ['failed', 'Interrupted'],
}

/** "4 min 05 s" from two instants. Elapsed time only; no amount is computed. */
function span(fromIso: string, toMs: number): string {
  const s = Math.max(0, Math.round((toMs - new Date(fromIso).getTime()) / 1000))
  const h = Math.floor(s / 3600)
  const m = Math.floor((s % 3600) / 60)
  const sec = String(s % 60).padStart(2, '0')
  return h > 0 ? `${h} h ${m} min` : m > 0 ? `${m} min ${sec} s` : `${s % 60} s`
}

function useNow(active: boolean) {
  const [now, setNow] = useState(() => Date.now())
  useEffect(() => {
    if (!active) return
    const t = window.setInterval(() => setNow(Date.now()), 1000)
    return () => window.clearInterval(t)
  }, [active])
  return now
}

function StageIcon({ status }: { status: PipelineStage['status'] }) {
  const base = 'flex size-8 shrink-0 items-center justify-center rounded-full'
  if (status === 'done')
    return (
      <span className={`${base} bg-jade text-white`}>
        <Check aria-hidden className="size-4" />
      </span>
    )
  if (status === 'running')
    return (
      <span className={`${base} bg-saffron text-ink`}>
        <Loader2 aria-hidden className="size-4 motion-safe:animate-spin" />
      </span>
    )
  if (status === 'failed' || status === 'cancelled')
    return (
      <span className={`${base} bg-vermilion text-white`}>
        <X aria-hidden className="size-4" />
      </span>
    )
  return (
    <span className={`${base} bg-white text-slate ring-1 ring-border`}>
      <Circle aria-hidden className="size-3" />
    </span>
  )
}

const STAGE_WORD: Record<PipelineStage['status'], string> = {
  waiting: 'waiting',
  running: 'running',
  done: 'done',
  failed: 'failed',
  cancelled: 'cancelled',
}

export function PipelineRunPage() {
  const { jobId = '0' } = useParams()
  const id = Number(jobId)
  const { can } = useAuth()
  const run = usePipelineRun(id)
  const cancel = useCancelRun(id)
  const retry = useRetryRun(id)
  const active = run.data?.status === 'running' || run.data?.status === 'queued'
  const now = useNow(active)
  const logRef = useRef<HTMLOListElement>(null)
  const logLength = run.data?.log?.length ?? 0
  useEffect(() => {
    // Keep the newest event in view as the run writes more.
    const el = logRef.current
    if (el) el.scrollTop = el.scrollHeight
  }, [logLength])

  const header = (
    <header className="flex items-center justify-between bg-ink px-6 py-3">
      <Link to="/cases" className="flex items-center gap-1 text-sage hover:text-white" aria-label="All cases">
        <ChevronLeft className="size-4" />
        <Wordmark />
      </Link>
      <UserMenu />
    </header>
  )
  if (run.isLoading)
    return (
      <div className="min-h-svh bg-mist">
        {header}
        <p className="p-8 text-sm text-slate">Loading the run…</p>
      </div>
    )
  if (run.isError || !run.data)
    return (
      <div className="min-h-svh bg-mist">
        {header}
        <p role="alert" className="p-8 text-sm text-vermilion">
          The run could not be loaded: {(run.error as Error | null)?.message}
        </p>
      </div>
    )

  const r = run.data
  const [badge, word] = RUN_BADGE[r.status]
  const actionError = [cancel.error, retry.error].find(Boolean)
  const done = r.stages.filter((s) => s.status === 'done').length
  return (
    <div className="min-h-svh bg-mist">
      {header}
      <main className="mx-auto grid max-w-6xl gap-6 px-6 py-10">
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-sm text-slate">Pipeline run #{r.job_id}</p>
            <h1 className="font-heading text-[1.9rem] leading-tight text-ink">{r.issuer_name}</h1>
            <p className="mt-1 text-sm text-slate">
              Case ID <span className="figure text-ink">{r.slug}</span>, model {r.provider === 'ollama' ? 'Ollama (local)' : 'Gemini'},
              bid <span className="figure text-ink">₹ {r.bid} crore</span>, started by {r.created_by}{' '}
              {istDateTime(r.created_at)}
            </p>
          </div>
          <div className="flex items-center gap-3">
            <StatusBadge status={badge} label={word} />
            {active && can('run') && (
              <Button type="button" variant="outline" onClick={() => cancel.mutate()} disabled={cancel.isPending}>
                Cancel the run
              </Button>
            )}
            {(r.status === 'failed' || r.status === 'cancelled' || r.status === 'interrupted') && can('run') && (
              <Button type="button" onClick={() => retry.mutate()} disabled={retry.isPending}>
                Retry
              </Button>
            )}
            {r.status === 'succeeded' && (
              <Button asChild>
                <Link to={`/cases/${r.slug}`}>Open case</Link>
              </Button>
            )}
          </div>
        </div>
        {actionError && (
          <p role="alert" className="rounded-md bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
            {actionError instanceof ApiError ? actionError.detail : (actionError as Error).message}
          </p>
        )}

        <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
          <section className="rounded-xl bg-white p-6 shadow-card">
            <div className="mb-5 flex items-center justify-between gap-3">
              <h2 className="font-heading text-[1.2rem] text-ink">Stages</h2>
              <span className="figure text-xs text-slate">
                {done} of {r.stages.length} done
              </span>
            </div>
            <ol aria-label="Pipeline stages" className="relative grid gap-0">
              {r.stages.map((s, i) => {
                const last = i === r.stages.length - 1
                const time =
                  s.started_at && s.finished_at
                    ? span(s.started_at, new Date(s.finished_at).getTime())
                    : s.started_at && s.status === 'running'
                      ? span(s.started_at, now)
                      : null
                return (
                  <li key={s.name} className="relative flex gap-4 pb-6 last:pb-0" aria-current={s.status === 'running' ? 'step' : undefined}>
                    {!last && (
                      <span
                        aria-hidden
                        className={`absolute top-8 bottom-0 left-4 w-px ${s.status === 'done' ? 'bg-jade' : 'bg-border'}`}
                      />
                    )}
                    <StageIcon status={s.status} />
                    <div className="min-w-0 flex-1 pt-1">
                      <div className="flex flex-wrap items-baseline justify-between gap-2">
                        <p className={`font-heading text-[1.05rem] ${s.status === 'waiting' ? 'text-slate' : 'text-ink'}`}>
                          {stageLabel(s.name)}
                        </p>
                        <span className="figure text-xs text-slate">
                          {time ? `${STAGE_WORD[s.status]}, ${time}` : STAGE_WORD[s.status]}
                        </span>
                      </div>
                      {s.detail && (
                        <p
                          className={`mt-0.5 text-[13px] break-words ${
                            s.status === 'failed' || s.status === 'cancelled' ? 'text-vermilion' : 'text-slate'
                          }`}
                        >
                          {s.detail}
                        </p>
                      )}
                    </div>
                  </li>
                )
              })}
            </ol>
            {active && (
              <p className="mt-6 border-t border-border pt-4 text-xs text-slate">
                This page updates every 2 seconds. You can leave it; the run continues on the server.
              </p>
            )}
          </section>

          <section className="rounded-xl bg-ink p-6 text-white shadow-card" aria-label="Run log">
            <h2 className="font-heading text-[1.2rem]">Log</h2>
            <ol ref={logRef} className="mt-3 grid max-h-[28rem] gap-2 overflow-y-auto pr-1 text-[12px]">
              {(r.log ?? []).map((e, i) => (
                <li key={i} className="grid grid-cols-[auto_minmax(0,1fr)] gap-3">
                  <span className="figure text-sage">{istDateTime(e.at).replace(/^\d+ \w+ \d+, /, '')}</span>
                  <span className="text-white/85">
                    {humanise(e.action.replace(/^pipeline\./, '').replace(/\./g, ' '))}
                    {e.detail && <span className="text-white/55"> {stageLabel(e.detail)}</span>}
                  </span>
                </li>
              ))}
              {(r.log ?? []).length === 0 && <li className="text-sage">No events yet.</li>}
            </ol>
          </section>
        </div>
      </main>
    </div>
  )
}
