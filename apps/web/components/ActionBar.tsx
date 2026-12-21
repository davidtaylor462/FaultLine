"use client";
import { useEffect, useState } from "react";
import { api, type RunDetail, type User } from "@/lib/api";

export default function ActionBar({ run, onChanged }: { run: RunDetail | null; onChanged: () => void }) {
  const [users, setUsers] = useState<User[]>([]);
  const [userId, setUserId] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ kind: "ok" | "err"; text: string } | null>(null);
  const [rejecting, setRejecting] = useState(false);
  const [reason, setReason] = useState("");

  useEffect(() => {
    api.users().then((u) => {
      setUsers(u);
      setUserId((cur) => cur || u.find((x) => x.role === "engineer")?.id || u[0]?.id || "");
    }, () => {});
  }, []);

  if (!run) return null;
  const rem = run.proposed_remediation;
  const paused = run.state === "AWAITING_APPROVAL";
  const decided = run.approved_at != null;

  const act = async (fn: () => Promise<unknown>, ok: string) => {
    setBusy(true);
    setMsg(null);
    try {
      await fn();
      setMsg({ kind: "ok", text: ok });
      setRejecting(false);
      onChanged();
      setTimeout(onChanged, 1500);
    } catch (e) {
      setMsg({ kind: "err", text: e instanceof Error ? e.message : String(e) });
    } finally {
      setBusy(false);
    }
  };

  let status: string;
  if (run.state === "EXECUTED") status = "Remediation executed.";
  else if (run.state === "REJECTED") status = "Remediation rejected.";
  else if (decided) status = "Approved — executing…";
  else if (!paused) status = "Investigation in progress…";
  else if (!rem) status = "No remediation proposed — citations could not be validated. Review the evidence manually.";
  else status = "";

  return (
    <section className="rounded-lg border border-amber/40 bg-panel p-4" aria-label="Remediation approval">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="min-w-0">
          <h2 className="text-xs font-semibold uppercase tracking-wide text-amber">Proposed remediation</h2>
          {rem ? (
            <p className="mt-1 text-sm">
              <span className="rounded bg-amber/15 px-1.5 py-0.5 font-mono text-amber">{rem.action}</span>{" "}
              <span className="font-mono">{rem.service}</span> — undo deploy <span className="font-mono text-blue">{rem.bad_sha}</span>
              {rem.rationale && <span className="block text-xs text-mute">{rem.rationale}</span>}
            </p>
          ) : (
            <p className="mt-1 text-sm text-mute">{status || "—"}</p>
          )}
          {rem && status && <p className="mt-1 text-xs text-mute">{status}</p>}
          {run.citation_valid === false && (
            <p className="mt-1 text-xs text-red">⚠ Citation validation failed — confidence capped.</p>
          )}
        </div>
        {paused && rem && !decided && (
          <div className="flex flex-wrap items-center gap-2">
            <label className="text-xs text-mute">
              Acting as{" "}
              <select value={userId} onChange={(e) => setUserId(e.target.value)}
                      className="rounded border border-line bg-panel2 px-2 py-1 text-xs text-ink">
                {users.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
              </select>
            </label>
            {!rejecting && (
              <button disabled={busy || !userId} onClick={() => setRejecting(true)}
                      className="rounded-md border border-line px-3 py-1.5 text-sm hover:border-red/60 disabled:opacity-50">Reject</button>
            )}
            <button disabled={busy || !userId} onClick={() => act(() => api.approve(run.run_id, userId), "Approved. Executing remediation…")}
                    className="rounded-md bg-green px-3 py-1.5 text-sm font-semibold text-black hover:brightness-110 disabled:opacity-50">
              Approve &amp; Execute
            </button>
          </div>
        )}
        {paused && !rem && !decided && (
          <button disabled={busy || !userId} onClick={() => setRejecting(true)}
                  className="rounded-md border border-line px-3 py-1.5 text-sm hover:border-red/60">Dismiss…</button>
        )}
      </div>
      {rejecting && (
        <div className="mt-3 flex gap-2">
          <input value={reason} onChange={(e) => setReason(e.target.value)} placeholder="Why reject?" aria-label="Rejection reason"
                 className="flex-1 rounded border border-line bg-panel2 px-2 py-1.5 text-sm" />
          <button disabled={busy || !reason.trim()} onClick={() => act(() => api.reject(run.run_id, userId, reason), "Rejected.")}
                  className="rounded-md bg-red px-3 py-1.5 text-sm font-semibold text-black disabled:opacity-50">Confirm reject</button>
          <button onClick={() => setRejecting(false)} className="px-2 text-sm text-mute">Cancel</button>
        </div>
      )}
      {msg && <p role={msg.kind === "err" ? "alert" : "status"} className={`mt-2 text-xs ${msg.kind === "err" ? "text-red" : "text-green"}`}>{msg.text}</p>}
    </section>
  );
}
