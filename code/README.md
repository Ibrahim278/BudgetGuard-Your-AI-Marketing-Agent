# BudgetGuard: campaign budget agent and evaluator

BudgetGuard recommends which ads to fund, where to run them and how to split each
client's budget. It leaves money unallocated when the evidence does not support
it, and proposes creative edits or A/B tests when more evidence would change the plan.

## Setup and run

```bash
# from the repository root, Python 3.10+
pip install -r code/requirements.txt        # optional: Pillow, anthropic; ffmpeg/ffprobe optional for video
python3 code/main.py                         # writes ./output.csv, code/traces/*, code/evaluation/usage_report.md
python3 code/evaluation/main.py --samples    # writes code/evaluation/evaluation.md
```

One command reproduces `output.csv`: `python3 code/main.py`. Without Claude
credentials a full run takes about 2 seconds, makes no model calls and is fully
deterministic.

### Optional Claude layer

With `ANTHROPIC_API_KEY` (or `SPENDGUARD_ANTHROPIC_API_KEY`) set (and `anthropic` installed), the same command adds a
Claude pass on top of the finished plans (default `claude-opus-5-5`, adaptive
thinking, structured JSON output, prompt caching, server-side refusal fallback):

- **Rationale rewrite**: answers the client's question first in plain prose.
- **Test copy drafts**: a draft variant (opening line, full copy, scene direction)
  for each proposed single-change test, added to the creative brief.
- **Visual placement check**: frames from the funded creative (the image, or
  three frames from the video via ffmpeg) are checked against the placement rule.
- **Judge**: `code/evaluation/main.py` grades every 10th case for answer quality,
  grounding, consistency, actionability and clarity.

Safeguards: the model never changes an allocation, amount or metric. Every
answer goes through locks: a rationale may only use numbers from the
deterministic draft (and the question), must still name every funded ad, must
keep the direct answer to each ask the question makes (for example `Yes:` /
`Partly:`, the stress test, `rests on` for supporting reports), and copy drafts
must keep the current copy's sentence count. A failed check, refusal or API
error keeps the deterministic text. Answers are cached in
`code/traces/llm_cache/`, so reruns are reproducible and free. Real token counts
and cost per task go to `evaluation/usage_report.md`. Flags: `--llm auto|on|off`,
`--model`, `--workers`; evaluator `--judge auto|on|off`, `--judge-every`.

## Layout

| Path | Role |
| --- | --- |
| `agent/tools.py` | Traced retrieval tools: `get_brief`, `list_case_scopes`, `get_ad_limits`, `query_performance`, `get_ab_tests`, `get_video_segments`, `inspect_creative` (catalog copy/CTA + local media metadata), `campaign_ads` |
| `agent/metrics.py` | Picks the authoritative outcome report (latest signed/final report by `as_of`, ignoring dashboard, provisional and partial exports), reads secondary rates, applies the operator |
| `agent/planner.py` | Builds ad x scope candidates, applies eligibility, caps, ad limits, request terms (shared caps, block bookings, dated contribution terms, minimum outcomes, placement creative requirements) and allocates |
| `agent/analysis.py` | A/B arm reconstruction, catalog-verified creative diffs, video segment response, breakdowns, reference-benchmark comparability |
| `agent/report.py` | Writes the eight output columns and the trace for each case, including production briefs for creative edits |
| `agent/llm.py` | Optional Claude client: structured output, disk cache, usage and cost, numbers lock, video frame extraction |
| `agent/enrich.py` | Optional post-pass: rationale rewrite, test copy drafts, visual placement check |
| `main.py` | Batch runner |
| `evaluation/main.py` | Evaluator |
| `evaluation/judge.py` | Optional Claude judge for the written plan |
| `traces/` | Per-case tool-call traces for the scored run and the sample run |

## How the agent decides

1. **Evidence at the cutoff.** Only deliveries, outcome and secondary reports,
   limits, segments and A/B readouts published on or before `as_of` are used.
   Later reports are only used to say when a pending result will land.
2. **Metrics.** For each client ad in each case scope, deliveries are pooled;
   the qualifying outcome uses the latest authoritative report (a signed review
   replaces a cumulative snapshot; dashboard placeholders, provisional or
   partial exports never count). The secondary rate is numerator / denominator
   from the latest settled report.
3. **Fundable** means: eligible scope with room, client (not peer) ad, settled
   primary result, settled secondary that meets the operator and limit, active ad
   limit above zero, plus any request rule (minimum outcomes, required creative).
4. **Allocation.** Candidates are ranked on the client objective (cost per
   outcome, outcomes per dollar, or net value per dollar using the stated or
   signed contribution) and filled greedily within the budget, scope caps, the
   latest effective ad limit and any stated shared cap. Requests that offer
   indivisible blocks book at most one complete block, chosen on projected whole
   outcomes or positive projected net value.
5. **Unallocated** is the budget minus the rollout allocations; test costs are
   never subtracted from it.

## Direct answers to the request

Before the general rationale, each plan answers the specific ask in the request,
computed from the same evidence:

