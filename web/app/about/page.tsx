import Link from "next/link";

const STEPS = [
  ["Retrieve", "Traced tools read the client brief, eligible markets and audiences, spend caps, ad limits, delivery, outcome and guardrail reports, A/B tests, video segments and the creatives. Nothing published after the decision date is used."],
  ["Measure", "For each ad in each eligible market, results are pooled and read from the latest authoritative report. Dashboard placeholders, provisional and partial exports never count."],
  ["Compare", "Completed A/B tests are rebuilt arm by arm. The served ads are diffed to see what really changed, and one element only gets credit when nothing else differed."],
  ["Guard", "Options that break the client's guardrail, lack settled results or have no room are excluded, and the reason is recorded."],
  ["Allocate", "The budget is split greedily across what qualifies, ranked on the client's goal, within caps and limits. Money nothing can absorb is held back, with what would release it."],
  ["Check", "An independent evaluator re-reads the raw data and grades the plan on evidence, reasoning and decision. Every plan in this app, including what-if scenarios, is graded."],
];

export default function About() {
  return (
    <div className="mx-auto max-w-3xl space-y-8">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">How BudgetGuard works</h1>
        <p className="mt-3 text-zinc-600">
          BudgetGuard is an evidence-first budget planner for ad campaigns. It recommends which ads to fund, where to run them and
          how to split a client&apos;s budget, while keeping a second metric the client cares about (returns, cancellations,
          uninstalls) inside its limit.
        </p>
      </div>
      <ol className="space-y-4">
        {STEPS.map(([t, d], i) => (
          <li key={t} className="card flex gap-4">
            <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-blue-50 font-semibold text-brand">{i + 1}</span>
            <div><h2 className="font-semibold">{t}</h2><p className="mt-1 text-sm text-zinc-600">{d}</p></div>
          </li>
        ))}
      </ol>
      <section className="card space-y-3 text-sm text-zinc-700">
        <h2 className="text-base font-semibold text-zinc-900">Where AI fits</h2>
        <p>
          Every allocation, amount and metric comes from deterministic Python, so the same evidence always gives the same plan and
          every number can be traced to a record. Claude is used where language helps: turning a question typed in plain English
          into a planning request, rewriting the explanation, drafting copy for proposed tests and checking creative frames.
        </p>
        <p>
          Model output goes through a numbers lock: any figure that does not already appear in the evidence sends the text back to
          the deterministic version, so the model can never invent a result.
        </p>
      </section>
      <section className="card space-y-2 text-sm text-zinc-700">
        <h2 className="text-base font-semibold text-zinc-900">Architecture</h2>
        <pre className="overflow-x-auto rounded-md bg-zinc-50 p-3 font-mono text-xs">{`browser ─> Next.js (web/) ─/api/py/*─> FastAPI (api/) ─> planner + evaluator (code/)
                                                        └─> Supabase (accounts, approvals, uploads)
                                                        └─> Claude (questions, explanations)`}</pre>
        <p>
          Source on <a className="text-brand hover:underline" href="https://github.com/Ibrahim278/BudgetGuard-Your-AI-Marketing-Agent">GitHub</a>. Try it on the{" "}
          <Link className="text-brand hover:underline" href="/dashboard">budget review</Link> or{" "}
          <Link className="text-brand hover:underline" href="/ask">ask your own question</Link>.
        </p>
      </section>
    </div>
  );
}
