"""Plan a client's own data: turn an uploaded table of ads and results into the
same dataset layout the agent reads, then run the unchanged planner on it."""
from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

REQUIRED = ["ad_id", "market", "platform", "spend_usd", "outcomes"]
OPTIONAL = ["ad_copy", "cta", "country", "audience", "channel", "os", "language", "max_spend_usd",
            "guardrail_numerator", "guardrail_denominator", "reported_on", "delivery_date", "impressions", "clicks", "guardrail_reported_on",
            "delivery_end_date", "ad_name"]
DATES = ["reported_on", "delivery_date", "guardrail_reported_on", "delivery_end_date"]
# Days returns, cancellations and the like get to arrive before a guardrail rate counts as settled.
SETTLE_DAYS = int(os.environ.get("SPENDGUARD_SETTLE_DAYS", "14"))
TEMPLATE = ",".join(REQUIRED + OPTIONAL) + "\n" + (
    "ad_1,California,Facebook,420,61,Try the new trainer,Shop Now,US,adults 25-44,facebook_feed,iOS,en-US,150,22,380,2026-11-20,2026-11-01,52000,1300,,,\n"
    "ad_2,California,Facebook,410,48,Built for everyday miles,Shop Now,US,adults 25-44,facebook_feed,iOS,en-US,150,17,350,2026-11-20,2026-11-01,50000,1100,,,\n"
    "ad_1,New York,Instagram,300,30,Try the new trainer,Shop Now,US,adults 25-44,instagram_feed,iOS,en-US,100,25,240,2026-11-20,2026-11-01,40000,900,,,\n")

OBJECTIVES = {"cost_per_outcome", "net_value"}
OPERATORS = {"<=", "<", ">=", ">"}


class UploadError(ValueError):
    pass


def _f(v: Any, name: str, row: int, required: bool = False) -> float | None:
    if v is None or str(v).strip() == "":
        if required:
            raise UploadError(f"row {row}: {name} is required")
        return None
    try:
        return float(str(v).replace(",", "").replace("$", ""))
    except ValueError as exc:
        raise UploadError(f"row {row}: {name} must be a number, got {v!r}") from exc


def _date(v: Any) -> date | None:
    try:
        return date.fromisoformat(str(v)) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(v)) else None
    except ValueError:
        return None


def parse_csv(text: str) -> list[dict]:
    rdr = csv.DictReader(io.StringIO(text.strip()))
    cols = [c.strip() for c in (rdr.fieldnames or [])]
    missing = [c for c in REQUIRED if c not in cols]
    if missing:
        raise UploadError(f"missing columns: {', '.join(missing)}")
    rows = []
    for i, raw in enumerate(rdr, start=2):
        r = {k.strip(): (v or "").strip() for k, v in raw.items() if k}
        if not any(r.values()):
            continue
        out = {k: r.get(k, "") for k in REQUIRED + OPTIONAL}
        for k in ["spend_usd", "outcomes"]:
            out[k] = _f(out[k], k, i, required=True)
        for k in ["max_spend_usd", "guardrail_numerator", "guardrail_denominator", "impressions", "clicks"]:
            out[k] = _f(out[k], k, i)
        if out["guardrail_numerator"] is not None and (out["guardrail_denominator"] or 0) < out["guardrail_numerator"]:
            raise UploadError(f"row {i}: guardrail_numerator cannot exceed guardrail_denominator")
        for k in DATES:
            if out[k] and _date(out[k]) is None:
                raise UploadError(f"row {i}: {k} must be a date like 2026-11-20, got {out[k]!r}")
        out["ad_name"] = " ".join(out["ad_name"].split())[:120]
        if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}", out["ad_id"]):
            raise UploadError(f"row {i}: ad_id should be letters, digits, - or _")
        rows.append(out)
    if not rows:
        raise UploadError("no data rows")
    if len(rows) > 2000:
        raise UploadError("at most 2,000 rows per upload")
    return rows


