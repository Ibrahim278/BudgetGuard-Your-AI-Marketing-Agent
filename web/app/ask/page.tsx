"use client";
import Link from "next/link";
import { useState } from "react";
import { money, postAsk, useClients, useHealth, words, type AskResponse } from "@/lib/api";
import { AllocationChart } from "@/components/AllocationChart";
import { PlanDetails } from "@/components/PlanDetails";
import { Badge, ErrorBox, Section } from "@/components/ui";

const EXAMPLES = [
  "Where should Nike put $300 while keeping the eligible air return rate at or below 9%?",
  "Can Starbucks commit $200 today for fulfilled first app orders? How much cushion is left to the uninstall limit?",
  "If PUMA's uninstall limit tightened to 8%, which ad and market should get $130?",
  "How many outcomes per $100 would Samsung get from a $250 budget?",
];

export default function AskPage() {
  const { data: clients } = useClients();
  const { data: health } = useHealth();
  const [q, setQ] = useState("");
  const [cid, setCid] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<unknown>(null);
  const [res, setRes] = useState<AskResponse | null>(null);

  const submit = async (question = q) => {
    if (question.trim().length < 8) return;
    setBusy(true);
    setErr(null);
    try {
      setRes(await postAsk({ question, campaign_id: cid || undefined }));
    } catch (e) {
      setErr(e);
      setRes(null);
    } finally {
      setBusy(false);
    }
  };

  const p = res?.ask.parsed;
  const deep = res
    ? `/cases/${res.ask.based_on}?${new URLSearchParams(
        Object.entries({ b: p?.budget_usd, l: p?.secondary_limit_pct, d: p?.as_of }).filter(([, v]) => v != null).map(([k, v]) => [k, String(v)]),
      )}`
    : "";

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Ask BudgetGuard</h1>
        <p className="mt-1 max-w-3xl text-zinc-600">
          Type a budget question in plain English. {health?.llm.enabled ? "Claude reads it" : "BudgetGuard reads it"}, maps it onto the
          client&apos;s approved markets, and the planner answers with a split it can back with evidence. The evaluator checks the result.
        </p>
      </div>
      <div className="card space-y-3">
        <textarea
          value={q}
          onChange={(e) => setQ(e.target.value)}
          onKeyDown={(e) => (e.metaKey || e.ctrlKey) && e.key === "Enter" && submit()}
          rows={3}
          placeholder="Where should Nike put $300 while keeping returns at or below 9%?"
          className="w-full resize-y rounded-md border border-zinc-300 bg-white p-3 text-sm"
        />
        <div className="flex flex-wrap items-center gap-2">
          <select value={cid} onChange={(e) => setCid(e.target.value)} className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm">
            <option value="">Client: detect from the question</option>
            {clients?.map((c) => <option key={c.campaign_id} value={c.campaign_id}>{c.brand}</option>)}
          </select>
          <button
            disabled={busy || q.trim().length < 8}
            onClick={() => submit()}
            className="ml-auto rounded-lg bg-brand px-4 py-2 text-sm font-medium text-[#fff] disabled:opacity-50"
          >
            {busy ? "Planning…" : "Plan it"}
          </button>
        </div>
        <div className="flex flex-wrap gap-2">
          {EXAMPLES.map((e) => (
            <button key={e} onClick={() => { setQ(e); submit(e); }} className="rounded-full border border-zinc-200 px-3 py-1 text-left text-xs text-zinc-600 hover:border-brand hover:text-zinc-900">
              {e}
            </button>
          ))}
        </div>
      </div>

      {err != null && <ErrorBox error={err} />}

      {res && p && (
        <>
          <Section
            title="How BudgetGuard read your question"
            aside={<span className="text-xs text-zinc-500">{res.ask.parser === "claude" ? "Read by Claude" : "Read by the rule-based parser"}</span>}
          >
            <div className="flex flex-wrap gap-2 text-sm">
              <span className="rounded-full bg-blue-50 px-3 py-1 text-blue-800">Client: {res.client?.brand}</span>
              <span className="rounded-full bg-zinc-100 px-3 py-1">Budget: {money(Number(res.request.budget_usd))}{p.budget_usd == null && " (from the latest request)"}</span>
              <span className="rounded-full bg-zinc-100 px-3 py-1">
                Guardrail: {words(res.request.secondary_metric)} {res.request.secondary_operator} {res.request.secondary_limit_pct}%{p.secondary_limit_pct == null && " (client default)"}
              </span>
              <span className="rounded-full bg-zinc-100 px-3 py-1">Evidence as of {res.request.as_of}</span>
              <Badge status={res.evaluation.verdict} label={`evaluator: ${res.evaluation.verdict.toLowerCase().replace(/_/g, " ")}`} />
            </div>
            {p.notes && <p className="mt-3 text-sm text-amber-800">Note: {p.notes}</p>}
            <p className="mt-3 text-xs text-zinc-500">
              Planned on {res.client?.brand}&apos;s approved markets from {res.ask.based_on}. <Link href={deep} className="text-brand hover:underline">Open in the full plan view</Link> to adjust it or compare scenarios.
            </p>
          </Section>
          <Section title="Recommended budget split" aside={<span className="text-sm text-zinc-500">about {res.expected.expected_outcomes} expected outcomes</span>}>
            <AllocationChart allocations={res.plan.allocations_json} unallocated={res.plan.unallocated_budget_usd} budget={Number(res.request.budget_usd)} scopes={res.scopes} />
          </Section>
          <PlanDetails data={res} />
        </>
      )}
    </div>
  );
}
