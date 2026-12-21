"use client";
import { api } from "@/lib/api";
import { usePolled } from "@/lib/useWarRoom";

function Tile({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="rounded-lg border border-line bg-panel p-3">
      <div className="text-[11px] uppercase tracking-wide text-mute">{label}</div>
      <div className="mt-1 text-xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="text-[11px] text-mute">{hint}</div>}
    </div>
  );
}

export default function LlmMetrics() {
  const { data: m, error } = usePolled(api.llm, 5000);
  if (error) return <p role="alert" className="text-sm text-red">Could not load LLM metrics: {error}</p>;
  if (!m) return <p className="text-sm text-mute">Loading…</p>;
  const events = m.recent.filter((r) => r.fallback_used || r.error);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Tile label="LLM calls" value={String(m.calls)} />
        <Tile label="Semantic cache hit rate" value={`${(m.cache_hit_rate * 100).toFixed(0)}%`} hint={`${m.cache_hits} hits`} />
        <Tile label="Fallback events" value={String(m.fallback_count)} hint="secondary model or rules" />
        <Tile label="p95 latency" value={m.p95_latency_ms == null ? "—" : `${Math.round(m.p95_latency_ms)} ms`} />
        <Tile label="Tokens" value={(m.prompt_tokens + m.completion_tokens).toLocaleString()} hint={`${m.prompt_tokens.toLocaleString()} in / ${m.completion_tokens.toLocaleString()} out`} />
        <Tile label="Spend" value={`$${m.total_cost_usd.toFixed(4)}`} hint="needs model prices configured" />
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <section className="rounded-lg border border-line bg-panel p-3">
          <h3 className="mb-2 text-sm font-semibold">Model fallback events</h3>
          {events.length === 0 ? <p className="text-sm text-mute">None — primary model is healthy.</p> : (
            <ul className="space-y-1.5 text-xs">
              {events.map((e) => (
                <li key={e.id} className="rounded border border-line bg-panel2 p-2">
                  <span className="font-mono text-amber">{e.provider}</span> served the request
                  {e.error && <span className="block text-mute">after: {e.error}</span>}
                </li>
              ))}
            </ul>
          )}
        </section>
        <section className="rounded-lg border border-line bg-panel p-3">
          <h3 className="mb-2 text-sm font-semibold">Recent calls</h3>
          <table className="w-full text-xs">
            <thead className="text-left text-mute"><tr><th className="pb-1 font-normal">Time</th><th className="font-normal">Model</th><th className="text-right font-normal">Latency</th><th className="font-normal pl-2">Flags</th></tr></thead>
            <tbody>
              {m.recent.map((r) => (
                <tr key={r.id} className="border-t border-line">
                  <td className="py-1 text-mute">{new Date(r.created_at).toLocaleTimeString([], { hour12: false })}</td>
                  <td className="font-mono">{r.model}</td>
                  <td className="text-right tabular-nums">{r.latency_ms} ms</td>
                  <td className="pl-2">{r.cache_hit && <span className="text-green">cache</span>} {r.fallback_used && <span className="text-amber">fallback</span>}</td>
                </tr>
              ))}
              {m.recent.length === 0 && <tr><td colSpan={4} className="py-2 text-mute">No calls yet — trigger a scenario.</td></tr>}
            </tbody>
          </table>
        </section>
      </div>
    </div>
  );
}
