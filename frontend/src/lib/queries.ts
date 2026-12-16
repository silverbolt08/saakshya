import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { apiFetch } from './api'
import type {
  CaseListItem,
  CaseSummary,
  DocumentItem,
  DocumentMeta,
  Fact,
  FactDetail,
} from './types'

/** Every query key in one place, so later screens can invalidate precisely. */
export const qk = {
  cases: ['cases'] as const,
  summary: (slug: string) => ['cases', slug, 'summary'] as const,
  documents: (caseId: number) => ['case-id', caseId, 'documents'] as const,
  facts: (slug: string) => ['cases', slug, 'facts'] as const,
  fact: (slug: string, fieldId: string, period: string | null) =>
    ['cases', slug, 'facts', fieldId, period] as const,
}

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
