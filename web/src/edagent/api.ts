/** Thin client for the EDAgent API (FastAPI, see /api). */

export const API_BASE = (import.meta.env.VITE_EDAGENT_API_URL ?? '').replace(/\/$/, '');

/** A value the server will not guess at: each choice carries the filters that would then apply. */
export interface FilterChoice { label: string; filters: Filter[] }

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public choices: FilterChoice[] = []) {
    super(message);
  }
}

async function request<T>(path: string, init?: RequestInit & { timeoutMs?: number; as?: 'blob' }): Promise<T> {
  const ctrl = new AbortController();
  const abort = () => ctrl.abort();
  init?.signal?.addEventListener('abort', abort, { once: true });
  if (init?.signal?.aborted) ctrl.abort();
  const timer = setTimeout(() => ctrl.abort(), init?.timeoutMs ?? 90_000);
  try {
    const res = await fetch(`${API_BASE}${path}`, { ...init, signal: ctrl.signal });
    if (!res.ok) {
      let code = 'error';
      let message = `Request failed (HTTP ${res.status}).`;
      let choices: FilterChoice[] = [];
      try {
        const body = await res.json();
        code = body?.error?.code ?? code;
        message = body?.error?.message ?? message;
        choices = body?.error?.choices ?? choices;
      } catch (e) {
        if (ctrl.signal.aborted) throw e;
      }
      throw new ApiError(res.status, code, message, choices);
    }
    return await (init?.as === 'blob' ? res.blob() : res.json()) as T;
  } catch (e) {
    if (e instanceof ApiError) throw e;
    if (init?.signal?.aborted) throw new ApiError(0, 'cancelled', 'The request was cancelled.');
    throw new ApiError(0, (e as Error).name === 'AbortError' ? 'timeout' : 'network',
      (e as Error).name === 'AbortError' ? 'The EDAgent server took too long to respond.' : 'The EDAgent server could not be reached.');
  } finally {
    clearTimeout(timer);
    init?.signal?.removeEventListener('abort', abort);
  }
}

export type ProviderStatus = 'not_configured' | 'configured' | 'working' | 'rate_limited' | 'invalid_model'
  | 'auth_failed' | 'timeout' | 'unavailable';

export interface ProviderInfo {
  id: string; label: string; key_hint: string; server_configured: boolean;
  status?: ProviderStatus; model?: string | null; detail?: string | null; retry_after_seconds?: number;
}

export interface Health {
  status: string;
  ai: {
    server_configured: boolean; byok_allowed: boolean; server_providers: string[];
    verified_providers?: string[];
    default_provider?: string; default_models?: Record<string, string>;
    providers: ProviderInfo[];
  };
  limits: { max_upload_mb: number; max_rows: number; max_columns: number; session_ttl_minutes: number; supported_extensions: string[] };
}

export interface ColumnInfo {
  name: string;
  dtype: string;
  kind: 'numeric' | 'categorical' | 'datetime' | 'boolean' | 'text' | 'identifier';
  role?: ColumnInfo['kind'] | 'entity';
  role_source?: 'inferred' | 'user';
  role_reason?: string;
  derived_from?: { operation: string; parts: string[] }; // calculated from other columns
  missing: number;
  missing_percent: number;
  unique: number;
  stats?: Record<string, number | string | null>;
  top_values?: { value: unknown; count: number }[];
  sample?: unknown[];
}

export interface Overview {
  rows: number;
  columns: number;
  memory_mb: number;
  memory_bytes?: number;
  duplicate_rows: number;
  complete_rows: number;
  missing_cells: number;
  column_info: ColumnInfo[];
  warnings: { column: string | null; kind: string; severity: 'info' | 'warning'; message: string }[];
  kinds: Record<string, string[]>;
}

export interface Figure {
  data: Plotly.Data[];
  layout: Partial<Plotly.Layout>;
}

export interface Filter { column: string; op: string; value?: unknown; exact?: boolean }

/** The global filters in force, and the rows they leave. */
export interface Scope { description: string; rows: number; total_rows: number }
export interface ActiveScope extends Scope { filters: Filter[]; mode: 'all' | 'any'; notes: string[] }

