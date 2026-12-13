"""Clients a workspace adds itself: a brief plus rows of ad performance.

The rows are written into the same tables as the demo dataset, so the agent and
the evaluator read an uploaded client exactly as they read the demo ones.
"""
from __future__ import annotations

import csv
import io
import math
import re
import shutil
import sqlite3
import tempfile
import threading
from collections import OrderedDict
from datetime import date
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from .core import Context, DataStore, evaluator_module

MAX_ROWS = 5000
MAX_CSV_BYTES = 3_000_000
PREFIX = "custom_"

TEXT = ["ad_name", "ad_copy", "cta", "country", "region", "audience", "platform", "channel", "device", "os", "language"]
DATES = ["date", "reported_on", "outcomes_due", "limit_due"]
INTS = ["impressions", "clicks", "outcomes", "limit_numerator", "limit_denominator"]
MONEY = ["spend_usd", "max_spend_usd"]
COLUMNS = ["ad_name", "date", "country", "region", "audience", "platform", "channel", "device", "os", "language",
           "impressions", "clicks", "spend_usd", "outcomes", "outcomes_due", "limit_numerator", "limit_denominator", "limit_due",
           "reported_on", "max_spend_usd", "eligible", "ad_copy", "cta"]
MARKET = ["country", "region", "audience", "platform", "channel", "device", "os", "language"]
KEY = ["ad_name", *MARKET, "date"]

TEMPLATE = ",".join(COLUMNS) + """
Spring sale video,2026-12-01,US,Chicago,Gift shoppers,Instagram,instagram_feed,mobile,iOS,en-US,12000,310,140,21,,1,21,,2026-12-08,120,yes,Gifts that arrive on time.,Shop now
Spring sale carousel,2026-12-01,US,Chicago,Gift shoppers,Instagram,instagram_feed,mobile,iOS,en-US,11800,355,140,18,,3,18,,2026-12-08,120,yes,Ten gifts under $50.,Shop now
Spring sale video,2026-12-01,US,Boston,Gift shoppers,Facebook,facebook_feed,mobile,iOS,en-US,9000,240,120,14,,,14,2026-12-20,2026-12-08,90,yes,Gifts that arrive on time.,Shop now
"""


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


class ClientSettings(BaseModel):
    brand: str = Field(min_length=1, max_length=80)
    goal: str = Field("", max_length=160)
    question: str = Field("", max_length=2000)
    budget_usd: float = Field(gt=0, le=10_000_000)
    testing_allowance_usd: float = Field(0, ge=0, le=10_000_000)
    objective: Literal["cost_per_outcome", "max_confirmed_outcomes", "net_value"] = "cost_per_outcome"
    outcome: str = Field(min_length=2, max_length=80)
    outcome_value_usd: float | None = Field(None, gt=0, le=1_000_000)
    limit_metric: str = Field(min_length=2, max_length=80)
    limit_operator: Literal["<=", ">="] = "<="
    limit_pct: float = Field(ge=0, le=100)
    as_of: date | None = None  # blank means today
    decision_deadline: date | None = None

    @field_validator("brand", "goal", "question", "outcome", "limit_metric")
    @classmethod
    def one_line(cls, v: str) -> str:
        return " ".join(v.replace("·", "-").split())

    @model_validator(mode="after")
    def check(self):
        if self.objective == "net_value" and not self.outcome_value_usd:
            raise ValueError("Enter what one outcome is worth to plan for net value.")
        if not slug(self.outcome) or not slug(self.limit_metric) or not self.brand:
            raise ValueError("Use letters or numbers in the brand, outcome and limit names.")
        return self


class ImportProblem(ValueError):
    def __init__(self, problems: list[str]):
        super().__init__("; ".join(problems[:5]))
        self.problems = problems


def _number(raw: str, whole: bool) -> float | int:
    x = float(raw.replace("$", "").replace(",", "").strip())
    if not math.isfinite(x) or x < 0 or x > 1e12:
        raise ValueError
    if whole:
        if x != int(x):
            raise ValueError
        return int(x)
    return round(x, 2)


