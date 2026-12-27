export type ClauseNumber = number | string;

export interface ApiError extends Error {
  status?: number;
  code?: string;
  retryAfter?: string | null;
  payload?: unknown;
}

export interface Features {
  session_status?: boolean;
  request_replay?: boolean;
  chat_recovery?: boolean;
  inheritance_follow_up?: boolean;
  feedback?: boolean;
  account_history?: boolean;
  reader_sync?: boolean;
  admin_portal?: boolean;
}

export interface ModelAvailability {
  status?: string;
  file_name?: string;
  file_exists?: boolean;
}

export interface ModelStatusResponse {
  active_model?: string;
  active_port?: number;
  endpoint?: string;
  is_server_online?: boolean;
  served_models?: string[];
  available_models?: Record<string, ModelAvailability>;
  detail?: string;
  deployment_tier?: string;
  corpus_sha256?: string;
  temperature_policy?: {
    exam_modes: number;
    FREE_CHAT: number;
  };
  [key: string]: unknown;
}

export interface HealthReadyResponse {
  ready: boolean;
  corpus_db: {
    ok: boolean;
    mode: string;
    corpus_sha256: string;
  };
  sessions_db: {
    ok: boolean;
    journal_mode: string;
  };
  cloud_llm: {
    ready: boolean;
    endpoint: string;
    model: string;
    served_models?: string[];
    detail: string;
  };
  corpus_stats?: {
    articles: number;
    codes: number;
    textbook_chunks: number;
  } | null;
  gpu_workers?: Record<string, { state?: string; status?: string; detail?: string; [key: string]: unknown }> | null;
}

export type CaseAction = "auto" | "continue" | "new";

export interface CompareCitation {
  label: string;
  verified: boolean;
  article_id?: string | null;
}

export interface CompareSide {
  model_key: string;
  model_name: string;
  model_label: string;
  prompt_format?: string;
  mode: string;
  status: string;
  symbolic_status: string;
  repaired: boolean;
  answer: string;
  error_detail?: string;
  latency_ms: number;
  verified_citations_count: number;
  total_citations_count: number;
  unverified_citations: string[];
  citations: CompareCitation[];
}

export interface CompareResult {
  query: string;
  mode: string;
  results?: CompareSide[];
  left_7b: CompareSide;
  right_14b: CompareSide;
}

export interface CompareBranchStub {
  model_key: string;
  model_label: string;
  prompt_format?: string;
}

export interface CompareProgress {
  query: string;
  mode: string;
  branches: CompareBranchStub[];
  retrievalDone: boolean;
  evidenceCount?: number;
  sides: Record<string, CompareSide>;
  done: boolean;
  error?: string;
}

export interface ModelProfileConfig {
  prompt_format: "vietlaw_barem" | "xml_context_4part" | "custom_system" | "raw";
  custom_system_prompt: string;
  use_rag: boolean;
  rag_top_k: number;
  rag_max_context_chars: number;
  max_history_turns: number;
  max_tokens: number;
  temperature_override: number | null;
  slot_extractor: "self" | "shared_primary" | "regex_only" | "disabled";
  use_symbolic_override: boolean;
  enable_guided_repair: boolean;
  enable_citation_sanitize: boolean;
  abstain_on_missing_rag: boolean;
  think_open_tag: string | null;
  think_close_tag: string | null;
}

export interface CatalogModel {
  id: string;
  label: string;
  author?: string;
  base_model?: string;
  is_custom: boolean;
  visibility: string;
  credit_cost: number;
  prompt_format?: string;
}

export interface RegisteredModelSpec {
  id: string;
  label: string;
  author: string;
  owner_username?: string;
  base_model: string;
  transport: "openai_http" | "modal_worker";
  base_url: string;
  served_model_name: string;
  has_api_key?: boolean;
  api_key?: string;
  clear_api_key?: boolean;
  visibility: "pro_admin" | "admin_only" | "all";
  enabled: boolean;
  credit_cost: number;
  profile: ModelProfileConfig;
  notes: string;
}
export interface SymbolicAnchor {
  status?: string;
  mode?: string;
  verdict?: string;
  structured_table?: Record<string, unknown>[];
  arithmetic_steps?: string[];
  state_escheat_622_vnd?: number;
  assumptions?: string[];
  citations?: string[];
  scenarios?: { condition: string; structured_table: Record<string, unknown>[] }[];
}
export interface CourseSource {
  source_url?: string;
  license?: string;
  page?: number;
  page_verified?: boolean;
  author?: string;
  edition?: string;
}
export interface Hit extends CourseSource {
  as_of?: string;
  clause_number?: ClauseNumber;
  book?: import("../context/textbook").BookCitation;
  fixture?: boolean;
  effective_date?: string;
  document_number?: string;
  as_of_status?: string;
  applicability_note?: string;
  is_active?: number | boolean;
  verification_source?: string;
  verification_status?: string;
  source_doc?: string;
  doc_id?: string;
  doc_type?: string;
  article_id?: string;
  law_code?: string;
  law_name?: string;
  article_number?: number;
  chapter?: string;
  title?: string;
  content?: string;
  deprecation_warning?: string;
}
export interface ModelUse {
  model_attempted?: boolean;
  model_fallback?: boolean;
  model_fallback_reason?: "unavailable" | "timeout" | "incomplete" | "empty" | "rejected" | null;
}
export interface ChatProgress {
  stage: string;
  message: string;
  elapsed_ms?: number;
  request_id?: string;
}
export interface InterpretedFact {
  label: string;
  value: boolean | number | string | null;
  status?: string;
  fromPrevious?: boolean;
}
export interface ChatInterpretation {
  mode?: string;
  intent?: string;
  summary?: string;
  facts?: InterpretedFact[];
  assumptions?: string[];
  sub_questions?: string[];
}
export interface EvidenceCoverage {
  packed?: number;
  total?: number;
  required?: number;
  available?: number;
  missing?: string[];
}
export interface ChatMetadata {
  request_id?: string;
  interpretation?: ChatInterpretation;
  evidence_coverage?: EvidenceCoverage;
  model_revision?: string;
  adapter_id?: string | null;
  stage_timings_ms?: Record<string, number>;
  repaired?: boolean;
  fallback_reason?: string;
}
export type ExamPartStatus = "answer" | "clarification" | "abstain" | "error" | "partial";