export interface ResultBody {
  table_role?: 'plotted' | 'summary';
  scope?: Scope; // global filters it was computed under
  kind: 'chart' | 'analysis';
  title: string;
  figure?: Figure;
  table?: { columns: string[]; rows: Record<string, unknown>[] };
  facts?: Record<string, unknown>;
  notes?: string[];
  rows_used?: number;
  rows_total?: number;
  operation?: string;
  params?: Record<string, unknown>;
  spec?: Record<string, unknown>;
  evidence?: Record<string, unknown>;
  resolution?: Resolution;
  column_roles?: Record<string, ColumnInfo['role']>;
}

/** How the server read a typed value; the same for row search and chat results. */
export interface Resolution {
  query: string;
  status: 'matched' | 'ambiguous' | 'suggestions' | 'unmatched';
  method: string;
  candidates: string[];
  matched_rows: number;
  value?: string;  // the single label an entity match settled on
  labels?: number; // distinct labels matched, when more than are listed
}

export interface ChartResult extends ResultBody {
  id: string;
  created: string;
  schema_version?: number; // column roles it was computed under
  global_filters?: boolean;
  retained_result_ids?: string[];
}

export interface ChatRecord {
  id?: string;
  kind: 'chat';
  type: 'answer' | 'clarify' | 'decline' | 'error' | 'note';
  question: string;
  message?: string;
  options?: string[];
  clarification_id?: string;
  retained_result_ids?: string[];
  schema_version?: number;
  result?: ResultBody;
  more_results?: ResultBody[]; // further steps of a multi-step answer
  interpretation?: string; // optional AI reading, shown beside the computed findings
  interpreter?: { provider: string; model: string };
  explanation?: string;
  explanation_source?: 'ai' | 'template';
  plan?: Record<string, unknown>;
  template?: Record<string, unknown>; // the plan as written, when later steps depend on earlier ones
  withheld_numbers?: string[];
  provider?: string;
  model?: string | null;
  provider_notes?: string[];
}

export interface ModelCheck { provider: string; model: string; auto: boolean; models: string[]; failures: { model: string; reason: string }[] }

export interface LlmChoice { provider: string; key?: string; model?: string }

const llmHeaders = (c?: LlmChoice): Record<string, string> => c ? {
  'X-LLM-Provider': c.provider,
  ...(c.key ? { 'X-LLM-Api-Key': c.key } : {}),
  ...(c.model ? { 'X-LLM-Model': c.model } : {}),
} : {};

export type SessionResult = ChartResult | (ChatRecord & { id: string; created: string });

/** Results are changed from their latest state: a slow request must not overwrite a newer list. */
export type ResultsChange = (change: (current: SessionResult[]) => SessionResult[]) => void;

/** Where a catalogue dataset came from; sessions, saved copies and reports carry it. */
export interface DatasetSource {
  id: string; title: string; version: string; delivery: 'bundled' | 'downloaded';
  description: string; variant: string; licence: string; licence_url: string; page: string | null; citation: string;
  column_notes?: Record<string, string>; questions: string[];
}

export interface LibraryDataset extends DatasetSource {
  category: string; rows: number; columns: number; bytes: number;
  preview: { columns: string[]; rows: string[][] };
}

export interface SessionPayload {
  session_id: string;
  filename: string;
  format: string;
  details: Record<string, unknown>;
  notes: string[];
  overview: Overview;
  expires_at: string;
  ttl_minutes: number;
  schema_version?: number;
  date_formats?: Record<string, string>;
  suggestions?: string[];
  highlights?: string[];
  scope?: ActiveScope | null;
  source?: DatasetSource | null;
  warning?: string | null;
  results: SessionResult[];
}

export type ReportDepth = 'quick' | 'detailed';
export type ExportKind = 'report.html' | 'results.json' | 'bundle.zip';

