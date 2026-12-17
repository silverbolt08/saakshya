import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './api'
import type {
  AuditEvent,
  AuditVerify,
  CaseListItem,
  CaseSummary,
  Comment,
  CommentEntity,
  Dismissal,
  DocType,
  DocumentItem,
  DocumentMeta,
  ExceptionItem,
  Fact,
  FactDetail,
  MetricResult,
  NewIpoMeta,
  NoteJson,
  OutputVersion,
  Override,
  OverrideIn,
  PipelineRun,
  PipelineStatus,
  PolicyReport,
  ProviderStatus,
  Scorecard,
  Transition,
  VersionDiff,
} from './types'

/** Every query key in one place, so later screens can invalidate precisely. */
export const qk = {
  cases: ['cases'] as const,
  summary: (slug: string) => ['cases', slug, 'summary'] as const,
  documents: (caseId: number) => ['case-id', caseId, 'documents'] as const,
  facts: (slug: string) => ['cases', slug, 'facts'] as const,
  fact: (slug: string, fieldId: string, period: string | null) =>
    ['cases', slug, 'facts', fieldId, period] as const,
  // Under the facts prefix, so invalidating the facts after a review action refreshes it too.
  conflicts: (slug: string) => ['cases', slug, 'facts', { status: 'CONFLICT' }] as const,
  metrics: (slug: string) => ['cases', slug, 'metrics'] as const,
  policy: (slug: string) => ['cases', slug, 'policy'] as const,
  comments: (slug: string, entityType: string, entityId: string) =>
    ['cases', slug, 'comments', entityType, entityId] as const,
  outputs: (slug: string) => ['cases', slug, 'outputs'] as const,
  note: (slug: string, version: number) => ['cases', slug, 'outputs', version, 'note'] as const,
  transitions: (slug: string, version: number) =>
    ['cases', slug, 'outputs', version, 'transitions'] as const,
  diff: (slug: string, from: number, to: number) => ['cases', slug, 'diff', from, to] as const,
  exceptions: (slug: string) => ['cases', slug, 'exceptions'] as const,
  audit: (slug: string, offset: number, limit: number) => ['cases', slug, 'audit', offset, limit] as const,
  scorecard: ['eval', 'scorecard'] as const,
  pipeline: {
    providers: ['pipeline', 'providers'] as const,
    industries: ['pipeline', 'industries'] as const,
    run: (jobId: number) => ['pipeline', 'runs', jobId] as const,
  },
}

const casePath = (slug: string) => `/cases/${encodeURIComponent(slug)}`

export function factPath(slug: string, fieldId: string, period: string | null): string {
  const base = `/cases/${encodeURIComponent(slug)}/facts/${encodeURIComponent(fieldId)}`
  return period === null ? base : `${base}?period=${encodeURIComponent(period)}`
}

export const useCases = () =>
  useQuery({ queryKey: qk.cases, queryFn: () => apiFetch<CaseListItem[]>('/cases') })

export const useCaseSummary = (slug: string) =>
  useQuery({
    queryKey: qk.summary(slug),
    queryFn: () => apiFetch<CaseSummary>(`/cases/${encodeURIComponent(slug)}/summary`),
  })

export const useDocuments = (caseId: number) =>
  useQuery({
    queryKey: qk.documents(caseId),
    queryFn: () => apiFetch<DocumentItem[]>(`/cases/${caseId}/documents`),
    enabled: caseId > 0,
  })

export const useFacts = (slug: string) =>
  useQuery({
    queryKey: qk.facts(slug),
    queryFn: () => apiFetch<Fact[]>(`/cases/${encodeURIComponent(slug)}/facts`),
  })

export const useFact = (slug: string, fieldId: string | null, period: string | null) =>
  useQuery({
    queryKey: qk.fact(slug, fieldId ?? '', period),
    queryFn: () => apiFetch<FactDetail>(factPath(slug, fieldId as string, period)),
    enabled: fieldId !== null,
    // Keep showing the previous fact while the next loads, so the source pane (and the
    // parsed PDF inside it) stays mounted when moving between rows.
    placeholderData: keepPreviousData,
  })

/** POST /cases/{case_id}/documents: multipart with the file and a JSON `meta` field. */
export function useUploadDocument(caseId: number) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ file, meta }: { file: File; meta: DocumentMeta }) => {
      const form = new FormData()
      form.append('file', file)
      form.append('meta', JSON.stringify(meta))
      return apiFetch<DocumentItem>(`/cases/${caseId}/documents`, { method: 'POST', body: form })
    },
    onSuccess: () => client.invalidateQueries({ queryKey: qk.documents(caseId) }),
  })
}

