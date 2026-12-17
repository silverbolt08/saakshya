import { Upload } from 'lucide-react'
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
import { useUploadDocument } from '@/lib/queries'
import type { Confidentiality, DocType, DocumentMeta } from '@/lib/types'

export const DOC_TYPE_LABELS: Record<DocType, string> = {
  rhp: 'Red herring prospectus (RHP)',
  exchange_filing: 'Exchange filing',
  price_band_ad: 'Price band advertisement',
  rating_rationale: 'Rating rationale',
  anchor_filing: 'Anchor allocation filing',
  investment_policy: 'Investment policy',
  cme_summary: 'CME summary',
  market_snapshot: 'Market snapshot',
  previous_note: 'Previous IC note',
  template: 'Template',
}

const CONFIDENTIALITY: { value: Confidentiality; label: string }[] = [
  { value: 'public', label: 'Public' },
  { value: 'internal', label: 'Internal' },
  { value: 'confidential', label: 'Confidential (DCM-only)' },
]

interface FormState {
  doc_type: DocType
  source_owner: string
  confidentiality: Confidentiality
  version_label: string
  doc_date: string
  retrieved_at: string
  source_url: string
  is_synthetic: boolean
}

const EMPTY: FormState = {
  doc_type: 'rhp',
  source_owner: '',
  confidentiality: 'public',
  version_label: '',
  doc_date: '',
  retrieved_at: '',
  source_url: '',
  is_synthetic: false,
}

/** The `meta` JSON for the upload route. A `datetime-local` value is read in the browser's
 * zone and sent as UTC ISO, because the server refuses naive timestamps. */
export function buildMeta(f: FormState): DocumentMeta {
  const meta: DocumentMeta = {
    doc_type: f.doc_type,
    source_owner: f.source_owner.trim(),
    confidentiality: f.confidentiality,
    version_label: f.version_label.trim() || null,
    doc_date: f.doc_date || null,
    is_synthetic: f.is_synthetic,
  }
  if (f.doc_type === 'market_snapshot') {
    meta.retrieved_at = f.retrieved_at ? new Date(f.retrieved_at).toISOString() : null
    meta.source_url = f.source_url.trim() || null
  }
  return meta
}

export function UploadDialog({ caseId }: { caseId: number }) {
  const [open, setOpen] = useState(false)
  const [file, setFile] = useState<File | null>(null)
  const [form, setForm] = useState<FormState>(EMPTY)
  const upload = useUploadDocument(caseId)
  const snapshot = form.doc_type === 'market_snapshot'
  const set = <K extends keyof FormState>(k: K, v: FormState[K]) => setForm((f) => ({ ...f, [k]: v }))

  function reset() {
    setFile(null)
    setForm(EMPTY)
    upload.reset()
  }

  function submit(e: FormEvent) {
    e.preventDefault()
    if (!file) return
    upload.mutate(
      { file, meta: buildMeta(form) },
      {
        onSuccess: () => {
          setOpen(false)
          reset()
        },
      },
    )
  }

  const error = upload.error instanceof ApiError ? upload.error.detail : upload.error?.message
  return (
    <Dialog
      open={open}
      onOpenChange={(o) => {
        setOpen(o)
        if (!o) reset()
      }}
    >
      <DialogTrigger asChild>
        <Button size="sm">
          <Upload aria-hidden="true" />
          Upload document
        </Button>
      </DialogTrigger>
      <DialogContent className="sm:max-w-lg">
        <form onSubmit={submit} className="grid gap-4">
          <DialogHeader>
            <DialogTitle className="font-heading text-lg">Upload a source document</DialogTitle>
            <DialogDescription>
              The file is checksummed, registered and parsed in the background. A file already in
              this case is recorded as a duplicate and not parsed again.
            </DialogDescription>
          </DialogHeader>
          <div className="grid gap-1.5">
            <Label htmlFor="up-file">File</Label>
            <Input
              id="up-file"
              type="file"
              required
              onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div className="grid gap-1.5">
              <Label htmlFor="up-type">Document type</Label>
              <NativeSelect
                id="up-type"
                className="w-full"
                value={form.doc_type}
                onChange={(e) => set('doc_type', e.target.value as DocType)}
              >
                {Object.entries(DOC_TYPE_LABELS).map(([v, l]) => (
                  <NativeSelectOption key={v} value={v}>
                    {l}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="up-conf">Confidentiality</Label>
              <NativeSelect
                id="up-conf"
                className="w-full"
                value={form.confidentiality}
                onChange={(e) => set('confidentiality', e.target.value as Confidentiality)}
              >
                {CONFIDENTIALITY.map((c) => (
                  <NativeSelectOption key={c.value} value={c.value}>
                    {c.label}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="up-owner">Source owner</Label>
              <Input
                id="up-owner"
                required
                placeholder="SEBI, NSE, issuer, DCM desk"
                value={form.source_owner}
                onChange={(e) => set('source_owner', e.target.value)}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="up-version">Version label</Label>
              <Input
                id="up-version"
                placeholder="Optional"
                value={form.version_label}
                onChange={(e) => set('version_label', e.target.value)}
              />
            </div>
            <div className="grid gap-1.5">
              <Label htmlFor="up-date">Document date</Label>
              <Input
                id="up-date"
                type="date"
                value={form.doc_date}
                onChange={(e) => set('doc_date', e.target.value)}
              />
            </div>
            <label className="flex items-end gap-2 pb-2 text-sm">
              <input
                type="checkbox"
                className="size-4 accent-ink"
                checked={form.is_synthetic}
                onChange={(e) => set('is_synthetic', e.target.checked)}
              />
              Synthetic prototype data
            </label>
          </div>
          {snapshot && (
            <fieldset className="grid gap-3 rounded-md border border-border bg-mist/60 p-3">
              <legend className="px-1 text-xs text-slate">
                A market snapshot needs where and when it was captured
              </legend>
              <div className="grid gap-1.5">
                <Label htmlFor="up-url">Source URL</Label>
                <Input
                  id="up-url"
                  type="url"
                  required
                  value={form.source_url}
                  onChange={(e) => set('source_url', e.target.value)}
                />
              </div>
              <div className="grid gap-1.5">
                <Label htmlFor="up-retrieved">Retrieved at (your local time)</Label>
                <Input
                  id="up-retrieved"
                  type="datetime-local"
                  required
                  value={form.retrieved_at}
                  onChange={(e) => set('retrieved_at', e.target.value)}
                />
              </div>
            </fieldset>
          )}
          {error && (
            <p role="alert" className="rounded-sm bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
              {error}
            </p>
          )}
          <DialogFooter>
            <Button type="submit" disabled={!file || upload.isPending}>
              {upload.isPending ? 'Uploading…' : 'Upload and parse'}
            </Button>
          </DialogFooter>
        </form>
      </DialogContent>
    </Dialog>
  )
}