export interface ExamPart {
  label: string;
  mode: string;
  status: ExamPartStatus;
  source: string;
  source_ids: string[];
  as_of?: string;
  depends_on: string[];
  requires_results?: string[];
  /** Verified statutory snapshots associated with this part, grouped by date. */
  source_dates?: Record<string, string[]>;
  /** Half-open Unicode code point range over the original question. */
  start: number;
  end: number;
}

export interface ExamPreambleSources {
  source_ids: string[];
  as_of: string;
  as_of_until: string;
}

export interface ExamProvenance {
  preamble_sources?: ExamPreambleSources;
  version: 1;
  complete: boolean;
  parts: ExamPart[];
}

export type FollowUpMode = "none" | "why_true_false" | "what_if";

export interface QuickSummary {
  verdict: string;
  conclusion_type?: string;
  key_points: string[];
  legal_basis: string[];
}

export interface WhatIfRequest {
  session_id?: string | null;
  base_query: string;
  modified_query: string;
  mode?: string;
  as_of?: string;
  base_summary?: QuickSummary;
}

export interface WhatIfResponse {
  mode: string;
  before_summary: QuickSummary;
  after_summary: QuickSummary;
  changed: boolean;
  diff_lines: string[];
  changed_citations: string[];
  after_answer: string;
  after_provenance: Provenance;
  after_symbolic_anchor?: SymbolicAnchor | null;
}

export interface Provenance extends ModelUse, ChatMetadata {
  exam?: ExamProvenance;
  textbook298?: import("../context/textbook").BookTrace;
  warnings?: string[];
  session_id?: string;
  mode?: string;
  quick_summary?: QuickSummary;
  claim_links?: {
    source_id: string;
    source_type?: "article" | "textbook";
    quote: string;
    claim: string;
    clause_number?: ClauseNumber;
    point?: string;
  }[];
  missing_citations?: string[];
  as_of?: string;
  legal_checked_through?: string;
  legal_update_notice?: string;
  verified_parts?: {
    textbook_ids?: string[];
    source_ids?: string[];
    symbolic_calculation?: string;
  };
  statutory_hits?: Hit[];
  textbook_hits?: Hit[];
  expanded_evidence?: Hit[];
  extraction_missing_fields?: string[];
  symbolic_proof?: SymbolicAnchor;
  abstain?: { should_abstain?: boolean };
  answer_source?: string;
}
export interface Telemetry extends ModelUse, ChatMetadata {
  raw_llm_used?: boolean;
  model_queue_ms?: number;
  warnings?: string[];
  as_of?: string;
  symbolic_proof?: SymbolicAnchor;
  turn_id?: number;
  mode?: string;
  outcome?: string;
  total_ms?: number;
  answer_source?: string;
  extraction_missing_fields?: string[];
  guardrail?: {
    audit_target?: string;
    claim_entailment?: string;
    grounding_issue?: boolean | string;
    unverified?: boolean;
    citations: Citation[];
  };
  final_provenance?: Provenance;
}
export interface StreamErrorPayload {
  code: string;
  retryable: boolean;
}
export interface ChatResult {
  answer: string;
  sessionId: string;
  error?: StreamErrorPayload;
  provenance: Provenance;
  anchor?: SymbolicAnchor;
  telemetry: Telemetry;
}
export interface LegalUpdate {
  legal_checked_through?: string;
  legal_update_notice?: string;
}

export interface ArticleList extends LegalUpdate {
  items: StatuteArticle[];
  total: number;
}
export interface Unit extends CourseSource {
  chunk_id: string;
  chapter_number?: number;
  chapter_title?: string;
  section_title: string;
  content: string;
}
export interface Chapter {
  sections?: import("../context/study").Section[];
  chapter_number: number;
  chapter_title: string;
  theory_units: Unit[];
  barem_sections: Unit[];
}

