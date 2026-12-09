// Thin fetch wrapper. All backend JSON endpoints live under /api/v1/.
const BASE = '/api/v1'

// ---- Shared types — mirror the Python JSON shapes ----

// /api/v1/sessions returns this shape per row (see api_list_sessions in app.py).
// Note: stop_reason / total_rounds are NOT in this response — they're only in
// the SessionDetail shape under `session`.
export interface SessionRow {
  id: string
  title: string
  query: string
  status: string
  created_at: string
  total_cost_usd: number
}

export interface SessionDetailSession extends SessionRow {
  // Detail view also returns these (the list view doesn't).
  stop_reason: string
  total_rounds: number
  enabled_members: string[]
  normalize_mode: string
  devils_advocate: boolean
  roles: Record<string, string>
  temperatures: Record<string, number>
  synthesis_error: string  // empty = no failure; populated when chair raised
  // Per-session overrides; null = used the global setting.
  max_rounds_override: number | null
  stagnation_threshold_override: number | null
  stagnation_patience_override: number | null
  // Empty string = use the global settings.council.vision_model.
  vision_model_override: string
}

export interface FirstOpinion {
  member_id: string
  real_model: string
  content: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
}

export interface Contribution {
  member_id: string
  label: string
  real_model: string
  position: string
  vote: 'agree' | 'disagree'
  confidence: number
  dissent_reason: string
  citations: string[]
  // Reasons FOR this position + acknowledged drawbacks of it / strengths of
  // alternatives. Optional in the schema — older sessions and parse failures
  // yield empty lists.
  pros: string[]
  cons: string[]
  free_text: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
  in_majority: boolean | null  // null: unknown (no clear majority)
}

export interface Round {
  index: number
  label_map: Record<string, string>
  contributions: Contribution[]
  // Server-computed objective majority. `majority_position` is a display
  // string drawn from one of the member positions that share the dominant
  // first-answer noun (e.g. "Rust" / "Framework Laptop 13"). `majority_clear`
  // is true only when strictly more than half the members hold it.
  majority_position: string | null
  majority_count: number
  majority_total: number
  majority_clear: boolean
}

export interface Synthesis {
  content: string
  dissent_summary: string
  chair_model: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
}

export interface SessionFile {
  filename: string
  original_name: string
  mime: string
  size_bytes: number
}

export interface PerMember {
  member_id: string
  model: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
}

export interface Clarification {
  id: number
  round_index: number
  text: string
  created_at: string
}

export interface VisionSummary {
  id: number
  source: string        // 'upload: shot.png' | 'doc.pdf · page 1'
  summary: string
  real_model: string
  tokens_in: number
  tokens_out: number
  cost_usd: number
  created_at: string
}

export interface SessionDetail {
  session: SessionDetailSession
  first_opinions: FirstOpinion[]
  rounds: Round[]
  synthesis: Synthesis | null
  session_files: SessionFile[]
  clarifications: Clarification[]
  vision_summaries: VisionSummary[]
  member_id_to_model: Record<string, string>
  per_member: PerMember[]
  total_tokens_in: number
  total_tokens_out: number
}

export interface ModelRow {
  name: string
  provider: string
  enabled: boolean
  default_in_council: boolean
  supports_vision: boolean
  has_key?: boolean  // only on /models: false when the provider's API key is missing
}

export interface CouncilSettings {
  max_rounds: number
  stagnation_threshold: number
  chair_model: string
  vision_model: string
  default_normalize_mode: 'normalize' | 'native'
  system_prompt_template: string
  daily_budget_usd: number
  monthly_budget_usd: number
}

export interface PricingRow {
  name: string
  input_per_mtok: number
  output_per_mtok: number
  // Where the price came from; null when the model has no price at all.
  source?: 'litellm' | 'manual' | 'local' | null
  updated_at?: string | null   // ISO UTC: when the source last confirmed it
  known?: boolean
}

export interface PricingStatus {
  auto_update: boolean
  last_success_at: string | null
  last_error: string | null
  unknown_models: string[]     // no price: their cost counts as $0
  unlisted_models: string[]    // automatic price the latest fetch didn't confirm
}

// As returned by /api/v1/settings under pending_candidates[]. The endpoint
// only lists status='pending' rows, so `status` is omitted server-side.
export interface MemoryCandidate {
  id: number
  session_id: string
  content: string
  created_at: string
}

export interface SettingsBody {
  models: ModelRow[]
  council: CouncilSettings
  secrets_masked: Record<string, string>
  pricing_rows: PricingRow[]
  pricing_status: PricingStatus
  memory_text: string
  pending_candidates: MemoryCandidate[]
}

export interface SpendBody {
  today_usd: number
  this_month_usd: number
  daily_budget_usd: number
  monthly_budget_usd: number
  per_model_today: Record<string, number>
  per_model_this_month: Record<string, number>
  unknown_models: string[]   // no price: costs count as $0, caps can't see them
}

export interface RunCouncilResponse {
  session_id: string
}

// ---- Internals ----

