# Token usage and cost report

Run: full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, 500 requests from `dataset/marketing_requests.csv`, 295.89 s wall time).
Model layer: enabled (claude-opus-5-5, effort medium).

| Task | Model | Model calls | Answers reused from cache | Input tokens (all) | of which cache reads | Output tokens | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| creative_copy | claude-opus-5-5 | 73 | 99 | 61983 | 0 | 58781 | 1.4236 |
| rationale | claude-opus-5-5 | 283 | 217 | 589618 | 149564 | 175010 | 5.2930 |
| vision_check | claude-opus-5-5 | 0 | 18 | 0 | 0 | 0 | 0.0000 |
| **Total** | | **356** | **334** | **651601** | **149564** | **233791** | **6.7166** |

- Requests in the run: 500
- Average tokens per request: 1770.8
- Cost per request: $0.0134
- API errors: 0; refusals or truncations: 0;
  answers rejected by the numbers lock: 32 (deterministic text kept for those)

Prices used (USD per million tokens) for claude-opus-5-5: input 4.0, output 20.0, cache write 5.0, cache read 0.2. Token counts come from each response's `usage` field.

Every allocation, amount, metric and comparison is computed by deterministic
Python before any model call. The optional Claude layer (`code/agent/llm.py`,
`code/agent/enrich.py`) only rewrites the rationale, drafts copy for proposed
tests and visually checks creatives for placement rules; each answer must pass
a numbers lock (no number that is not already in the evidence) or the
deterministic text is kept. With no credentials the run makes zero model calls.
