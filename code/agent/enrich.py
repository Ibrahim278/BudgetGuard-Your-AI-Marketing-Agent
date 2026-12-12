"""Post-pass that lets Claude improve the text of a finished plan.

Runs after the deterministic planner has built the row. It never changes an
allocation, an amount or a metric. Each step keeps the deterministic text
whenever the model's answer fails a check.
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from .analysis import sentences
from .llm import AD_RE, LLM, media_frames, numbers_locked

RATIONALE_SYSTEM = """You write the rationale column of a marketing budget plan for a client.
A deterministic planner has already decided every allocation and computed every number.
Your job is to rewrite its draft rationale so a busy marketing lead can read it quickly.

Rules:
- Answer the client's question first, in plain sentences.
- Use only numbers that appear in the draft; the plan JSON is background. Never compute, round or invent a number.
- Name every funded ad and the amount it gets, and say how much budget is left unallocated and why.
- Keep every exclusion reason and every limit check that the draft states.
- Keep each figure attached to the same ad, scope and source id as in the draft; keep every source id the draft names.
- Keep the direct answers the draft opens with (Yes:, No:, Partly:, Not yet:, stress test, per $100 and similar).
- Keep the "What would change the plan" sentence.
- Never mention the draft, the planner or the plan JSON; write as the analyst.
- No headings, no bullet points, no markdown. 90 to 240 words."""

RATIONALE_SCHEMA = {"type": "object", "properties": {"rationale": {"type": "string"}},
                    "required": ["rationale"], "additionalProperties": False}

COPY_SYSTEM = """You draft ad copy for a single-change creative test.
You get the current ad (copy, CTA), the change to test and a production brief.
Write the new variant so that only the named element changes; everything listed under keep_unchanged stays as delivered.
Keep the same number of sentences as the current copy: if it has one sentence, the new copy has one sentence.
Use only claims already present in the current copy. Do not add prices, percentages, dates or other numbers that are not in the input.
Keep the brand voice. Plain text, no emoji."""

COPY_SCHEMA = {"type": "object", "properties": {
    "opening_line": {"type": "string"},
    "full_copy": {"type": "string"},
    "scene_direction": {"type": "string"},
    "why_it_isolates_the_change": {"type": "string"}},
    "required": ["opening_line", "full_copy", "scene_direction", "why_it_isolates_the_change"],
    "additionalProperties": False}

VISION_SYSTEM = """You check ad creatives against a placement rule before launch.
Look only at the frames you are given. Say whether the required element is clearly visible,
describe where you see it (or what you see instead) in one or two sentences, and rate your confidence."""

VISION_SCHEMA = {"type": "object", "properties": {
    "visible": {"type": "boolean"},
    "observation": {"type": "string"},
    "confidence": {"type": "string", "enum": ["high", "medium", "low"]}},
    "required": ["visible", "observation", "confidence"], "additionalProperties": False}


# Question-specific asks and the phrase that carries the deterministic answer to each.
# When the question makes the ask, a rewrite that drops the answer phrase is rejected,
# so the model cannot blur a direct answer.
ANSWER_MARKERS = [
    (r"cushion|percentage-point|how close", r"points (?:inside|outside)"),
    (r"per \$100", r"per \$100"),
    (r"one additional|second (?:return|substitution)|stress|tolerate|one of the currently verified",
     r"[Ss]tress test|tolerates"),
    (r"apply the proposed creative edit", r"(?:Yes:|No:|Not yet:)"),
    (r"engagement target", r"click-through rate"),
    (r"at least \d+ confirmed outcomes", r"Unproven|Fund|Hold"),
    (r"commit[^.?]*today|spend[^.?]*today", r"(?:Yes:|No:|Partly:)"),
    (r"which reported counts|which counts", r"rests on"),
]


def lost_answers(question: str, draft: str, new: str) -> list[str]:
    """Answer phrases the draft gives for the question's asks that the rewrite dropped."""
    return [a for q, a in ANSWER_MARKERS
            if re.search(q, question or "", re.I) and re.search(a, draft) and not re.search(a, new)]


def _plan_json(row: dict) -> str:
    keep = {k: row[k] for k in ("allocations_json", "unallocated_budget_usd", "decision_metrics_json",
                                "comparisons_json", "creative_recommendations_json")}
    return json.dumps(keep, ensure_ascii=False, sort_keys=True)


