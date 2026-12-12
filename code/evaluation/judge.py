"""Optional Claude judge for the written parts of each plan.

The deterministic checks in main.py decide PASS/FAIL. The judge adds a second
opinion on what those checks cannot score well: whether the rationale answers
the client's question, stays grounded in the cited evidence, agrees with the
allocations, and reads clearly. It runs only when credentials are present.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from agent.llm import LLM  # noqa: E402

JUDGE_SYSTEM = """You grade one marketing budget plan written by an AI agent.
You get the client request, the plan's allocations, metrics, comparisons, creative recommendations,
evidence references and rationale. Score each criterion from 1 (poor) to 5 (excellent):

- answers_question: the rationale directly answers what the client asked, including any specific ask.
- grounded: every claim and number in the rationale is supported by the plan JSON or the cited evidence.
- consistent: the rationale agrees with the allocations and the unallocated amount.
- actionable: creative recommendations and proposed tests are specific enough to brief and run.
- clarity: a busy marketing lead can follow it.

List concrete issues (empty list when none). Be strict; do not reward length."""

CRITERIA = ["answers_question", "grounded", "consistent", "actionable", "clarity"]
JUDGE_SCHEMA = {"type": "object", "properties": {
    **{c: {"type": "integer", "enum": [1, 2, 3, 4, 5]} for c in CRITERIA},
    "issues": {"type": "array", "items": {"type": "string"}}},
    "required": CRITERIA + ["issues"], "additionalProperties": False}


def judge_cases(llm: LLM, reqs: dict[str, dict], rows: dict[str, dict], every: int = 10) -> list[dict]:
    out = []
    ids = sorted(rows)[::max(1, every)]
    for cid in ids:
        req, row = reqs.get(cid), rows[cid]
        if not req:
            continue
        payload = {"request": req, "plan": {k: (json.loads(v) if k.endswith("_json") else v) for k, v in row.items()}}
        res = llm.json_call("judge", JUDGE_SYSTEM,
                            [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, sort_keys=True)}],
                            JUDGE_SCHEMA, max_tokens=3000)
        if res:
            out.append({"case_id": cid, **res})
    return out


def judge_section(llm: LLM, graded: list[dict]) -> list[str]:
    if not llm.enabled:
        return ["## Model judge", "", f"Not run: {llm.reason}. Run with credentials to add Claude's scores "
                "for answer quality, grounding, consistency, actionability and clarity.", ""]
    lines = ["## Model judge", "",
             f"Claude ({llm.model}) graded {len(graded)} cases (every 10th case_id) on a 1 to 5 scale. "
             f"Calls {llm.usage['calls']}, reused from cache {llm.usage['cached_answers']}, errors {llm.usage['errors']}, "
             f"cost ${llm.cost_usd():.4f}. These scores are advisory; the verdicts above come from the deterministic checks.", ""]
    if graded:
        avg = {c: sum(g[c] for g in graded) / len(graded) for c in CRITERIA}
        lines += ["| " + " | ".join(CRITERIA) + " |", "| " + " | ".join("---" for _ in CRITERIA) + " |",
                  "| " + " | ".join(f"{avg[c]:.2f}" for c in CRITERIA) + " |", "",
                  "| case_id | " + " | ".join(CRITERIA) + " | issues |", "| --- |" + " --- |" * (len(CRITERIA) + 1)]
        for g in graded:
            iss = "; ".join(g["issues"]).replace("|", "/") or "none"
            lines.append(f"| {g['case_id']} | " + " | ".join(str(g[c]) for c in CRITERIA) + f" | {iss} |")
        lines.append("")
    return lines
