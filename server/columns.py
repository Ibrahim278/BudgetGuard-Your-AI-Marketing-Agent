"""Read ordinary ad exports: find the header row, guess which column is which, and convert to the upload format.

Meta, Google Ads and store reports name their columns differently, put totals in the rows and write
dates and numbers in local styles. inspect() proposes a match for a person to confirm; convert() applies
it and says what it changed or skipped. Nothing is guessed silently: anything uncertain becomes a note.
"""
from __future__ import annotations

import csv
import hashlib
import io
import re
from datetime import date, datetime

from .uploads import DATES, OPTIONAL, REQUIRED, UploadError

NUMERIC = ["spend_usd", "outcomes", "max_spend_usd", "guardrail_numerator", "guardrail_denominator", "impressions", "clicks"]
EMPTY = {"", "-", "--", "—", "n/a", "null"}
MAX_ROWS = 20_000
BOTH = REQUIRED + OPTIONAL

# First match wins, so the more specific names come first.
ALIASES: dict[str, list[str]] = {
    "ad_id": ["ad_id", "ad name", "ad", "creative name", "utm content", "order utm content", "ad id"],
    "market": ["market", "region", "region (matched)", "dma region", "state", "shipping region", "location",
               "country", "country/territory", "country/territory (matched)", "shipping country"],
    "platform": ["platform", "publisher platform", "network", "utm source", "order utm source"],
    "spend_usd": ["spend_usd", "amount spent", "cost", "spend", "ad spend", "total spent"],
    "outcomes": ["outcomes", "fulfilled orders", "purchases", "website purchases", "orders", "conversions", "conv.", "results"],
    "ad_copy": ["ad_copy", "ad copy", "primary text", "body", "text"],
    "cta": ["cta", "call to action"],
    "country": ["country", "country/territory", "country/territory (matched)", "shipping country"],
    "audience": ["audience", "audience segment"],
    "channel": ["channel", "placement"],
    "max_spend_usd": ["max_spend_usd", "max spend", "spend cap"],
    "guardrail_numerator": ["guardrail_numerator", "returns", "returned orders", "refunds", "refunded orders", "cancellations", "uninstalls"],
    "guardrail_denominator": ["guardrail_denominator", "fulfilled orders", "orders", "purchases", "website purchases", "installs"],
    "reported_on": ["reported_on", "reported on"],
    "guardrail_reported_on": ["guardrail_reported_on"],
    "delivery_date": ["delivery_date", "day", "date", "reporting starts", "start date"],
    "delivery_end_date": ["delivery_end_date", "reporting ends", "end date"],
    "impressions": ["impressions", "impr."],
    "clicks": ["clicks", "link clicks", "clicks (all)"],
    "os": ["os"],
    "language": ["language"],
}


def norm(h: str) -> str:
    return re.sub(r"\s+", " ", str(h or "").replace("﻿", "").strip().lower())


def _base(h: str) -> str:
    """'Amount spent (USD)' and 'Cost (EUR)' match like 'amount spent' and 'cost'."""
    return re.sub(r" \([a-z]{3}\)$", "", norm(h))


KNOWN = {a for v in ALIASES.values() for a in v}


def read_table(text: str) -> tuple[list[str], list[dict]]:
    """Headers and rows, whatever the separator and however many title lines come first."""
    text = text.replace("﻿", "").replace("\x00", "").strip("\r\n")
    best: tuple[int, int, list[list[str]]] | None = None
    for sep in (",", "\t", ";"):
        rows = []
        for i, r in enumerate(csv.reader(io.StringIO(text), delimiter=sep)):
            if i > MAX_ROWS + 10:
                raise UploadError(f"at most {MAX_ROWS:,} rows per file")
            rows.append(r)
        for i, r in enumerate(rows[:10]):
            score = sum(1 for h in r if _base(h) in KNOWN)
            if best is None or score > best[0] or (score == best[0] == 0 and len(r) > len(best[2][best[1]])):
                best = (score, i, rows)
    if best is None or len(best[2][best[1]]) < 2:
        raise UploadError("couldn't find a header row. Export the report as CSV, with one column per metric")
    _, at, rows = best
    heads, seen = [], {}
    for h in rows[at]:                       # repeated names stay distinguishable
        h = h.strip()
        seen[h] = seen.get(h, 0) + 1
        heads.append(h if seen[h] == 1 else f"{h} #{seen[h]}")
    out = [dict(zip(heads, [*r, *[""] * (len(heads) - len(r))])) for r in rows[at + 1:] if any(c.strip() for c in r)]
    return [h for h in heads if h], out