def validate_brief(b: dict) -> dict:
    out = {
        "brand": str(b.get("brand") or "").strip()[:80],
        "goal": str(b.get("goal") or "").strip()[:200],
        "budget_usd": float(b.get("budget_usd") or 0),
        "objective": b.get("objective") or "cost_per_outcome",
        "outcome_value_usd": float(b["outcome_value_usd"]) if b.get("outcome_value_usd") not in (None, "") else None,
        "success_event": re.sub(r"[^a-z0-9_]+", "_", str(b.get("success_event") or "qualifying_outcome").lower()).strip("_") or "qualifying_outcome",
        "secondary_metric": re.sub(r"[^a-z0-9_]+", "_", str(b.get("secondary_metric") or "").lower()).strip("_"),
        "secondary_operator": b.get("secondary_operator") or "<=",
        "secondary_limit_pct": float(b.get("secondary_limit_pct") or 0),
        "as_of": str(b.get("as_of") or date.today().isoformat()),
        "settle_days": SETTLE_DAYS if b.get("settle_days") in (None, "") else int(b["settle_days"]),
        "question": str(b.get("question") or "").strip()[:1000],
    }
    if not out["brand"]:
        raise UploadError("brand is required")
    if out["budget_usd"] <= 0:
        raise UploadError("budget_usd must be above 0")
    if out["objective"] not in OBJECTIVES:
        raise UploadError(f"objective must be one of {sorted(OBJECTIVES)}")
    if out["objective"] == "net_value" and not out["outcome_value_usd"]:
        raise UploadError("net_value needs outcome_value_usd")
    if out["secondary_operator"] not in OPERATORS:
        raise UploadError("secondary_operator must be <=, <, >= or >")
    if not 0 <= out["settle_days"] <= 90:
        raise UploadError("settle_days must be between 0 and 90")
    if _date(out["as_of"]) is None:
        raise UploadError("as_of must be YYYY-MM-DD")
    return out


SCHEMA = {
    "ads": "ad_id TEXT PRIMARY KEY, campaign_id TEXT, ad_copy TEXT, cta TEXT, media_path TEXT DEFAULT '', ad_source TEXT, brand TEXT, ad_name TEXT",
    "case_scopes": "scope_id TEXT PRIMARY KEY, case_id TEXT, country TEXT, region TEXT, audience TEXT, platform TEXT, channel TEXT, device TEXT, os TEXT, language TEXT, age_band TEXT, eligible INTEGER, max_spend_usd REAL",
    "delivery_report": "delivery_id TEXT PRIMARY KEY, scope_id TEXT, delivery_date TEXT, impressions INTEGER, clicks INTEGER, interactions INTEGER, video_starts INTEGER, spend_usd REAL, ad_id TEXT, delivery_end_date TEXT",
    "outcome_reports": "report_id TEXT PRIMARY KEY, delivery_id TEXT, event TEXT, stage TEXT, count INTEGER, reported_on TEXT, settles_on TEXT, measurement_definition TEXT",
    "secondary_reports": "report_id TEXT PRIMARY KEY, delivery_id TEXT, metric TEXT, numerator INTEGER, denominator INTEGER, window_days INTEGER, reported_on TEXT, settles_on TEXT",
    "ad_limits": "limit_id TEXT PRIMARY KEY, scope_id TEXT, ad_id TEXT, max_spend_usd REAL, remaining_capacity INTEGER, effective_on TEXT, reported_on TEXT, reason TEXT",
    "ab_tests": "comparison_id TEXT, arm_id TEXT, delivery_id TEXT, assignment_method TEXT, changed_element TEXT, held_fixed TEXT, reported_on TEXT",
    "video_segment_metrics": "segment_report_id TEXT PRIMARY KEY, delivery_id TEXT, segment_start_ms INTEGER, segment_end_ms INTEGER, playbacks_at_start INTEGER, playbacks_at_end INTEGER, cta_clicks INTEGER, reported_on TEXT",
}

def display_name(r: dict) -> str:
    """The ad's name as a person wrote it. Datasets saved before names were kept have only an id made
    from the name (Holiday_Gift), so put the spaces back; plain ids such as ad_1 stay as they are."""
    if r.get("ad_name"):
        return r["ad_name"]
    i = r["ad_id"]
    return i.replace("_", " ") if re.search(r"[A-Z]", i) else i


