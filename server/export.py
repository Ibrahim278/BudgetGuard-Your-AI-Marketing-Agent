"""Client-ready exports of one plan: a one-page PDF (reportlab) and a spreadsheet-safe CSV.

Both take the API's plan response (request, plan, scopes, ads, client, confidence, evaluation).
"""
import csv
import io
import re
from xml.sax.saxutils import escape


def usd(x) -> str:
    if x is None:
        return "n/a"
    x = float(x)
    return f"${x:,.0f}" if abs(x - round(x)) < 1e-9 else f"${x:,.2f}"


def words(s: str) -> str:
    return (s or "").replace("_", " ")


def safe_cell(v):
    """Stop Excel and Sheets from running text that starts with = + - @ as a formula (CSV injection)."""
    return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v


def _market(scope: dict, scope_id: str) -> str:
    return scope.get("region") or scope.get("country") or scope_id


def _rows(data: dict) -> list[dict]:
    plan, conf = data["plan"], data.get("confidence") or {}
    funded = {(a["ad_variant_id"], a["scope"]["scope_id"]): a["allocation_usd"] for a in plan["allocations_json"]}
    out = []
    for m in plan["decision_metrics_json"]:
        key = (m["ad_variant_id"], m["scope"]["scope_id"])
        s = (data.get("scopes") or {}).get(key[1]) or {}
        why = m.get("excluded_because") or []
        ad = (data.get("ads") or {}).get(key[0]) or {}
        out.append({"ad_id": key[0], "ad": ad.get("ad_name") or ad.get("ad_copy") or key[0],
                    "market": _market(s, key[1]), "platform": s.get("platform", ""), "amount": funded.get(key, 0.0),
                    "funded": key in funded, "m": m, "confidence": (conf.get(f"{key[0]}|{key[1]}") or {}).get("level", "n/a"),
                    "why": "; ".join(why) if isinstance(why, list) else str(why)})
    return out


def to_csv(data: dict) -> str:
    req, plan = data["request"], data["plan"]
    brand = (data.get("client") or {}).get("brand", req.get("campaign_id", ""))
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\r\n")
    w.writerow(["case_id", "client", "evidence_up_to", "ad", "market", "platform", "allocation_usd", "spend_to_date_usd",
                "qualifying_outcomes", "primary_metric", "primary_value", "guardrail", "guardrail_value_pct",
                "guardrail_limit_pct", "meets_limit", "confidence", "excluded_because"])
    for r in _rows(data):
        m, sec = r["m"], r["m"].get("secondary") or {}
        w.writerow([safe_cell(v) for v in [req["case_id"], brand, req["as_of"], r["ad_id"], r["market"], r["platform"], r["amount"],
                                          m.get("spend_usd"), m.get("qualifying_outcomes"), m["primary"].get("name"), m["primary"].get("value"),
                                          sec.get("name"), sec.get("value"), sec.get("limit"), sec.get("meets_limit"), r["confidence"], r["why"]]])
    w.writerow([])
    for k, v in (("unallocated_usd", plan["unallocated_budget_usd"]), ("budget_usd", req["budget_usd"]), ("rationale", plan["rationale"])):
        w.writerow([k, safe_cell(v)])
    return "﻿" + buf.getvalue()   # BOM so Excel reads UTF-8


def _latin(text: str) -> str:
    """reportlab's built-in fonts cover Western European text only."""
    for a, b in {"≤": "<=", "≥": ">=", "→": "->", "‑": "-", "·": "-"}.items():
        text = text.replace(a, b)
    return escape(text.encode("cp1252", "ignore").decode("cp1252"))


def _clip(text: str, n: int) -> str:
    text = text or ""
    return text if len(text) <= n else text[: n - 1].rsplit(" ", 1)[0] + "..."


