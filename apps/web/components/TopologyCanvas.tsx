"use client";
import { useMemo } from "react";
import {
  Background, Controls, Handle, MarkerType, Position, ReactFlow,
  type Edge, type Node, type NodeProps,
} from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import type { Impacted, Topology } from "@/lib/api";
import { layerLayout } from "@/lib/layout";

type Status = "failing" | "impacted" | "healthy";
type ServiceData = { name: string; team: string; tier: string; status: Status; hops?: number };
type ServiceFlowNode = Node<ServiceData, "service">;

const RING: Record<Status, string> = {
  failing: "border-red bg-red/10 pulse-red",
  impacted: "border-amber bg-amber/10",
  healthy: "border-line bg-panel2",
};

function ServiceNodeView({ data }: NodeProps<ServiceFlowNode>) {
  return (
    <div className={`w-[168px] rounded-lg border px-3 py-2 text-xs ${RING[data.status]}`}>
      <Handle type="target" position={Position.Top} className="!bg-line" />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-[12px] font-semibold text-ink">{data.name}</span>
        <span
          className={`h-2 w-2 shrink-0 rounded-full ${
            data.status === "failing" ? "bg-red" : data.status === "impacted" ? "bg-amber" : "bg-green"
          }`}
          aria-label={data.status}
        />
      </div>
      <div className="mt-1 flex items-center justify-between text-mute">
        <span>{data.team}</span>
        <span>
          {data.status === "failing" ? "root cause zone" : data.status === "impacted" ? `${data.hops} hop${data.hops === 1 ? "" : "s"}` : data.tier}
        </span>
      </div>
      <Handle type="source" position={Position.Bottom} className="!bg-line" />
    </div>
  );
}

const nodeTypes = { service: ServiceNodeView };

export default function TopologyCanvas({
  topology, rootName, blast, height = 420,
}: { topology: Topology; rootName?: string; blast?: Impacted[]; height?: number }) {
  const { nodes, edges } = useMemo(() => {
    const pos = layerLayout(topology.nodes, topology.edges, 195, 135);
    const hops = new Map((blast ?? []).map((b) => [b.name, b.hops]));
    const statusOf = (name: string): Status =>
      name === rootName ? "failing" : hops.has(name) ? "impacted" : "healthy";
    const byId = new Map(topology.nodes.map((n) => [n.id, n]));
    const ns: ServiceFlowNode[] = topology.nodes.map((n) => ({
      id: n.id, type: "service", position: pos[n.id] ?? { x: 0, y: 0 }, draggable: false,
      data: { name: n.name, team: n.team, tier: n.tier, status: statusOf(n.name), hops: hops.get(n.name) },
    }));
    const es: Edge[] = topology.edges.map((e) => {
      const s = byId.get(e.source)!, t = byId.get(e.target)!;
      const hot = statusOf(s.name) !== "healthy" && statusOf(t.name) !== "healthy";
      const color = hot ? (statusOf(t.name) === "failing" ? "#ff5d6c" : "#f5a524") : "#2b3445";
      return {
        id: `${e.source}-${e.target}`, source: e.source, target: e.target, animated: hot,
        markerEnd: { type: MarkerType.ArrowClosed, color },
        style: { stroke: color, strokeWidth: hot ? 2 : 1.2 },
      };
    });
    return { nodes: ns, edges: es };
  }, [topology, rootName, blast]);

  return (
    <div style={{ height }} className="overflow-hidden rounded-lg border border-line bg-bg" role="figure"
         aria-label="Service dependency graph">
      <ReactFlow nodes={nodes} edges={edges} nodeTypes={nodeTypes} fitView fitViewOptions={{ padding: 0.08 }}
                 nodesConnectable={false} elementsSelectable={false} minZoom={0.4}>
        <Background color="#1a2130" gap={22} />
        <Controls showInteractive={false} />
      </ReactFlow>
    </div>
  );
}
