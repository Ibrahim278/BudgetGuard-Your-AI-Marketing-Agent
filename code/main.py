"""Run the BudgetGuard agent over a marketing request file and write output.csv.

Usage:
    python3 code/main.py                       # scored run -> ./output.csv, traces in code/traces/
    python3 code/main.py --requests dataset/sample_marketing_requests.csv --out code/evaluation/sample_output_run.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from concurrent.futures import ThreadPoolExecutor  # noqa: E402

from agent.enrich import enrich_row  # noqa: E402
from agent.llm import LLM, PRICES  # noqa: E402
from agent.report import build_row, row_to_csv  # noqa: E402
from agent.tools import DataStore, load_requests  # noqa: E402

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]


def run(requests_path: Path, out_path: Path, dataset: Path, trace_dir: Path | None,
        llm: LLM | None = None, workers: int = 8) -> dict:
    store = DataStore(dataset)
    reqs = load_requests(requests_path)
    rows, traces = [], {}
    t0 = time.time()
    # 1) deterministic plans (all allocation decisions happen here)
    results = [build_row(store, req) for req in reqs]
    # 2) optional model pass over the text; never changes amounts
    if llm and llm.enabled:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            results = list(pool.map(lambda r: enrich_row(llm, r), results))
    for req, res in zip(reqs, results):
        rows.append(row_to_csv(res["row"]))
        traces[req["case_id"]] = res["trace"]
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    if trace_dir:
        trace_dir.mkdir(parents=True, exist_ok=True)
        with open(trace_dir / f"{requests_path.stem}_traces.jsonl", "w", encoding="utf-8") as fh:
            for cid, tr in traces.items():
                fh.write(json.dumps(tr, ensure_ascii=False, default=str) + "\n")
    u = llm.usage if llm else {}
    return {"requests": len(reqs), "seconds": round(time.time() - t0, 2),
            "llm": (llm.reason if llm else "off"), "model": (llm.model if llm and llm.enabled else None),
            "model_calls": u.get("calls", 0), "cached_answers": u.get("cached_answers", 0),
            "errors": u.get("errors", 0), "refusals": u.get("refusals", 0), "rejected_answers": u.get("rejected", 0),
            "input_tokens": u.get("input_tokens", 0), "output_tokens": u.get("output_tokens", 0),
            "cache_creation_input_tokens": u.get("cache_creation_input_tokens", 0),
            "cache_read_input_tokens": u.get("cache_read_input_tokens", 0),
            "cost_usd": llm.cost_usd() if llm else 0.0,
            "by_task": {k: {**v, "cost_usd": llm.cost_usd(v)} for k, v in llm.by_task.items()} if llm else {}}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", default=str(HERE.parent / "dataset" / "marketing_requests.csv"))
    ap.add_argument("--out", default=str(HERE.parent / "output.csv"))
    ap.add_argument("--dataset", default=str(HERE.parent / "dataset"))
    ap.add_argument("--traces", default=str(HERE / "traces"))
    ap.add_argument("--llm", choices=["auto", "on", "off"], default="auto",
                    help="auto: use Claude only when credentials are present (default)")
    ap.add_argument("--model", default=None, help="Claude model id (default claude-opus-5-5)")
    ap.add_argument("--workers", type=int, default=8, help="parallel model requests")
    a = ap.parse_args()
    kw = {"model": a.model} if a.model else {}
    llm = LLM(mode=a.llm, cache_dir=HERE / "traces" / "llm_cache", **kw)
    print(f"model layer: {llm.reason}", file=sys.stderr)
    stats = run(Path(a.requests), Path(a.out), Path(a.dataset), Path(a.traces) if a.traces else None, llm, a.workers)
    (HERE / "traces").mkdir(exist_ok=True)
    with open(HERE / "traces" / f"{Path(a.requests).stem}_run_stats.json", "w") as fh:
        json.dump(stats, fh, indent=2)
    if Path(a.requests).name == "marketing_requests.csv":
        write_usage_report(stats, HERE / "evaluation" / "usage_report.md")
    print(json.dumps(stats))


def write_usage_report(stats: dict, path: Path) -> None:
    n = stats["requests"]
    tot_in = stats["input_tokens"] + stats["cache_creation_input_tokens"] + stats["cache_read_input_tokens"]
    total = tot_in + stats["output_tokens"]
    model = stats.get("model") or "n/a"
    rows = []
    for task, u in sorted(stats.get("by_task", {}).items()):
        tin = u.get("input_tokens", 0) + u.get("cache_creation_input_tokens", 0) + u.get("cache_read_input_tokens", 0)
        rows.append(f"| {task} | {model} | {u.get('calls', 0)} | {u.get('cached_answers', 0)} | {tin} | "
                    f"{u.get('cache_read_input_tokens', 0)} | {u.get('output_tokens', 0)} | {u.get('cost_usd', 0):.4f} |")
    if not rows:
        rows.append(f"| planner, tools, comparisons (deterministic) | none | 0 | 0 | 0 | 0 | 0 | 0.0000 |")
    price = PRICES.get(model)
    price_txt = (f"Prices used (USD per million tokens) for {model}: input {price[0]}, output {price[1]}, "
                 f"cache write {price[2]}, cache read {price[3]}." if price else "No model was called, so no prices apply.")
    path.write_text(f"""# Token usage and cost report

Run: full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, {n} requests from `dataset/marketing_requests.csv`, {stats['seconds']} s wall time).
Model layer: {stats.get('llm')}.
Provider: {'Anthropic (Messages API)' if stats.get('model_calls') else 'none'}; model: {model}.

| Task | Model | Model calls | Answers reused from cache | Input tokens (all) | of which cache reads | Output tokens | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
{chr(10).join(rows)}
| **Total** | | **{stats['model_calls']}** | **{stats.get('cached_answers', 0)}** | **{tot_in}** | **{stats['cache_read_input_tokens']}** | **{stats['output_tokens']}** | **{stats.get('cost_usd', 0):.4f}** |

- Requests in the run: {n}
- Total tokens: {total} (input {tot_in}, output {stats['output_tokens']})
- Average tokens per request: {total / max(n, 1):.1f}
- Estimated total cost: ${stats.get('cost_usd', 0):.4f}
- Estimated cost per request: ${stats.get('cost_usd', 0) / max(n, 1):.4f}
- Answers reused from the disk cache cost nothing in this run; they were paid for when first requested
  in an earlier run with identical inputs, and their tokens are not counted above.
- API errors: {stats.get('errors', 0)}; refusals or truncations: {stats.get('refusals', 0)};
  answers rejected by the numbers lock: {stats.get('rejected_answers', 0)} (deterministic text kept for those)

{price_txt} Token counts come from each response's `usage` field.

Every allocation, amount, metric and comparison is computed by deterministic
Python before any model call. The optional Claude layer (`code/agent/llm.py`,
`code/agent/enrich.py`) only rewrites the rationale, drafts copy for proposed
tests and visually checks creatives for placement rules; each answer must pass
a numbers lock (no number that is not already in the evidence) or the
deterministic text is kept. With no credentials the run makes zero model calls.
""", encoding="utf-8")


if __name__ == "__main__":
    main()
