"""Metric reconstruction from delivery-level records at the as_of cutoff."""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Report definitions that do not count as the client's settled qualifying outcome.
NON_AUTHORITATIVE = re.compile(
    r"placeholder|dashboard|provisional|operational|rolling|partial export|preview|tracked starts|"
    r"denominator for the old|numerator for the old|engaged sessions|paid outbound clicks",
    re.I,
)
PENDING_DEF = re.compile(r"review still open|pending", re.I)


def _r2(x: float | None) -> float | None:
    return None if x is None else round(x + 1e-12, 2)


@dataclass
class OutcomeRead:
    count: int | None
    status: str  # confirmed | pending | unavailable
    report_id: str | None
    settles_on: str | None = None
    superseded: list[str] = field(default_factory=list)
    ignored: list[str] = field(default_factory=list)


def read_outcome(reports: list[dict], event: str) -> OutcomeRead:
    """Pick the authoritative qualifying-outcome report for one delivery."""
    rel = [r for r in reports if r["stage"] == "outcome" and r["event"] == event]
    if not rel:
        return OutcomeRead(None, "unavailable", None)
    ignored = [r["report_id"] for r in rel if r["measurement_definition"] and NON_AUTHORITATIVE.search(r["measurement_definition"])]
    usable = [r for r in rel if r["report_id"] not in ignored]
    if not usable:
        return OutcomeRead(None, "unavailable", None, ignored=ignored)
    usable.sort(key=lambda r: (r["reported_on"], r["report_id"]))
    latest = usable[-1]
    superseded = [r["report_id"] for r in usable[:-1]]
    if latest["count"] is None:
        return OutcomeRead(None, "pending", latest["report_id"], latest["settles_on"], superseded, ignored)
    return OutcomeRead(int(latest["count"]), "confirmed", latest["report_id"], None, superseded, ignored)


@dataclass
class SecondaryRead:
    numerator: int | None
    denominator: int | None
    status: str
    report_id: str | None
    window_days: int | None = None
    settles_on: str | None = None
    metric: str | None = None


def read_secondary(reports: list[dict], metric: str) -> SecondaryRead:
    rel = [r for r in reports if r["metric"] == metric]
    if not rel:
        return SecondaryRead(None, None, "unavailable", None, metric=metric)
    rel.sort(key=lambda r: (r["reported_on"], r["report_id"]))
    latest = rel[-1]
    if latest["numerator"] is None:
        return SecondaryRead(None, latest["denominator"], "pending", latest["report_id"], latest["window_days"], latest["settles_on"], metric)
    if not latest["denominator"]:
        return SecondaryRead(latest["numerator"], latest["denominator"], "unavailable", latest["report_id"], latest["window_days"], None, metric)
    return SecondaryRead(int(latest["numerator"]), int(latest["denominator"]), "confirmed", latest["report_id"], latest["window_days"], None, metric)


def meets(value: float | None, op: str, limit: float) -> bool | None:
    if value is None:
        return None
    v = round(value, 6)
    if op == "<=":
        return v <= limit
    if op == ">=":
        return v >= limit
    if op == "<":
        return v < limit
    if op == ">":
        return v > limit
    return None


def funnel_counts(reports: list[dict]) -> dict[str, int]:
    out: dict[str, tuple[str, int]] = {}
    for r in reports:
        if r["stage"] != "funnel" or r["count"] is None:
            continue
        prev = out.get(r["event"])
        if prev is None or r["reported_on"] >= prev[0]:
            out[r["event"]] = (r["reported_on"], int(r["count"]))
    return {k: v[1] for k, v in out.items()}