def with_names(x: Any, names: dict[str, str]) -> Any:
    """Replace ad ids with ad names inside display text, leaving the fields that hold ids alone."""
    names = {k: v for k, v in names.items() if k != v}
    if not names:
        return x
    find = re.compile(r"(?<![\w-])(" + "|".join(re.escape(k) for k in sorted(names, key=len, reverse=True)) + r")(?![\w-])")

    def walk(v: Any, key: str = "") -> Any:
        if isinstance(v, dict):
            return {k: walk(i, k) for k, i in v.items()}
        if isinstance(v, list):
            return [walk(i, key) for i in v]
        return find.sub(lambda m: names[m[1]], v) if isinstance(v, str) and not key.endswith("_id") and key != "reference" else v
    return walk(x)


def _scope_key(r: dict) -> tuple:
    return (r["market"], r["platform"], r.get("channel") or "", r.get("audience") or "")


def settling(brief: dict, rows: list[dict]) -> dict:
    """Which rows' guardrail counts are too new to trust.

    Returns arrive days after the order, so a guardrail counted one day after delivery always looks
    good. A row is settled once its guardrail was counted at least settle_days after its last delivery
    day. If an ad has settled rows in a market, its newer rows are left out of the plan; if it has none,
    its guardrail is pending and nothing is spent on it there.
    """
    days = int(brief.get("settle_days", SETTLE_DAYS))
    out: dict[str, Any] = {"days": days, "rows": {}, "waiting": []}
    if not brief.get("secondary_metric") or days == 0:
        return out
    default_report = brief["as_of"] if brief["as_of"] < "2100" else ""   # counts are as of the brief unless dated
    late, has_settled = {}, set()
    for i, r in enumerate(rows):
        if r.get("guardrail_numerator") is None:
            continue
        key = (r["ad_id"], *_scope_key(r))
        end = _date(r.get("delivery_end_date") or r.get("delivery_date") or "")
        counted = _date(r.get("guardrail_reported_on") or r.get("reported_on") or default_report)
        if end and counted and (counted - end).days >= days:
            has_settled.add(key)
        else:
            late[i] = (key, end, counted)
    for i, (key, end, counted) in late.items():
        mode = "skipped" if key in has_settled else "pending"
        ready = (end + timedelta(days=days)).isoformat() if end else None
        out["rows"][i] = {"mode": mode, "ready": ready}
        out["waiting"].append({"ad_id": key[0], "ad_name": display_name(rows[i]), "market": key[1], "platform": key[2], "mode": mode,
                               "delivered_to": end.isoformat() if end else None,
                               "counted_on": counted.isoformat() if counted else None, "ready_on": ready})
    return out


CASE_ID, CAMPAIGN_ID = "upload_case", "upload_campaign"


def _key(brief: dict, rows: list[dict]) -> str:
    return hashlib.sha256(json.dumps([brief, rows], sort_keys=True, default=str).encode()).hexdigest()[:16]


