"use client";
import ChaosPanel from "@/components/ChaosPanel";
import LlmMetrics from "@/components/LlmMetrics";

export default function Observability() {
  return (
    <main className="mx-auto max-w-[1400px] space-y-5 p-5">
      <h1 className="text-lg font-semibold">LLM observability</h1>
      <div className="grid gap-5 xl:grid-cols-[1fr_360px]">
        <LlmMetrics />
        <ChaosPanel />
      </div>
    </main>
  );
}