export const useConflicts = (slug: string) =>
  useQuery({
    queryKey: qk.conflicts(slug),
    queryFn: () => apiFetch<Fact[]>(`${casePath(slug)}/facts?status=CONFLICT`),
  })

export const useMetrics = (slug: string) =>
  useQuery({
    queryKey: qk.metrics(slug),
    queryFn: () => apiFetch<MetricResult[]>(`${casePath(slug)}/metrics`),
  })

export const usePolicy = (slug: string) =>
  useQuery({
    queryKey: qk.policy(slug),
    queryFn: () => apiFetch<PolicyReport>(`${casePath(slug)}/policy`),
  })

/** POST /cases/{slug}/overrides. The override applies at the next analysis; the facts and the
 * summary are refetched so the review state shows at once. */
export function useCreateOverride(slug: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: OverrideIn) =>
      apiFetch<Override>(`${casePath(slug)}/overrides`, { method: 'POST', body: JSON.stringify(body) }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: qk.facts(slug) }),
        client.invalidateQueries({ queryKey: qk.summary(slug) }),
      ]),
  })
}

export function commentsPath(slug: string, entityType: string, entityId: string): string {
  const q = new URLSearchParams({ entity_type: entityType, entity_id: entityId })
  return `${casePath(slug)}/comments?${q.toString()}`
}

export const useComments = (slug: string, entityType: CommentEntity, entityId: string) =>
  useQuery({
    queryKey: qk.comments(slug, entityType, entityId),
    queryFn: () => apiFetch<Comment[]>(commentsPath(slug, entityType, entityId)),
  })

export function useAddComment(slug: string, entityType: CommentEntity, entityId: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ body, period }: { body: string; period: string | null }) =>
      apiFetch<Comment>(`${casePath(slug)}/comments`, {
        method: 'POST',
        body: JSON.stringify({ entity_type: entityType, entity_id: entityId, period, body }),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.comments(slug, entityType, entityId) }),
  })
}

/** POST /cases/{slug}/what-if with the bid as a decimal string. Nothing is stored but an audit
 * event, so no saved query is invalidated. */
export function useWhatIf(slug: string) {
  return useMutation({
    mutationFn: (bid: string) =>
      apiFetch<PolicyReport>(`${casePath(slug)}/what-if`, {
        method: 'POST',
        body: JSON.stringify({ bid_amount: bid }),
      }),
  })
}

// --- outputs (Task 10) ------------------------------------------------------------------------

export const useOutputs = (slug: string) =>
  useQuery({
    queryKey: qk.outputs(slug),
    queryFn: () => apiFetch<OutputVersion[]>(`${casePath(slug)}/outputs`),
  })

/** The latest output version of a case, or null when nothing has been rendered. */
export function latestVersion(outputs: OutputVersion[] | undefined): OutputVersion | null {
  if (!outputs || outputs.length === 0) return null
  return outputs.reduce((a, b) => (b.version > a.version ? b : a))
}

export const useNote = (slug: string, version: number | null) =>
  useQuery({
    queryKey: qk.note(slug, version ?? 0),
    queryFn: () => apiFetch<NoteJson>(`${casePath(slug)}/outputs/${version}/note`),
    enabled: version !== null,
  })

export const useTransitions = (slug: string, version: number | null) =>
  useQuery({
    queryKey: qk.transitions(slug, version ?? 0),
    queryFn: () => apiFetch<Transition[]>(`${casePath(slug)}/outputs/${version}/transitions`),
    enabled: version !== null,
  })

export const useDiff = (slug: string, pair: { from: number; to: number } | null) =>
  useQuery({
    queryKey: qk.diff(slug, pair?.from ?? 0, pair?.to ?? 0),
    queryFn: () =>
      apiFetch<VersionDiff>(`${casePath(slug)}/diff?from=${pair?.from}&to=${pair?.to}`),
    enabled: pair !== null,
  })

/** After a new version or a state change: the version list, the case header (latest version
 * and state) and the summary all change. */
function refreshOutputs(client: ReturnType<typeof useQueryClient>, slug: string) {
  return Promise.all([
    client.invalidateQueries({ queryKey: qk.outputs(slug) }),
    client.invalidateQueries({ queryKey: qk.cases, exact: true }),
    client.invalidateQueries({ queryKey: qk.summary(slug) }),
  ])
}

/** POST /cases/{slug}/regenerate: a new analysis and a new output version. Everything the
 * analysis feeds (facts, metrics, policy, exceptions) is refetched. */
export function useRegenerate(slug: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (bid: string | null) =>
      apiFetch<{ version: number; analysis_id: string }>(`${casePath(slug)}/regenerate`, {
        method: 'POST',
        body: JSON.stringify(bid === null ? {} : { bid_amount: bid }),
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: ['cases'] }),
  })
}

export type TransitionAction = 'submit' | 'return' | 'approve'

