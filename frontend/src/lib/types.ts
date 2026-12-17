// TypeScript mirrors of the backend JSON (backend/saakshya/api/*). Every amount, metric result
// and percentage is a decimal STRING as the server sends it; the client never parses numbers.
// Integers here are ids, page numbers, versions and counts only.

export type Role = 'analyst' | 'reviewer' | 'approver' | 'viewer'
export type Clearance = 'internal' | 'dcm_only'
export type Permission = 'read' | 'run' | 'comment' | 'review' | 'submit' | 'approve'

/** GET /auth/me, and `user` in the POST /auth/login response. */
export interface User {
  username: string
  display_name: string
  role: Role
  clearance: Clearance
}

export interface LoginResponse {
  access_token: string
  token_type: 'bearer'
  user: User
}

export type IssueProfile = 'mainboard' | 'sme'
export type LifecycleStage = 'pre_anchor' | 'post_anchor' | 'bidding' | 'post_listing'
export type OutputState = 'draft' | 'in_review' | 'approved' | 'changes_requested'
export type Conclusion = 'CLEAR' | 'BREACH' | 'BLOCKED'

/** One item of GET /cases. */
export interface CaseListItem {
  id: number
  slug: string
  issuer_name: string
  issue_profile: IssueProfile
  lifecycle_stage: LifecycleStage
  as_of: string
  latest_analysis_id: string | null
  conclusion: Conclusion | null
  provisional: boolean | null
  latest_version: number | null
  latest_state: OutputState | null
  /** The latest New IPO pipeline run for this case, if it was made from the browser. */
  pipeline?: CasePipelineState | null
}

export type PipelineStatus = 'queued' | 'running' | 'succeeded' | 'failed' | 'cancelled' | 'interrupted'

export interface CasePipelineState {
  job_id: number
  status: PipelineStatus
  failed_stage: string | null
}

/** GET /cases/{slug}/summary. */
export interface CaseSummary {
  id: number
  slug: string
  issuer_name: string
  issue_profile: IssueProfile
  lifecycle_stage: LifecycleStage
  as_of: string
  created_at: string
  documents: Record<string, number>
  facts: Record<string, number>
  metrics: Record<string, number>
  exceptions: {
    by_category: Record<string, Record<string, number>>
    open_hard_blocks: number
  }
  pipeline: Record<
    'extraction_run_finished' | 'analysis_finished' | 'output_rendered',
    { id: number; ts: string } | null
  >
}

// --- documents --------------------------------------------------------------------------------

export type DocType =
  | 'rhp'
  | 'exchange_filing'
  | 'price_band_ad'
  | 'rating_rationale'
  | 'anchor_filing'
  | 'investment_policy'
  | 'cme_summary'
  | 'market_snapshot'
  | 'previous_note'
  | 'template'

export type Confidentiality = 'public' | 'internal' | 'confidential'
export type ParseStatus = 'pending' | 'parsing' | 'parsed' | 'failed'

/** One item of GET /cases/{case_id}/documents. A masked row has no `sha256` or `source_url`. */
export interface DocumentItem {
  id: number
  case_id: number
  doc_type: DocType
  file_name: string
  version_label: string | null
  doc_date: string | null
  source_owner: string
  confidentiality: Confidentiality
  sha256?: string
  ingested_at: string
  retrieved_at: string | null
  source_url?: string | null
  parse_status: ParseStatus
  parse_error: string | null
  hierarchy_rank: number | null
  page_count: number | null
  is_synthetic: boolean
  duplicate_of: number | null
  scanned_page_count: number
  masked: boolean
}

/** The JSON `meta` form field of POST /cases/{case_id}/documents (DocumentMeta). */
export interface DocumentMeta {
  doc_type: DocType
  source_owner: string
  confidentiality: Confidentiality
  version_label?: string | null
  doc_date?: string | null
  retrieved_at?: string | null
  source_url?: string | null
  is_synthetic?: boolean
}

// --- facts ------------------------------------------------------------------------------------

export type FactStatus = 'OK' | 'REVIEW' | 'MISSING' | 'CONFLICT' | 'INADMISSIBLE' | 'NOT_APPLICABLE'
export type ReviewState = 'extracted' | 'verified' | 'corrected' | 'rejected' | 'conflict_resolved'
export type Unit =
  | 'INR_crore'
  | 'INR_per_share'
  | 'shares'
  | 'percent'
  | 'ratio'
  | 'count'
  | 'date'
  | 'text'

export type GateResult = 'pass' | 'fail' | 'n/a'

export interface Gate {
  gate: number
  result: GateResult
  detail: string
}

/** A highlight rectangle in PDF points, top-left origin. */
export interface Box {
  x0: number
  y0: number
  x1: number
  y1: number
}

