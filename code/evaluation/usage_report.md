# Token usage and cost report

Run: full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, 500 requests from `dataset/marketing_requests.csv`, 367.03 s wall time).
Model layer: enabled (claude-opus-5-5, effort medium).

| Task | Model | Model calls | Answers reused from cache | Input tokens (all) | of which cache reads | Output tokens | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| creative_copy | claude-opus-5-5 | 89 | 83 | 72230 | 0 | 69145 | 1.6718 |
| rationale | claude-opus-5-5 | 344 | 156 | 614766 | 0 | 211093 | 6.6809 |
| vision_check | claude-opus-5-5 | 13 | 5 | 14244 | 0 | 2847 | 0.1139 |
| **Total** | | **446** | **244** | **701240** | **0** | **283085** | **8.4667** |

- Requests in the run: 500
- Average tokens per request: 1968.7
- Cost per request: $0.0169
- API errors: 0; refusals or truncations: 2;
  answers rejected by the numbers lock: 66 (deterministic text kept for those)

Prices used (USD per million tokens) for claude-opus-5-5: input 4.0, output 20.0, cache write 5.0, cache read 0.2. Token counts come from each response's `usage` field.

Every allocation, amount, metric and comparison is computed by deterministic
Python before any model call. The optional Claude layer (`code/agent/llm.py`,
`code/agent/enrich.py`) only rewrites the rationale, drafts copy for proposed
tests and visually checks creatives for placement rules; each answer must pass
a numbers lock (no number that is not already in the evidence) or the
deterministic text is kept. With no credentials the run makes zero model calls.
