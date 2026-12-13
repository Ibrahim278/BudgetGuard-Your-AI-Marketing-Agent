"""Comparison, creative and benchmark analysis built on the retrieved evidence."""
from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any

from .metrics import _r2, meets, read_outcome, read_secondary
from .tools import Tools

DIMENSIONS = ["country", "region", "audience", "platform", "channel", "device", "os", "language", "age_band"]


def fmt_date(d: str | None) -> str:
    if not d:
        return "an unknown date"
    y, m, dd = (int(x) for x in d.split("-"))
    return date(y, m, dd).strftime("%b %-d")


def add_days(d: str, n: int) -> str:
    y, m, dd = (int(x) for x in d.split("-"))
    return (date(y, m, dd) + timedelta(days=n)).isoformat()


def last_day(d: dict) -> str:
    """Uploaded results can cover a range of days; the challenge data has one date per delivery."""
    return max(d["delivery_date"], d.get("delivery_end_date") or "")


def fmt_days(d: dict) -> str:
    """'on Nov 1' or 'from Nov 1 to Nov 28'."""
    a, b = d["delivery_date"], last_day(d)
    return f"on {fmt_date(a)}" if a == b else f"from {fmt_date(a)} to {fmt_date(b)}"


def delivery_days(deliveries: list[dict]) -> int:
    """How many different days these deliveries ran on. A mistyped end date can't make this loop for long."""
    return len({add_days(d["delivery_date"], i) for d in deliveries for i in range(min(days_between(d["delivery_date"], last_day(d)), 366) + 1)})


def days_between(a: str, b: str) -> int:
    ya, ma, da = (int(x) for x in a.split("-"))
    yb, mb, db = (int(x) for x in b.split("-"))
    return (date(yb, mb, db) - date(ya, ma, da)).days


def ms_to_ts(ms: int) -> str:
    s = ms / 1000.0
    m = int(s // 60)
    rest = s - 60 * m
    if abs(rest - round(rest)) < 1e-6:
        return f"{m:02d}:{int(round(rest)):02d}"
    return f"{m:02d}:{rest:04.1f}"


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?…])\s+|\n+", text or "") if s.strip()]


# ---------------------------------------------------------------------------
# Creative diff from the ad catalog (what actually changed between two ads)
# ---------------------------------------------------------------------------
def creative_diff(a: dict, b: dict) -> list[str]:
    changes = []
    if not a or not b:
        return changes
    if (a.get("media_path") or "") != (b.get("media_path") or ""):
        if not a.get("media_path") or not b.get("media_path"):
            changes.append("media attachment")
        else:
            changes.append("media asset")
    ca, cb = sentences(a.get("ad_copy") or ""), sentences(b.get("ad_copy") or "")
    if ca != cb:
        if len(cb) > len(ca) and cb[-len(ca):] == ca if ca else False:
            changes.append("added opening line")
        elif len(ca) > len(cb) and ca[-len(cb):] == cb if cb else False:
            changes.append("removed opening line")
        elif _non_ascii_share(a.get("ad_copy") or "") != _non_ascii_share(b.get("ad_copy") or ""):
            changes.append("copy language")
        else:
            changes.append("ad copy")
    if (a.get("cta") or "").strip().lower() != (b.get("cta") or "").strip().lower():
        changes.append("CTA label")
    return changes


def _non_ascii_share(text: str) -> bool:
    if not text:
        return False
    return sum(1 for ch in text if ord(ch) > 127 and ch not in "“”’‘—–…•✨🏡🎁🍫🏈") / max(len(text), 1) > 0.15


