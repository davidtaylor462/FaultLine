export const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
// An empty NEXT_PUBLIC_API_URL means "same origin" (web + API behind one load balancer).
export const WS_BASE = API
  ? API.replace(/^http/, "ws")
  : typeof window !== "undefined"
    ? window.location.origin.replace(/^http/, "ws")
    : "";
export const INLINE = process.env.NEXT_PUBLIC_INLINE_AGENT !== "false";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(API + path, { cache: "no-store", ...init });
  if (!r.ok) {
    let msg = r.statusText;
    try {
      const body = await r.json();
      msg = body.detail ?? msg;
    } catch {}
    throw new ApiError(r.status, typeof msg === "string" ? msg : JSON.stringify(msg));
  }
  return r.json() as Promise<T>;
}

const post = <T,>(path: string, body?: unknown, headers: Record<string, string> = {}) =>
  call<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });

// ---- types ----------------------------------------------------------------------------------
export type TopologyNode = { id: string; name: string; tier: string; team: string };
export type TopologyEdge = { source: string; target: string; protocol: string; criticality: string };
export type Topology = { nodes: TopologyNode[]; edges: TopologyEdge[] };

export type Impacted = { service_id: string; name: string; hops: number; team: string };
export type IncidentSummary = {
  id: string; title: string; status: string; severity: string; root_service: string;
  opened_at: string; run_id: string | null; run_state: string | null;
};
export type IncidentDetail = {
  id: string; title: string; status: string; severity: string; opened_at: string;
  root_service: { id: string; name: string }; blast_radius: Impacted[];
  run_id: string | null; run_state: string | null;
};

export type Citation = { event_id?: string; chunk_id?: string };
export type ToolCall = Record<string, unknown> & { tool?: string };
export type Checkpoint = {
  seq: number; step: string; reasoning_summary: string | null; confidence: number | null;
  citations: Citation[]; tool_calls: ToolCall[]; otel_span_id: string | null;
};
export type Deploy = { event_id: string; service: string; sha: string | null; message: string; occurred_at: string; diff: string | null };
export type Spike = { service: string; count: number; top_message: string; event_ids: string[] };
export type Chunk = { chunk_id: string; title: string; content: string; score: number };
export type Remediation = { action: string; service: string; bad_sha: string; rationale?: string };
export type Claim = { text: string; event_ids: string[]; chunk_ids: string[] };
export type Hypothesis = { root_cause: string; confidence: number; claims: Claim[]; remediation: Remediation | null; source?: string };
export type RunDetail = {
  run_id: string; incident_id: string; state: string; proposed_remediation: Remediation | null;
  approved_at: string | null; citation_valid: boolean | null; hypothesis: Hypothesis | null;
  evidence: { blast_radius: Impacted[]; deploys: Deploy[]; error_spikes: Spike[]; chunks: Chunk[] };
  checkpoints: Checkpoint[];
};
export type Histogram = {
  bucket_seconds: number;
  buckets: { t: string; counts: Record<string, number>; total: number }[];
  deploys: { t: string; service: string; message: string; sha: string | null }[];
};
export type LlmCall = {
  id: string; created_at: string; provider: string; model: string; latency_ms: number;
  cache_hit: boolean; fallback_used: boolean; error: string | null; run_id: string | null;
};
export type LlmMetrics = {
  calls: number; cache_hits: number; cache_hit_rate: number; fallback_count: number;
  p95_latency_ms: number | null; total_cost_usd: number; prompt_tokens: number; completion_tokens: number;
  recent: LlmCall[];
};
export type Span = {
  id: string; name: string; kind: string; parent: string | null; start_ms: number; duration_ms: number;
  attrs: Record<string, unknown>;
};
export type Waterfall = { run_id: string; trace_id: string | null; total_ms: number; spans: Span[] };
export type User = { id: string; name: string; role: string };

// ---- calls ----------------------------------------------------------------------------------
export const api = {
  topology: () => call<Topology>("/api/v1/topology"),
  incidents: () => call<IncidentSummary[]>("/api/v1/incidents"),
  incident: (id: string) => call<IncidentDetail>(`/api/v1/incidents/${id}`),
  histogram: (id: string) => call<Histogram>(`/api/v1/incidents/${id}/events?bucket_seconds=10`),
  run: (id: string) => call<RunDetail>(`/api/v1/investigations/${id}`),
  waterfall: (id: string) => call<Waterfall>(`/api/v1/investigations/${id}/waterfall`),
  users: () => call<User[]>("/api/v1/users"),
  llm: () => call<LlmMetrics>("/api/v1/observability/llm"),
  scenarios: () => call<{ name: string; title: string }[]>("/api/v1/chaos/scenarios"),
  trigger: (name: string) =>
    post<{ incident_id: string }>(`/api/v1/chaos/scenarios/${name}${INLINE ? "?inline=true" : ""}`),
  approve: (runId: string, userId: string) =>
    post<{ status: string }>(
      `/api/v1/investigations/${runId}/approve${INLINE ? "?inline=true" : ""}`,
      { user_id: userId },
      { "Idempotency-Key": crypto.randomUUID() },
    ),
  reject: (runId: string, userId: string, reason: string) =>
    post<{ status: string }>(`/api/v1/investigations/${runId}/reject`, { user_id: userId, reason }),
};
