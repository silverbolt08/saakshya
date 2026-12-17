import { useState } from 'react'
import type { FormEvent } from 'react'
import { DiffTable } from '@/components/DiffTable'
import { FileDownload } from '@/components/FileDownload'
import { StatusBadge } from '@/components/StatusBadge'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { Textarea } from '@/components/ui/textarea'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { istDateTime } from '@/lib/format'
import { latestVersion, useDiff, useOutputs, useRegenerate, useTransition, useTransitions } from '@/lib/queries'
import type { TransitionAction } from '@/lib/queries'
import type { OutputVersion } from '@/lib/types'
import { BID_PATTERN } from './PolicyPage'

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e)
}

function Regenerate({ latestBid }: { latestBid: boolean }) {
  const { slug } = useCase()
  const { user } = useAuth()
  const regen = useRegenerate(slug)
  const [bid, setBid] = useState('')
  const [invalid, setInvalid] = useState<string | null>(null)
  const dcm = user?.clearance === 'dcm_only'

  function submit(e: FormEvent) {
    e.preventDefault()
    setInvalid(null)
    const value = bid.trim()
    if (value && !BID_PATTERN.test(value)) {
      setInvalid('Enter the bid in ₹ crore, e.g. 10 or 12.5')
      return
    }
    regen.mutate(value ? value : null)
  }

  return (
    <form onSubmit={submit} className="flex flex-wrap items-end gap-3" aria-label="Regenerate">
      {dcm && (
        <div className="grid gap-1">
          <Label htmlFor="regen-bid" className="text-xs text-slate">
            Bid (₹ crore, optional)
          </Label>
          <Input
            id="regen-bid"
            className="h-8 w-36"
            inputMode="decimal"
            placeholder={latestBid ? 'Same as last' : 'None'}
            value={bid}
            onChange={(e) => setBid(e.target.value)}
          />
        </div>
      )}
      <Button type="submit" disabled={regen.isPending}>
        {regen.isPending ? 'Regenerating…' : 'Regenerate'}
      </Button>
      <p className="basis-full text-xs text-slate">
        A new analysis with every recorded correction applied, and a new output version. Earlier versions are kept.
      </p>
      {invalid && (
        <p role="alert" className="basis-full text-sm text-vermilion">
          {invalid}
        </p>
      )}
      {regen.isError && (
        <p role="alert" className="basis-full text-sm text-vermilion">
          {errorText(regen.error)}
        </p>
      )}
      {regen.isSuccess && (
        <p role="status" className="basis-full text-sm text-jade">
          v{regen.data.version} rendered from analysis {regen.data.analysis_id}.
        </p>
      )}
    </form>
  )
}

function Workflow({ latest }: { latest: OutputVersion }) {
  const { slug } = useCase()
  const { can } = useAuth()
  const move = useTransition(slug)
  const history = useTransitions(slug, latest.version)
  const [reason, setReason] = useState('')
  const state = latest.state
  const canSubmit = can('submit') && (state === 'draft' || state === 'changes_requested')
  const canDecide = can('approve') && state === 'in_review'

  function run(action: TransitionAction, why?: string) {
    move.mutate(
      { version: latest.version, action, reason: why },
      { onSuccess: () => setReason('') },
    )
  }

  return (
    <section className="rounded-xl border-t-4 border-t-saffron bg-white p-5 shadow-card" aria-label="Review workflow">
      <div className="flex items-center gap-2">
        <h3 className="font-heading text-[1.2rem] text-ink">Workflow · v{latest.version}</h3>
        <StatusBadge status={state} />
      </div>
      <div className="mt-3 flex flex-wrap items-end gap-3">
        {canSubmit && (
          <Button type="button" onClick={() => run('submit')} disabled={move.isPending}>
            Submit
          </Button>
        )}
        {canDecide && (
          <>
            <Button type="button" onClick={() => run('approve')} disabled={move.isPending}>
              Approve
            </Button>
            <div className="grid min-w-72 flex-1 gap-1">
              <Label htmlFor="return-reason" className="text-xs text-slate">
                Reason for returning
              </Label>
              <Textarea id="return-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} />
            </div>
            <Button
              type="button"
              variant="outline"
              onClick={() => run('return', reason.trim())}
              disabled={move.isPending || reason.trim() === ''}
            >
              Return
            </Button>
          </>
        )}
        {!canSubmit && !canDecide && (
          <p className="text-sm text-slate">
            {state === 'approved'
              ? 'Approved. Regenerate to start a new version.'
              : state === 'in_review'
                ? 'Waiting for an approver who made no part of this version.'
                : 'Your role cannot move this version.'}
          </p>
        )}
      </div>
      {move.isError && (
        <p role="alert" className="mt-3 rounded-sm bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
          {errorText(move.error)}
        </p>
      )}
      <ol className="mt-4 grid gap-1.5 border-l-2 border-mist pl-4 text-xs text-slate" aria-label="Transitions">
        {(history.data ?? []).map((t) => (
          <li key={t.id} className="relative before:absolute before:top-1.5 before:-left-[21px] before:size-2 before:rounded-full before:bg-jade">
            {istDateTime(t.created_at)} · <strong className="text-ink">{t.actor}</strong> {t.action}: {t.from_state} →{' '}
            {t.to_state}
            {t.reason && <> · “{t.reason}”</>}
          </li>
        ))}
      </ol>
    </section>
  )
}

