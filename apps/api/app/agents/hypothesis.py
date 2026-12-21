"""Hypothesis schema, deterministic rule-based fallback, and citation validation."""

import json
import re
from typing import Any

ALLOWED_ACTIONS = {"rollback"}


def evidence_ids(ctx: dict[str, Any]) -> tuple[set[str], set[str]]:
    events = {d["event_id"] for d in ctx.get("deploys", [])}
    for s in ctx.get("error_spikes", []):
        events.update(s["event_ids"])
    chunks = {c["chunk_id"] for c in ctx.get("chunks", [])}
    return events, chunks


def rule_based_hypothesis(ctx: dict[str, Any]) -> dict[str, Any]:
    """Deterministic root-cause guess used when no LLM is reachable. Blames the most recent
    deploy on the root service or anything in its blast radius, and cites real evidence ids."""
    scope = {ctx["incident"]["root_service"], *(b["name"] for b in ctx.get("blast_radius", []))}
    deploys = [d for d in ctx.get("deploys", []) if d["service"] in scope]
    claims: list[dict[str, Any]] = []
    remediation = None
    suspect = deploys[0] if deploys else None  # deploys are ordered newest first
    if suspect:
        claims.append({
            "text": f"Deploy {suspect.get('sha')} to {suspect['service']} ({suspect['message']}) "
                    "immediately preceded the error cascade.",
            "event_ids": [suspect["event_id"]], "chunk_ids": [],
        })
        remediation = {
            "action": "rollback", "service": suspect["service"], "bad_sha": suspect.get("sha"),
            "rationale": f"Roll back {suspect['service']} to the build before {suspect.get('sha')}.",
        }
    for s in ctx.get("error_spikes", [])[:2]:
        claims.append({"text": f"{s['count']} errors on {s['service']}: {s['top_message']}",
                       "event_ids": s["event_ids"][:3], "chunk_ids": []})
    if ctx.get("chunks"):
        c = ctx["chunks"][0]
        claims.append({"text": f"Runbook '{c['title']}' matches the observed symptoms.",
                       "event_ids": [], "chunk_ids": [c["chunk_id"]]})
    root = (f"Recent deploy {suspect.get('sha')} on {suspect['service']} is the likely trigger."
            if suspect else "No recent deploy found; cause undetermined.")
    return {"root_cause": root, "confidence": 0.55 if suspect else 0.25, "claims": claims,
            "remediation": remediation, "source": "rule-based"}


def parse_hypothesis(text: str) -> dict[str, Any] | None:
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        obj = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return obj if isinstance(obj, dict) else None


def validate_hypothesis(h: dict[str, Any] | None, ctx: dict[str, Any]) -> list[str]:
    """Every claim must cite >=1 real event_id/chunk_id; a remediation must target a known service
    and a sha that actually appears in a deploy event for it. Returns human-readable errors."""
    if h is None:
        return ["response was not a JSON object"]
    errors: list[str] = []
    events, chunks = evidence_ids(ctx)
    if not isinstance(h.get("root_cause"), str) or not h["root_cause"].strip():
        errors.append("root_cause missing")
    claims = h.get("claims")
    if not isinstance(claims, list) or not claims:
        errors.append("claims missing")
        claims = []
    for i, c in enumerate(claims):
        ev, ch = c.get("event_ids") or [], c.get("chunk_ids") or []
        if not ev and not ch:
            errors.append(f"claim {i} has no citations")
        errors += [f"claim {i} cites unknown event_id {e}" for e in ev if e not in events]
        errors += [f"claim {i} cites unknown chunk_id {x}" for x in ch if x not in chunks]
    rem = h.get("remediation")
    if rem is not None:
        known = {ctx["incident"]["root_service"], *(b["name"] for b in ctx.get("blast_radius", []))}
        shas = {(d["service"], d.get("sha")) for d in ctx.get("deploys", [])}
        if rem.get("action") not in ALLOWED_ACTIONS:
            errors.append(f"remediation action {rem.get('action')!r} not allowed")
        if rem.get("service") not in known:
            errors.append(f"remediation targets unknown service {rem.get('service')!r}")
        elif (rem.get("service"), rem.get("bad_sha")) not in shas:
            errors.append(f"remediation sha {rem.get('bad_sha')!r} is not a deploy of {rem['service']}")
    conf = h.get("confidence")
    if not isinstance(conf, int | float) or not 0 <= conf <= 1:
        errors.append("confidence must be a number in [0,1]")
    return errors