export interface Citation {
  document_id: number
  page_no: number | null
  doc_label: string | null
  quote: string | null
}

export interface Alternative {
  value: string
  document_id: number
  /** The citation label of the document ("RHP", "Anchor filing", …). */
  doc_label: string | null
  page_no: number | null
  rank: number | null
  candidate_id: number
  quote: string | null
  highlight: Box[]
}

/** One item of GET /cases/{slug}/facts. */
export interface Fact {
  field_id: string
  label: string
  category: string
  period: string | null
  status: FactStatus
  value: string | null
  unit: Unit
  basis: string | null
  gates: Gate[]
  gates_passed: number
  citation: Citation | null
  alternatives: Alternative[]
  suggested_candidate_id: number | null
  reasons: string[]
  stale: boolean
  retrieved_at: string | null
  review_state: ReviewState
  override_id: number | null
}

export interface PageGeometry {
  width_pt: number
  height_pt: number
  printed_page_no?: string | null
}

export interface Candidate {
  id: number
  extractor: string
  value: string | null
  document_id: number
  page_no: number | null
  quote: string | null
  status: string
  gates: Gate[]
}

/** GET /cases/{slug}/facts/{field_id}?period=… */
export interface FactDetail extends Fact {
  page: PageGeometry | null
  highlight: Box[]
  candidates: Candidate[]
}

// --- metrics, policy, exceptions (Task 3) -----------------------------------------------------

export interface InputLineage {
  ref: string
  value: string | null
  status: string
  source: string | null
}

export interface CrossCheck {
  field_id: string
  computed: string
  extracted: string
  matches: boolean
  source: string | null
  note: string
  mismatch: boolean
}

export type MetricStatus = 'OK' | 'REVIEW' | 'BLOCKED' | 'MISSING_INPUT' | 'REFUSED' | 'MASKED'

export interface MetricResult {
  metric_id: string
  label: string | null
  period: string | null
  status: MetricStatus
  result: string | null
  display: string | null
  unit: Unit
  formula: string
  excel_hint: string | null
  inputs: InputLineage[]
  refusal_code: string | null
  reason: string | null
  cross_check: CrossCheck | null
}

export type RuleStatus = 'PASS' | 'FAIL' | 'MANUAL_REVIEW' | 'CONDITIONAL'

export interface RuleResult {
  rule_id: string
  title: string
  status: RuleStatus
  measure_display: string | null
  threshold: string | null
  comparator: string
  reasons: string[]
  inputs: InputLineage[]
  near_limit: boolean
  /** GET /policy only (absent in a what-if response): the rule's kind from the policy file. */
  kind?: 'check' | 'limit' | null
  /** GET /policy only: measure ÷ limit × 100 as a server decimal string for every `<=` limit
   * test, null elsewhere, the masked marker for a viewer. The browser never computes it. */
  utilisation_pct?: string | null
}

/** GET /cases/{slug}/policy. */
export interface PolicyReport {
  results: RuleResult[]
  conclusion: Conclusion
  provisional: boolean
  reasons: string[]
  interim_loss: string | null
}

export interface ExceptionItem {
  id: number
  category: string
  severity: string
  hard_block: boolean
  entity_type: string
  entity_id: string
  period: string | null
  message: string
  dismissal: {
    actor: string
    reason: string
    ts: string
    carried_from: number | null
  } | null
}

export interface AuditEvent {
  id: number
  ts: string
  actor: string
  action: string
  entity_type: string
  entity_id: string
  before: unknown
  after: unknown
  reason: string | null
  version: number | null
  prev_hash: string
  hash: string
}

export interface AuditVerify {
  ok: boolean
  checked: number
  first_bad_event_id: number | null
}

// --- review (Task 4) --------------------------------------------------------------------------

export type OverrideAction = 'verify' | 'correct' | 'reject' | 'resolve'
export type Scale = 'none' | 'lakh' | 'million' | 'crore'

/** The body of POST /cases/{slug}/overrides (OverrideIn). */
export interface OverrideIn {
  field_id: string
  period: string | null
  action: OverrideAction
  reason: string
  value?: string | null
  scale?: Scale
  candidate_id?: number | null
  document_id?: number | null
  page_no?: number | null
  quote?: string | null
}

export interface Override {
  id: number
  field_id: string
  period: string | null
  action: OverrideAction
  value: string | null
  unit: Unit | null
  scale: string
  replaced_value: string | null
  replaced_status: string | null
  chosen_candidate_id: number | null
  citation: { document_id: number; page_no: number | null; quote: string | null } | null
  reason: string
  actor: string
  based_on_analysis_id: string
  created_at: string
}

export type CommentEntity = 'field' | 'metric' | 'rule' | 'note_section' | 'exception' | 'output'

