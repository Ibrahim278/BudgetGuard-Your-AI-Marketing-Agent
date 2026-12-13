"""Alert rules on a client's latest plan: thin guardrail cushion, money held back, pending results."""
from __future__ import annotations

import json
import urllib.request

KINDS = {
    "cushion_below": "Guardrail cushion falls below {t} points",
    "held_back_above": "Held-back money rises above ${t:g}",
    "pending_results": "Options are waiting on pending results",
    "plan_changed": "New results change the approved plan",
}


def plan_diff(approved: dict, current: dict, tolerance: float = 0.01) -> list[str]:
    """Differences between an approved plan snapshot and a fresh plan, as readable lines."""
    def amounts(snap):
        return {(a["ad_variant_id"], a["scope"]["scope_id"]): float(a["allocation_usd"]) for a in snap.get("allocations") or []}
    was, now = amounts(approved), amounts(current)
    lines = []
    for key in sorted(set(was) | set(now)):
        a, b = was.get(key, 0.0), now.get(key, 0.0)
        if abs(a - b) > tolerance:
            ad, scope = key
            lines.append(f"{ad} in {scope}: ${a:,.2f} -> ${b:,.2f}")
    if abs(float(approved.get("unallocated_usd") or 0) - float(current.get("unallocated_usd") or 0)) > tolerance:
        lines.append(f"held back: ${float(approved.get('unallocated_usd') or 0):,.2f} -> ${float(current.get('unallocated_usd') or 0):,.2f}")
    return lines


def evaluate(rule: dict, row: dict) -> tuple[bool, str]:
    """row is a portfolio row for the rule's client. Returns (firing, message)."""
    k, t = rule["kind"], rule.get("threshold")
    brand = row["brand"]
    if k == "cushion_below":
        c = row.get("min_cushion_pts")
        firing = c is not None and c < float(t or 0)
        return firing, f"{brand}: funded ad sits {c} points inside its {row['secondary_metric'].replace('_', ' ')} limit (alert below {t})."
    if k == "held_back_above":
        u = row.get("unallocated_usd") or 0
        firing = u > float(t or 0)
        return firing, f"{brand}: ${u:,.2f} of ${row['budget_usd']:,.2f} is held back (alert above ${float(t or 0):,.2f})."
    if k == "pending_results":
        n = row.get("pending_results") or 0
        return n > 0, f"{brand}: {n} option(s) are waiting on pending results."
    return False, ""


def notify(webhook_url: str, text: str) -> bool:
    """Slack-compatible incoming webhook ({"text": ...}). Returns True on 2xx."""
    if not webhook_url.startswith("https://"):
        return False
    req = urllib.request.Request(webhook_url, data=json.dumps({"text": text}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return 200 <= r.status < 300
    except Exception:  # noqa: BLE001 - a broken webhook must not break the run
        return False
