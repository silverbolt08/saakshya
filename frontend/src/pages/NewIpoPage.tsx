import { ChevronLeft, FileUp, Lock } from 'lucide-react'
import { useState } from 'react'
import type { DragEvent, FormEvent } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { UserMenu } from '@/components/UserMenu'
import { Wordmark } from '@/components/Wordmark'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { NativeSelect, NativeSelectOption } from '@/components/ui/native-select'
import { ApiError } from '@/lib/api'
import { useAuth } from '@/lib/auth'
import { STAGE_LABELS } from '@/lib/pipeline'
import { useBankIndustries, useProviders, useStartRun } from '@/lib/queries'
import type { IssueProfile, LifecycleStage, OfferStructure, ProviderName } from '@/lib/types'
import { BID_PATTERN } from './PolicyPage'

const SLUG_RE = /^[a-z0-9-]{3,40}$/

/** "Acme Widgets Ltd" → "acme-widgets-ltd": lowercase, runs of anything else → "-", 40 max. */
export function suggestSlug(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, '-')
    .replace(/^-+|-+$/g, '')
    .slice(0, 40)
    .replace(/-+$/, '')
}

/** Now in India as a datetime-local value ("2026-12-17T18:05"). */
function nowIst(): string {
  const parts = new Intl.DateTimeFormat('en-GB', {
    timeZone: 'Asia/Kolkata', year: 'numeric', month: '2-digit', day: '2-digit',
    hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
  }).formatToParts(new Date())
  const get = (t: string) => parts.find((p) => p.type === t)?.value ?? '00'
  return `${get('year')}-${get('month')}-${get('day')}T${get('hour')}:${get('minute')}`
}

const STAGES: Array<[LifecycleStage, string]> = [
  ['pre_anchor', 'Pre anchor'],
  ['post_anchor', 'Post anchor'],
  ['bidding', 'Bidding'],
  ['post_listing', 'Post listing'],
]
const OFFERS: Array<[OfferStructure, string]> = [
  ['fresh_and_ofs', 'Fresh issue and offer for sale'],
  ['fresh_only', 'Fresh issue only'],
  ['ofs_only', 'Offer for sale only'],
]
const PROVIDER_LABEL: Record<ProviderName, string> = { ollama: 'Ollama (local)', gemini: 'Gemini' }
const PROVIDER_NOTE: Record<ProviderName, string> = {
  ollama: 'Runs on this machine. Nothing leaves it.',
  gemini: 'Only the public prospectus is sent; the bank’s files never are.',
}

function Shell({ children }: { children: React.ReactNode }) {
  return (
    <div className="min-h-svh bg-mist">
      <header className="flex items-center justify-between bg-ink px-6 py-3">
        <Link to="/cases" className="flex items-center gap-1 text-sage hover:text-white" aria-label="All cases">
          <ChevronLeft className="size-4" />
          <Wordmark />
        </Link>
        <UserMenu />
      </header>
      <main className="mx-auto max-w-6xl px-6 py-10">{children}</main>
    </div>
  )
}

function Field({ id, label, hint, children }: { id: string; label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5">
      <Label htmlFor={id}>{label}</Label>
      {children}
      {hint && <p className="text-xs text-slate">{hint}</p>}
    </div>
  )
}

