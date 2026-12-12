# Token usage and cost report

Run: final full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, 500 requests from `dataset/marketing_requests.csv`, 1.01 s wall time).

| Provider | Model | Model calls | Input tokens | Output tokens | Total tokens | Estimated cost (USD) |
| --- | --- | --- | --- | --- | --- | --- |
| none (deterministic tools + rule-based planner) | n/a | 0 | 0 | 0 | 0 | 0.00 |
| **Total** | | **0** | **0** | **0** | **0** | **0.00** |

- Requests in the run: 500
- Average tokens per request: 0.0
- Estimated cost per request: $0.00

The agent calls no language model. Evidence retrieval, metric reconstruction,
allocation, comparison analysis, creative inspection (ffprobe/Pillow metadata,
catalog diffs, video segment metrics) and the written rationale are all
produced by deterministic Python, so the run is fully reproducible and has no
token cost. The evaluator is also deterministic and makes no model calls.