/** Non-2xx response. `message` is FastAPI's `detail` string when present. */
export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

async function toApiError(res: Response): Promise<ApiError> {
  const text = await res.text().catch(() => '')
  let detail: unknown
  try { detail = JSON.parse(text)?.detail } catch { /* not JSON — use raw text */ }
  return new ApiError(
    typeof detail === 'string' && detail ? detail : `HTTP ${res.status}: ${text || res.statusText}`,
    res.status,
  )
}

async function request<T = unknown>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(BASE + path, options)
  if (!res.ok) throw await toApiError(res)
  const ct = res.headers.get('content-type') || ''
  if (ct.includes('application/json')) return res.json() as Promise<T>
  return (await res.text()) as unknown as T
}

const json = (body: unknown): RequestInit => ({
  method: 'POST',
  headers: { 'content-type': 'application/json' },
  body: JSON.stringify(body),
})

// ---- API surface ----

export const api = {
  getRecentSessions: (q?: string) =>
    request<{ sessions: SessionRow[]; query: string }>(
      `/sessions?q=${encodeURIComponent(q || '')}`,
    ),
  getModels: () => request<{ models: ModelRow[] }>('/models'),

  runCouncil: async (formData: FormData): Promise<RunCouncilResponse> => {
    const res = await fetch(BASE + '/council/run', { method: 'POST', body: formData })
    if (!res.ok) throw await toApiError(res)
    return res.json()
  },
  stopCouncil: (sid: string) => request<{ ok: boolean }>(`/sessions/${sid}/stop`, { method: 'POST' }),
  addClarification: (sid: string, text: string) =>
    request<{ ok: boolean; id: number; round_index: number }>(
      `/sessions/${sid}/clarification`,
      json({ text }),
    ),
  deleteSession: (sid: string) => request<{ ok: boolean }>(`/sessions/${sid}`, { method: 'DELETE' }),

  getSession: (sid: string) => request<SessionDetail>(`/sessions/${sid}`),
  rerunSession: (sid: string) => request<RunCouncilResponse>(`/sessions/${sid}/rerun`, { method: 'POST' }),
  exportUrl: (sid: string) => `/api/v1/sessions/${sid}/export`,

  saveMemoryCandidate: (id: number) =>
    request<{ ok: boolean; error?: string }>(`/memory/candidates/${id}/save`, { method: 'POST' }),
  discardMemoryCandidate: (id: number) =>
    request<{ ok: boolean; error?: string }>(`/memory/candidates/${id}/discard`, { method: 'POST' }),
  getMemoryText: () => request<{ text: string }>('/memory'),
  saveMemoryText: (text: string) => request<{ ok: boolean }>('/memory', json({ memory_text: text })),
  wipeMemory: () => request<{ ok: boolean }>('/memory', { method: 'DELETE' }),

  getSettings: () => request<SettingsBody>('/settings'),
  toggleModel: (name: string) =>
    request<{ ok: boolean }>(`/settings/models/${encodeURIComponent(name)}/toggle`, { method: 'POST' }),
  toggleVision: (name: string) =>
    request<{ ok: boolean; supports_vision: boolean }>(
      `/settings/models/${encodeURIComponent(name)}/toggle-vision`, { method: 'POST' },
    ),
  addModel: (data: { name: string; provider: string; enabled?: boolean; default_in_council?: boolean; supports_vision?: boolean }) =>
    request<{ ok: boolean }>('/settings/models', json(data)),
  deleteModel: (name: string) =>
    request<{ ok: boolean }>(`/settings/models/${encodeURIComponent(name)}/delete`, { method: 'POST' }),
  saveKeys: (keys: Record<string, string>) => request<{ ok: boolean }>('/settings/keys', json(keys)),
  // `apiKey` is optional: when present, the server uses it for this test
  // instead of the persisted secret — lets the user paste-and-test without
  // clicking Save first. Pass empty/undefined to fall back to live.secrets.
  testKey: (family: string, apiKey?: string) =>
    request<{ ok: boolean; model?: string; tokens?: number; error?: string }>(
      `/settings/keys/test/${family}`,
      apiKey
        ? { method: 'POST', headers: { 'content-type': 'application/json' },
            body: JSON.stringify({ api_key: apiKey }) }
        : { method: 'POST' },
    ),
  saveCouncil: (data: CouncilSettings) => request<{ ok: boolean }>('/settings/council', json(data)),
  // Only the rows the user edited (they become manual); `reset` hands rows
  // back to the automatic price list.
  savePricing: (pricing: PricingRow[], reset: string[] = []) =>
    request<{ ok: boolean }>('/settings/pricing', json({ pricing, reset })),
  refreshPricing: () =>
    request<{ changed: string[]; pricing_status: PricingStatus }>('/settings/pricing/refresh', { method: 'POST' }),
  setPriceAutoUpdate: (enabled: boolean) =>
    request<{ ok: boolean }>('/settings/pricing/auto-update', json({ enabled })),
  getSpend: () => request<SpendBody>('/spend'),
}
