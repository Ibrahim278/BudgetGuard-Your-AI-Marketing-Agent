"""Run the SpendGuard agent over a marketing request file and write output.csv.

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

from agent.report import build_row, row_to_csv  # noqa: E402
from agent.tools import DataStore, load_requests  # noqa: E402

COLUMNS = ["case_id", "allocations_json", "unallocated_budget_usd", "decision_metrics_json",
           "creative_recommendations_json", "comparisons_json", "evidence_refs_json", "rationale"]


def run(requests_path: Path, out_path: Path, dataset: Path, trace_dir: Path | None) -> dict:
    store = DataStore(dataset)
    reqs = load_requests(requests_path)
    rows, traces = [], {}
    t0 = time.time()
    for req in reqs:
        res = build_row(store, req)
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
    return {"requests": len(reqs), "seconds": round(time.time() - t0, 2), "model_calls": 0,
            "input_tokens": 0, "output_tokens": 0}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", default=str(HERE.parent / "dataset" / "marketing_requests.csv"))
    ap.add_argument("--out", default=str(HERE.parent / "output.csv"))
    ap.add_argument("--dataset", default=str(HERE.parent / "dataset"))
    ap.add_argument("--traces", default=str(HERE / "traces"))
    a = ap.parse_args()
    stats = run(Path(a.requests), Path(a.out), Path(a.dataset), Path(a.traces) if a.traces else None)
    (HERE / "traces").mkdir(exist_ok=True)
    with open(HERE / "traces" / f"{Path(a.requests).stem}_run_stats.json", "w") as fh:
        json.dump(stats, fh, indent=2)
    if Path(a.requests).name == "marketing_requests.csv":
        write_usage_report(stats, HERE / "evaluation" / "usage_report.md")
    print(json.dumps(stats))


def write_usage_report(stats: dict, path: Path) -> None:
    n = stats["requests"]
    path.write_text(f"""# Token usage and cost report

Run: final full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, {n} requests from `dataset/marketing_requests.csv`, {stats['seconds']} s wall time).

| Provider | Model | Model calls | Input tokens | Output tokens | Total tokens | Estimated cost (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| none (deterministic tools + rule-based planner) | n/a | {stats['model_calls']} | {stats['input_tokens']} | {stats['output_tokens']} | {stats['input_tokens'] + stats['output_tokens']} | 0.00 |
| **Total** | | **{stats['model_calls']}** | **{stats['input_tokens']}** | **{stats['output_tokens']}** | **{stats['input_tokens'] + stats['output_tokens']}** | **0.00** |

- Requests in the run: {n}
- Average tokens per request: {(stats['input_tokens'] + stats['output_tokens']) / max(n, 1):.1f}
- Estimated cost per request: $0.00

The agent calls no language model. Evidence retrieval, metric reconstruction,
allocation, comparison analysis, creative inspection (ffprobe/Pillow metadata,
catalog diffs, video segment metrics) and the written rationale are all
produced by deterministic Python, so the run is fully reproducible and has no
token cost. The evaluator is also deterministic and makes no model calls.
""", encoding="utf-8")


if __name__ == "__main__":
    main()
