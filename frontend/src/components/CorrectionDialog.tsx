import { useState } from 'react'
import type { FormEvent } from 'react'
import { Button } from '@/components/ui/button'
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { Textarea } from '@/components/ui/textarea'
import { DOC_TYPE_LABELS } from '@/components/UploadDialog'
import { ValueNode } from '@/components/ValueNode'
import { ApiError } from '@/lib/api'
import { useCase } from '@/lib/caseContext'
import { citeLabel, unitLabel } from '@/lib/format'
import { useCreateOverride, useDocuments } from '@/lib/queries'
import type { Fact, Override, OverrideAction, OverrideIn, Scale, Unit } from '@/lib/types'

export type CorrectionMode = OverrideAction

export interface CorrectionDialogProps {
  fact: Fact
  mode: CorrectionMode
  /** Called when the dialog closes: after a saved action or on cancel. */
  onDone(): void
  /** Called first when the server accepted the action. */
  onSaved?(o: Override): void
}

const SCALES: { value: Scale; label: string }[] = [
  { value: 'none', label: 'As written (no scale)' },
  { value: 'lakh', label: 'Lakh' },
  { value: 'million', label: 'Million' },
  { value: 'crore', label: 'Crore' },
]

const COPY: Record<CorrectionMode, { title: string; submit: string; help: string }> = {
  verify: {
    title: 'Verify value',
    submit: 'Verify value',
    help: 'Record that you checked this value against its cited page.',
  },
  correct: {
    title: 'Correct value',
    submit: 'Save correction',
    help: 'Give the right value in the field’s unit, how the quote writes it (for example in million), the page and the exact quote. The server checks that the quote is on that page and contains the value.',
  },
  reject: {
    title: 'Reject value',
    submit: 'Reject value',
    help: 'The value is withdrawn from the analysis and the field is treated as missing.',
  },
  resolve: {
    title: 'Resolve conflict',
    submit: 'Resolve conflict',
    help: 'Choose the source you accept, or enter a value with its citation. The suggestion is only a suggestion.',
  },
}

const ENTER = 'enter'

interface Cited {
  value: string
  scale: Scale
  documentId: string
  pageNo: string
  quote: string
}

function CitationFields({
  cited,
  set,
  unit,
}: {
  cited: Cited
  set: (k: keyof Cited, v: string) => void
  unit: Unit
}) {
  const kase = useCase()
  const docs = useDocuments(kase.id)
  return (
    <div className="grid grid-cols-2 gap-3">
      <div className="grid gap-1.5">
        <Label htmlFor="cd-value">{unitLabel(unit) ? `Value (${unitLabel(unit)})` : 'Value'}</Label>
        <Input id="cd-value" value={cited.value} onChange={(e) => set('value', e.target.value)} />
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="cd-scale">How the quote writes it</Label>
        <NativeSelect
          id="cd-scale"
          className="w-full"
          value={cited.scale}
          onChange={(e) => set('scale', e.target.value)}
        >
          {SCALES.map((s) => (
            <NativeSelectOption key={s.value} value={s.value}>
              {s.label}
            </NativeSelectOption>
          ))}
        </NativeSelect>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="cd-doc">Document</Label>
        <NativeSelect
          id="cd-doc"
          className="w-full"
          value={cited.documentId}
          onChange={(e) => set('documentId', e.target.value)}
        >
          <NativeSelectOption value="">Choose…</NativeSelectOption>
          {(docs.data ?? [])
            .filter((d) => !d.masked)
            .map((d) => (
              <NativeSelectOption key={d.id} value={String(d.id)}>
                {`${DOC_TYPE_LABELS[d.doc_type]} – ${d.file_name}`}
              </NativeSelectOption>
            ))}
        </NativeSelect>
      </div>
      <div className="grid gap-1.5">
        <Label htmlFor="cd-page">Page</Label>
        <Input
          id="cd-page"
          inputMode="numeric"
          value={cited.pageNo}
          onChange={(e) => set('pageNo', e.target.value)}
        />
      </div>
      <div className="col-span-2 grid gap-1.5">
        <Label htmlFor="cd-quote">Quote from the page</Label>
        <Textarea id="cd-quote" value={cited.quote} onChange={(e) => set('quote', e.target.value)} />
      </div>
    </div>
  )
}

/** Verify, correct, reject or resolve one fact. The server decides; a refusal is shown here
 * and nothing changes. */