# ---------------------------------------------------------------------------
# Completed A/B comparisons
# ---------------------------------------------------------------------------
def analyze_comparison(t: Tools, comp: dict, req: dict) -> dict[str, Any]:
    event, metric = req["success_event"], req["secondary_metric"]
    op, limit = req["secondary_operator"], float(req["secondary_limit_pct"])
    rows = comp["rows"]
    arms: dict[str, list[dict]] = {}
    for r in rows:
        arms.setdefault(r["arm_id"], []).append(r)
    arm_results = []
    source_ids = [comp["comparison_id"]]
    for arm_id in sorted(arms):
        drows = arms[arm_id]
        spend = 0.0
        outs, secs, ads, dids = [], [], [], []
        pending = []
        for r in drows:
            d = t.s.deliveries.get(r["delivery_id"])
            if not d:
                continue
            dids.append(d["delivery_id"])
            ads.append(d["ad_id"])
            spend += float(d["spend_usd"])
            o = read_outcome([x for x in t.s.outcomes_by_delivery.get(d["delivery_id"], []) if x["reported_on"] <= t.as_of], event)
            s = read_secondary([x for x in t.s.secondary_by_delivery.get(d["delivery_id"], []) if x["reported_on"] <= t.as_of], metric)
            outs.append(o)
            secs.append(s)
            source_ids += [x for x in [d["delivery_id"], o.report_id, s.report_id] if x]
            if o.status != "confirmed":
                pending.append(f"{d['delivery_id']} outcome {o.status}")
            if s.status != "confirmed":
                pending.append(f"{d['delivery_id']} {metric} {s.status}")
        outcome = sum(o.count for o in outs) if outs and all(o.status == "confirmed" for o in outs) else None
        num = sum(s.numerator for s in secs) if secs and all(s.status == "confirmed" for s in secs) else None
        den = sum(s.denominator for s in secs) if secs and all(s.status == "confirmed" for s in secs) else None
        rate = 100.0 * num / den if num is not None and den else None
        arm_results.append({
            "arm_id": arm_id, "deliveries": dids, "ads": sorted(set(ads)), "spend": round(spend, 2),
            "outcomes": outcome, "cpo": _r2(spend / outcome) if outcome else None,
            "secondary_num": num, "secondary_den": den, "secondary_rate": _r2(rate),
            "meets_limit": meets(rate, op, limit), "pending": pending,
            "label": drows[0]["assignment_method"].split(".")[0],
        })
    # What actually changed: verify against the served ad catalog.
    control_ads = arm_results[0]["ads"] if arm_results else []
    catalog_changes: list[str] = []
    mixed_payload = False
    for ar in arm_results[1:]:
        if len(ar["ads"]) > 1:
            mixed_payload = True
        for ad_id in ar["ads"]:
            for cad in control_ads:
                for ch in creative_diff(t.s.ads.get(cad, {}), t.s.ads.get(ad_id, {})):
                    if ch not in catalog_changes:
                        catalog_changes.append(ch)
    stated = [s for s in sentences(rows[0]["changed_element"]) if not re.match(
        r"(This is the|The caption opens|The button reads|Arm B contains|Use the (served )?ad catalog|The incumbent)", s)]
    for r in rows:
        for s in sentences(r["changed_element"]):
            if re.match(r"(The caption adds|Added an opening|The CTA changed|Primary ad copy language|The attachment changed|The product image changed)", s) and s not in stated:
                stated.append(s)
    held = _held_fixed(rows[0]["held_fixed"])
    if "CTA label" in catalog_changes:
        held = [h for h in held if "cta" not in h.lower()]
    varied = list(catalog_changes)
    for st in stated:
        both = re.search(r"changed in both (.+?) and (.+?)\.?$", st)
        if both:
            varied = [v for v in varied if v != "media asset"] + [both.group(1), both.group(2)]
        elif re.search(r"also reports|different|two captions", st, re.I):
            extra = _short_change(st)
            if not any(w in extra.lower() for w in ["cta"]) or "CTA label" not in varied:
                varied.append(extra)
    if "copy language" in varied and "caption language" in varied:
        varied.remove("caption language")
    if not varied:
        windows = []
        for ar in arm_results:
            segs = sorted((x for d in ar["deliveries"] for x in t.s.segments_by_delivery.get(d, []) if x["reported_on"] <= t.as_of),
                          key=lambda x: x["segment_start_ms"])
            if segs:
                windows.append(f"{ar['arm_id']} {ms_to_ts(segs[0]['segment_start_ms'])}\u2013{ms_to_ts(segs[-1]['segment_end_ms'])}")
        if len(windows) == len(arm_results) and len(set(w.split(' ', 1)[1] for w in windows)) > 1:
            varied = ["portion of the same master video that played (" + "; ".join(windows) + ")"]
    if not varied:
        varied = [_short_change(s) for s in stated if not s.startswith("The planned comparison")] or ["creative presentation"]
    varied = list(dict.fromkeys(varied))
    isolated = len(varied) == 1 and not mixed_payload
    random = any(re.search(r"random", r["assignment_method"], re.I) for r in rows)
    return {
        "comparison_id": comp["comparison_id"], "arms": arm_results, "varied": varied, "stated_change": stated,
        "held_fixed": held, "isolated": isolated, "randomized": random, "mixed_payload": mixed_payload,
        "reported_on": max(r["reported_on"] for r in rows), "source_ids": list(dict.fromkeys(source_ids)),
    }