def _source(heads: set[str]) -> str:
    if set(REQUIRED) <= heads:
        return "budgetguard"
    if "amount spent" in heads:
        return "meta"
    if "cost" in heads and heads & {"impr.", "currency code", "campaign type", "conversions", "conv."}:
        return "google_ads"
    if any(h.startswith(("utm ", "order utm ")) for h in heads) or {"financial status", "lineitem name"} <= heads:
        return "store"
    return "other"


def guess(headers: list[str]) -> dict[str, str]:
    by: dict[str, str] = {}
    for h in headers:
        by.setdefault(_base(h), h)
    out = {}
    for field, names in ALIASES.items():
        hit = next((by[n] for n in names if n in by), None)
        if hit:
            out[field] = hit
    if out.get("country") == out.get("market"):
        out.pop("country", None)
    if "guardrail_numerator" not in out:      # a denominator means nothing on its own
        out.pop("guardrail_denominator", None)
    if _base(out.get("delivery_date", "")) in ("day", "date"):   # one row per day: the report's end date isn't the row's
        out.pop("delivery_end_date", None)
    return out


def inspect(text: str) -> dict:
    headers, rows = read_table(text)
    src = _source({_base(h) for h in headers})
    mapping = guess(headers)
    constants = {}
    if "platform" not in mapping and src in ("meta", "google_ads"):
        constants["platform"] = "Meta" if src == "meta" else "Google Ads"
    order = date_order([r.get(mapping[f], "") for f in DATES if f in mapping for r in rows])
    return {"source": src, "ready": set(REQUIRED) <= {h.strip() for h in text.strip().split("\n", 1)[0].split(",")}, "headers": headers, "row_count": len(rows),
            "mapping": mapping, "constants": constants, "date_order": order,
            "samples": {h: next((r[h].strip()[:60] for r in rows if r.get(h, "").strip()), "") for h in headers},
            "missing": [f for f in REQUIRED if f not in mapping and f not in constants]}


# -- values -------------------------------------------------------------------
def number(v: str, what: str, line: int) -> float | None:
    s = re.sub(r"[\s$€£¥ ]|USD|EUR|GBP", "", str(v or ""))
    if s.lower() in EMPTY:
        return None
    if re.fullmatch(r"-?\d{1,3}(\.\d{3})+,\d+|-?\d+,\d{1,2}", s):     # 1.234,56
        s = s.replace(".", "").replace(",", ".")
    try:
        x = float(s.replace(",", ""))
    except ValueError as exc:
        raise UploadError(f"row {line}: {what} should be a number, got {str(v)[:40]!r}") from exc
    if not 0 <= x < 1e12:                     # also refuses nan and inf
        raise UploadError(f"row {line}: {what} can't be {str(v)[:40]!r}")
    return x


SLASHED = re.compile(r"(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})\b")


def date_order(values: list[str]) -> str:
    """'mdy' or 'dmy' when the dates settle it, 'ambiguous' when they don't, '' when the question doesn't arise."""
    hits = [m for m in (SLASHED.match(str(v).strip()) for v in values) if m]
    if not hits:
        return ""
    if any(int(m[1]) > 12 for m in hits):
        return "dmy"
    return "mdy" if any(int(m[2]) > 12 for m in hits) else "ambiguous"


def iso_date(v: str, order: str, what: str, line: int) -> str:
    s = str(v or "").strip()
    if s.lower() in EMPTY:
        return ""
    try:
        m = SLASHED.match(s)
        if m:
            a, b, y = int(m[1]), int(m[2]), int(m[3])
            return date(y, b, a).isoformat() if order == "dmy" else date(y, a, b).isoformat()
        m = re.match(r"(\d{4})[-/](\d{1,2})[-/](\d{1,2})", s)
        if m:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        for f in ("%b %d, %Y", "%B %d, %Y", "%d %b %Y", "%d %B %Y"):
            try:
                return datetime.strptime(s, f).date().isoformat()
            except ValueError:
                continue
    except ValueError:
        pass
    raise UploadError(f"row {line}: {what} isn't a date we can read: {s[:40]!r}. Try 2026-11-20")


def slug(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_\-]+", "_", name.strip()).strip("_")
    if not s:                                 # a name with no Latin letters or digits still needs its own id
        return "ad_" + hashlib.sha256(name.encode()).hexdigest()[:8]
    return s if len(s) <= 40 else f"{s[:31]}_{hashlib.sha256(name.encode()).hexdigest()[:8]}"


