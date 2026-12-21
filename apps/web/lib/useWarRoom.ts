"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, type Checkpoint, type IncidentDetail, type RunDetail, WS_BASE } from "./api";

const TERMINAL = new Set(["EXECUTED", "REJECTED", "FAILED"]);

export type WarRoom = {
  incident: IncidentDetail | null;
  run: RunDetail | null;
  checkpoints: Checkpoint[];
  live: "connecting" | "live" | "reconnecting";
  error: string | null;
  refresh: () => void;
};

/**
 * Live state for one incident. The WebSocket pushes checkpoints the moment the worker commits them
 * (merged by `seq`); a snapshot refetch fills in evidence/hypothesis and repairs anything missed
 * while the socket was down, so the screen converges even if frames are dropped.
 */
export function useWarRoom(incidentId: string): WarRoom {
  const [incident, setIncident] = useState<IncidentDetail | null>(null);
  const [run, setRun] = useState<RunDetail | null>(null);
  const [live, setLive] = useState<WarRoom["live"]>("connecting");
  const [error, setError] = useState<string | null>(null);
  const [streamed, setStreamed] = useState<Record<number, Checkpoint>>({});
  const runId = useRef<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const inc = await api.incident(incidentId);
      setIncident(inc);
      if (inc.run_id) {
        runId.current = inc.run_id;
        setRun(await api.run(inc.run_id));
      }
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [incidentId]);

  useEffect(() => {
    let closed = false;
    let ws: WebSocket | null = null;
    let retry: ReturnType<typeof setTimeout>;
    let attempt = 0;
    let debounce: ReturnType<typeof setTimeout>;

    const connect = () => {
      ws = new WebSocket(`${WS_BASE}/ws/incidents/${incidentId}`);
      ws.onmessage = (ev) => {
        const m = JSON.parse(ev.data);
        if (m.type === "subscribed") {
          attempt = 0;
          setLive("live");
          refresh(); // catch up on anything published before we subscribed
        } else if (m.type === "checkpoint") {
          setStreamed((s) => ({ ...s, [m.seq]: m as Checkpoint }));
          clearTimeout(debounce);
          debounce = setTimeout(refresh, 150);
        }
      };
      ws.onclose = () => {
        if (closed) return;
        setLive("reconnecting");
        retry = setTimeout(connect, Math.min(1000 * 2 ** attempt++, 8000));
      };
    };
    connect();
    refresh();
    // Safety net: poll until the run reaches a resting state.
    const poll = setInterval(() => {
      if (!run || !TERMINAL.has(run.state)) refresh();
    }, 3000);
    return () => {
      closed = true;
      clearInterval(poll);
      clearTimeout(retry);
      clearTimeout(debounce);
      ws?.close();
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [incidentId, refresh]);

  const merged = new Map<number, Checkpoint>();
  for (const c of run?.checkpoints ?? []) merged.set(c.seq, c);
  for (const c of Object.values(streamed)) if (!merged.has(c.seq)) merged.set(c.seq, c);
  const checkpoints = [...merged.values()].sort((a, b) => a.seq - b.seq);
  return { incident, run, checkpoints, live, error, refresh };
}

export function usePolled<T>(fn: () => Promise<T>, ms: number): { data: T | null; error: string | null } {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    let off = false;
    const tick = () =>
      fn().then(
        (d) => !off && (setData(d), setError(null)),
        (e) => !off && setError(e instanceof Error ? e.message : String(e)),
      );
    tick();
    const t = setInterval(tick, ms);
    return () => {
      off = true;
      clearInterval(t);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ms]);
  return { data, error };
}
