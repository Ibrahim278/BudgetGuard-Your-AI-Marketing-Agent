# Token usage and cost report

Run: full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, 500 requests from `dataset/marketing_requests.csv`, 1.38 s wall time).
Model layer: no ANTHROPIC_API_KEY in the environment.

| Task | Model | Model calls | Answers reused from cache | Input tokens (all) | of which cache reads | Output tokens | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| planner, tools, comparisons (deterministic) | none | 0 | 0 | 0 | 0 | 0 | 0.0000 |
| **Total** | | **0** | **0** | **0** | **0** | **0** | **0.0000** |

- Requests in the run: 500
- Average tokens per request: 0.0
- Cost per request: $0.0000
- API errors: 0; refusals or truncations: 0;
  answers rejected by the numbers lock: 0 (deterministic text kept for those)

No model was called, so no prices apply. Token counts come from each response's `usage` field.

Every allocation, amount, metric and comparison is computed by deterministic
Python before any model call. The optional Claude layer (`code/agent/llm.py`,
`code/agent/enrich.py`) only rewrites the rationale, drafts copy for proposed
tests and visually checks creatives for placement rules; each answer must pass
a numbers lock (no number that is not already in the evidence) or the
deterministic text is kept. With no credentials the run makes zero model calls.
