import type { DocumentItem, Fact, Gate } from '@/lib/types'

export const passGates: Gate[] = [1, 2, 3, 4, 5].map((g) => ({ gate: g, result: 'pass', detail: `detail ${g}` }))

export const makeFact = (over: Partial<Fact> = {}): Fact => ({
  field_id: 'financial.revenue_from_operations', label: 'Revenue from operations',
  category: 'financial', period: 'FY2026', status: 'OK', value: '575.31', unit: 'INR_crore',
  basis: 'consolidated', gates: passGates, gates_passed: 5,
  citation: { document_id: 7, page_no: 330, doc_label: 'RHP', quote: 'Revenue from operations 5,753.10' },
  alternatives: [], suggested_candidate_id: null, reasons: [], stale: false,
  retrieved_at: '2026-12-09T09:00:00Z', review_state: 'extracted', override_id: null, ...over,
})

export const conflictFact = makeFact({
  field_id: 'financial.total_borrowings', label: 'Total borrowings', period: 'FY2024',
  status: 'CONFLICT', value: null, gates: [], gates_passed: 0, citation: null,
  alternatives: [
    { value: '956.26', document_id: 7, doc_label: 'RHP', page_no: 396, rank: 1, candidate_id: 41,
      quote: 'Total borrowings 956.26', highlight: [{ x0: 70, y0: 200, x1: 320, y1: 212 }] },
    { value: '963.58', document_id: 7, doc_label: 'RHP', page_no: 401, rank: 2, candidate_id: 42,
      quote: 'Total borrowings 963.58', highlight: [{ x0: 72, y0: 300, x1: 300, y1: 312 }] },
  ],
  suggested_candidate_id: 41,
  reasons: ['two candidates disagree'],
})

export const rhpDoc: DocumentItem = {
  id: 7, case_id: 1, doc_type: 'rhp', file_name: 'rhp.pdf', version_label: null, doc_date: null,
  source_owner: 'SEBI', confidentiality: 'public', sha256: 'a'.repeat(64),
  ingested_at: '2026-12-09T09:00:00Z', retrieved_at: null, source_url: null, parse_status: 'parsed',
  parse_error: null, hierarchy_rank: 1, page_count: 554, is_synthetic: false, duplicate_of: null,
  scanned_page_count: 0, masked: false,
}
