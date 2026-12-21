"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { usePolled } from "@/lib/useWarRoom";

export default function ChaosPanel() {
  const router = useRouter();
  const { data: scenarios, error } = usePolled(api.scenarios, 60000);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const fire = async (name: string) => {
    setBusy(name);
    setErr(null);
    try {
      const r = await api.trigger(name);
      router.push(`/incidents/${r.incident_id}`);
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
      setBusy(null);
    }
  };

  return (
    <section className="rounded-lg border border-line bg-panel p-4">
      <h2 className="text-sm font-semibold">Trigger chaos scenario</h2>
      <p className="mt-1 text-xs text-mute">
        Seeds an 8-service topology, emits a cascading failure, and starts an investigation.
      </p>
      <div className="mt-3 space-y-2">
        {(scenarios ?? []).map((s) => (
          <button key={s.name} onClick={() => fire(s.name)} disabled={busy !== null}
                  className="flex w-full items-center justify-between rounded-md border border-line bg-panel2 px-3 py-2 text-left text-sm transition hover:border-red/60 disabled:opacity-50">
            <span>
              <span className="block font-mono text-xs text-mute">{s.name}</span>
              {s.title}
            </span>
            <span className="ml-3 shrink-0 rounded bg-red/15 px-2 py-1 text-xs font-medium text-red">
              {busy === s.name ? "Simulating…" : "Simulate outage"}
            </span>
          </button>
        ))}
        {!scenarios && !error && <p className="text-xs text-mute">Loading scenarios…</p>}
      </div>
      {(err || error) && <p role="alert" className="mt-2 text-xs text-red">API error: {err ?? error}</p>}
    </section>
  );
}