- cushion to the secondary limit in percentage points
- one-more-failure stress test and the most failures the reviewed cohort can take
- outcomes per $100 of observed spend, net contribution per dollar
- funnel-to-outcome rates (for example starts that reached delivery)
- pooled cost and secondary rate across the funded cohorts
- spare room if more money arrives, and which closed placement to ask to reopen
- which options fail a stated minimum-outcome rule, and that the funded ad clears it
- "can we commit the money today?" as Yes / Partly / No with the amount and the
  decision deadline
- which outcome reports support the plan, by id and count
- A/B lift, whether a single element can take credit, and whether an edit is
  ready for the next flight (yes / no / not yet, with the pending report date)
- peer reference click-through rate against the client's, and whether it is a
  usable benchmark
- the creative element to keep visible for placement reviews
- proposed tests use the topic the request names (text-only prompt, size cue,
  product crop, draft creative question)

Each plan also says which bound set each funded amount (remaining budget, scope
cap, ad limit id, capacity or shared cap), why options that also pass rank behind
the funded one, which breakdown separates a funded placement from one with no room,
and ends with **What would change the plan**: how many more secondary failures the
funded cohort can take, a caveat when it rests on 3 days of delivery or fewer, and
which pending report could release held money.

## How comparisons are used

- Completed A/B tests touching the case's deliveries are reconstructed arm by arm
  (spend, settled outcomes, cost per outcome, secondary counts, pending items),
  pooling multiple deliveries per arm.
- What changed is verified against the served ad catalog (copy, opening line,
  CTA, media, language) and the playback window, not just the test label. A
  single element only gets credit when it is the only difference; otherwise the
  result supports the full ad.
- A proposed test names arms, what varies, what stays fixed and the switch rule on
  the primary metric and secondary limit. When prices are given, it reports the
  two-arm cost plus fees against the post-rollout balance (`fits_budget`), and
  timing against any stated review date (`fits_deadline`).
- Each creative recommendation carries a production brief: base ad, media file
  and format, current opening line and CTA, the one element to change, what stays
  fixed, the success metric and the guardrail. When arm prices are given, the
  test also states the expected outcomes per arm at the current cost per outcome.
  When no price is given, the test is sized at 20 outcomes per arm at the observed
  cost per outcome, with the readout day after outcomes settle (`sizing`).
- Video edits cite the segment window with the strongest CTA response per 100
  playbacks against the opening window (timestamps from the linked original).
- Peer or reference extracts are checked for brand, qualifying event, measurement
  window, eligibility and audience before being used as a benchmark.

## How the evaluator reviews decisions

`evaluation/main.py` re-reads the SQLite files with its own queries and checks
every case for evidence (brief and scopes retrieved, sources exist, nothing after
`as_of`, metrics match a recomputation), reasoning (funded variants inside the
limit, A/B arm figures, isolated-element credit, test specification and cost
arithmetic) and decision (budget reconciliation, eligibility, scope caps, ad
limits, shared caps, no qualifying option left unfunded). It also checks that
question-specific asks (cushion, per-$100, stress test, edit readiness, peer
target, minimum outcomes) are answered in the rationale, and re-runs the 37
samples and scores agreement with the worked plans. Results are in
`evaluation/evaluation.md`; token use is in `evaluation/usage_report.md`.

## Results (final run)

| Check | Result |
| --- | --- |
| Scored requests written to `output.csv` | 500 / 500, header and JSON format checks pass |
| Evaluator verdicts | 500 PASS, 0 warnings, 0 fail |
| Sample allocations vs worked plans | 37 / 37 exact (ad, scope, amount) |
| Sample unallocated budget | 37 / 37 |
| Sample completed comparisons analyzed | 37 / 37 |
| Sample proposed-test presence | 37 / 37 |
| Claude layer (submitted run) | 500 calls + 190 cached, 0 errors, 1.08M input (264k cache reads) / 325k output tokens, $9.80 |
| Claude answers rejected by the locks (deterministic text kept) | 54 |
| Claude judge, 50 cases (advisory, previous version) | answers 3.86, grounded 3.74, consistent 4.50, actionable 2.76, clarity 3.72 |
| Runtime | about 2 s without a key; about 7 min with Claude (8 workers) |

## Submission files

| File | How to produce |
| --- | --- |
| `output.csv` | `python3 code/main.py` (written to the repo root) |
| `code.zip` | `(cd code && zip -r ../code.zip . -x '__pycache__/*' '*/__pycache__/*')` |
| `chat_transcript.zip` | `log.txt` + `agent-trace.zip` at the root (see `SUBMISSION.md`) |

## Limits and nondeterminism

- Without credentials the same inputs always give the same `output.csv`. With
  the Claude layer, first-run wording can vary; cached answers make reruns identical.
  Allocations never depend on the model.
- Without credentials, creative inspection is metadata and text based (file
  names, copy, CTA, segment metrics, ffprobe/Pillow), so placement rules are
  matched on the creative's name and copy. The visual check needs the Claude layer.
