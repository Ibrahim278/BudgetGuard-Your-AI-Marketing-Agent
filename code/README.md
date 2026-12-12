# SpendGuard: campaign budget agent and evaluator

SpendGuard recommends which ads to fund, where to run them and how to split each
client's budget. It leaves money unallocated when the evidence does not support
it, and proposes creative edits or A/B tests when more evidence would change the plan.

## Setup and run

```bash
# from the repository root, Python 3.10+
pip install -r code/requirements.txt        # optional (Pillow); ffprobe optional for video metadata
python3 code/main.py                         # writes ./output.csv, code/traces/*, code/evaluation/usage_report.md
python3 code/evaluation/main.py --samples    # writes code/evaluation/evaluation.md
```

One command reproduces `output.csv`: `python3 code/main.py`. A full run takes
about 2 seconds. Output is deterministic: no model calls, no randomness.

## Layout

| Path | Role |
| --- | --- |
| `agent/tools.py` | Traced retrieval tools: `get_brief`, `list_case_scopes`, `get_ad_limits`, `query_performance`, `get_ab_tests`, `get_video_segments`, `inspect_creative` (catalog copy/CTA + local media metadata), `campaign_ads` |
| `agent/metrics.py` | Picks the authoritative outcome report (latest signed/final report by `as_of`, ignoring dashboard, provisional and partial exports), reads secondary rates, applies the operator |
| `agent/planner.py` | Builds ad x scope candidates, applies eligibility, caps, ad limits, request terms (shared caps, block bookings, dated contribution terms, minimum outcomes, placement creative requirements) and allocates |
| `agent/analysis.py` | A/B arm reconstruction, catalog-verified creative diffs, video segment response, breakdowns, reference-benchmark comparability |
| `agent/report.py` | Writes the eight output columns and the trace for each case |
| `main.py` | Batch runner |
| `evaluation/main.py` | Evaluator |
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
- which options fail a stated minimum-outcome rule
- A/B lift, whether a single element can take credit, and whether an edit is
  ready for the next flight (yes / no / not yet, with the pending report date)
- peer reference click-through rate against the client's, and whether it is a
  usable benchmark
- the creative element to keep visible for placement reviews
- proposed tests use the topic the request names (text-only prompt, size cue,
  product crop, draft creative question)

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
| Model calls / tokens / cost | 0 / 0 / $0.00 |
| Runtime | about 1 second for 500 requests |

## Submission files

| File | How to produce |
| --- | --- |
| `output.csv` | `python3 code/main.py` (written to the repo root) |
| `code.zip` | `(cd code && zip -r ../code.zip . -x '__pycache__/*' '*/__pycache__/*')` |
| `chat_transcript.zip` | `log.txt` + `agent-trace.zip` at the root (see `SUBMISSION.md`) |

## Limits and nondeterminism

- None: the same inputs always give the same `output.csv`.
- Creative inspection is metadata and text based (file names, copy, CTA,
  segment metrics, ffprobe/Pillow). It does not look at pixels, so placement
  rules that depend on what a frame shows are matched on the creative's name and
  copy and flagged in the trace rather than verified visually.