class _Ids:
    """One id per distinct ad. Two ads that share a name but not a platform id stay separate."""

    def __init__(self) -> None:
        self.by_ad: dict[tuple[str, str], str] = {}
        self.used: set[str] = set()
        self.renamed = False

    def __call__(self, name: str, uid: str) -> str:
        key = (name, uid)
        if key not in self.by_ad:
            base = new = slug(name)
            n = 2
            while new.lower() in self.used:
                new, n = f"{base[:36]}_{n}", n + 1
            self.used.add(new.lower())
            self.renamed |= new != name
            self.by_ad[key] = new
        return self.by_ad[key]


def convert(text: str, mapping: dict[str, str], constants: dict[str, str], order: str = "") -> dict:
    headers, rows = read_table(text)
    mapping = {k: v for k, v in mapping.items() if v}
    constants = {k: v.strip() for k, v in constants.items() if v and v.strip() and k not in mapping}
    for f, h in mapping.items():
        if f not in BOTH or h not in headers:
            raise UploadError(f"can't match {f} to {h!r}")
    if set(constants) - {"market", "platform"}:
        raise UploadError("only market and platform can be the same for every row")
    missing = [f for f in REQUIRED if f not in mapping and f not in constants]
    if missing:
        raise UploadError(f"choose a column for: {', '.join(missing)}")
    if ("guardrail_numerator" in mapping) != ("guardrail_denominator" in mapping):
        raise UploadError("the guardrail needs both columns: for example returns, and the orders they came from")

    notes: list[str] = []
    cells = {f: [r.get(h, "") for r in rows] for f, h in mapping.items()}
    found = date_order([v for f in DATES if f in cells for v in cells[f]])
    use = found if found in ("mdy", "dmy") else (order if order in ("mdy", "dmy") else "mdy")
    if found == "ambiguous":
        notes.append(f"Dates like 05/06/2026 were read as {'day/month' if use == 'dmy' else 'month/day'}/year.")
    uid_col = next((h for h in headers if _base(h) == "ad id" and h != mapping["ad_id"]), None)
    ids, out, no_ad, zeros, fractions = _Ids(), [], 0, 0, False
    for i, r in enumerate(rows):
        line, get = i + 1, (lambda f: str(r.get(mapping[f], "")).strip() if f in mapping else constants.get(f, ""))
        name, uid = get("ad_id"), str(r.get(uid_col, "")).strip() if uid_col else ""
        if name.lower() in EMPTY:
            name = uid
        first = next((str(v).strip() for v in r.values() if str(v).strip()), "")
        if name.lower() in EMPTY or re.match(r"(grand )?totals?\b(:| |$)", first, re.I):
            no_ad += 1
            continue
        rec = {f: get(f) for f in BOTH}
        for f in NUMERIC:
            rec[f] = number(rec[f], f, line)
        if rec["spend_usd"] is None and rec["outcomes"] is None:
            no_ad += 1
            continue
        if rec["outcomes"] is None:           # ad platforms leave the cell empty when nothing happened
            rec["outcomes"], zeros = 0.0, zeros + 1
        rec["spend_usd"] = rec["spend_usd"] or 0.0
        for f in ("outcomes", "guardrail_numerator", "guardrail_denominator", "impressions", "clicks"):
            if rec[f] is not None and rec[f] != int(rec[f]):
                rec[f], fractions = float(int(rec[f])), True
        for f in DATES:
            rec[f] = iso_date(rec[f], use, f, line)
        for f in ("market", "platform"):
            if rec[f].lower() in EMPTY:
                rec[f] = "Unknown"
        rec["ad_id"] = ids(name, uid)
        rec["ad_copy"] = rec["ad_copy"] or name
        out.append(rec)
    if not out:
        raise UploadError("no rows with an ad and results")
    if len(out) > 2000:
        raise UploadError(f"{len(out):,} rows is over the 2,000 limit. Export totals per ad and market instead of per day")

    if no_ad:
        notes.append(f"Skipped {no_ad} row{'s' * (no_ad != 1)} with no ad or no numbers, usually totals.")
    if zeros:
        notes.append(f"{zeros} row{'s' * (zeros != 1)} had no outcome count and {'were' if zeros != 1 else 'was'} read as 0.")
    if fractions:
        notes.append("Part-counts such as 12.5 conversions were rounded down.")
    if ids.renamed:
        notes.append("Ad names were shortened to simple ids. The full name is kept as the ad copy.")
    currency = {m[1].upper() for h in (mapping.get("spend_usd", ""),) if (m := re.search(r"\(([A-Za-z]{3})\)\s*$", h))}
    cur_col = next((h for h in headers if norm(h) in ("currency", "currency code")), None)
    if cur_col:
        currency |= {str(r.get(cur_col, "")).strip().upper() for r in rows if re.fullmatch(r"[A-Za-z]{3}", str(r.get(cur_col, "")).strip())}
    if len(currency) > 1:
        raise UploadError(f"this file mixes currencies ({', '.join(sorted(currency))}). Export one currency at a time")
    if currency - {"USD"}:
        notes.append(f"Spend is in {currency.pop()} but the app labels it $. Enter the budget in the same currency.")
    kinds = next((h for h in headers if norm(h) in ("result indicator", "result type")), None)
    if kinds and _base(mapping["outcomes"]) == "results" and len({r[kinds].strip() for r in rows if r.get(kinds, "").strip()}) > 1:
        notes.append("Results mixes different kinds of result. Pick one outcome column, such as Purchases, to compare ads fairly.")
    if "guardrail_numerator" not in mapping:
        notes.append("There are no return counts here, so a plan with a guardrail will hold the money until you add them.")
    if "delivery_date" not in mapping:
        notes.append("There are no delivery dates, so BudgetGuard can't tell whether returns have had time to arrive.")
    return {"csv": write(out), "rows": len(out), "ads": len(ids.by_ad), "notes": notes}


