"use client";
import Link from "next/link";
import ChaosPanel from "@/components/ChaosPanel";
import TopologyCanvas from "@/components/TopologyCanvas";
import { api } from "@/lib/api";
import { usePolled } from "@/lib/useWarRoom";

const SEV: Record<string, string> = { fatal: "text-red", error: "text-red", warn: "text-amber" };

export default function Home() {
  const topo = usePolled(api.topology, 15000);
  const incidents = usePolled(api.incidents, 4000);
  const latest = incidents.data?.[0];
  const detail = usePolled(() => (latest ? api.incident(latest.id) : Promise.resolve(null)), 4000);

  return (
    <main className="mx-auto grid max-w-[1400px] gap-5 p-5 lg:grid-cols-[1fr_380px]">
      <section>
        <div className="mb-2 flex items-baseline justify-between">
          <h1 className="text-lg font-semibold">Service topology</h1>
          {detail.data && (
            <Link href={`/incidents/${detail.data.id}`} className="text-xs text-red hover:underline">
              Active incident: {detail.data.title} →
            </Link>
          )}
        </div>
        {topo.data && topo.data.nodes.length > 0 ? (
          <TopologyCanvas topology={topo.data} rootName={detail.data?.root_service.name} blast={detail.data?.blast_radius} height={520} />
        ) : (
          <div className="grid h-[520px] place-items-center rounded-lg border border-dashed border-line text-sm text-mute">
            {topo.error ? <span role="alert" className="text-red">Cannot reach the API ({topo.error}). Is it running on :8000?</span>
              : "No services yet — simulate an outage to seed the demo topology."}
          </div>
        )}
        <p className="mt-2 flex gap-4 text-xs text-mute">
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-red" />failing</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-amber" />in blast radius</span>
          <span><span className="mr-1 inline-block h-2 w-2 rounded-full bg-green" />healthy</span>
        </p>
      </section>
      <aside className="space-y-5">
        <ChaosPanel />
        <section className="rounded-lg border border-line bg-panel p-4">
          <h2 className="text-sm font-semibold">Incidents</h2>
          <ul className="mt-2 divide-y divide-line">
            {(incidents.data ?? []).map((i) => (
              <li key={i.id}>
                <Link href={`/incidents/${i.id}`} className="block py-2 hover:bg-panel2">
                  <span className="text-sm">{i.title}</span>
                  <span className="mt-0.5 flex gap-3 text-[11px] text-mute">
                    <span className={SEV[i.severity] ?? ""}>{i.severity}</span>
                    <span>{i.root_service}</span>
                    <span>{i.run_state ?? "no run"}</span>
                    <span>{new Date(i.opened_at).toLocaleTimeString([], { hour12: false })}</span>
                  </span>
                </Link>
              </li>
            ))}
            {incidents.data?.length === 0 && <li className="py-2 text-sm text-mute">No incidents.</li>}
          </ul>
        </section>
      </aside>
    </main>
  );
}
