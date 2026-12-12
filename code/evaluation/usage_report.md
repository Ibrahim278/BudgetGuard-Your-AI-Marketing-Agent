# Token usage and cost report

Run: full-dataset run that produced the submitted `output.csv`
(`python3 code/main.py`, 500 requests from `dataset/marketing_requests.csv`, 408.81 s wall time).
Model layer: enabled (claude-opus-5-5, effort medium).
Provider: Anthropic (Messages API); model: claude-opus-5-5.

| Task | Model | Model calls | Answers reused from cache | Input tokens (all) | of which cache reads | Output tokens | Cost (USD) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| creative_copy | claude-opus-5-5 | 0 | 172 | 0 | 0 | 0 | 0.0000 |
| rationale | claude-opus-5-5 | 500 | 0 | 1075433 | 264204 | 325012 | 9.8023 |
| vision_check | claude-opus-5-5 | 0 | 18 | 0 | 0 | 0 | 0.0000 |
| **Total** | | **500** | **190** | **1075433** | **264204** | **325012** | **9.8023** |

- Requests in the run: 500
- Total tokens: 1400445 (input 1075433, output 325012)
- Average tokens per request: 2800.9
- Estimated total cost: $9.8023
- Estimated cost per request: $0.0196
- Answers reused from the disk cache cost nothing in this run; they were paid for when first requested
  in an earlier run with identical inputs, and their tokens are not counted above.
- API errors: 0; refusals or truncations: 0;
  answers rejected by the numbers lock: 54 (deterministic text kept for those)

Prices used (USD per million tokens) for claude-opus-5-5: input 4.0, output 20.0, cache write 5.0, cache read 0.2. Token counts come from each response's `usage` field.

Every allocation, amount, metric and comparison is computed by deterministic
Python before any model call. The optional Claude layer (`code/agent/llm.py`,
`code/agent/enrich.py`) only rewrites the rationale, drafts copy for proposed
tests and visually checks creatives for placement rules; each answer must pass
a numbers lock (no number that is not already in the evidence) or the
deterministic text is kept. With no credentials the run makes zero model calls.
