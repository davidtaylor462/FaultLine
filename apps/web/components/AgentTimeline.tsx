"use client";
import type { Checkpoint, Citation, RunDetail } from "@/lib/api";

const LABEL: Record<string, string> = {
  INIT: "Investigation started", BLAST_RADIUS: "Blast radius", CORRELATE_EVENTS: "Correlate deploys & logs",
  GRAPHRAG_RETRIEVE: "GraphRAG retrieval", SYNTHESIZE_HYPOTHESIS: "Synthesize hypothesis",
  AWAITING_APPROVAL: "Awaiting approval", EXECUTED: "Remediation executed", REJECTED: "Remediation rejected",
};
const NEXT: Record<string, string> = {
  INIT: "BLAST_RADIUS", BLAST_RADIUS: "CORRELATE_EVENTS", CORRELATE_EVENTS: "GRAPHRAG_RETRIEVE",
  GRAPHRAG_RETRIEVE: "SYNTHESIZE_HYPOTHESIS", SYNTHESIZE_HYPOTHESIS: "AWAITING_APPROVAL",
};

export function citationLabel(c: Citation, run: RunDetail | null): string {
  if (c.chunk_id) return run?.evidence.chunks.find((x) => x.chunk_id === c.chunk_id)?.title ?? `runbook ${c.chunk_id.slice(0, 6)}`;
  const d = run?.evidence.deploys.find((x) => x.event_id === c.event_id);
  return d ? `deploy ${d.sha ?? ""} · ${d.service}` : `event ${c.event_id?.slice(0, 6)}`;
}

export function CitationPill({ c, run, onOpen }: { c: Citation; run: RunDetail | null; onOpen: (c: Citation) => void }) {
  const isChunk = !!c.chunk_id;
  return (
    <button onClick={() => onOpen(c)} title="Open cited evidence"
            className={`max-w-[260px] truncate rounded-full border px-2 py-0.5 text-[11px] transition hover:brightness-125 ${
              isChunk ? "border-violet/40 bg-violet/10 text-violet" : "border-blue/40 bg-blue/10 text-blue"}`}>
      {isChunk ? "📖 " : "● "}
      {citationLabel(c, run)}
    </button>
  );
}

function Confidence({ v }: { v: number }) {
  const color = v >= 0.6 ? "bg-green" : v >= 0.35 ? "bg-amber" : "bg-red";
  return (
    <span className="flex items-center gap-1.5 text-[11px] text-mute" title="Agent confidence">
      <span className="h-1.5 w-14 overflow-hidden rounded bg-line">
        <span className={`block h-full ${color}`} style={{ width: `${Math.round(v * 100)}%` }} />
      </span>
      {Math.round(v * 100)}%
    </span>
  );
}

export default function AgentTimeline({
  checkpoints, run, state, onOpen,
}: { checkpoints: Checkpoint[]; run: RunDetail | null; state: string | null; onOpen: (c: Citation) => void }) {
  const last = checkpoints.at(-1)?.step ?? null;
  const pending = last && !["AWAITING_APPROVAL", "EXECUTED", "REJECTED", "FAILED"].includes(last) ? NEXT[last] : null;
  const uniqueCites = (cp: Checkpoint) =>
    cp.citations.filter((c, i, a) => a.findIndex((x) => (x.event_id ?? x.chunk_id) === (c.event_id ?? c.chunk_id)) === i);

  return (
    <ol className="relative space-y-3 border-l border-line pl-5" aria-label="Agent investigation timeline">
      {checkpoints.length === 0 && (
        <li className="text-sm text-mute">Waiting for the investigation agent to pick up this incident…</li>
      )}
      {checkpoints.map((cp) => {
        const cites = uniqueCites(cp);
        return (
          <li key={cp.seq} className="slide-in relative rounded-lg border border-line bg-panel p-3">
            <span className={`absolute -left-[26px] top-4 h-2.5 w-2.5 rounded-full ring-4 ring-bg ${
              cp.step === "EXECUTED" ? "bg-green" : cp.step === "REJECTED" ? "bg-red" : cp.step === "AWAITING_APPROVAL" ? "bg-amber" : "bg-blue"}`} />
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h3 className="text-sm font-medium">{LABEL[cp.step] ?? cp.step}</h3>
              <div className="flex items-center gap-3">
                {cp.confidence != null && <Confidence v={cp.confidence} />}
                <span className="font-mono text-[11px] text-mute">#{cp.seq}</span>
              </div>
            </div>
            {cp.reasoning_summary && <p className="mt-1 text-[13px] leading-snug text-ink/90">{cp.reasoning_summary}</p>}
            {cp.tool_calls.length > 0 && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {cp.tool_calls.map((t, i) => (
                  <span key={i} className="rounded bg-panel2 px-1.5 py-0.5 font-mono text-[10px] text-mute">
                    {String(t.tool)}
                    {t.cache_hit ? " · cache hit" : ""}
                    {t.fallback_used ? " · fallback" : ""}
                    {t.self_correction ? " · self-correction" : ""}
                    {typeof t.result_count === "number" ? ` · ${t.result_count}` : ""}
                  </span>
                ))}
              </div>
            )}
            {cites.length > 0 && cp.step !== "CORRELATE_EVENTS" && (
              <div className="mt-2 flex flex-wrap gap-1.5">
                {cites.slice(0, 6).map((c, i) => <CitationPill key={i} c={c} run={run} onOpen={onOpen} />)}
                {cites.length > 6 && <span className="text-[11px] text-mute">+{cites.length - 6} more</span>}
              </div>
            )}
          </li>
        );
      })}
      {pending && state !== "FAILED" && (
        <li className="relative rounded-lg border border-dashed border-line p-3 text-sm text-mute">
          <span className="absolute -left-[26px] top-4 h-2.5 w-2.5 animate-pulse rounded-full bg-mute ring-4 ring-bg" />
          Running: {LABEL[pending]}…
        </li>
      )}
    </ol>
  );
}
