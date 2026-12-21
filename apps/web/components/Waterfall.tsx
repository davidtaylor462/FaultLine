"use client";
import { useEffect, useState } from "react";
import { api, type Span, type Waterfall as W } from "@/lib/api";

const COLOR: Record<string, string> = {
  queue: "#8791a5", graph: "#5aa7ff", events: "#22d3ee", retrieval: "#a78bfa", llm: "#f5a524",
  approval: "#3ddc97", exec: "#3ddc97", init: "#8791a5", other: "#8791a5",
};

export default function Waterfall({ runId }: { runId: string | null }) {
  const [w, setW] = useState<W | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => {
    if (!runId) return;
    api.waterfall(runId).then(setW, (e) => setErr(String(e.message ?? e)));
  }, [runId]);

  if (!runId) return <p className="text-sm text-mute">No investigation run yet.</p>;
  if (err) return <p className="text-sm text-red">{err}</p>;
  if (!w) return <p className="text-sm text-mute">Loading trace…</p>;
  const total = Math.max(w.total_ms, 1);
  const fmt = (ms: number) => (ms >= 1000 ? `${(ms / 1000).toFixed(2)} s` : `${ms} ms`);
  const label = (s: Span) => s.name.replaceAll("_", " ").toLowerCase().replace(/^./, (c) => c.toUpperCase());

  return (
    <div>
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-2 text-xs text-mute">
        <span>Execution waterfall · total <b className="text-ink">{fmt(w.total_ms)}</b></span>
        {w.trace_id && <span className="font-mono">trace {w.trace_id}</span>}
      </div>
      <div className="space-y-1">
        {w.spans.map((s) => {
          const left = Math.min((s.start_ms / total) * 100, 99.4);
          const width = Math.max((s.duration_ms / total) * 100, 0.4);
          const child = s.parent != null;
          return (
            <div key={s.id} className="grid grid-cols-[190px_1fr_72px] items-center gap-2 text-xs">
              <span className={`truncate ${child ? "pl-4 text-mute" : ""}`} title={s.name}>{child ? "↳ " : ""}{label(s)}</span>
              <div className="relative h-5 rounded bg-panel2">
                <div className="absolute top-0.5 h-4 rounded-sm" style={{ left: `${left}%`, width: `${Math.min(width, 100 - left)}%`, background: COLOR[s.kind] ?? COLOR.other, opacity: child ? 0.75 : 1 }}
                     title={JSON.stringify(s.attrs)} />
              </div>
              <span className="text-right font-mono text-mute">
                {fmt(s.duration_ms)}
                {s.attrs.cache_hit ? <span className="ml-1 text-green" title="semantic cache hit">⚡</span> : null}
                {s.attrs.fallback_used ? <span className="ml-1 text-amber" title="fallback model / rules">↩</span> : null}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
