"""What a plan expected, how to say it to a client, and how the real results compare once it has run."""
from __future__ import annotations

import math
from datetime import date

from .export import usd, words


def plan_lines(res: dict) -> list[dict]:
    """One entry per funded ad and market, with the settled evidence its expectation rests on.
    Saved with each approval, so later changes to the data can't move the goalposts."""
    by = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in res["plan"]["decision_metrics_json"]}
    out = []
    for a in res["plan"]["allocations_json"]:
        sid = a["scope"]["scope_id"]
        m, s = by.get((a["ad_variant_id"], sid)) or {}, (res.get("scopes") or {}).get(sid) or {}
        sec = m.get("secondary") or {}
        ch = s.get("channel") or ""
        out.append({"ad_id": a["ad_variant_id"], "ad_name": ((res.get("ads") or {}).get(a["ad_variant_id"]) or {}).get("ad_name") or a["ad_variant_id"],
                    "placement": "" if ch.lower() == (s.get("platform") or "").lower() else words(ch), "market": s.get("region") or s.get("country") or sid, "platform": s.get("platform") or "",
                    "audience": s.get("audience") or "", "allocation_usd": a["allocation_usd"], "base_spend_usd": m.get("spend_usd") or 0,
                    "base_outcomes": m.get("qualifying_outcomes") or 0, "guardrail_pct": sec.get("value")})
    return out


LIMIT = {"<=": "at or below", "<": "below", ">=": "at or above", ">": "above"}


def client_summary(res: dict, lines: list[dict]) -> list[str]:
    """The plan in a few plain sentences for a client. Every figure is taken from the plan."""
    req, plan = res["request"], res["plan"]
    event, metric = words(req["success_event"]), words(req["secondary_metric"])
    events = event if event.endswith("s") else event + "s"
    limit = f"{LIMIT.get(req['secondary_operator'], req['secondary_operator'])} {float(req['secondary_limit_pct'] or 0):g}%"
    out = []
    if lines:
        top = max(lines, key=lambda x: x["allocation_usd"])
        where = f"{top['ad_name']} in {top['market']}"
        out.append(f"We recommend putting {usd(top['allocation_usd'])} into {where}." if len(lines) == 1 else
                   f"We recommend splitting {usd(round(sum(x['allocation_usd'] for x in lines), 2))} across {len(lines)} options. "
                   f"The largest share, {usd(top['allocation_usd'])}, goes to {where}.")
        n = int(top["base_outcomes"])
        if n:
            said = f"So far it has brought in {n:,} {events if n != 1 else event} at {usd(round(top['base_spend_usd'] / n, 2))} each"
            out.append(said + (f", with a {metric} of {top['guardrail_pct']:.1f}%. The agreed limit is {limit}." if metric and top["guardrail_pct"] is not None else "."))
    else:
        out.append("We recommend not spending this budget yet, because no ad has strong enough results.")
    over = [m for m in plan["decision_metrics_json"] if (m.get("secondary") or {}).get("meets_limit") is False and m["secondary"].get("value") is not None]
    if over:
        m = max(over, key=lambda x: x.get("spend_usd") or 0)
        s, ad = (res.get("scopes") or {}).get(m["scope"]["scope_id"]) or {}, (res.get("ads") or {}).get(m["ad_variant_id"]) or {}
        more = f" {len(over) - 1} other{'s were' if len(over) > 2 else ' was'} left out for the same reason." if len(over) > 1 else ""
        out.append(f"We left out {ad.get('ad_name') or m['ad_variant_id']} in {s.get('region') or s.get('country') or 'one market'} because its "
                   f"{metric} is {m['secondary']['value']:.1f}%, outside the limit.{more}")
    left = float(plan["unallocated_budget_usd"])
    if lines and left > 0.005:
        out.append(f"{usd(left)} is held back, because nothing else has enough evidence or room to spend it well.")
    if lines and metric:
        out.append(f"We'll check the {metric} again before suggesting a bigger budget.")
    return out


