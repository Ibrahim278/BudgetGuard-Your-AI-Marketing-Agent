"""Client-ready exports of one plan: a one-page PDF and a CSV."""
from __future__ import annotations

import csv
import io
from xml.sax.saxutils import escape

from .core import Context


def usd(x: float | None) -> str:
    if x is None:
        return "n/a"
    return f"${x:,.0f}" if abs(x - round(x)) < 1e-9 else f"${x:,.2f}"


def words(s: str) -> str:
    return s.replace("_", " ")


def _facts(data: dict) -> dict:
    req, plan = data["request"], data["plan"]
    metrics = {(m["ad_variant_id"], m["scope"]["scope_id"]): m for m in plan["decision_metrics_json"]}
    conf = {(c["ad_id"], c["scope_id"]): c for c in data["confidence"]}
    rows = []
    for a in plan["allocations_json"]:
        key = (a["ad_variant_id"], a["scope"]["scope_id"])
        s, m, ad = data["scopes"].get(key[1], {}), metrics.get(key, {}), data["ads"].get(key[0], {})
        rows.append({"ad": ad.get("name") or key[0], "ad_id": key[0], "market": s.get("region") or s.get("country") or key[1],
                     "platform": s.get("platform", ""), "audience": s.get("audience", ""), "amount": a["allocation_usd"],
                     "primary": m.get("primary", {}), "secondary": m.get("secondary", {}), "confidence": conf.get(key, {}).get("level", "n/a")})
    return {"brand": (data["client"] or {}).get("brand", req["campaign_id"]), "rows": rows,
            "budget": float(req["budget_usd"]), "left": plan["unallocated_budget_usd"],
            "limit": f"{words(req['secondary_metric'])} {req['secondary_operator']} {req['secondary_limit_pct']}%"}


def safe_cell(v):
    """Stop spreadsheet apps from running text cells as formulas."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def to_csv(data: dict) -> str:
    f, req = _facts(data), data["request"]
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["client", "request", "evidence_up_to", "ad_id", "ad", "market", "platform", "audience", "allocation_usd",
                "past_result", "past_result_unit", "limit_metric", "limit_metric_pct", "limit_pct", "confidence"])
    lead = [f["brand"], req["case_id"], req["as_of"]]
    for r in f["rows"]:
        w.writerow([safe_cell(v) for v in [*lead, r["ad_id"], r["ad"], r["market"], r["platform"], r["audience"], r["amount"],
                                          r["primary"].get("value"), f"{words(req['objective'])} ({r['primary'].get('unit', '')})",
                                          words(req["secondary_metric"]), r["secondary"].get("value"), float(req["secondary_limit_pct"]),
                                          r["confidence"]]])
    w.writerow([safe_cell(v) for v in [*lead, "", "Unallocated", "", "", "", f["left"], "", "", "", "", "", ""]])
    return "﻿" + buf.getvalue()


def _latin(text: str) -> str:
    """The built-in PDF fonts cover Western European text only."""
    for a, b in {"≤": "<=", "≥": ">=", "→": "->", "‑": "-"}.items():
        text = text.replace(a, b)
    return escape(text.encode("cp1252", "ignore").decode("cp1252"))


def _clip(text: str, n: int) -> str:
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "…"


def to_pdf(data: dict, approval: str | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    f, req, plan = _facts(data), data["request"], data["plan"]
    blue, ink, mute, line = colors.HexColor("#257de0"), colors.HexColor("#191919"), colors.HexColor("#666666"), colors.HexColor("#e4e4e7")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12.5, textColor=ink)
    small = ParagraphStyle("s", parent=base, fontSize=7.5, leading=10, textColor=mute)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=15, spaceBefore=10, spaceAfter=4)
    right = ParagraphStyle("r", parent=base, alignment=2)
    P = lambda t, st=base: Paragraph(_latin(str(t)), st)  # noqa: E731

    story = [P(f"{f['brand']}: recommended budget split", h1),
             P(f"Request {req['case_id']} · evidence up to {req['as_of']}" + (f" · decide by {req['decision_deadline']}" if req.get("decision_deadline") else "")
               + (f" · {approval}" if approval else ""), small), Spacer(1, 6), P(_clip(req["question"], 420))]
    if data["overrides"]:
        story.append(P("What-if scenario: the budget, limit or cutoff differs from the client's request.", small))
    funded = f["budget"] - f["left"]
    cells = [[P("Budget", small), P("Recommended spend", small), P("Left unallocated", small), P("Client limit", small)],
             [P(usd(f["budget"])), P(usd(round(funded, 2))), P(usd(f["left"])), P(f["limit"])]]
    story += [Spacer(1, 8), Table(cells, colWidths=[110, 120, 110, 192], style=TableStyle([
        ("BOX", (0, 0), (-1, -1), .6, line), ("INNERGRID", (0, 0), (-1, -1), 0, colors.white), ("VALIGN", (0, 0), (-1, -1), "TOP")]))]

    story.append(P("Where the money goes", h2))
    if f["rows"]:
        table = [[P(h, small) for h in ("Ad", "Market", "Spend", words(req["objective"]), words(req["secondary_metric"]), "Confidence")]]
        for r in f["rows"][:12]:
            pv, sv = r["primary"], r["secondary"]
            table.append([P(_clip(r["ad"], 60)), P(f"{r['market']} · {r['platform']}"), P(usd(r["amount"]), right),
                          P(usd(pv.get("value")) if pv.get("unit") == "USD" else pv.get("value", "n/a"), right),
                          P(f"{sv.get('value')}% ({sv.get('numerator')}/{sv.get('denominator')})", right), P(r["confidence"])])
        story.append(Table(table, colWidths=[132, 120, 56, 74, 94, 56], repeatRows=1, style=TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), .8, blue), ("LINEBELOW", (0, 1), (-1, -1), .4, line), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
        if len(f["rows"]) > 12:
            story.append(P(f"{len(f['rows']) - 12} more funded options are in the CSV export.", small))
    else:
        story.append(P("Nothing qualifies for funding yet, so the whole budget stays unallocated."))

    story += [P("Why", h2), P(_clip(plan["rationale"], 1900))]
    tests = [c for c in plan["comparisons_json"] if c.get("status") == "proposed"]
    if tests:
        story += [P("Suggested test", h2), P(f"Vary {', '.join(tests[0]['varied'])}; keep {', '.join(tests[0]['held_fixed'])} the same.")]
    refs = plan["evidence_refs_json"]
    story.append(P("Evidence", h2))
    story += [P(f"{e['source_id']}: {_clip(e['detail'], 130)}", small) for e in refs[:10]]
    if len(refs) > 10:
        story.append(P(f"and {len(refs) - 10} more records, listed in the app.", small))
    checks = data["evaluation"]["checks"]
    story += [Spacer(1, 8), P(f"Independent checks passed: {sum(c['ok'] for c in checks)} of {len(checks)}. Confidence reflects sample size only. "
                              "Past results may not repeat at a higher spend. Prepared with SpendGuard.", small)]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=36, bottomMargin=30,
                            title=f"{_latin(f['brand'])} budget plan", author="SpendGuard")
    doc.build([KeepInFrame(doc.width, doc.height - 12, story, mode="shrink")])
    return buf.getvalue()


def filename(ctx: Context, data: dict, ext: str) -> str:
    import re

    brand = re.sub(r"[^A-Za-z0-9]+", "-", (data["client"] or {}).get("brand", "client")).strip("-") or "client"
    return f"{brand}-{data['request']['case_id']}-plan.{ext}"
