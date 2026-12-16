import { MessageSquare } from 'lucide-react'
import { useState } from 'react'
import type { FormEvent } from 'react'
import { MaskedValue, isMasked } from '@/components/MaskedValue'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { useCase } from '@/lib/caseContext'
import { istDateTime } from '@/lib/format'
import { useAddComment, useComments } from '@/lib/queries'
import type { CommentEntity } from '@/lib/types'

export interface CommentThreadProps {
  entityType: CommentEntity
  entityId: string
  /** When given, only this period's comments are listed and new ones carry it. */
  period?: string | null
}

/** The comments on one entity, oldest first. Anyone may read; posting needs `comment`. */
export function CommentThread({ entityType, entityId, period }: CommentThreadProps) {
  const kase = useCase()
  const { can } = useAuth()
  const list = useComments(kase.slug, entityType, entityId)
  const add = useAddComment(kase.slug, entityType, entityId)
  const [body, setBody] = useState('')
  const inputId = `comment-${entityType}-${entityId}-${period ?? ''}`
  const shown = (list.data ?? []).filter((c) => period === undefined || c.period === period)

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!body.trim()) return
    add.mutate({ body, period: period ?? null }, { onSuccess: () => setBody('') })
  }

  const error = add.error instanceof ApiError ? add.error.detail : add.error?.message
  return (
    <section aria-label="Comments" className="grid gap-2">
      <h3 className="flex items-center gap-1.5 text-sm font-semibold text-ink">
        <MessageSquare className="size-3.5" aria-hidden="true" /> Comments
      </h3>
      {list.isLoading && <p className="text-xs text-slate">Loading comments…</p>}
      {list.isError && (
        <p role="alert" className="text-xs text-vermilion">
          Comments could not be loaded: {(list.error as Error).message}
        </p>
      )}
      {list.data && shown.length === 0 && <p className="text-xs text-slate">No comments yet.</p>}
      {shown.length > 0 && (
        <ol className="grid gap-2">
          {shown.map((c) => (
            <li key={c.id} className="rounded-md bg-mist/70 px-3 py-2 text-[13px]">
              <p className="flex flex-wrap items-baseline gap-x-2 text-xs text-slate">
                <span className="font-medium text-ink">{c.actor}</span>
                <time dateTime={c.created_at}>{istDateTime(c.created_at)}</time>
              </p>
              <p className="mt-0.5 whitespace-pre-wrap text-ink">
                {isMasked(c.body) ? <MaskedValue /> : c.body}
              </p>
            </li>
          ))}
        </ol>
      )}
      {can('comment') ? (
        <form onSubmit={submit} className="grid gap-1.5">
          <Label htmlFor={inputId} className="text-xs text-slate">
            New comment
          </Label>
          <Textarea id={inputId} value={body} onChange={(e) => setBody(e.target.value)} className="bg-white" />
          {error && (
            <p role="alert" className="text-xs text-vermilion">
              {error}
            </p>
          )}
          <Button type="submit" size="sm" className="justify-self-end" disabled={!body.trim() || add.isPending}>
            Add comment
          </Button>
        </form>
      ) : (
        <p className="text-xs text-slate">Read-only: your role can read comments but not add them.</p>
      )}
    </section>
  )
}
