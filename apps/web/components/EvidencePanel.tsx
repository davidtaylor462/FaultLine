"use client";
import { useEffect, useState } from "react";
import { api, type Citation, type Histogram, type RunDetail } from "@/lib/api";

const PALETTE = ["#ff5d6c", "#f5a524", "#5aa7ff", "#a78bfa", "#3ddc97", "#f472b6", "#22d3ee", "#c084fc"];
const hhmmss = (iso: string) => new Date(iso).toLocaleTimeString([], { hour12: false });

function DiffView({ diff }: { diff: string }) {
  return (
    <pre className="overflow-x-auto rounded-md border border-line bg-bg p-2 font-mono text-[11px] leading-relaxed">
      {diff.split("\n").map((l, i) => (
        <div key={i} className={l.startsWith("+") ? "bg-green/10 text-green" : l.startsWith("-") ? "bg-red/10 text-red" : "text-mute"}>
          {l || " "}
        </div>
      ))}
    </pre>
  );
}

function LogHistogram({ h }: { h: Histogram }) {
  if (h.buckets.length === 0) return <p className="text-sm text-mute">No warn/error events in the window.</p>;
  const step = h.bucket_seconds * 1000;
  const times = [...h.buckets.map((b) => new Date(b.t).getTime()), ...h.deploys.map((d) => new Date(d.t).getTime())];
  const first = Math.floor(Math.min(...times) / step) * step;
  const last = Math.max(...h.buckets.map((b) => new Date(b.t).getTime()));
  const slots = Math.round((last - first) / step) + 1;
  const byTime = new Map(h.buckets.map((b) => [new Date(b.t).getTime(), b]));
  const services = [...new Set(h.buckets.flatMap((b) => Object.keys(b.counts)))].sort();
  const color = (s: string) => PALETTE[services.indexOf(s) % PALETTE.length];
  const max = Math.max(...h.buckets.map((b) => b.total), 1);
  const W = 560, H = 150, pad = { l: 28, r: 6, t: 14, b: 20 };
  const bw = (W - pad.l - pad.r) / slots;
  const y = (v: number) => pad.t + (H - pad.t - pad.b) * (1 - v / max);

  return (
    <div>
      <svg viewBox={`0 0 ${W} ${H}`} className="w-full" role="img"
           aria-label={`Error and warning events per ${h.bucket_seconds} seconds, stacked by service`}>
        {[0, 0.5, 1].map((f) => (
          <g key={f}>
            <line x1={pad.l} x2={W - pad.r} y1={y(max * f)} y2={y(max * f)} stroke="#232b39" strokeWidth={0.6} />
            <text x={pad.l - 4} y={y(max * f) + 3} textAnchor="end" fontSize={8} fill="#8791a5">{Math.round(max * f)}</text>
          </g>
        ))}
        {Array.from({ length: slots }, (_, i) => {
          const b = byTime.get(first + i * step);
          let acc = 0;
          return (
            <g key={i}>
              {b && services.map((s) => {
                const n = b.counts[s] ?? 0;
                if (!n) return null;
                const rect = <rect key={s} x={pad.l + i * bw + 1} width={Math.max(bw - 2, 1)} y={y(acc + n)} height={y(acc) - y(acc + n)} fill={color(s)} rx={1}>
                  <title>{`${hhmmss(b.t)} · ${s}: ${n}`}</title>
                </rect>;
                acc += n;
                return rect;
              })}
              {i % Math.ceil(slots / 6) === 0 && (
                <text x={pad.l + i * bw} y={H - 6} fontSize={8} fill="#8791a5">{hhmmss(new Date(first + i * step).toISOString())}</text>
              )}
            </g>
          );
        })}
        {h.deploys.map((d, i) => {
          const x = pad.l + ((new Date(d.t).getTime() - first) / step) * bw;
          if (x < pad.l - 1 || x > W) return null;
          return (
            <g key={i}>
              <line x1={x} x2={x} y1={pad.t - 4} y2={H - pad.b} stroke="#8791a5" strokeDasharray="3 3" />
              <text x={x + 3} y={pad.t} fontSize={8} fill="#dde3ee">deploy {d.sha}</text>
            </g>
          );
        })}
      </svg>
      <ul className="mt-1 flex flex-wrap gap-3 text-[11px] text-mute">
        {services.map((s) => (
          <li key={s} className="flex items-center gap-1">
            <span className="h-2 w-2 rounded-sm" style={{ background: color(s) }} />{s}
          </li>
        ))}
      </ul>
    </div>
  );
}