def write(rows: list[dict]) -> str:
    cols = [c for c in BOTH if c in REQUIRED or any(r.get(c) not in (None, "") for r in rows)]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(cols)
    for r in rows:
        w.writerow(["" if r.get(c) is None else f"{r[c]:.10g}" if isinstance(r.get(c), float) else r.get(c, "") for c in cols])
    return buf.getvalue()


# -- returns from the store -----------------------------------------------------
def add_returns(ads: list[dict], text: str, counted_on: str) -> dict:
    """Fill the guardrail counts of parsed upload rows from a store report of orders and returns per ad."""
    headers, rows = read_table(text)
    m = guess(headers)
    need = [label for f, label in (("ad_id", "the ad (for example UTM content)"), ("guardrail_numerator", "Returns"),
                                   ("guardrail_denominator", "Orders")) if f not in m]
    if need:
        raise UploadError(f"the returns file needs a column for {' and '.join(need)}")
    ids: dict[str, set[str]] = {}
    for r in ads:
        for n in (r["ad_id"], r.get("ad_copy") or ""):
            if n:
                ids.setdefault(slug(n).lower(), set()).add(r["ad_id"])
    by_market = "market" in m
    got: dict[tuple, list[float]] = {}
    unknown = set()
    for i, r in enumerate(rows, start=1):
        name = r[m["ad_id"]].strip()
        num, den = number(r[m["guardrail_numerator"]], "returns", i), number(r[m["guardrail_denominator"]], "orders", i)
        if name.lower() in EMPTY or den is None:
            continue
        hit = ids.get(slug(name).lower(), set())
        if len(hit) != 1:
            unknown.add(name)
            continue
        t = got.setdefault((next(iter(hit)), norm(r[m["market"]]) if by_market else ""), [0.0, 0.0])
        t[0] += num or 0.0
        t[1] += den
    where: dict[tuple, list[int]] = {}
    for i, r in enumerate(ads):
        where.setdefault((r["ad_id"], norm(r["market"]) if by_market else ""), []).append(i)
    filled, split, unmatched = 0, 0, 0
    out = [dict(r) for r in ads]
    for key, (num, den) in got.items():
        at = where.get(key, [])
        if not at:
            unmatched += 1
        elif len(at) > 1:                     # one total can't be divided between several rows honestly
            split += 1
        else:
            if num > den:
                raise UploadError(f"{key[0]}: more returns ({num:g}) than orders ({den:g})")
            out[at[0]].update(guardrail_numerator=float(int(num)), guardrail_denominator=float(int(den)), guardrail_reported_on=counted_on)
            filled += 1
    if not filled:
        raise UploadError("no row in the returns file matches exactly one ad and market in your results")
    notes = [f"Added returns to {filled} of {len(ads)} rows. Check that both files cover the same dates."]
    if split:
        notes.append(f"{split} total{'s' * (split != 1)} could belong to several rows and {'were' if split != 1 else 'was'} left out. Export both files with one row per ad and market.")
    if unmatched or unknown:
        notes.append(f"{unmatched + len(unknown)} ad or market name{'s' * (unmatched + len(unknown) != 1)} in the returns file didn't match your results.")
    return {"csv": write(out), "rows": len(out), "filled": filled, "notes": notes}