export const api = {
  health: (options?: { timeoutMs?: number; signal?: AbortSignal }) =>
    request<Health>('/api/health', { timeoutMs: options?.timeoutMs ?? 95_000, signal: options?.signal }),
  upload: (file: File, sheet?: string) => {
    const fd = new FormData();
    fd.append('file', file);
    if (sheet) fd.append('sheet', sheet);
    // Reading a large file is slow on the free server: in simulation a workbook near the size limit took five minutes.
    return request<SessionPayload>('/api/sessions', { method: 'POST', body: fd, timeoutMs: 360_000 });
  },
  library: () => request<{ datasets: LibraryDataset[] }>('/api/library'),
  /** The server loads the chosen catalogue dataset; a saved copy also names the version it was made from. */
  openDataset: (id: string, version?: string) => request<SessionPayload>(`/api/library/${encodeURIComponent(id)}/sessions`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ version }), timeoutMs: 120_000,
  }),
  session: (sid: string) => request<SessionPayload>(`/api/sessions/${encodeURIComponent(sid)}`),
  roles: (sid: string, roles: Record<string, string>, dateFormats?: Record<string, string>) =>
    request<SessionPayload>(`/api/sessions/${encodeURIComponent(sid)}/roles`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ roles, date_formats: dateFormats }),
    }),
  recompute: (sid: string, rid: string) => request<SessionResult>(
    `/api/sessions/${encodeURIComponent(sid)}/results/${encodeURIComponent(rid)}/recompute`, { method: 'POST', timeoutMs: 120_000 }),
  filters: (sid: string, filters: Filter[], mode: 'all' | 'any') => request<SessionPayload>(`/api/sessions/${encodeURIComponent(sid)}/filters`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ filters, mode }),
  }),
  restore: (sid: string, recipe: object) => request<SessionPayload & { skipped: string[] }>(`/api/sessions/${encodeURIComponent(sid)}/restore`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(recipe), timeoutMs: 120_000,
  }),
  remove: (sid: string) => request<{ deleted: boolean }>(`/api/sessions/${encodeURIComponent(sid)}`, { method: 'DELETE' }),
  rows: (sid: string, offset: number, limit: number, search?: { column: string; value: string; match: string }) =>
    request<{ total: number; rows_searched: number; columns: string[]; rows: Record<string, unknown>[]; offset: number; resolution?: Resolution; source_rows?: number[] }>(
      `/api/sessions/${encodeURIComponent(sid)}/rows${search ? '/search' : ''}?offset=${offset}&limit=${limit}`,
      search ? { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(search) } : undefined,
    ),
  chart: (sid: string, spec: Record<string, unknown>) =>
    request<ChartResult>(`/api/sessions/${encodeURIComponent(sid)}/charts`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(spec),
    }),
  deleteResult: (sid: string, rid: string) =>
    request<{ deleted: boolean }>(`/api/sessions/${encodeURIComponent(sid)}/results/${rid}`, { method: 'DELETE' }),
  models: (c: LlmChoice, signal?: AbortSignal) =>
    request<ModelCheck>('/api/models', { method: 'POST', headers: llmHeaders(c), timeoutMs: 25_000, signal }),
  chat: (sid: string, question: string, llm?: LlmChoice, options?: {
    signal?: AbortSignal; allowAi?: boolean; interpret?: boolean; clarificationId?: string; choice?: number; reset?: boolean;
  }) =>
    request<ChatRecord & { id?: string }>(`/api/sessions/${encodeURIComponent(sid)}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', ...llmHeaders(llm) },
      signal: options?.signal,
      body: JSON.stringify({
        question, allow_ai: options?.allowAi, interpret: options?.interpret,
        clarification_id: options?.clarificationId, choice: options?.choice, reset: options?.reset,
      }),
      timeoutMs: 120_000,
    }),
  exportFile: (sid: string, kind: ExportKind) =>
    request<Blob>(`/api/sessions/${encodeURIComponent(sid)}/export/${kind}`, { as: 'blob', timeoutMs: 120_000 }),
  report: (sid: string, depth: ReportDepth, objective?: string) => request<Blob>(`/api/sessions/${encodeURIComponent(sid)}/report`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ depth, objective }), as: 'blob', timeoutMs: 120_000,
  }),
};
