"use client";
import Link from "next/link";
import { useState } from "react";
import { useEvaluation } from "@/lib/api";
import { Badge, ErrorBox, Loading, Section, Stat } from "@/components/ui";

const GOLD_LABELS: Record<string, string> = {
  alloc_exact: "Exact allocations",
  unalloc_exact: "Exact unallocated amount",
  funded_set_exact: "Same funded ads and markets",
  analyzed_match: "Same A/B tests analyzed",
  proposed_match: "Same test proposals",
};

export default function EvaluationPage() {
  const { data, error } = useEvaluation();
  const [q, setQ] = useState("");
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Running the evaluator" />;
  const cases = data.per_case.filter((c) => !q || c.case_id.includes(q));

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Evaluation</h1>
        <p className="mt-2 max-w-3xl text-zinc-600">
          An independent evaluator re-reads the raw dataset and checks every submitted plan: the format of the output,
          whether the cited evidence exists and was published before the cutoff, whether the comparisons support the
          claims, and whether the decision stayed within the budget, spend caps and the client&apos;s guardrail.
        </p>
      </div>
      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        {Object.entries(data.verdicts).map(([k, v]) => (
          <Stat key={k} label={k.replace(/_/g, " ")} value={`${v} / ${data.cases}`} />
        ))}
        {Object.entries(data.areas).map(([k, v]) => (
          <Stat key={k} label={`${k} checks`} value={`${v.passed} / ${v.total}`} />
        ))}
      </div>
      <Section title="Agreement with the published sample answers">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          {Object.entries(GOLD_LABELS).map(([k, label]) => (
            <div key={k} className="rounded-lg bg-zinc-50 p-3">
              <div className="text-xs text-zinc-500">{label}</div>
              <div className="text-xl font-semibold tabular-nums">
                {data.sample_gold[k]} / {data.sample_gold.cases}
              </div>
            </div>
          ))}
        </div>
      </Section>
      <Section
        title="Per-case verdicts"
        aside={<input value={q} onChange={(e) => setQ(e.target.value)} placeholder="case_…" className="w-40 rounded-md border border-zinc-300 px-2 py-1 text-sm" />}
      >
        <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-6">
          {cases.map((c) => (
            <Link key={c.case_id} href={`/cases/${c.case_id}`} className="flex items-center justify-between rounded-md border border-zinc-200 px-2 py-1.5 text-xs hover:border-brand">
              <span className="font-mono">{c.case_id}</span>
              <Badge status={c.verdict} label={c.verdict === "PASS" ? "pass" : undefined} />
            </Link>
          ))}
        </div>
      </Section>
    </div>
  );
}