/** One item of GET /cases/{slug}/comments. A DCM-only body reads as the masked marker. */
export interface Comment {
  id: number
  entity_type: CommentEntity
  entity_id: string
  period: string | null
  body: string
  actor: string
  created_at: string
}

// --- outputs (Task 5) -------------------------------------------------------------------------

export interface OutputVersion {
  version: number
  analysis_id: string
  provider: string
  created_at: string
  state: OutputState
  files: string[]
}

export interface Transition {
  id: number
  version: number
  action: string
  from_state: OutputState
  to_state: OutputState
  actor: string
  reason: string | null
  created_at: string
}

/** `IC` lines are left blank for the Investment Committee to fill in. */
export type ProvenanceTag = 'EXTRACTED' | 'CALCULATED' | 'AI_NARRATIVE' | 'EXCEPTION' | 'IC'

export interface NoteLine {
  tag: ProvenanceTag
  label: string | null
  text: string
  citations: string[]
  /** Parallel to `citations`: [document_id, page_no] of a citation that names a page, else null. */
  refs: Array<[number, number] | null>
  /** "field:<id>@<period>" or "field:<id>" on EXTRACTED lines. */
  fact_ref: string | null
  exception: boolean
  grey: boolean
}

export interface NoteSection {
  name: string
  narrative_status: string | null
  sources: string[]
  lines: NoteLine[]
}

/** GET /cases/{slug}/outputs/{version}/note. */
export interface NoteJson {
  case_name: string
  as_of: string
  as_of_display: string
  stage: string
  analysis_id: string
  version: number
  synthetic: boolean
  banner: string | null
  header: string
  conclusion_line: string
  sections: NoteSection[]
}

export interface DiffSide<T> {
  before: T | null
  after: T | null
}

/** GET /cases/{slug}/diff?from=&to= */
export interface VersionDiff {
  case: string
  from: number
  to: number
  analyses: { before: string; after: string }
  facts: Array<
    { field_id: string; period: string | null; cause: number | null } & DiffSide<{
      status: FactStatus
      value: string | null
    }>
  >
  metrics: Array<{ metric_id: string; period: string | null } & DiffSide<string>>
  rules: Array<{ rule_id: string } & DiffSide<{ status: RuleStatus; measure: string | null }>>
  conclusion: DiffSide<{ conclusion: Conclusion; provisional: boolean }>
  exceptions: {
    added: Omit<ExceptionItem, 'id' | 'dismissal'>[]
    removed: Omit<ExceptionItem, 'id' | 'dismissal'>[]
  }
  bid: DiffSide<string>
  causes: Array<{
    id: number
    action: string
    field_id: string
    period: string | null
    actor: string
    reason: string
  }>
}

// --- eval (Task 7) ----------------------------------------------------------------------------

export interface ScoreItem {
  id: string
  rubric: string
  label: string
  value: string
  target: string
  status: 'pass' | 'fail' | 'info'
  detail: string
}

/** GET /eval/scorecard. */
export interface Scorecard {
  generated_at: string
  gold_verified: Record<string, boolean>
  cases: Record<string, { items: ScoreItem[] }>
}

/** One row of POST /cases/{slug}/exceptions/dismiss. */
export interface Dismissal {
  id: number
  exception_id: number
  actor: string
  reason: string
  carried_from: number | null
  ts: string
}

// --- New IPO pipeline (/pipeline/*) -------------------------------------------------------------

export type OfferStructure = 'fresh_only' | 'ofs_only' | 'fresh_and_ofs'
export type ProviderName = 'ollama' | 'gemini'

/** GET /pipeline/providers: which live models a run may use now. */
export interface ProviderStatus {
  name: ProviderName
  available: boolean
  reason: string | null
}

/** The `meta` JSON of POST /pipeline/runs. `bid` is a decimal string in ₹ crore. */
export interface NewIpoMeta {
  slug: string
  issuer_name: string
  issue_profile: IssueProfile
  lifecycle_stage: LifecycleStage
  as_of: string
  offer_structure: OfferStructure
  bank_industry: string
  bid: string
  provider: ProviderName
}

export type StageStatus = 'waiting' | 'running' | 'done' | 'failed' | 'cancelled'

export interface PipelineStage {
  name: string
  status: StageStatus
  started_at: string | null
  finished_at: string | null
  detail: string | null
}

/** GET /pipeline/runs/{id}. */
export interface PipelineRun {
  job_id: number
  slug: string
  issuer_name: string
  provider: ProviderName
  bid: string
  status: PipelineStatus
  stages: PipelineStage[]
  created_by: string
  created_at: string
  updated_at: string
  case_exists?: boolean
  log?: Array<{ at: string; action: string; detail: string | null }>
}
