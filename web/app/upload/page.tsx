"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { postJson, type PlanResponse } from "@/lib/api";
import { jsonOrThrow, useAuth } from "@/lib/auth";
import { AllocationChart } from "@/components/AllocationChart";
import { BriefForm, EMPTY_BRIEF, type Brief } from "@/components/BriefForm";
import { ColumnMatcher, readFile, type Converted, type Inspected } from "@/components/ColumnMatcher";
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
  const [match, setMatch] = useState<{ text: string; found: Inspected } | null>(null);
  const [notes, setNotes] = useState<string[]>([]);
  const [fileErr, setFileErr] = useState("");

  useEffect(() => {
    fetch("/api/py/uploads/template").then((r) => r.json()).then((t) => setCsv((c) => c || t.csv)).catch(() => {});
  }, []);

  /** Our own format goes straight in; any other export is matched and confirmed first. Returns true when it is ready. */
  const load = async (text: string, keepNotes = false) => {
    setFileErr("");
    if (!keepNotes) setNotes([]);
    setMatch(null);
    setRes(null);
    setSaved(null);
    try {
      const found = await postJson<Inspected>("/api/py/uploads/columns", { csv: text });
      if (found.ready) {
        setCsv(text);
        return true;
      }
      setMatch({ text, found });
    } catch (e) {
      setFileErr((e as Error).message);
    }
    return false;
  };
  const done = (r: Converted) => {
    setCsv(r.csv);
    setNotes(r.notes);
    setMatch(null);
  };
  const addReturns = async (f: File) => {
    setFileErr("");
    try {
      done(await postJson<Converted>("/api/py/uploads/returns", { csv, returns_csv: await readFile(f), counted_on: new Date().toISOString().slice(0, 10) }));
      setRes(null);
    } catch (e) {
      setFileErr((e as Error).message);
    }
  };
  const pick = (go: (f: File) => Promise<unknown>) => async (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) await go(f).catch((x) => setFileErr((x as Error).message));
  };

  const run = async () => {
    if (!brief.brand.trim()) {
      setFileErr("Enter the client's name under “The client” first.");
      return;
    }
    setBusy(true);
    setErr(null);
    setSaved(null);
    try {
      if (!(await load(csv, true))) return;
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
            <input type="file" accept=".csv,.tsv,.txt,text/csv" className="hidden" onChange={pick(async (f) => load(await readFile(f)))} />
          </label>
        }
      >
        <p className="mb-2 text-xs text-zinc-500">
          Load or paste an export from Meta Ads or Google Ads and BudgetGuard matches the columns for you. Break the report down by ad and
          region, and include the dates.
        </p>
        <details className="mb-2 text-xs text-zinc-500">
          <summary className="cursor-pointer">Or use BudgetGuard&apos;s own format</summary>
          Required columns: ad_id, market, platform, spend_usd, outcomes. Optional: guardrail_numerator and guardrail_denominator (for
          example returns and orders), max_spend_usd (room left in that market), ad_copy, cta, audience, channel, reported_on. Add
          delivery_date (and delivery_end_date for a range): without it BudgetGuard can&apos;t tell whether returns have had time to arrive, and holds
          the money.
        </details>
        {match && <div className="mb-3"><ColumnMatcher key={match.text} text={match.text} found={match.found} onDone={done} onCancel={() => setMatch(null)} /></div>}
        {fileErr && <p role="alert" className="mb-2 rounded-md border border-red-200 bg-red-50 p-2 text-sm text-red-800">{fileErr}</p>}
        {notes.length > 0 && <ul role="status" className="mb-2 list-disc rounded-md border border-amber-200 bg-amber-50 p-2 pl-6 text-sm text-amber-800">{notes.map((n) => <li key={n}>{n}</li>)}</ul>}
        <textarea aria-label="Results per ad and market" value={csv} onChange={(e) => setCsv(e.target.value)} rows={8} spellCheck={false} className="w-full rounded-md border border-zinc-300 bg-white p-2 font-mono text-xs" />
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <button disabled={busy} onClick={run} className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-[#fff] disabled:opacity-50">{busy ? "Planning…" : "Plan it"}</button>
          <label className="cursor-pointer rounded-lg border border-zinc-300 px-4 py-2 text-sm font-medium hover:bg-zinc-50" title="A store report with one row per ad: the ad (for example UTM content), orders, returns and, if you have it, the region">
            Add returns from your store
            <input type="file" accept=".csv,.tsv,.txt,text/csv" className="hidden" onChange={pick(addReturns)} />
          </label>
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
            <AllocationChart allocations={res.plan.allocations_json} unallocated={res.plan.unallocated_budget_usd} budget={Number(res.request.budget_usd)} scopes={res.scopes} ads={res.ads} />
            <FundedEvidence data={res} />
            <SettlingNotice data={res} />
          </Section>
          <PlanDetails data={res} />
        </>
      )}
    </div>
  );
}