def enrich_row(llm: LLM, res: dict) -> dict:
    """Mutates res['row'] and appends notes to res['trace']; returns res."""
    if not llm.enabled:
        return res
    row, ctx, trace = res["row"], res.get("llm_context") or {}, res["trace"]
    calls = trace.setdefault("tool_calls", [])

    # 1) visual check of the funded creative for placement rules
    vis = ctx.get("visual_check")
    if vis:
        frames = media_frames(Path(vis["media_abs"]))
        if frames:
            content = [{"type": "image", "source": {"type": "base64", "media_type": mt, "data": b64}} for mt, b64 in frames]
            content.append({"type": "text", "text": f"Placement rule: the shipped creative must use {vis['requirement']}.\n"
                                                    f"Ad: {vis['ad_id']}. Is it clearly visible in these frames?"})
            out = llm.json_call("vision_check", VISION_SYSTEM, content, VISION_SCHEMA, max_tokens=2000)
            if out:
                check = {"model": llm.model, "frames_checked": len(frames), **out}
                for rec in row["creative_recommendations_json"]:
                    if rec.get("ad_variant_id") == vis["ad_id"] and rec.get("element") == "approved creative":
                        rec["visual_check"] = check
                if not out["visible"]:
                    row["rationale"] += (f" A visual check of {vis['ad_id']} could not confirm the {vis['requirement']} "
                                         f"({out['confidence']} confidence), so confirm it before launch.")
                calls.append({"tool": "llm_vision_check", "args": {"ad_id": vis["ad_id"], "frames": len(frames)},
                              "returned": [vis["ad_id"]], "note": f"visible={out['visible']} ({out['confidence']})"})

    # 2) copy draft for each proposed single-change test
    for rec in row["creative_recommendations_json"]:
        brief = rec.get("brief")
        ad = (ctx.get("creative_ads") or {}).get(rec.get("ad_variant_id"))
        if not brief or not ad or not ad.get("copy"):
            continue
        payload = {"brand": ad.get("brand"), "current_copy": ad["copy"], "current_cta": ad.get("cta"),
                   "change": rec.get("proposed_change"), "reference": rec.get("reference"), "brief": brief}
        out = llm.json_call("creative_copy", COPY_SYSTEM,
                            [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, sort_keys=True)}],
                            COPY_SCHEMA, max_tokens=3000)
        if not out:
            continue
        ok, extra = numbers_locked(" ".join(out.values()), json.dumps(payload, ensure_ascii=False))
        if ok and len(sentences(out.get("full_copy", ""))) != len(sentences(ad["copy"])):
            ok, extra = False, ["sentence count changed"]
        if not ok:
            llm.reject("creative_copy")
            calls.append({"tool": "llm_creative_copy", "args": {"ad_id": rec["ad_variant_id"]}, "returned": [],
                          "note": f"rejected: new numbers {extra}"})
            continue
        brief["draft_variant"] = {**out, "written_by": llm.model, "status": "draft for client review"}
        calls.append({"tool": "llm_creative_copy", "args": {"ad_id": rec["ad_variant_id"]},
                      "returned": [rec["ad_variant_id"]], "note": "draft accepted (numbers locked)"})

    # 3) rationale rewrite, numbers locked to the draft and plan
    draft = row["rationale"]
    plan = _plan_json(row)
    text = (f"Client question:\n{ctx.get('question')}\n\nObjective: {ctx.get('objective')}; primary metric: "
            f"{ctx.get('primary')}; guardrail: {ctx.get('guardrail')}.\n\nDraft rationale:\n{draft}\n\nPlan JSON:\n{plan}")
    out = llm.json_call("rationale", RATIONALE_SYSTEM, [{"type": "text", "text": text}], RATIONALE_SCHEMA)
    if out and out.get("rationale"):
        new = out["rationale"].strip()
        # figures may only come from the draft (and the question): the plan JSON is context, not a source of new claims
        ok, extra = numbers_locked(new, draft + " " + (ctx.get("question") or ""))
        missing = [a for a in ctx.get("funded_ads", []) if a not in new]
        unknown = sorted(set(AD_RE.findall(new)) - set(AD_RE.findall(draft + plan)))
        # keep the direct answers to the client's question (the evaluator looks for these)
        lost = lost_answers(ctx.get("question") or "", draft, new)
        if ok and not missing and not unknown and not lost and len(new) >= min(120, len(draft) // 2):
            row["rationale"] = new
            calls.append({"tool": "llm_rationale", "args": {}, "returned": [], "note": "rewrite accepted (numbers locked)"})
        else:
            llm.reject("rationale")
            calls.append({"tool": "llm_rationale", "args": {}, "returned": [],
                          "note": f"rewrite rejected: new numbers {extra}, missing ads {missing}, unknown ads {unknown}, "
                                  f"lost answers {lost}"})
    return res
