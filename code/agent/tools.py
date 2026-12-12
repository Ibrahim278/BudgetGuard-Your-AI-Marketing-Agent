"""Evidence retrieval tools.

Every tool reads the supplied CSV / SQLite / media files, never answers from
labels, and records each call in a trace so the evaluator can audit exactly
which evidence the agent looked at.
"""
from __future__ import annotations

import csv
import json
import os
import re
import sqlite3
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_DATASET = REPO_ROOT / "dataset"


def _rows(conn: sqlite3.Connection, sql: str, args: tuple = ()) -> list[dict]:
    cur = conn.execute(sql, args)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, r)) for r in cur.fetchall()]


@dataclass
class Trace:
    """Ordered log of tool calls for one request."""

    case_id: str
    calls: list[dict] = field(default_factory=list)

    def log(self, tool: str, args: dict, result_ids: list[str], note: str = "") -> None:
        self.calls.append({"tool": tool, "args": args, "returned": result_ids, "note": note})


class DataStore:
    """Read-only access to the dataset. Loaded once, shared across requests."""

    def __init__(self, dataset_dir: str | os.PathLike = DEFAULT_DATASET):
        self.root = Path(dataset_dir)
        self._dbs: dict[str, sqlite3.Connection] = {}
        for name in [
            "ads", "case_scopes", "delivery_report", "outcome_reports",
            "secondary_reports", "ad_limits", "ab_tests", "video_segment_metrics",
        ]:
            conn = sqlite3.connect(f"file:{self.root / (name + '.sqlite')}?mode=ro", uri=True)
            self._dbs[name] = conn
        self.ads = {r["ad_id"]: r for r in _rows(self._dbs["ads"], "select * from ads")}
        self.scopes = {r["scope_id"]: r for r in _rows(self._dbs["case_scopes"], "select * from case_scopes")}
        self.deliveries = {r["delivery_id"]: r for r in _rows(self._dbs["delivery_report"], "select * from delivery_report")}
        self.deliveries_by_scope: dict[str, list[dict]] = {}
        for d in self.deliveries.values():
            self.deliveries_by_scope.setdefault(d["scope_id"], []).append(d)
        self.outcomes_by_delivery = self._group("outcome_reports", "delivery_id")
        self.secondary_by_delivery = self._group("secondary_reports", "delivery_id")
        self.ab_by_delivery = self._group("ab_tests", "delivery_id")
        self.ab_by_comparison = self._group("ab_tests", "comparison_id")
        self.segments_by_delivery = self._group("video_segment_metrics", "delivery_id")
        self.limits_by_scope = self._group("ad_limits", "scope_id")
        self.scopes_by_case: dict[str, list[dict]] = {}
        for s in self.scopes.values():
            if s["case_id"]:
                self.scopes_by_case.setdefault(s["case_id"], []).append(s)
        self.briefs = self._load_briefs()

    def _group(self, table: str, key: str) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for r in _rows(self._dbs[table], f"select * from {table}"):
            out.setdefault(r[key], []).append(r)
        return out

    def _load_briefs(self) -> dict[str, dict]:
        briefs = {}
        for p in sorted((self.root / "campaign_briefs").glob("*.md")):
            text = p.read_text(encoding="utf-8")
            m = re.search(r"Campaign ID\*\*\s*`([^`]+)`", text)
            if not m:
                continue
            title = text.splitlines()[0].lstrip("# ").strip()
            budget = re.search(r"Total budget\*\*\s*USD\s*([\d,.]+)", text)
            test = re.search(r"Testing allowance\*\*\s*Up to USD\s*([\d,.]+)", text)
            primary = re.search(r"Primary metric\*\*\s*(.+)", text)
            qual = re.search(r"Qualifying outcome\*\*\s*(.+)", text)
            briefs[m.group(1)] = {
                "campaign_id": m.group(1),
                "file": f"campaign_briefs/{p.name}",
                "title": title,
                "brand": title.split("·")[0].strip(),
                "total_budget_usd": float(budget.group(1).replace(",", "")) if budget else None,
                "testing_allowance_usd": float(test.group(1).replace(",", "")) if test else None,
                "primary_metric": primary.group(1).strip() if primary else None,
                "qualifying_outcome": qual.group(1).strip() if qual else None,
                "text": text,
            }
        return briefs


def load_requests(path: str | os.PathLike) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