export function CitationDrawer({ cite, run, onClose }: { cite: Citation; run: RunDetail; onClose: () => void }) {
  const chunk = cite.chunk_id ? run.evidence.chunks.find((c) => c.chunk_id === cite.chunk_id) : undefined;
  const deploy = cite.event_id ? run.evidence.deploys.find((d) => d.event_id === cite.event_id) : undefined;
  const spike = cite.event_id ? run.evidence.error_spikes.find((s) => s.event_ids.includes(cite.event_id!)) : undefined;
  useEffect(() => {
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  return (
    <aside role="dialog" aria-label="Cited evidence" className="slide-in fixed inset-y-0 right-0 z-30 w-[min(440px,100vw)] overflow-y-auto border-l border-line bg-panel p-5 shadow-2xl">
      <div className="flex items-start justify-between gap-3">
        <h3 className="text-sm font-semibold">{chunk ? chunk.title : deploy ? `Deploy ${deploy.sha} · ${deploy.service}` : spike ? `Errors on ${spike.service}` : "Evidence"}</h3>
        <button onClick={onClose} className="rounded px-2 text-mute hover:text-ink" aria-label="Close">✕</button>
      </div>
      {chunk && (<>
        <p className="mt-1 text-[11px] text-mute">Runbook / postmortem · retrieval score {chunk.score}</p>
        <p className="mt-3 whitespace-pre-wrap text-[13px] leading-relaxed">{chunk.content}</p>
      </>)}
      {deploy && (<>
        <p className="mt-1 text-[11px] text-mute">{hhmmss(deploy.occurred_at)} · event {deploy.event_id}</p>
        <p className="mt-3 text-[13px]">{deploy.message}</p>
        {deploy.diff && <div className="mt-3"><DiffView diff={deploy.diff} /></div>}
      </>)}
      {spike && (
        <p className="mt-3 text-[13px] leading-relaxed">
          <span className="font-mono text-mute">{spike.count}×</span> {spike.top_message}
        </p>
      )}
      {!chunk && !deploy && !spike && <p className="mt-3 text-sm text-mute">This id is not in the gathered evidence.</p>}
    </aside>
  );
}

type Tab = "diff" | "logs" | "runbooks";

export default function EvidencePanel({ run, incidentId, onOpen }: { run: RunDetail | null; incidentId: string; onOpen: (c: Citation) => void }) {
  const [tab, setTab] = useState<Tab>("diff");
  const [hist, setHist] = useState<Histogram | null>(null);
  const spikes = run?.evidence.error_spikes.length ?? 0;
  useEffect(() => {
    if (spikes === 0 && hist) return;
    api.histogram(incidentId).then(setHist, () => {});
  }, [incidentId, spikes]); // eslint-disable-line react-hooks/exhaustive-deps

  const tabs: [Tab, string][] = [["diff", "Git diffs"], ["logs", "Log spikes"], ["runbooks", "Runbooks"]];
  return (
    <section className="rounded-lg border border-line bg-panel">
      <div role="tablist" className="flex border-b border-line text-sm">
        {tabs.map(([k, label]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                  className={`px-4 py-2 ${tab === k ? "border-b-2 border-blue text-ink" : "text-mute hover:text-ink"}`}>{label}</button>
        ))}
      </div>
      <div className="max-h-[420px] space-y-3 overflow-y-auto p-3">
        {tab === "diff" && (run?.evidence.deploys.length ? run.evidence.deploys.map((d) => (
          <article key={d.event_id}>
            <button onClick={() => onOpen({ event_id: d.event_id })} className="text-left text-[13px] hover:underline">
              <span className="font-mono text-blue">{d.sha}</span> · {d.service} <span className="text-mute">· {hhmmss(d.occurred_at)}</span>
              <span className="block text-mute">{d.message}</span>
            </button>
            {d.diff && <div className="mt-2"><DiffView diff={d.diff} /></div>}
          </article>
        )) : <p className="text-sm text-mute">No deploys correlated yet.</p>)}
        {tab === "logs" && (hist ? <LogHistogram h={hist} /> : <p className="text-sm text-mute">Loading…</p>)}
        {tab === "runbooks" && (run?.evidence.chunks.length ? run.evidence.chunks.map((c) => (
          <button key={c.chunk_id} onClick={() => onOpen({ chunk_id: c.chunk_id })}
                  className="block w-full rounded-md border border-line bg-panel2 p-2 text-left hover:border-violet/50">
            <span className="text-[13px] font-medium">{c.title}</span>
            <span className="mt-0.5 line-clamp-2 block text-xs text-mute">{c.content}</span>
          </button>
        )) : <p className="text-sm text-mute">No runbooks retrieved yet.</p>)}
      </div>
    </section>
  );
}