export interface StatuteRequest {
  book?: import("../context/textbook").BookCitation;
  studyNote?: Hit;
  fixture?: boolean;
  returnHref?: string;
  preview?:boolean;
  conflictingVersions?: boolean;
  snapshot?: Hit;
  quote?: string;
  articleId?: string;
  clauses?: ClauseNumber[];
  articleNumber?: number;
  lawCode?: string;
  context?: string;
  point?: string;
  asOf?: string;
  label?: string;
}

export interface StatuteArticle extends LegalUpdate {
  as_of?: string;
  clause_number?: ClauseNumber;
  edition_id?: string;
  document_number?: string;
  source_url?: string;
  deprecation_warning?: string;
  is_active?: number | boolean;
  doc_type?: string;
  article_id: string;
  law_code: string;
  law_name?: string;
  article_number?: number;
  title: string;
  chapter?: string;
  effective_date?: string;
  source_doc?: string;
  verification_status?: "verified_official" | "curated_unverified" | string;
  verification_source?: string;
  section?: string;
  section_code?: string;
  is_textbook_corpus?: boolean;
  word_count?: number;
  content?: string;
  full_text?: string;
  prev_article_id?: string | null;
  prev_article_number?: number | null;
  next_article_id?: string | null;
  next_article_number?: number | null;
  [key: string]: unknown;
}

export type HeirRelation =
  "SPOUSE" | "CHILD" | "FATHER" | "MOTHER" | "GRANDCHILD_REPRESENTATION" | "OTHER_WILL_BENEFICIARY";

export type HeirStatus =
  "ALIVE" | "PREDECEASED" | "DISINHERITED" | "UNWORTHY_621" | "DISCLAIMED_620";

export interface HeirNode {
  id: string;
  name: string;
  relation: HeirRelation;
  age?: number | null;
  is_minor: boolean;
  is_incapable_of_work: boolean;
  status: HeirStatus;
  will_share_fraction?: string | null;
  will_amount_vnd?: number | null;
  children: HeirNode[];
}

export interface InheritanceCaseState {
  deceased_name: string;
  spouse_name?: string | null;
  tai_san_chung_vnd: number;
  tai_san_rieng_vnd: number;
  no_chung_vo_chong_vnd: number;
  no_rieng_vnd: number;
  chi_phi_mai_tang_vnd: number;
  has_valid_will: boolean;
  heirs: HeirNode[];
}

export interface PatchOperation {
  op: "SET_FIELD" | "UPDATE_HEIR_STATUS" | "ADD_HEIR" | "REMOVE_HEIR";
  target_id?: string | null;
  field?: string | null;
  value?: unknown;
}

export interface CriminalAgeInput {
  subject_name: string;
  age_years: number;
  offense_name: string;
  offense_article_blhs?: number | null;
  max_penalty_years?: number | null;
  severity?: "LESS_SERIOUS" | "SERIOUS" | "VERY_SERIOUS" | "EXTREMELY_SERIOUS" | null;
  is_intentional: boolean;
}

export interface FeedbackPayload {
  session_id?: string | null;
  turn_id?: number | null;
  query: string;
  mode: string;
  rating: 1 | -1;
  error_category?: string;
  correction_note?: string;
}
export interface Citation {
  article_id?: string;
  raw_text?: string;
  raw?: string;
  verified?: boolean;
  is_verified?: boolean;
  details?: string;
  clause_number?: ClauseNumber;
}
export interface Audit {
  audited_text: string;
  guardrail: {
    status?: string;
    claim_entailment?: string;
    precision?: number;
    citations?: Citation[];
    verified_citations?: string[];
    unverified_citations?: string[];
  };
}
export interface AgeReport {
  conclusion: string;
  age_str?: string;
  citation?: string;
  solution_text: string;
}
export interface PrepReport {
  expanded_abbreviations: { abbr: string; expansion: string }[];
  quantifier_polarity_flags: Record<string, unknown>;
  normalized_query: string;
  was_modified: boolean;
  detected_archetype?: string;
  sub_questions_count: number;
  sub_questions: { index: number; question: string; archetype: string }[];
}
type Allocation = {
  heir_name?: string;
  heir_id?: string;
  name?: string;
  amount_vnd?: number;
  exact_fraction?: string;
};
export interface EstateReport {
  scope?: string;
  estate_assumptions?: string[];
  solution_text: string;
  ast_latency_ms?: number;
  estate_conservation?: { is_conserved: boolean };
  v2_result?: {
    net_estate_vnd?: number;
    conservation_verified?: boolean;
    state_escheat_622_vnd?: number;
    allocations?: Allocation[];
    shares?: Allocation[];
    citations?: string[];
  };
  slots?: {
    tai_san_chung: number;
    tai_san_rieng: number;
    nghia_vu_tai_san: number;
    co_di_chuc: boolean;
  };
}