export function NewIpoPage() {
  const { can } = useAuth()
  const navigate = useNavigate()
  const providers = useProviders()
  const industries = useBankIndustries()
  const start = useStartRun()
  const [file, setFile] = useState<File | null>(null)
  const [link, setLink] = useState('')
  const [dragging, setDragging] = useState(false)
  const [name, setName] = useState('')
  const [slug, setSlug] = useState('')
  const [slugEdited, setSlugEdited] = useState(false)
  const [profile, setProfile] = useState<IssueProfile>('mainboard')
  const [stage, setStage] = useState<LifecycleStage>('pre_anchor')
  const [asOf, setAsOf] = useState(nowIst)
  const [offer, setOffer] = useState<OfferStructure>('fresh_and_ofs')
  const [industry, setIndustry] = useState('')
  const [bid, setBid] = useState('10')
  const [chosen, setChosen] = useState<ProviderName | null>(null)

  if (!can('run'))
    return (
      <Shell>
        <div className="flex max-w-xl items-start gap-3 rounded-xl bg-white p-6 shadow-card">
          <Lock aria-hidden className="mt-1 size-5 text-slate" />
          <div>
            <h1 className="font-heading text-[1.4rem] text-ink">New IPO</h1>
            <p className="mt-1 text-sm text-ink">Starting a pipeline needs the run permission</p>
            <p className="mt-1 text-sm text-slate">Ask an analyst, reviewer or approver to start it.</p>
          </div>
        </div>
      </Shell>
    )

  const list = providers.data ?? []
  const available = list.filter((p) => p.available)
  const provider = chosen && available.some((p) => p.name === chosen) ? chosen : (available[0]?.name ?? null)
  const effectiveSlug = slugEdited ? slug : suggestSlug(name)
  const bidOk = BID_PATTERN.test(bid.trim()) && !/^0+(\.0+)?$/.test(bid.trim())
  const linkOk = /^https:\/\/\S+$/.test(link.trim())
  const ready =
    (file !== null || linkOk) && name.trim() !== '' && SLUG_RE.test(effectiveSlug) && industry !== '' && bidOk &&
    asOf !== '' && provider !== null && !start.isPending

  function take(f: File | undefined) {
    if (f) {
      setFile(f)
      setLink('')
    }
  }
  function drop(e: DragEvent) {
    e.preventDefault()
    setDragging(false)
    take(e.dataTransfer.files[0])
  }
  function submit(e: FormEvent) {
    e.preventDefault()
    if (!ready || !provider) return
    start.mutate(
      {
        ...(file ? { file } : { url: link.trim() }),
        meta: {
          slug: effectiveSlug, issuer_name: name.trim(), issue_profile: profile, lifecycle_stage: stage,
          as_of: `${asOf}:00+05:30`, offer_structure: offer, bank_industry: industry, bid: bid.trim(),
          provider,
        },
      },
      { onSuccess: (r) => navigate(`/runs/${r.job_id}`) },
    )
  }

  const error = start.error instanceof ApiError ? start.error.detail : start.error?.message
  return (
    <Shell>
      <h1 className="font-heading text-[1.9rem] text-ink">New IPO</h1>
      <p className="mt-1 max-w-2xl text-sm text-slate">
        Upload a prospectus and Saakshya runs the whole pipeline on it with a live model: it reads every page,
        extracts and checks each figure, tests the bank’s policy at your bid and drafts the IC note.
      </p>
      <div className="mt-8 grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(0,1fr)]">
        <form onSubmit={submit} className="grid gap-6 rounded-xl bg-white p-6 shadow-card" aria-label="New IPO">
          <label
            htmlFor="rhp"
            onDragOver={(e) => {
              e.preventDefault()
              setDragging(true)
            }}
            onDragLeave={() => setDragging(false)}
            onDrop={drop}
            className={`flex cursor-pointer flex-col items-center gap-2 rounded-xl border-2 border-dashed px-6 py-8 text-center transition ${
              dragging ? 'border-saffron bg-tint/40' : file ? 'border-jade/50 bg-jade/5' : 'border-ink/20 hover:border-saffron'
            }`}
          >
            <FileUp aria-hidden className="size-7 text-saffron" />
            <span className="font-heading text-[1.1rem] text-ink">
              {file ? file.name : 'Prospectus PDF'}
            </span>
            <span className="text-xs text-slate">
              {file ? 'Drop another file to replace it' : 'Drop the red herring prospectus here, or click to choose it'}
            </span>
            <input
              id="rhp"
              type="file"
              accept="application/pdf,.pdf"
              className="sr-only"
              onChange={(e) => take(e.target.files?.[0])}
            />
          </label>

          <Field
            id="rhp-link"
            label="…or a link to it"
            hint="The server fetches it from SEBI, BSE, NSE or another allowlisted site. SEBI works best; the exchanges often refuse automated downloads."
          >
            <Input
              id="rhp-link"
              type="url"
              inputMode="url"
              placeholder="https://www.sebi.gov.in/sebi_data/attachdocs/…/….pdf"
              value={link}
              onChange={(e) => {
                setLink(e.target.value)
                if (e.target.value.trim()) setFile(null)
              }}
            />
          </Field>

          <div className="grid gap-4 sm:grid-cols-2">
            <Field id="issuer" label="Issuer name">
              <Input id="issuer" value={name} onChange={(e) => setName(e.target.value)} placeholder="Acme Widgets Limited" />
            </Field>
            <Field id="slug" label="Case ID" hint="Lowercase letters, digits and hyphens; 3 to 40 characters.">
              <Input
                id="slug"
                value={effectiveSlug}
                aria-invalid={effectiveSlug !== '' && !SLUG_RE.test(effectiveSlug) ? true : undefined}
                onChange={(e) => {
                  setSlugEdited(true)
                  setSlug(e.target.value)
                }}
              />
            </Field>
            <Field id="board" label="Board">
              <NativeSelect id="board" className="w-full" value={profile} onChange={(e) => setProfile(e.target.value as IssueProfile)}>
                <NativeSelectOption value="mainboard">Mainboard</NativeSelectOption>
                <NativeSelectOption value="sme">SME</NativeSelectOption>
              </NativeSelect>
            </Field>
            <Field id="stage" label="Stage">
              <NativeSelect id="stage" className="w-full" value={stage} onChange={(e) => setStage(e.target.value as LifecycleStage)}>
                {STAGES.map(([v, l]) => (
                  <NativeSelectOption key={v} value={v}>
                    {l}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            <Field id="asof" label="Information cut-off (IST)" hint="Sources dated after this are not admissible.">
              <Input id="asof" type="datetime-local" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
            </Field>
            <Field id="offer" label="Offer structure">
              <NativeSelect id="offer" className="w-full" value={offer} onChange={(e) => setOffer(e.target.value as OfferStructure)}>
                {OFFERS.map(([v, l]) => (
                  <NativeSelectOption key={v} value={v}>
                    {l}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            <Field
              id="industry"
              label="Bank industry"
              hint="Industry mapping is unconfirmed; the industry-limit rule will need review."
            >
              <NativeSelect id="industry" className="w-full" value={industry} onChange={(e) => setIndustry(e.target.value)}>
                <NativeSelectOption value="">Choose an industry</NativeSelectOption>
                {(industries.data?.industries ?? []).map((i) => (
                  <NativeSelectOption key={i} value={i}>
                    {i}
                  </NativeSelectOption>
                ))}
              </NativeSelect>
            </Field>
            <Field id="bid" label="Proposed bid (₹ crore)" hint="A decimal amount, such as 10 or 12.5.">
              <Input
                id="bid"
                inputMode="decimal"
                value={bid}
                aria-invalid={bid !== '' && !bidOk ? true : undefined}
                onChange={(e) => setBid(e.target.value)}
              />
            </Field>
          </div>

          <fieldset className="grid gap-2">
            <legend className="mb-1 text-sm font-medium text-ink">Model</legend>
            {providers.isLoading && <p className="text-sm text-slate">Checking which models are available…</p>}
            {list.map((p) => (
              <label
                key={p.name}
                htmlFor={`model-${p.name}`}
                className={`flex items-start gap-3 rounded-lg border px-4 py-3 ${
                  p.available ? 'cursor-pointer border-border hover:border-ink/40' : 'border-dashed border-border opacity-70'
                } ${provider === p.name ? 'border-saffron bg-tint/30' : ''}`}
              >
                <input
                  id={`model-${p.name}`}
                  type="radio"
                  name="model"
                  className="mt-1 accent-[#0E2A24]"
                  disabled={!p.available}
                  checked={provider === p.name}
                  onChange={() => setChosen(p.name)}
                  aria-label={PROVIDER_LABEL[p.name]}
                />
                <span>
                  <span className="block text-sm font-medium text-ink">{PROVIDER_LABEL[p.name]}</span>
                  <span className="block text-xs text-slate">{p.available ? PROVIDER_NOTE[p.name] : p.reason}</span>
                </span>
              </label>
            ))}
          </fieldset>

          {error && (
            <p role="alert" className="rounded-md bg-vermilion/10 px-3 py-2 text-sm text-vermilion">
              {error}
            </p>
          )}
          <div className="flex flex-wrap items-center gap-4">
            <Button type="submit" disabled={!ready} className="h-10 px-5">
              {start.isPending ? (file ? 'Uploading…' : 'Fetching the prospectus…') : 'Start the pipeline'}
            </Button>
            {available.length === 0 && !providers.isLoading && (
              <span className="text-xs text-vermilion">No model is available; start Ollama or set a Gemini key.</span>
            )}
          </div>
        </form>

        <aside className="rounded-xl bg-ink p-6 text-white shadow-card">
          <h2 className="font-heading text-[1.2rem]">What happens next</h2>
          <ol className="mt-4 grid gap-3">
            {Object.values(STAGE_LABELS).map((label, i) => (
              <li key={label} className="flex items-baseline gap-3 text-sm">
                <span className="figure w-4 shrink-0 font-heading text-saffron">{i + 1}</span>
                <span className="text-white/85">{label}</span>
              </li>
            ))}
          </ol>
          <p className="mt-6 text-xs leading-5 text-sage">
            A 500-page prospectus takes about 30 to 60 minutes with the local model. You can leave the run page;
            the run continues on the server. The bank’s synthetic policy and exposure data are attached for you.
          </p>
        </aside>
      </div>
    </Shell>
  )
}