def to_pdf(data: dict, approval: str | None = None) -> bytes:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.platypus import KeepInFrame, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    req, plan = data["request"], data["plan"]
    brand = (data.get("client") or {}).get("brand", req.get("campaign_id", "Client"))
    rows = [r for r in _rows(data) if r["funded"]]
    budget, left = float(req["budget_usd"]), float(plan["unallocated_budget_usd"])
    limit = f"{words(req['secondary_metric'])} {req['secondary_operator']} {req['secondary_limit_pct']}%"

    blue, ink, mute, line = colors.HexColor("#2563eb"), colors.HexColor("#18181b"), colors.HexColor("#71717a"), colors.HexColor("#e4e4e7")
    base = ParagraphStyle("b", fontName="Helvetica", fontSize=9, leading=12.5, textColor=ink)
    small = ParagraphStyle("s", parent=base, fontSize=7.5, leading=10, textColor=mute)
    h1 = ParagraphStyle("h1", parent=base, fontName="Helvetica-Bold", fontSize=18, leading=22)
    h2 = ParagraphStyle("h2", parent=base, fontName="Helvetica-Bold", fontSize=11, leading=15, spaceBefore=10, spaceAfter=4)
    right = ParagraphStyle("r", parent=base, alignment=2)

    def P(t, st=base):
        return Paragraph(_latin(str(t)), st)

    sub = f"Request {req['case_id']} - evidence up to {req['as_of']}"
    if req.get("decision_deadline"):
        sub += f" - decide by {req['decision_deadline']}"
    if approval:
        sub += f" - {approval}"
    story = [P(f"{brand}: recommended budget split", h1), P(sub, small), Spacer(1, 6)]
    if req.get("question"):
        story.append(P(_clip(req["question"], 420)))
    if data.get("overrides"):
        story.append(P("What-if scenario: the budget, limit or cutoff differs from the client's request.", small))
    cells = [[P("Budget", small), P("Recommended spend", small), P("Left unallocated", small), P("Client limit", small)],
             [P(usd(budget)), P(usd(round(budget - left, 2))), P(usd(left)), P(limit)]]
    story += [Spacer(1, 8), Table(cells, colWidths=[110, 120, 110, 192], style=TableStyle([
        ("BOX", (0, 0), (-1, -1), .6, line), ("VALIGN", (0, 0), (-1, -1), "TOP")]))]

    story.append(P("Where the money goes", h2))
    if rows:
        table = [[P(h, small) for h in ("Ad", "Market", "Spend", words(req["objective"]), words(req["secondary_metric"]), "Confidence")]]
        for r in rows[:12]:
            pv, sv = r["m"]["primary"], r["m"].get("secondary") or {}
            table.append([P(_clip(r["ad"], 60)), P(f"{r['market']} - {r['platform']}"), P(usd(r["amount"]), right),
                          P(usd(pv.get("value")) if pv.get("unit") == "USD" else pv.get("value", "n/a"), right),
                          P(f"{sv.get('value')}% ({sv.get('numerator')}/{sv.get('denominator')})" if sv else "n/a", right), P(r["confidence"])])
        story.append(Table(table, colWidths=[132, 120, 56, 74, 94, 56], repeatRows=1, style=TableStyle([
            ("LINEBELOW", (0, 0), (-1, 0), .8, blue), ("LINEBELOW", (0, 1), (-1, -1), .4, line), ("VALIGN", (0, 0), (-1, -1), "TOP")])))
        if len(rows) > 12:
            story.append(P(f"{len(rows) - 12} more funded options are in the CSV export.", small))
    else:
        story.append(P("Nothing qualifies for funding yet, so the whole budget stays unallocated."))

    story += [P("Why", h2), P(_clip(plan["rationale"], 1900))]
    tests = [c for c in plan.get("comparisons_json") or [] if c.get("status") == "proposed"]
    if tests:
        t = tests[0]
        story += [P("Suggested test", h2), P(f"Vary {', '.join(t.get('varied') or [])}; keep {', '.join(t.get('held_fixed') or [])} the same.")]
    refs = plan.get("evidence_refs_json") or []
    if refs:
        story.append(P("Evidence", h2))
        story += [P(f"{((data.get('ads') or {}).get(e.get('source_id')) or {}).get('ad_name') or e.get('source_id')}: {_clip(str(e.get('detail', '')), 130)}", small) for e in refs[:10]]
        if len(refs) > 10:
            story.append(P(f"and {len(refs) - 10} more records, listed in the app.", small))
    checks = (data.get("evaluation") or {}).get("checks") or []
    story += [Spacer(1, 8), P(f"Independent checks passed: {sum(1 for c in checks if c['ok'])} of {len(checks)}. Confidence reflects sample "
                              "size only. Past results may not repeat at a higher spend. Prepared with BudgetGuard.", small)]

    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=letter, leftMargin=40, rightMargin=40, topMargin=36, bottomMargin=30,
                            title=f"{_latin(brand)} budget plan", author="BudgetGuard")
    doc.build([KeepInFrame(doc.width, doc.height - 12, story, mode="shrink")])
    return buf.getvalue()


def filename(data: dict, ext: str) -> str:
    brand = (data.get("client") or {}).get("brand") or "client"
    slug = re.sub(r"[^A-Za-z0-9]+", "-", brand).strip("-") or "client"
    return f"{slug}-{data['request']['case_id']}-plan.{ext}"


def response(data: dict, fmt: str, approval: str | None = None):
    """FastAPI download response for /export/{fmt} routes."""
    from fastapi import HTTPException
    from fastapi.responses import Response
    if fmt == "pdf":
        body, media = to_pdf(data, approval), "application/pdf"
    elif fmt == "csv":
        body, media = to_csv(data).encode("utf-8"), "text/csv; charset=utf-8"
    else:
        raise HTTPException(404, "format must be pdf or csv")
    return Response(body, media_type=media, headers={"Content-Disposition": f'attachment; filename="{filename(data, fmt)}"'})
