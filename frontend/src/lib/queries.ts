import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './api'
import type {
  CaseListItem,
  CaseSummary,
  Comment,
  CommentEntity,
  DocumentItem,
  DocumentMeta,
  Fact,
  FactDetail,
  MetricResult,
  Override,
  OverrideIn,
  PolicyReport,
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