@lru_cache(maxsize=32)
def _materialize(key: str, payload: str) -> str:
    brief, rows = json.loads(payload)
    root = Path(tempfile.gettempdir()) / "spendguard_uploads" / key
    (root / "campaign_briefs").mkdir(parents=True, exist_ok=True)
    (root / "media").mkdir(exist_ok=True)
    dbs = {}
    for t, cols in SCHEMA.items():
        p = root / f"{t}.sqlite"
        p.unlink(missing_ok=True)
        c = sqlite3.connect(p)
        c.execute(f"create table {t} ({cols})")
        dbs[t] = c
    scopes: dict[tuple, str] = {}
    caps: dict[str, float] = {}
    ads_seen = set()
    unsettled = settling(brief, rows)["rows"]
    for i, r in enumerate(rows, start=1):
        wait = unsettled.get(i - 1)
        if wait and wait["mode"] == "skipped":
            continue
        key2 = _scope_key(r)
        if key2 not in scopes:
            sid = f"scope_{len(scopes) + 1}"
            scopes[key2] = sid
            dbs["case_scopes"].execute("insert into case_scopes values (?,?,?,?,?,?,?,?,?,?,?,?,?)", (
                sid, CASE_ID, r.get("country") or "", r["market"], r.get("audience") or "all eligible", r["platform"],
                r.get("channel") or r["platform"].lower(), "mobile", r.get("os") or "", r.get("language") or "", "18+", 1, None))
        sid = scopes[key2]
        if r.get("max_spend_usd") is not None:
            caps[sid] = max(caps.get(sid, 0.0), r["max_spend_usd"])
        if r["ad_id"] not in ads_seen:
            ads_seen.add(r["ad_id"])
            dbs["ads"].execute("insert into ads values (?,?,?,?,?,?,?,?)",
                               (r["ad_id"], CAMPAIGN_ID, r.get("ad_copy") or "", r.get("cta") or "", "", "campaign", brief["brand"], display_name(r)))
        did = f"delivery_{i}"
        day = r.get("delivery_date") or brief["as_of"]
        rep = r.get("reported_on") or (brief["as_of"] if brief["as_of"] < "2100" else day)
        dbs["delivery_report"].execute("insert into delivery_report values (?,?,?,?,?,?,?,?,?,?)", (
            did, sid, day, int(r.get("impressions") or 0), int(r.get("clicks") or 0), None, None, r["spend_usd"], r["ad_id"], r.get("delivery_end_date") or None))
        dbs["outcome_reports"].execute("insert into outcome_reports values (?,?,?,?,?,?,?,?)", (
            f"outcome-report_{i}", did, brief["success_event"], "outcome", int(r["outcomes"]), rep, None, None))
        if brief["secondary_metric"] and r.get("guardrail_numerator") is not None:
            counted = r.get("guardrail_reported_on") or rep
            end, got = _date(r.get("delivery_end_date") or r.get("delivery_date") or ""), _date(counted)
            window = max(0, (got - end).days) if end and got else None   # days the counts had to arrive
            dbs["secondary_reports"].execute("insert into secondary_reports values (?,?,?,?,?,?,?,?)", (
                f"secondary-report_{i}", did, brief["secondary_metric"], None if wait else int(r["guardrail_numerator"]),
                int(r["guardrail_denominator"]), window, counted, wait and wait["ready"]))
    for sid, cap in caps.items():
        dbs["case_scopes"].execute("update case_scopes set max_spend_usd=? where scope_id=?", (cap, sid))
    for c in dbs.values():
        c.commit()
        c.close()
    (root / "campaign_briefs" / "upload.md").write_text(
        f"# {brief['brand']} · {brief['goal'] or 'Uploaded campaign'}\n\n- **Campaign ID** `{CAMPAIGN_ID}`\n\n"
        f"## Success criteria\n\n- **Primary metric** Cost per {brief['success_event'].replace('_', ' ')}.\n"
        f"- **Qualifying outcome** {brief['success_event'].replace('_', ' ')}.\n\n## Budget\n\n"
        f"- **Total budget** USD {brief['budget_usd']:g}.\n", encoding="utf-8")
    return str(root)


def dataset_for(brief: dict, rows: list[dict]) -> Path:
    payload = json.dumps([brief, rows], sort_keys=True, default=str)
    return Path(_materialize(_key(brief, rows), payload))


def request_for(brief: dict, budget: float | None = None, limit: float | None = None, as_of: str | None = None) -> dict:
    return {
        "case_id": CASE_ID, "campaign_id": CAMPAIGN_ID,
        "question": brief.get("question") or f"Where should {brief['brand']} spend ${budget or brief['budget_usd']:g}?",
        "as_of": as_of or brief["as_of"], "decision_deadline": "", "budget_usd": f"{budget if budget is not None else brief['budget_usd']:g}",
        "objective": brief["objective"], "success_event": brief["success_event"],
        "outcome_value_usd": f"{brief['outcome_value_usd']:g}" if brief.get("outcome_value_usd") else "", "incentive_cost_usd": "",
        "secondary_metric": brief["secondary_metric"], "secondary_operator": brief["secondary_operator"],
        "secondary_limit_pct": f"{limit if limit is not None else brief['secondary_limit_pct']:g}",
    }
