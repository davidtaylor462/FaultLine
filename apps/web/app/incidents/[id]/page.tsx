"use client";
import { useState } from "react";
import { useParams } from "next/navigation";
import ActionBar from "@/components/ActionBar";
import AgentTimeline from "@/components/AgentTimeline";
import ChaosPanel from "@/components/ChaosPanel";
import EvidencePanel, { CitationDrawer } from "@/components/EvidencePanel";
import { CitationPill } from "@/components/AgentTimeline";
import LlmMetrics from "@/components/LlmMetrics";
import TopologyCanvas from "@/components/TopologyCanvas";
import Waterfall from "@/components/Waterfall";
import { api, type Citation } from "@/lib/api";
import { usePolled, useWarRoom } from "@/lib/useWarRoom";

export default function IncidentPage() {
  const { id } = useParams<{ id: string }>();
  const { incident, run, checkpoints, live, error } = useWarRoom(id);
  const topo = usePolled(api.topology, 30000);
  const [tab, setTab] = useState<"war" | "trace">("war");
  const [cite, setCite] = useState<Citation | null>(null);
  const [, bump] = useState(0);
  const state = run?.state ?? incident?.run_state ?? null;

  if (error && !incident) return <main className="p-6"><p role="alert" className="text-red">Could not load incident: {error}</p></main>;
  if (!incident) return <main className="p-6 text-sm text-mute">Loading incident…</main>;

  return (
    <main className="mx-auto max-w-[1500px] space-y-4 p-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h1 className="text-lg font-semibold">{incident.title}</h1>
          <p className="mt-1 flex flex-wrap gap-3 text-xs text-mute">
            <span className="text-red">{incident.severity}</span>
            <span>root: <span className="font-mono text-ink">{incident.root_service.name}</span></span>
            <span>{incident.blast_radius.length} services impacted</span>
            <span>agent: {state ?? "queued"}</span>
          </p>
        </div>
        <span className={`rounded-full border px-2.5 py-1 text-xs ${live === "live" ? "border-green/40 text-green" : "border-amber/40 text-amber"}`}
              role="status">
          ● {live === "live" ? "live" : live}
        </span>
      </header>

      <div role="tablist" className="flex gap-1 border-b border-line text-sm">
        {([["war", "War room"], ["trace", "Trace & LLM"]] as const).map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}
                  className={`px-4 py-2 ${tab === k ? "border-b-2 border-blue text-ink" : "text-mute hover:text-ink"}`}>{l}</button>
        ))}
      </div>

      {tab === "war" ? (
        <>
          <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)_minmax(0,1fr)]">
            <section aria-label="Blast radius">
              <h2 className="mb-2 text-sm font-semibold">Blast radius</h2>
              {topo.data && <TopologyCanvas topology={topo.data} rootName={incident.root_service.name} blast={incident.blast_radius} height={470} />}
              <ul className="mt-2 space-y-1 text-xs text-mute">
                {incident.blast_radius.map((b) => (
                  <li key={b.service_id}><span className="font-mono text-amber">{b.hops}</span> hop · <span className="text-ink">{b.name}</span> ({b.team})</li>
                ))}
              </ul>
            </section>
            <section aria-label="Agent timeline">
              <h2 className="mb-2 text-sm font-semibold">Investigation</h2>
              <AgentTimeline checkpoints={checkpoints} run={run} state={state} onOpen={setCite} />
              {run?.hypothesis && (
                <div className="mt-4 rounded-lg border border-line bg-panel p-3">
                  <h3 className="text-xs font-semibold uppercase tracking-wide text-mute">Claims &amp; citations</h3>
                  <ul className="mt-2 space-y-2">
                    {run.hypothesis.claims.map((c, i) => (
                      <li key={i} className="text-[13px]">
                        {c.text}
                        <span className="mt-1 flex flex-wrap gap-1.5">
                          {c.event_ids.map((e) => <CitationPill key={e} c={{ event_id: e }} run={run} onOpen={setCite} />)}
                          {c.chunk_ids.map((x) => <CitationPill key={x} c={{ chunk_id: x }} run={run} onOpen={setCite} />)}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </section>
            <section aria-label="Evidence">
              <h2 className="mb-2 text-sm font-semibold">Evidence</h2>
              <EvidencePanel run={run} incidentId={id} onOpen={setCite} />
            </section>
          </div>
          <ActionBar run={run} onChanged={() => bump((n) => n + 1)} />
        </>
      ) : (
        <div className="grid gap-5 xl:grid-cols-[1fr_360px]">
          <div className="space-y-5">
            <section className="rounded-lg border border-line bg-panel p-4"><Waterfall runId={incident.run_id ?? run?.run_id ?? null} /></section>
            <LlmMetrics />
          </div>
          <ChaosPanel />
        </div>
      )}
      {cite && run && <CitationDrawer cite={cite} run={run} onClose={() => setCite(null)} />}
    </main>
  );
}