def chance(n1: int, s1: float, n0: int, s0: float) -> float | None:
    """Two-sided p-value that n1 outcomes for s1 and n0 for s0 come from the same rate.
    Exact: given the total, n1 is binomial with p = s1 / (s0 + s1)."""
    n, p = n0 + n1, s1 / (s0 + s1) if s0 > 0 and s1 > 0 else 0
    if not n or not 0 < p < 1:
        return None
    if n > 4000:
        z = (abs(n1 - n * p) - 0.5) / math.sqrt(n * p * (1 - p))
        return min(1.0, math.erfc(max(z, 0) / math.sqrt(2)))
    logs = [math.lgamma(n + 1) - math.lgamma(k + 1) - math.lgamma(n - k + 1) + k * math.log(p) + (n - k) * math.log(1 - p) for k in range(n + 1)]
    return min(1.0, sum(math.exp(x) for x in logs if x <= logs[n1] + 1e-7))


def verdict(actual: int, expected: float, p: float | None) -> str:
    if p is None:
        return "unknown"
    if p >= 0.05:
        return "in_line"
    return "better" if actual > expected else "worse"


def compare(snapshot: dict, result: dict) -> dict:
    """Expected outcomes are for the money actually spent, so under-spending isn't scored as a miss."""
    lines, limit = [], snapshot.get("secondary_limit_pct")
    op = snapshot.get("secondary_operator") or "<="
    days = (date.fromisoformat(result["counted_on"]) - date.fromisoformat(result["delivered_to"])).days
    settled = days >= int(snapshot.get("settle_days") or 0)
    tot = {"spend_usd": 0.0, "outcomes": 0, "expected": 0.0, "var": 0.0}
    for i, base in enumerate(snapshot["lines"]):
        a = next((x for x in result["lines"] if x["line"] == i), None)
        if not a or a["spend_usd"] <= 0:
            lines.append({**base, "line": i, "ran": False})
            continue
        s0, n0, s1, n1 = float(base["base_spend_usd"]), int(base["base_outcomes"]), float(a["spend_usd"]), int(a["outcomes"])
        exp = s1 * n0 / s0 if s0 else 0.0
        num, den = a.get("guardrail_numerator"), a.get("guardrail_denominator")
        rate = 100 * num / den if num is not None and den else None
        kept = None
        if rate is not None and settled and snapshot.get("secondary_metric"):
            lim = float(limit)
            kept = {"<=": rate <= lim, "<": rate < lim, ">=": rate >= lim, ">": rate > lim}[op]
        lines.append({**base, "line": i, "ran": True, "spend_usd": s1, "outcomes": n1, "expected_outcomes": round(exp, 1),
                      "cost_per_outcome": round(s1 / n1, 2) if n1 else None, "expected_cost": round(s0 / n0, 2) if n0 else None,
                      "verdict": verdict(n1, exp, chance(n1, s1, n0, s0)), "guardrail_numerator": num, "guardrail_denominator": den,
                      "actual_guardrail_pct": None if rate is None else round(rate, 2), "guardrail_kept": kept,
                      "guardrail_status": "missing" if rate is None else "settled" if settled else "too_early"})
        tot["spend_usd"] += s1
        tot["outcomes"] += n1
        tot["expected"] += exp
        tot["var"] += exp + (s1 * s1 * n0 / (s0 * s0) if s0 else 0)
    ran = [x for x in lines if x["ran"]]
    if len(ran) == 1:
        v = ran[0]["verdict"]
    else:                                     # several ads: normal approximation, only once there is enough to go on
        z = abs(tot["outcomes"] - tot["expected"]) / math.sqrt(tot["var"]) if tot["var"] else 0
        v = verdict(tot["outcomes"], tot["expected"], math.erfc(z / math.sqrt(2)) if tot["expected"] >= 10 else None)
    judged = [x["guardrail_kept"] for x in ran if x["guardrail_kept"] is not None]
    return {"lines": lines, "spend_usd": round(tot["spend_usd"], 2), "outcomes": tot["outcomes"], "expected_outcomes": round(tot["expected"], 1),
            "verdict": v, "guardrail_kept": sum(judged), "guardrail_judged": len(judged), "guardrail_settled": settled,
            "days_settled": days}
