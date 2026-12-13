"""The evidence behind each option in a plan, and a freshness check on the guardrail data.

For every ad and market the planner considered, this reports what a reviewer needs next
to the dollar amount: how many outcomes have settled, which delivery dates they cover,
when the outcome and guardrail numbers were last reported, and the evidence cutoff.

Freshness: the guardrail (returns, cancellations...) must describe the same deliveries
as the outcomes, and must not be much older than them. Otherwise a plan could weigh this
week's orders against last month's returns. A funded ad that fails this is flagged loudly.
"""
import os
from datetime import date

STALE_DAYS = int(os.environ.get("SPENDGUARD_GUARDRAIL_STALE_DAYS", "7"))


def _days(a: str, b: str) -> int:
    return (date.fromisoformat(a[:10]) - date.fromisoformat(b[:10])).days


def evidence_rows(store, req: dict, plan: dict) -> dict[str, dict]:
    """Keyed 'ad|scope'. Reads the same records the planner could see at req['as_of']."""
    as_of, event, metric = req["as_of"], req["success_event"], req["secondary_metric"]
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]) for a in plan["allocations_json"]}
    out = {}
    for m in plan["decision_metrics_json"]:
        ad, sid = m["ad_variant_id"], m["scope"]["scope_id"]
        dels = [d for d in store.deliveries_by_scope.get(sid, []) if d["ad_id"] == ad and d["delivery_date"] <= as_of]
        o_dates, g_dates, o_dels, g_dels, window, lags = [], [], set(), set(), None, []
        for d in dels:
            outs = [o for o in store.outcomes_by_delivery.get(d["delivery_id"], [])
                    if o["reported_on"] <= as_of and o["stage"] == "outcome" and o["event"] == event]
            secs = [s for s in store.secondary_by_delivery.get(d["delivery_id"], []) if s["reported_on"] <= as_of and s["metric"] == metric]
            if outs:
                o_dels.add(d["delivery_id"])
                o_dates.append(max(o["reported_on"] for o in outs))
            if secs:
                g_dels.add(d["delivery_id"])
                g_dates.append(max(s["reported_on"] for s in secs))
                latest = max(secs, key=lambda s: s["reported_on"])
                if latest.get("window_days") is not None:   # the shortest window is the one to worry about
                    window = latest["window_days"] if window is None else min(window, latest["window_days"])
            if outs and secs:   # same delivery: how much older is its guardrail report than its outcome report?
                lags.append((_days(max(o["reported_on"] for o in outs), max(s["reported_on"] for s in secs)), d["delivery_id"]))
        row = {
            "funded": (ad, sid) in funded, "cutoff": as_of,
            "settled_outcomes": m.get("qualifying_outcomes") if m["primary"].get("status") == "confirmed" else None,
            "outcome_status": m["primary"].get("status"), "guardrail_status": (m.get("secondary") or {}).get("status"),
            "deliveries_from": min((d["delivery_date"] for d in dels), default=None),
            "deliveries_to": max((d.get("delivery_end_date") or d["delivery_date"] for d in dels), default=None),
            "outcomes_reported_on": max(o_dates, default=None), "guardrail_reported_on": max(g_dates, default=None),
            "guardrail_window_days": window, "issues": [],
        }
        missing = sorted(o_dels - g_dels)
        if missing:
            row["issues"].append(f"guardrail data is missing for {len(missing)} of {len(o_dels)} deliveries with outcomes")
        # per delivery: outcome counts restated well after the guardrail report are not covered by it
        worst = max(lags, default=(0, None))
        if worst[0] > STALE_DAYS:
            row["issues"].append(f"for {worst[1]} the guardrail data is {worst[0]} days older than the outcome counts it is "
                                 f"compared with (limit {STALE_DAYS})")
        row["fresh"] = not row["issues"]
        out[f"{ad}|{sid}"] = row
    return out


def unsettled_funded(evidence: dict[str, dict], settle_days: int) -> list[str]:
    return [f"{k.replace('|', ' in ')}: guardrail counted {v['guardrail_window_days'] if v['guardrail_window_days'] is not None else 'an unknown number of'} "
            f"days after delivery" for k, v in evidence.items()
            if v["funded"] and (v["guardrail_window_days"] is None or v["guardrail_window_days"] < settle_days)]


def stale_funded(evidence: dict[str, dict]) -> list[str]:
    return [f"{k.replace('|', ' in ')}: {'; '.join(v['issues'])}" for k, v in evidence.items() if v["funded"] and not v["fresh"]]