export function useTransition(slug: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ version, action, reason }: { version: number; action: TransitionAction; reason?: string }) =>
      apiFetch<Transition>(`${casePath(slug)}/outputs/${version}/transitions`, {
        method: 'POST',
        body: JSON.stringify(reason === undefined ? { action } : { action, reason }),
      }),
    onSuccess: (t) =>
      Promise.all([
        refreshOutputs(client, slug),
        client.invalidateQueries({ queryKey: qk.transitions(slug, t.version) }),
      ]),
  })
}

// --- exceptions, audit, eval (Task 10) --------------------------------------------------------

export const useExceptions = (slug: string) =>
  useQuery({
    queryKey: qk.exceptions(slug),
    queryFn: () => apiFetch<ExceptionItem[]>(`${casePath(slug)}/exceptions`),
  })

export function useDismissExceptions(slug: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ ids, reason }: { ids: number[]; reason: string }) =>
      apiFetch<Dismissal[]>(`${casePath(slug)}/exceptions/dismiss`, {
        method: 'POST',
        body: JSON.stringify({ exception_ids: ids, reason }),
      }),
    onSuccess: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: qk.exceptions(slug) }),
        client.invalidateQueries({ queryKey: qk.summary(slug) }),
      ]),
  })
}

export const useAudit = (slug: string, offset: number, limit: number) =>
  useQuery({
    queryKey: qk.audit(slug, offset, limit),
    queryFn: () => apiFetch<AuditEvent[]>(`${casePath(slug)}/audit?limit=${limit}&offset=${offset}`),
    placeholderData: keepPreviousData,
  })

/** GET /cases/{slug}/audit/verify, run on demand (a button), so a mutation. */
export function useAuditVerify(slug: string) {
  return useMutation({
    mutationFn: () => apiFetch<AuditVerify>(`${casePath(slug)}/audit/verify`),
  })
}

export const useScorecard = () =>
  useQuery({ queryKey: qk.scorecard, queryFn: () => apiFetch<Scorecard>('/eval/scorecard') })

// --- New IPO pipeline ---------------------------------------------------------------------------

export const useProviders = () =>
  useQuery({ queryKey: qk.pipeline.providers, queryFn: () => apiFetch<ProviderStatus[]>('/pipeline/providers') })

export const useBankIndustries = () =>
  useQuery({
    queryKey: qk.pipeline.industries,
    queryFn: () => apiFetch<{ industries: string[] }>('/pipeline/bank-industries'),
  })

/** POST /pipeline/runs: the prospectus (a file, or a link the server fetches) and the request. */
export function useStartRun() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: ({ file, url, meta }: { file?: File; url?: string; meta: NewIpoMeta }) => {
      const form = new FormData()
      if (file) form.append('rhp', file)
      if (url) form.append('rhp_url', url)
      form.append('meta', JSON.stringify(meta))
      return apiFetch<{ job_id: number; slug: string }>('/pipeline/runs', { method: 'POST', body: form })
    },
    onSuccess: () => client.invalidateQueries({ queryKey: qk.cases }),
  })
}

const ACTIVE: PipelineStatus[] = ['queued', 'running']

/** A run, polled every 2 s while it is queued or running. */
export const usePipelineRun = (jobId: number) =>
  useQuery({
    queryKey: qk.pipeline.run(jobId),
    queryFn: () => apiFetch<PipelineRun>(`/pipeline/runs/${jobId}`),
    refetchInterval: (q) => (q.state.data && !ACTIVE.includes(q.state.data.status) ? false : 2000),
  })

function useRunAction(jobId: number, action: 'cancel' | 'retry') {
  const client = useQueryClient()
  return useMutation({
    mutationFn: () => apiFetch<PipelineRun>(`/pipeline/runs/${jobId}/${action}`, { method: 'POST' }),
    onSuccess: (run) => {
      client.setQueryData(qk.pipeline.run(jobId), run)
      client.invalidateQueries({ queryKey: qk.cases })
    },
  })
}

export const useCancelRun = (jobId: number) => useRunAction(jobId, 'cancel')
export const useRetryRun = (jobId: number) => useRunAction(jobId, 'retry')

/** POST /cases/{id}/documents/fetch: the server fetches a public PDF from an allowlisted host. */
export interface FetchDocumentIn {
  url: string
  doc_type: DocType
  source_owner: string
  doc_date: string | null
  version_label: string | null
}

export function useFetchDocument(caseId: number) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: FetchDocumentIn) =>
      apiFetch<DocumentItem>(`/cases/${caseId}/documents/fetch`, { method: 'POST', body: JSON.stringify(body) }),
    onSuccess: () => client.invalidateQueries({ queryKey: qk.documents(caseId) }),
  })
}