export function CorrectionDialog({ fact, mode, onDone, onSaved }: CorrectionDialogProps) {
  const kase = useCase()
  const save = useCreateOverride(kase.slug)
  const [reason, setReason] = useState('')
  const [choice, setChoice] = useState<string | null>(null)
  const [cited, setCited] = useState<Cited>({
    value: '',
    scale: 'none',
    documentId: fact.citation ? String(fact.citation.document_id) : '',
    pageNo: fact.citation?.page_no != null ? String(fact.citation.page_no) : '',
    quote: fact.citation?.quote ?? '',
  })
  const set = (k: keyof Cited, v: string) => setCited((c) => ({ ...c, [k]: v }))
  const copy = COPY[mode]
  const withCitation = mode === 'correct' || (mode === 'resolve' && choice === ENTER)
  const citationReady =
    cited.value.trim() !== '' && cited.documentId !== '' && /^\d+$/.test(cited.pageNo.trim()) && cited.quote.trim() !== ''
  const ready =
    reason.trim() !== '' &&
    (mode !== 'resolve' || choice !== null) &&
    (!withCitation || citationReady) &&
    !save.isPending

  function body(): OverrideIn {
    const base: OverrideIn = { field_id: fact.field_id, period: fact.period, action: mode, reason }
    if (withCitation) {
      return {
        ...base,
        value: cited.value.trim(),
        scale: cited.scale,
        document_id: Number(cited.documentId),
        page_no: Number(cited.pageNo.trim()),
        quote: cited.quote,
      }
    }
    if (mode === 'resolve') return { ...base, candidate_id: Number(choice) }
    return base
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready) return
    save.mutate(body(), {
      onSuccess: (o) => {
        onSaved?.(o)
        onDone()
      },
    })
  }

  const error = save.error instanceof ApiError ? save.error.detail : save.error?.message
  return (
    <Dialog open onOpenChange={(o) => !o && onDone()}>
      <DialogContent className="sm:max-w-xl">
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle className="font-heading text-lg">{copy.title}</DialogTitle>
            <DialogDescription>
              {fact.label}
              {fact.period ? ` · ${fact.period}` : ''}. {copy.help}
            </DialogDescription>
          </DialogHeader>

          {mode === 'resolve' && (
            <fieldset className="grid gap-2">
              <legend className="mb-1 text-sm font-medium text-ink">Accepted value</legend>
              {fact.alternatives.map((a) => {
                const suggested = a.candidate_id === fact.suggested_candidate_id
                return (
                  <label
                    key={a.candidate_id}
                    className="flex cursor-pointer items-start gap-2.5 rounded-md px-2.5 py-2 text-sm ring-1 ring-border ring-inset has-checked:bg-tint has-checked:ring-saffron"
                  >
                    <input
                      type="radio"
                      name="cd-choice"
                      className="mt-1"
                      value={String(a.candidate_id)}
                      checked={choice === String(a.candidate_id)}
                      onChange={() => setChoice(String(a.candidate_id))}
                    />
                    <span className="grid gap-0.5">
                      <span className="font-medium">
                        <ValueNode value={a.value} unit={fact.unit} empty="No value" />
                      </span>
                      <span className="text-xs text-slate">
                        {citeLabel(a.doc_label, a.page_no)}
                        {a.rank !== null && ` · source rank ${a.rank}`}
                        {suggested && (
                          <span className="ml-1.5 rounded-sm bg-mist px-1 text-ink">Suggested (suggestion only)</span>
                        )}
                      </span>
                    </span>
                  </label>
                )
              })}
              <label className="flex cursor-pointer items-center gap-2.5 rounded-md px-2.5 py-2 text-sm ring-1 ring-border ring-inset has-checked:bg-tint has-checked:ring-saffron">
                <input
                  type="radio"
                  name="cd-choice"
                  value={ENTER}
                  checked={choice === ENTER}
                  onChange={() => setChoice(ENTER)}
                />
                Enter a value with its citation
              </label>
            </fieldset>
          )}

          {withCitation && <CitationFields cited={cited} set={set} unit={fact.unit} />}

          <div className="grid gap-1.5">
            <Label htmlFor="cd-reason">Reason (required)</Label>
            <Textarea
              id="cd-reason"
              value={reason}
              placeholder="What you checked and why"
              onChange={(e) => setReason(e.target.value)}
            />
          </div>

          {error && (
            <p role="alert" className="rounded-md bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
              {error}
            </p>
          )}

          <DialogFooter>
            <Button type="button" variant="outline" onClick={onDone}>
              Cancel
            </Button>
            <Button type="submit" disabled={!ready}>
              {save.isPending ? 'Saving…' : copy.submit}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
