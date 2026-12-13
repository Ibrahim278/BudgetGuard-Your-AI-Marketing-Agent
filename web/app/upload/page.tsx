"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { postJson, type PlanResponse } from "@/lib/api";
import { jsonOrThrow, useAuth } from "@/lib/auth";
import { AllocationChart } from "@/components/AllocationChart";
import { BriefForm, EMPTY_BRIEF, type Brief } from "@/components/BriefForm";
import { FundedEvidence } from "@/components/FundedEvidence";
import { PlanDetails } from "@/components/PlanDetails";
import { SettlingNotice } from "@/components/SettlingNotice";
import { ErrorBox, Section } from "@/components/ui";

export default function UploadPage() {
  const { user, authFetch } = useAuth();
  const [brief, setBrief] = useState<Brief>(EMPTY_BRIEF);
  const [csv, setCsv] = useState("");
  const [name, setName] = useState("");
  const [res, setRes] = useState<PlanResponse | null>(null);
  const [err, setErr] = useState<unknown>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch("/api/py/uploads/template").then((r) => r.json()).then((t) => setCsv((c) => c || t.csv)).catch(() => {});
  }, []);

  const run = async () => {
    setBusy(true);
    setErr(null);
    setSaved(null);
    try {
      setRes(await postJson<PlanResponse>("/api/py/uploads/preview", { name: name || brief.brand, brief, csv }));
    } catch (e) {
      setErr(e);
    } finally {
      setBusy(false);
    }
  };
  const save = async () => {
    try {
      const u = await jsonOrThrow<{ id: string }>(await authFetch("/api/py/uploads", { method: "POST", body: JSON.stringify({ name: name || brief.brand, brief, csv }) }));
      setSaved(u.id);
    } catch (e) {
      setErr(e);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Plan your own client</h1>
        <p className="mt-1 max-w-3xl text-zinc-600">
          Describe the client and paste results per ad and market. BudgetGuard builds a dataset from them and runs the same planner and
          evaluator used on the 30 demo clients. Nothing is stored unless you save it.
        </p>
      </div>
      <Section title="1. The client">
        <BriefForm value={brief} onChange={setBrief} />
      </Section>
      <Section
        title="2. Results per ad and market"
        aside={
          <label className="cursor-pointer text-sm text-brand hover:underline">
            Load a CSV file
            <input type="file" accept=".csv,text/csv" className="hidden" onChange={async (e) => { const f = e.target.files?.[0]; if (f) setCsv(await f.text()); }} />
          </label>
        }
      >
        <p className="mb-2 text-xs text-zinc-500">
          Required columns: ad_id, market, platform, spend_usd, outcomes. Optional: guardrail_numerator and guardrail_denominator (for
          example returns and orders), max_spend_usd (room left in that market), ad_copy, cta, audience, channel, reported_on. Add
          delivery_date (and delivery_end_date for a range): without it BudgetGuard can&apos;t tell whether returns have had time to arrive, and holds
          the money.
        </p>
        <textarea value={csv} onChange={(e) => setCsv(e.target.value)} rows={8} spellCheck={false} className="w-full rounded-md border border-zinc-300 bg-white p-2 font-mono text-xs" />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button disabled={busy} onClick={run} className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-[#fff] disabled:opacity-50">{busy ? "Planning…" : "Plan it"}</button>
          {res && (user ? (
            <>
              <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name this dataset" className="rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm" />
              <button onClick={save} className="rounded-lg border border-zinc-300 px-4 py-2 text-sm font-medium hover:bg-zinc-50">Save to my account</button>
            </>
          ) : (
            <Link href="/account" className="text-sm text-brand hover:underline">Sign in to save this dataset</Link>
          ))}
          {saved && <Link href={`/uploads/${saved}`} className="text-sm text-green-700 hover:underline">Saved. Open it →</Link>}
        </div>
      </Section>
      {err != null && <ErrorBox error={err} />}
      {res && (
        <>
          <Section title="Recommended budget split" aside={<span className="text-sm text-zinc-500">about {res.expected.expected_outcomes} expected outcomes</span>}>
            <AllocationChart allocations={res.plan.allocations_json} unallocated={res.plan.unallocated_budget_usd} budget={Number(res.request.budget_usd)} scopes={res.scopes} />
            <FundedEvidence data={res} />
            <SettlingNotice data={res} />
          </Section>
          <PlanDetails data={res} />
        </>
      )}
    </div>
  );
}