def _held_fixed(text: str) -> list[str]:
    first = sentences(text)[0] if text else ""
    first = re.sub(r"^(Both arms shared|Same|Design controls and observed settings:|Across the arms, the test kept|"
                   r"For the [^,]+, the matched conditions were)\s*", "", first)
    first = re.sub(r"\s*fixed\.?$", "", first).rstrip(".")
    parts = [p.strip() for p in re.split(r",\s*(?:and\s+)?|\s+and\s+", first) if p.strip()]
    extra = [s.rstrip(".") for s in sentences(text)[1:] if re.search(r"held fixed", s)]
    for e in extra:
        parts += [p.strip() for p in re.split(r",\s*|\s+and\s+", re.sub(r"\s*held fixed", "", e)) if p.strip()]
    return parts


def _short_change(s: str) -> str:
    s = s.rstrip(".")
    if "CTA difference" in s:
        return "CTA label"
    if "PDF edition" in s:
        return "advertised PDF edition and destination"
    if "different languages" in s:
        return "caption language"
    if s.startswith("The caption adds"):
        return "added opening line"
    if s.startswith("Added an opening line"):
        return "added opening line"
    if s.startswith("The CTA changed"):
        return "CTA label"
    if s.startswith("Primary ad copy language"):
        return "copy language"
    if "attachment" in s:
        return "media attachment"
    return s[0].lower() + s[1:] if s else s


# ---------------------------------------------------------------------------
# Video segments: where viewers responded
# ---------------------------------------------------------------------------
def best_segment(t: Tools, delivery_ids: list[str]) -> dict | None:
    segs = []
    for did in delivery_ids:
        segs += t.get_video_segments(did)
    if not segs:
        return None
    segs.sort(key=lambda s: (s["delivery_id"], s["segment_start_ms"]))
    by_d: dict[str, list[dict]] = {}
    for s in segs:
        by_d.setdefault(s["delivery_id"], []).append(s)
    best = None
    for did, ss in by_d.items():
        opening = ss[0]
        for s in ss:
            rate = 100.0 * (s["cta_clicks"] or 0) / s["playbacks_at_start"] if s["playbacks_at_start"] else 0.0
            cand = {"segment": s, "rate": rate, "opening": opening,
                    "opening_rate": 100.0 * (opening["cta_clicks"] or 0) / opening["playbacks_at_start"] if opening["playbacks_at_start"] else 0.0,
                    "retention": s["playbacks_at_end"] / s["playbacks_at_start"] if s["playbacks_at_start"] else 0.0}
            if best is None or rate > best["rate"]:
                best = cand
    return best