def parse_csv(text: str) -> list[dict]:
    """Read a CSV into clean rows. Blank cells are left out, so an update only touches what it fills in."""
    if len(text.encode()) > MAX_CSV_BYTES:
        raise ImportProblem(["The file is larger than 3 MB."])
    reader = csv.reader(io.StringIO(text.lstrip("﻿")))
    try:
        header = [slug(h) for h in next(reader)]
    except StopIteration:
        raise ImportProblem(["The file is empty."]) from None
    problems = []
    unknown = [h for h in header if h and h not in COLUMNS]
    if unknown:
        problems.append(f"Unknown columns: {', '.join(unknown[:6])}. Use the template's column names.")
    if len(set(header)) != len(header):
        problems.append("Two columns have the same name.")
    if "ad_name" not in header:
        problems.append("The ad_name column is missing.")
    if problems:
        raise ImportProblem(problems)
    rows = []
    for n, cells in enumerate(reader, start=2):
        if not any(c.strip() for c in cells):
            continue
        if len(rows) >= MAX_ROWS:
            raise ImportProblem([f"The file has more than {MAX_ROWS:,} rows."])
        row: dict[str, Any] = {}
        for col, cell in zip(header, cells):
            cell = cell.strip()
            if not cell:
                continue
            try:
                if col in DATES:
                    row[col] = date.fromisoformat(cell).isoformat()
                elif col in INTS or col in MONEY:
                    row[col] = _number(cell, whole=col in INTS)
                elif col == "eligible":
                    if cell.lower() not in {"yes", "no", "true", "false", "1", "0"}:
                        raise ValueError
                    row[col] = cell.lower() in {"yes", "true", "1"}
                else:
                    row[col] = " ".join(cell.split())[:2000]
            except ValueError:
                want = ("a date like 2026-12-31" if col in DATES else "yes or no" if col == "eligible"
                        else "a whole number, 0 or more" if col in INTS else "an amount, 0 or more")
                problems.append(f"Row {n}: {col} should be {want}, not “{cell[:40]}”.")
        row["_line"] = n
        if "ad_name" not in row:
            problems.append(f"Row {n}: ad_name is blank.")
        rows.append(row)
    if not rows and not problems:
        problems.append("The file has no data rows.")
    if problems:
        raise ImportProblem(problems)
    return rows


def _check(row: dict, where: str) -> list[str]:
    out = [f"{where}: {c} is missing." for c in ("ad_name", "date", "country", "spend_usd") if c not in row]
    num, den = row.get("limit_numerator"), row.get("limit_denominator")
    if num is not None and (den is None or num > den):
        out.append(f"{where}: limit_numerator needs a limit_denominator that is at least as large.")
    for due, have in (("outcomes_due", "outcomes"), ("limit_due", "limit_numerator")):
        if row.get(due) and row.get("date") and have not in row and row[due] < row.get("reported_on", row["date"]):
            out.append(f"{where}: {due} is before the date the row was reported.")
    if row.get("reported_on") and row.get("date") and row["reported_on"] < row["date"]:
        out.append(f"{where}: reported_on is before the ad ran.")
    return out


def merge_rows(existing: list[dict], incoming: list[dict], replace: bool) -> tuple[list[dict], dict[str, int], list[dict]]:
    """Apply an import. Returns (rows, counts, rows whose pending result has now arrived)."""
    rows = [] if replace else [dict(r) for r in existing]
    problems, arrived = [], []
    counts = {"added": 0, "updated": 0}
    start = len(rows)
    for inc in incoming:
        inc = dict(inc)
        where = f"Row {inc.pop('_line', '?')}"
        # a blank key cell matches anything, so "ad + country" is enough to update a limit metric
        key = {k: inc[k] for k in KEY if k in inc}
        hits = [] if replace else [r for r in rows[:start] if all(r.get(k) == v for k, v in key.items())]
        exact = [r for r in hits if all(r.get(k) == inc.get(k) for k in KEY)]
        hits = exact or hits
        if len(hits) > 1 and not all(k in inc for k in ("date", "country", "spend_usd")):
            problems.append(f"{where}: matches {len(hits)} existing rows. Add the date or market columns to pick one.")
            continue
        if len(hits) == 1:
            row = hits[0]
            before = dict(row)
            row.update(inc)
            for have, due in (("outcomes", "outcomes_due"), ("limit_numerator", "limit_due")):
                if have in row:
                    row.pop(due, None)
                    if have not in before:
                        arrived.append({"ad_name": row["ad_name"], "market": row.get("region") or row["country"], "what": have})
            counts["updated"] += 1
        else:
            row = inc
            rows.append(row)
            counts["added"] += 1
        problems += _check(row, where)
        if len(problems) > 20:
            break
    if len(rows) > MAX_ROWS:
        problems.append(f"That would make more than {MAX_ROWS:,} rows.")
    if problems:
        raise ImportProblem(problems)
    return rows, counts, arrived


def request_for(cid: str, st: ClientSettings) -> dict:
    as_of = (st.as_of or date.today()).isoformat()
    question = st.question or f"How should we split this budget across {st.brand}'s ads and markets?"
    return {"case_id": cid, "campaign_id": cid, "question": question, "as_of": as_of,
            "decision_deadline": st.decision_deadline.isoformat() if st.decision_deadline else "",
            "budget_usd": f"{st.budget_usd:.2f}".rstrip("0").rstrip("."), "objective": st.objective,
            "success_event": slug(st.outcome), "outcome_value_usd": str(st.outcome_value_usd or ""), "incentive_cost_usd": "",
            "secondary_metric": slug(st.limit_metric), "secondary_operator": st.limit_operator,
            "secondary_limit_pct": f"{st.limit_pct:g}", "split": "custom"}


