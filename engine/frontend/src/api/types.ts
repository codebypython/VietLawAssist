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
  is_server_online?: boolean;
  available_models?: Record<string, ModelAvailability>;
  [key: string]: unknown;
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
  provenance?: Record<string, any> | null;
  telemetry?: Record<string, any> | null;
  [key: string]: any;
}