# ---------------------------------------------------------------------------
# Delivery-dimension breakdowns (which split decides eligibility)
# ---------------------------------------------------------------------------
def breakdown_notes(scopes: list[dict]) -> list[dict]:
    notes = []
    for i, a in enumerate(scopes):
        for b in scopes[i + 1:]:
            diff = [k for k in DIMENSIONS if (a.get(k) or "") != (b.get(k) or "")]
            if len(diff) == 1 and a["eligible"] != b["eligible"]:
                el, inel = (a, b) if a["eligible"] else (b, a)
                notes.append({"dimension": diff[0], "eligible": el, "ineligible": inel})
    return notes


def scope_label(s: dict) -> str:
    bits = [s.get("region") or s.get("country")]
    extra = [x for x in [s.get("os"), s.get("channel"), s.get("language"), s.get("age_band")] if x]
    return f"{bits[0]} ({', '.join(extra)})" if extra else bits[0]


# ---------------------------------------------------------------------------
# Peer / reference benchmark comparability
# ---------------------------------------------------------------------------
def reference_review(t: Tools, delivery_id: str, req: dict, client_scopes: list[dict]) -> dict:
    d = t.s.deliveries.get(delivery_id)
    out: dict[str, Any] = {"delivery_id": delivery_id, "usable": False, "reasons": [], "source_ids": [delivery_id]}
    if not d:
        out["reasons"].append("reference delivery not found")
        return out
    ad = t.s.ads.get(d["ad_id"], {})
    scope = t.s.scopes.get(d["scope_id"], {})
    out.update({"ad_id": d["ad_id"], "brand": ad.get("brand"), "ad_source": ad.get("ad_source"), "scope": scope,
                "spend": float(d["spend_usd"]), "clicks": d["clicks"], "impressions": d["impressions"],
                "delivery_date": d["delivery_date"]})
    t.trace.log("reference_review", {"delivery_id": delivery_id}, [delivery_id, d["ad_id"], d["scope_id"]])
    reports = [r for r in t.s.outcomes_by_delivery.get(delivery_id, []) if r["reported_on"] <= t.as_of]
    out["source_ids"] += [r["report_id"] for r in reports]
    qual = read_outcome(reports, req["success_event"])
    out["outcome"] = qual
    events = sorted({r["event"] for r in reports})
    out["events"] = events
    defs = [r["measurement_definition"] for r in reports if r["measurement_definition"]]
    out["definitions"] = defs
    if ad.get("ad_source") == "peer" or (ad.get("campaign_id") and ad.get("campaign_id") != req["campaign_id"]):
        out["reasons"].append(f"{ad.get('brand', 'peer')} is a peer brand, not the client")
    if qual.status != "confirmed":
        out["reasons"].append(f"no settled {req['success_event']} count (only {', '.join(events) or 'no outcome reports'})")
    for df in defs:
        if re.search(r"partial|incomplete|window|rolling|placeholder|old dashboard|provisional", df, re.I):
            out["reasons"].append(f"measurement: {df}")
    if scope:
        if scope.get("case_id") and scope["case_id"] != req["case_id"]:
            out["reasons"].append("scope belongs to another request")
        if scope.get("eligible") == 0:
            out["reasons"].append("its audience scope is not eligible for this booking")
        cs = [s for s in client_scopes if s["eligible"]]
        if cs and not any((s.get("audience") or "") == (scope.get("audience") or "") for s in cs):
            out["reasons"].append(f"different audience ({scope.get('audience')})")
        if cs and not any(s.get("country") == scope.get("country") for s in cs):
            out["reasons"].append(f"different market ({scope.get('region') or scope.get('country')})")
    secs = [r for r in t.s.secondary_by_delivery.get(delivery_id, []) if r["reported_on"] <= t.as_of]
    out["source_ids"] += [r["report_id"] for r in secs]
    out["usable"] = not out["reasons"]
    return out