SCHEMA = {
    "ads": "ad_id, campaign_id, ad_copy, cta, media_path, ad_source, brand, name",
    "case_scopes": "scope_id, case_id, country, region, audience, platform, channel, device, os, language, age_band, eligible, max_spend_usd",
    "delivery_report": "delivery_id, scope_id, delivery_date, impressions, clicks, interactions, video_starts, spend_usd, ad_id",
    "outcome_reports": "report_id, delivery_id, event, stage, count, reported_on, settles_on, measurement_definition",
    "secondary_reports": "report_id, delivery_id, metric, numerator, denominator, window_days, reported_on, settles_on",
    "ad_limits": "limit_id, scope_id, ad_id, max_spend_usd, remaining_capacity, effective_on, reported_on, reason",
    "ab_tests": "comparison_id, arm_id, delivery_id, assignment_method, changed_element, held_fixed, reported_on",
    "video_segment_metrics": "segment_report_id, delivery_id, segment_start_ms, segment_end_ms, playbacks_at_start, "
                             "playbacks_at_end, cta_clicks, reported_on",
}


def _tables(cid: str, st: ClientSettings, rows: list[dict]) -> dict[str, list[tuple]]:
    t: dict[str, list[tuple]] = {k: [] for k in SCHEMA}
    ads: dict[str, dict] = {}
    scopes: dict[tuple, dict] = {}
    for i, r in enumerate(rows, start=1):
        ad = ads.setdefault(r["ad_name"], {"id": f"ad_{len(ads) + 1}"})
        ad.update({k: r[k] for k in ("ad_copy", "cta") if k in r})
        market = tuple(r.get(k) for k in MARKET)
        sc = scopes.setdefault(market, {"id": f"scope_{len(scopes) + 1}", "cap": None, "eligible": True})
        if "max_spend_usd" in r:
            sc["cap"] = r["max_spend_usd"]
        if "eligible" in r:
            sc["eligible"] = r["eligible"]
        did, reported = f"delivery_{i}", r.get("reported_on", r["date"])
        t["delivery_report"].append((did, sc["id"], r["date"], r.get("impressions", 0), r.get("clicks", 0), None, None, r["spend_usd"], ad["id"]))
        t["outcome_reports"].append((f"outcome-report_{i}", did, slug(st.outcome), "outcome", r.get("outcomes"), reported, r.get("outcomes_due"), ""))
        t["secondary_reports"].append((f"secondary-report_{i}", did, slug(st.limit_metric), r.get("limit_numerator"),
                                       r.get("limit_denominator"), 0, reported, r.get("limit_due")))
    t["ads"] = [(a["id"], cid, a.get("ad_copy") or name, a.get("cta", ""), "", "campaign", st.brand, name) for name, a in ads.items()]
    t["case_scopes"] = [(s["id"], cid, m[0], m[1] or m[0], m[2] or "all audiences", m[3] or "all platforms", m[4] or "", *m[5:], None,
                         int(s["eligible"]), s["cap"]) for m, s in scopes.items()]
    return t


def _brief(cid: str, st: ClientSettings) -> str:
    goal = {"cost_per_outcome": "Lower the cost per", "max_confirmed_outcomes": "Get the most", "net_value": "Get the most net value from"}[st.objective]
    words = "at or below" if st.limit_operator == "<=" else "at or above"
    return (f"# {st.brand} · {st.goal or 'Campaign budget'}\n\n- **Campaign ID** `{cid}`\n\n## Success criteria\n\n"
            f"- **Primary metric** {goal} {st.outcome}.\n- **Qualifying outcome** {st.outcome}\n"
            f"- **Limit** Keep {st.limit_metric} {words} {st.limit_pct:g}%.\n\n## Budget\n\n"
            f"- **Total budget** USD {st.budget_usd:,.2f}\n- **Testing allowance** Up to USD {st.testing_allowance_usd:,.2f}\n")


_cache: OrderedDict[tuple, tuple[DataStore, Any]] = OrderedDict()
_lock = threading.Lock()


def context_for(record) -> Context:
    """Planning context for one uploaded client."""
    cid = f"{PREFIX}{record.id}"
    st = ClientSettings.model_validate(record.settings)
    key = (record.id, record.version, record.created_at)
    with _lock:
        hit = _cache.get(key)
        if hit:
            _cache.move_to_end(key)
    if not hit:
        tmp = Path(tempfile.mkdtemp(prefix="spendguard_"))
        try:
            for table, rows in _tables(cid, st, record.rows).items():
                conn = sqlite3.connect(tmp / f"{table}.sqlite")
                conn.execute(f"create table {table} ({SCHEMA[table]})")
                marks = ",".join("?" * len(SCHEMA[table].split(",")))
                conn.executemany(f"insert into {table} values ({marks})", rows)
                conn.commit()
                conn.close()
            (tmp / "campaign_briefs").mkdir()
            (tmp / "campaign_briefs" / f"{cid}.md").write_text(_brief(cid, st), encoding="utf-8")
            store = DataStore(tmp)
            hit = (store, evaluator_module().Raw(tmp))
            for conn in store._dbs.values():  # everything is in memory once loaded
                conn.close()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        with _lock:
            _cache[key] = hit
            while len(_cache) > 32:
                _cache.popitem(last=False)
    return Context(hit[0], hit[1], {cid: request_for(cid, st)})
