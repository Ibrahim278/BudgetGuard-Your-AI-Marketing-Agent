"""Turn a budget question typed in plain English into a planning request.

The planner needs a request anchored to a client's approved markets, so a new
question is mapped onto that client's most recent request and then overridden
with what the question states: budget, guardrail limit, evidence date. Claude
does the reading when it is switched on; otherwise a rule-based parser handles
the common phrasings, so the feature works with no API key.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

MONEY_RE = re.compile(r"\$\s?([\d,]+(?:\.\d+)?)\s*(k)?|([\d,]+(?:\.\d+)?)\s*(?:usd|dollars)", re.I)
PCT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%")
DATE_RE = re.compile(r"(20\d\d-\d\d-\d\d)")
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}
MONTH_RE = re.compile(r"\b(" + "|".join(MONTHS) + r")[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(20\d\d))?", re.I)

ASK_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["campaign_id", "budget_usd", "secondary_limit_pct", "as_of", "restated_question", "notes"],
    "properties": {
        "campaign_id": {"type": ["string", "null"], "description": "campaign_id of the client the question is about"},
        "budget_usd": {"type": ["number", "null"], "description": "budget to plan, if the question states one"},
        "secondary_limit_pct": {"type": ["number", "null"], "description": "guardrail limit in percent, if stated"},
        "as_of": {"type": ["string", "null"], "description": "evidence cutoff date YYYY-MM-DD, if stated"},
        "restated_question": {"type": "string", "description": "the question restated as a clear budget request to the planner"},
        "notes": {"type": "string", "description": "anything in the question the planner cannot honour, or empty"},
    },
}

ASK_SYSTEM = (
    "You turn a marketing manager's budget question into parameters for a deterministic ad-budget planner. "
    "Pick the client from the catalog by brand or product. Only fill budget, guardrail limit and date when the "
    "question states them; never invent numbers. Restate the question plainly, keeping any specific asks "
    "(for example cushion to the limit, outcomes per $100, can we commit today). Use notes for anything the "
    "planner cannot do, such as markets or ads outside the catalog."
)


def _num(s: str) -> float:
    return float(s.replace(",", ""))


def parse_rules(question: str, briefs: dict[str, dict], year_hint: str | None = None) -> dict[str, Any]:
    """Rule-based fallback: brand by name, first $ amount, first %, first date."""
    q = question.lower()
    campaign_id = None
    best = 0
    for cid, b in briefs.items():
        for name in {b["brand"].lower(), b["brand"].lower().replace("’", "'"), b["file"].split("/")[-1][:-3].replace("-", " ")}:
            if name and re.search(r"\b" + re.escape(name) + r"\b", q) and len(name) > best:
                campaign_id, best = cid, len(name)
    budget = None
    m = MONEY_RE.search(re.sub(r"\bper\s+\$\s?[\d,.]+k?", " ", question, flags=re.I))  # "per $100" is a unit, not a budget
    if m:
        budget = _num(m.group(1) or m.group(3)) * (1000 if m.group(2) else 1)
    limit = None
    p = PCT_RE.search(question)
    if p:
        limit = float(p.group(1))
    as_of = None
    d = DATE_RE.search(question)
    if d:
        as_of = d.group(1)
    else:
        mm = MONTH_RE.search(question)
        if mm:
            year = mm.group(3) or (year_hint or str(date.today().year))
            try:
                as_of = date(int(year), MONTHS[mm.group(1).lower()[:3]], int(mm.group(2))).isoformat()
            except ValueError:
                as_of = None
    return {"campaign_id": campaign_id, "budget_usd": budget, "secondary_limit_pct": limit, "as_of": as_of,
            "restated_question": question.strip(), "notes": "" if campaign_id else "No client named in the question."}


def parse_with_claude(llm, question: str, briefs: dict[str, dict]) -> dict[str, Any] | None:
    catalog = "\n".join(f"- {cid}: {b['brand']} · {b['title'].split('·')[-1].strip()} · goal: {b.get('primary_metric')}"
                        for cid, b in sorted(briefs.items()))
    content = [{"type": "text", "text": f"Client catalog:\n{catalog}\n\nQuestion:\n{question}"}]
    out = llm.json_call("ask_parse", ASK_SYSTEM, content, ASK_SCHEMA, max_tokens=1500)
    if not out or (out.get("campaign_id") and out["campaign_id"] not in briefs):
        return None
    return out


def base_request(campaign_id: str, requests: list[dict]) -> dict | None:
    """The client's most recent scored request; its markets and metrics anchor the new question."""
    own = [r for r in requests if r["campaign_id"] == campaign_id]
    if not own:
        return None
    scored = [r for r in own if r.get("split") == "test"] or own
    return max(scored, key=lambda r: (r["as_of"], int(r["case_id"].split("_")[1])))