function Compare({ versions }: { versions: OutputVersion[] }) {
  const { slug } = useCase()
  const nums = versions.map((v) => v.version)
  const [from, setFrom] = useState(nums.length > 1 ? nums[nums.length - 2] : nums[0])
  const [to, setTo] = useState(nums[nums.length - 1])
  const [pair, setPair] = useState<{ from: number; to: number } | null>(null)
  const diff = useDiff(slug, pair)
  return (
    <section className="rounded-xl bg-white p-5 shadow-card" aria-label="Compare versions">
      <h3 className="font-heading text-[1.1rem] text-ink">Compare versions</h3>
      <div className="mt-2 flex items-end gap-3">
        <div className="grid gap-1">
          <Label htmlFor="cmp-from" className="text-xs text-slate">
            From
          </Label>
          <NativeSelect id="cmp-from" size="sm" value={String(from)} onChange={(e) => setFrom(Number(e.target.value))}>
            {nums.map((n) => (
              <NativeSelectOption key={n} value={String(n)}>
                v{n}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <div className="grid gap-1">
          <Label htmlFor="cmp-to" className="text-xs text-slate">
            To
          </Label>
          <NativeSelect id="cmp-to" size="sm" value={String(to)} onChange={(e) => setTo(Number(e.target.value))}>
            {nums.map((n) => (
              <NativeSelectOption key={n} value={String(n)}>
                v{n}
              </NativeSelectOption>
            ))}
          </NativeSelect>
        </div>
        <Button type="button" variant="outline" onClick={() => setPair({ from, to })}>
          Compare
        </Button>
      </div>
      {diff.isLoading && <p className="mt-3 text-sm text-slate">Comparing…</p>}
      {diff.isError && (
        <p role="alert" className="mt-3 text-sm text-vermilion">
          {errorText(diff.error)}
        </p>
      )}
      {diff.data && (
        <div className="mt-3">
          <DiffTable diff={diff.data} />
        </div>
      )}
    </section>
  )
}

export function OutputsPage() {
  const { slug } = useCase()
  const { can } = useAuth()
  const outputs = useOutputs(slug)
  const latest = latestVersion(outputs.data)

  if (outputs.isLoading) return <p className="p-6 text-sm text-slate">Loading the output versions…</p>
  if (outputs.isError)
    return (
      <p role="alert" className="p-6 text-sm text-vermilion">
        The output versions could not be loaded: {errorText(outputs.error)}
      </p>
    )
  const versions = [...(outputs.data ?? [])].sort((a, b) => b.version - a.version)

  return (
    <div className="mx-auto grid max-w-6xl gap-5 p-6">
      <div className="flex items-start justify-between gap-6">
        <div>
          <h2 className="font-heading text-[1.6rem] text-ink">Outputs</h2>
          <p className="text-sm text-slate">
            Every render is a new, append-only version. The server sends the masked pack to anyone without DCM
            clearance.
          </p>
        </div>
      </div>
      {latest && <Workflow key={`wf-${latest.version}`} latest={latest} />}
      {can('run') && (
        <div className="rounded-xl bg-white p-5 shadow-card">
          <Regenerate latestBid={latest !== null} />
        </div>
      )}
      <div className="rounded-xl bg-white p-2 shadow-card">
      <table className="w-full text-[13px]">
        <thead className="text-left text-xs text-slate">
          <tr>
            <th className="px-2 py-1.5 font-medium">Version</th>
            <th className="px-2 py-1.5 font-medium">Created</th>
            <th className="px-2 py-1.5 font-medium">Provider</th>
            <th className="px-2 py-1.5 font-medium">State</th>
            <th className="px-2 py-1.5 font-medium">Analysis</th>
            <th className="px-2 py-1.5 font-medium">Files</th>
          </tr>
        </thead>
        <tbody>
          {versions.map((v) => (
            <tr key={v.version} aria-label={`v${v.version}`} className="border-t border-border align-top">
              <td className="px-2 py-2">
                <span className="flex items-center gap-2">
                  <span
                    aria-hidden
                    className={`size-2.5 rounded-full ring-4 ${latest && v.version === latest.version ? 'bg-saffron ring-tint' : 'bg-slate/40 ring-mist'}`}
                  />
                  <span className="figure font-heading text-[1.05rem] text-ink">v{v.version}</span>
                </span>
              </td>
              <td className="figure px-2 py-2">{istDateTime(v.created_at)}</td>
              <td className="px-2 py-2">{v.provider}</td>
              <td className="px-2 py-2">
                <StatusBadge status={v.state} />
                {latest && v.version !== latest.version && <span className="ml-1 text-xs text-slate">superseded</span>}
              </td>
              <td className="px-2 py-2 font-mono text-[12px]">{v.analysis_id}</td>
              <td className="px-2 py-2">
                <FileDownload version={v.version} names={v.files} />
              </td>
            </tr>
          ))}
          {versions.length === 0 && (
            <tr>
              <td colSpan={6} className="px-2 py-3 text-sm text-slate">
                No version yet. Regenerate to render the first one.
              </td>
            </tr>
          )}
        </tbody>
      </table>
      </div>
      {versions.length > 1 && (
        // Keyed by the latest version (distinct from the workflow card's key), so a new render
        // resets the default pair to the newest two.
        <Compare key={`cmp-${latest?.version}`} versions={[...versions].reverse()} />
      )}
    </div>
  )
}
