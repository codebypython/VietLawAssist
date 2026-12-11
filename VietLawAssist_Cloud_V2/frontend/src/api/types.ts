export type ThemeMode = "light" | "dark";

export interface QuotaSnapshot {
  limit: number;
  remaining: number;
  resetSeconds: number;
  updatedAt: string | null;
}

export interface ApiError extends Error {
  status?: number;
  retryAfter?: string | null;
  payload?: unknown;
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
}

export interface SymbolicAnchor {
  mode: string;
  verdict: string;
  structured_table: Array<Record<string, unknown>>;
  citations: string[];
  assumptions?: string[];
  scenarios?: Array<{
    condition: string;
    structured_table: Array<Record<string, unknown>>;
  }>;
}

export interface StreamErrorPayload {
  code: string;
  message: string;
  retryable: boolean;
}

export interface StatuteRequest {
  articleId?: string;
  articleNumber?: number;
  lawCode?: string;
  context?: string;
  label?: string;
}

export interface HighlightedEvidence {
  articleId?: string;
  articleNumber?: number;
  lawCode?: string;
  label?: string;
}

export interface StatuteArticle {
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
  [key: string]: unknown;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  query?: string;
  content?: string;
  think?: string;
  answer?: string;
  isStreaming?: boolean;
  symbolicAnchor?: SymbolicAnchor | null;
  streamError?: StreamErrorPayload | null;
  provenance?: Record<string, any> | null;
  telemetry?: Record<string, any> | null;
  feedbackSubmitted?: 1 | -1 | null;
  [key: string]: any;
}

export type HeirRelation =
  | "SPOUSE"
  | "CHILD"
  | "FATHER"
  | "MOTHER"
  | "GRANDCHILD_REPRESENTATION"
  | "OTHER_WILL_BENEFICIARY";

export type HeirStatus =
  | "ALIVE"
  | "PREDECEASED"
  | "DISINHERITED"
  | "UNWORTHY_621"
  | "DISCLAIMED_620";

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
