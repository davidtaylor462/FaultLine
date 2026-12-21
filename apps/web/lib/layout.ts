import type { TopologyEdge, TopologyNode } from "./api";

/** Layered layout: callers on top, dependencies below (longest-path layering; cycle-safe). */
export function layerLayout(nodes: TopologyNode[], edges: TopologyEdge[], dx = 230, dy = 140) {
  const callers = new Map<string, string[]>();
  for (const e of edges) callers.set(e.target, [...(callers.get(e.target) ?? []), e.source]);
  const memo = new Map<string, number>();
  const visiting = new Set<string>();
  const depth = (id: string): number => {
    if (memo.has(id)) return memo.get(id)!;
    if (visiting.has(id)) return 0;
    visiting.add(id);
    const d = Math.max(-1, ...(callers.get(id) ?? []).map(depth)) + 1;
    visiting.delete(id);
    memo.set(id, d);
    return d;
  };
  const layers = new Map<number, TopologyNode[]>();
  for (const n of [...nodes].sort((a, b) => a.name.localeCompare(b.name))) {
    const d = depth(n.id);
    layers.set(d, [...(layers.get(d) ?? []), n]);
  }
  const pos: Record<string, { x: number; y: number }> = {};
  const widest = Math.max(...[...layers.values()].map((l) => l.length), 1);
  for (const [d, layer] of layers) {
    const offset = ((widest - layer.length) * dx) / 2;
    layer.forEach((n, i) => (pos[n.id] = { x: offset + i * dx, y: d * dy }));
  }
  return pos;
}