class Tools:
    """Tool surface the planner calls. Each call is traced."""

    def __init__(self, store: DataStore, trace: Trace, as_of: str):
        self.s = store
        self.trace = trace
        self.as_of = as_of

    # -- brief -------------------------------------------------------------
    def get_brief(self, campaign_id: str) -> dict | None:
        b = self.s.briefs.get(campaign_id)
        self.trace.log("get_brief", {"campaign_id": campaign_id}, [b["file"]] if b else [])
        return b

    # -- scopes ------------------------------------------------------------
    def list_case_scopes(self, case_id: str) -> list[dict]:
        scopes = self.s.scopes_by_case.get(case_id, [])
        self.trace.log("list_case_scopes", {"case_id": case_id}, [x["scope_id"] for x in scopes])
        return scopes

    def get_ad_limits(self, scope_id: str) -> list[dict]:
        rows = self.s.limits_by_scope.get(scope_id, [])
        visible = [r for r in rows if r["reported_on"] <= self.as_of]
        self.trace.log("get_ad_limits", {"scope_id": scope_id, "as_of": self.as_of},
                       [r["limit_id"] for r in visible],
                       note=f"{len(rows) - len(visible)} limit records reported after as_of hidden")
        return visible

    # -- performance -------------------------------------------------------
    def query_performance(self, scope_id: str) -> list[dict]:
        """Deliveries in a scope with outcome and secondary reports visible at as_of."""
        out = []
        for d in sorted(self.s.deliveries_by_scope.get(scope_id, []), key=lambda x: x["delivery_id"]):
            if d["delivery_date"] > self.as_of:
                continue
            outs = [o for o in self.s.outcomes_by_delivery.get(d["delivery_id"], []) if o["reported_on"] <= self.as_of]
            secs = [o for o in self.s.secondary_by_delivery.get(d["delivery_id"], []) if o["reported_on"] <= self.as_of]
            out.append({"delivery": d, "outcomes": outs, "secondary": secs})
        self.trace.log("query_performance", {"scope_id": scope_id, "as_of": self.as_of},
                       [x["delivery"]["delivery_id"] for x in out])
        return out

    def future_reports(self, delivery_id: str) -> dict:
        """Reports dated after as_of. Used only to explain timing (never to decide)."""
        outs = [o for o in self.s.outcomes_by_delivery.get(delivery_id, []) if o["reported_on"] > self.as_of]
        secs = [o for o in self.s.secondary_by_delivery.get(delivery_id, []) if o["reported_on"] > self.as_of]
        return {"outcomes": outs, "secondary": secs}

    # -- comparisons ------------------------------------------------------
    def get_ab_tests(self, delivery_ids: list[str]) -> list[dict]:
        comps: dict[str, list[dict]] = {}
        for did in delivery_ids:
            for row in self.s.ab_by_delivery.get(did, []):
                comps.setdefault(row["comparison_id"], [])
        result = []
        for cid in sorted(comps):
            arms = [r for r in self.s.ab_by_comparison[cid]]
            if any(a["reported_on"] > self.as_of for a in arms):
                continue
            result.append({"comparison_id": cid, "rows": arms})
        self.trace.log("get_ab_tests", {"deliveries": len(delivery_ids), "as_of": self.as_of},
                       [r["comparison_id"] for r in result])
        return result

    def get_video_segments(self, delivery_id: str) -> list[dict]:
        rows = [r for r in self.s.segments_by_delivery.get(delivery_id, []) if r["reported_on"] <= self.as_of]
        rows.sort(key=lambda r: r["segment_start_ms"])
        self.trace.log("get_video_segments", {"delivery_id": delivery_id}, [r["segment_report_id"] for r in rows])
        return rows

    # -- creative ---------------------------------------------------------
    def inspect_creative(self, ad_id: str) -> dict:
        ad = dict(self.s.ads.get(ad_id) or {})
        if not ad:
            self.trace.log("inspect_creative", {"ad_id": ad_id}, [])
            return {}
        ad["media"] = media_info(str(self.s.root), ad.get("media_path") or "")
        self.trace.log("inspect_creative", {"ad_id": ad_id}, [ad_id] + ([ad["media_path"]] if ad.get("media_path") else []))
        return ad

    def campaign_ads(self, campaign_id: str) -> list[dict]:
        ads = [a for a in self.s.ads.values() if a["campaign_id"] == campaign_id]
        self.trace.log("campaign_ads", {"campaign_id": campaign_id}, [a["ad_id"] for a in ads])
        return ads


@lru_cache(maxsize=None)
def media_info(root: str, rel: str) -> dict:
    """Local multimodal inspection: image size / dominant layout, video duration and keyframe cues."""
    if not rel:
        return {"type": "none"}
    path = Path(root) / rel
    info: dict[str, Any] = {"path": rel, "exists": path.exists()}
    if not path.exists():
        return info
    ext = path.suffix.lower()
    if ext in {".jpg", ".jpeg", ".png", ".webp"}:
        info["type"] = "image"
        try:
            from PIL import Image  # type: ignore

            with Image.open(path) as im:
                info["width"], info["height"] = im.size
                info["orientation"] = "portrait" if im.size[1] > im.size[0] else ("square" if im.size[0] == im.size[1] else "landscape")
        except Exception as exc:  # pragma: no cover
            info["error"] = str(exc)
    elif ext in {".mp4", ".mov", ".webm"}:
        info["type"] = "video"
        try:
            out = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=width,height,codec_type",
                 "-of", "json", str(path)], capture_output=True, text=True, timeout=30)
            meta = json.loads(out.stdout or "{}")
            info["duration_s"] = round(float(meta.get("format", {}).get("duration", 0.0)), 2)
            for st in meta.get("streams", []):
                if st.get("codec_type") == "video":
                    info["width"], info["height"] = st.get("width"), st.get("height")
                if st.get("codec_type") == "audio":
                    info["has_audio"] = True
        except Exception as exc:  # pragma: no cover
            info["error"] = str(exc)
    else:
        info["type"] = "other"
    return info
