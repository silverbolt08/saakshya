import { Link2 } from 'lucide-react'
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
  DialogTrigger,
} from '@/components/ui/dialog'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { ApiError } from '@/lib/api'
import { useFetchDocument } from '@/lib/queries'
import type { DocType } from '@/lib/types'
import { DOC_TYPE_LABELS } from './UploadDialog'

/** Public by nature, so they may be fetched from the open web (the server checks this too). */
const FETCHABLE: DocType[] = ['rhp', 'exchange_filing', 'price_band_ad', 'rating_rationale', 'anchor_filing', 'market_snapshot']

const EMPTY = { url: '', doc_type: 'exchange_filing' as DocType, source_owner: '', doc_date: '', version_label: '' }

/** "Add from a link": the server fetches a public PDF from an allowlisted host and registers it. */
export function FetchDialog({ caseId }: { caseId: number }) {
  const [open, setOpen] = useState(false)
  const [form, setForm] = useState(EMPTY)
  const fetchDoc = useFetchDocument(caseId)
  const snapshot = form.doc_type === 'market_snapshot'
  const set = <K extends keyof typeof EMPTY>(k: K, v: (typeof EMPTY)[K]) => setForm((f) => ({ ...f, [k]: v }))
  const ready =
    /^https:\/\/\S+$/.test(form.url.trim()) && form.source_owner.trim() !== '' && (snapshot || form.doc_date !== '')

  function reset() {
    setForm(EMPTY)
    fetchDoc.reset()
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready) return
    fetchDoc.mutate(
      {
        url: form.url.trim(),
        doc_type: form.doc_type,
        source_owner: form.source_owner.trim(),
        doc_date: snapshot ? null : form.doc_date,
        version_label: form.version_label.trim() || null,
      },
      {
        onSuccess: () => {
          setOpen(false)
          reset()
        },
      },
    )
  }

  const error = fetchDoc.error instanceof ApiError ? fetchDoc.error.detail : fetchDoc.error?.message
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o)
        if (!o) reset()
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm" variant="outline">
          <Link2 aria-hidden="true" />
          Add from a link
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle className="font-heading text-lg">Add a public document from a link</DialogTitle>
            <DialogDescription>
              The server downloads the PDF from SEBI, the exchanges, a rating agency or the web archive, and records
              the link, its checksum and the time in the audit trail. It is recorded as Public.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor="fx-url">Link to the PDF</Label>
            <Input
              id="fx-url"
              type="url"
              inputMode="url"
              placeholder="https://www.bseindia.com/…/announcement.pdf"
              value={form.url}
              onChange={(e) => set('url', e.target.value)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="fx-type">Document type</Label>
              <NativeSelect
                id="fx-type"
                className="w-full"
                value={form.doc_type}
                onChange={(e) => set('doc_type', e.target.value as DocType)}
              >
                {FETCHABLE.map((t) => (
                  <NativeSelectOption key={t} value={t}>
                    {DOC_TYPE_LABELS[t]}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="fx-owner">Source owner</Label>
              <Input
                id="fx-owner"
                placeholder="SEBI, BSE, NSE, Crisil"
                value={form.source_owner}
                onChange={(e) => set('source_owner', e.target.value)}
              />
            </div>
            {!snapshot && (
              <div className="grid gap-1.5">
                <Label htmlFor="fx-date">Publication date</Label>
                <Input id="fx-date" type="date" value={form.doc_date} onChange={(e) => set('doc_date', e.target.value)} />
              </div>
            )}
            <div className="grid gap-1.5">
              <Label htmlFor="fx-version">Version label</Label>
              <Input
                id="fx-version"
                placeholder="Optional"
                value={form.version_label}
                onChange={(e) => set('version_label', e.target.value)}
              />
            </div>
          </div>
          <p className="text-xs text-slate">
            {snapshot
              ? 'A snapshot is stamped with the time it is fetched; one fetched after the case’s cut-off is not admissible.'
              : 'The date printed on the document decides whether it falls before the case’s cut-off.'}
          </p>
          {error && (
            <p role="alert" className="rounded-sm bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={!ready || fetchDoc.isPending}>
              {fetchDoc.isPending ? 'Fetching…' : 'Fetch and parse'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
