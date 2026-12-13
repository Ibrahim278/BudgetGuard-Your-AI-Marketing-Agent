"use client";
import { useEffect, useState } from "react";
import { money, plural, postJson, words } from "@/lib/api";
import { Loading, Section } from "@/components/ui";

type Line = { ad_id: string; ad_name?: string; placement?: string; market: string; platform: string; allocation_usd: number; base_spend_usd: number; base_outcomes: number; guardrail_pct: number | null };
type Shared = {
  plan: {
    brand: string; goal: string | null; budget_usd: string; unallocated_usd: number; as_of: string; success_event: string; expected_outcomes: number;
    secondary_metric: string; secondary_operator: string; secondary_limit_pct: string; rationale?: string; summary?: string[]; lines: Line[];
    waiting: { ad_id: string; ad_name?: string; market: string; mode: string; ready_on: string | null }[];
  };
  can_decide: boolean;
  expires_at: string;
  decided_at: string | null;
  decision: { status: string; name: string; comment: string | null } | null;
};
const LIMIT: Record<string, string> = { "<=": "at or below", "<": "below", ">=": "at or above", ">": "above" };
const day = (s: string) => new Date(s.length === 10 ? `${s}T00:00:00` : s).toLocaleDateString(undefined, { dateStyle: "long" });

export default function ShareView() {
  const [token, setToken] = useState("");
  const [data, setData] = useState<Shared | null>(null);
  const [err, setErr] = useState("");
  const [name, setName] = useState("");
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [formErr, setFormErr] = useState("");

  useEffect(() => {
    let live = true;
    const load = async () => {
      const t = location.hash.slice(1);
      try {
        if (t.length < 20) throw new Error("This link is missing its code. Copy the whole link and try again.");
        const d = await postJson<Shared>("/api/py/shared/view", { token: t });
        if (live) { setToken(t); setData(d); setErr(""); }
      } catch (e) {
        if (live) setErr(/^\d+$/.test((e as Error).message) ? "The plan couldn't be loaded. Try again shortly." : (e as Error).message);
      }
    };
    load();
    window.addEventListener("hashchange", load);
    return () => { live = false; window.removeEventListener("hashchange", load); };
  }, []);

  if (err) return <div className="mx-auto max-w-lg space-y-2 py-10 text-center"><h1 className="text-2xl font-semibold">This plan isn&apos;t available</h1><p className="text-zinc-600">{err}</p></div>;
  if (!data) return <Loading what="Loading the plan" />;
  const p = data.plan;
  const budget = Number(p.budget_usd);
  const decide = async (status: "approved" | "changes_requested") => {
    setBusy(true);
    setFormErr("");
    try {
      setData(await postJson<Shared>("/api/py/shared/decision", { token, status, name, comment: comment || null }));
    } catch (e) {
      setFormErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <p className="text-sm text-zinc-500">Campaign plan for</p>
        <h1 className="text-3xl font-semibold tracking-tight">{p.brand}</h1>
        {p.goal && <p className="mt-1 text-zinc-600">{p.goal}</p>}
        <p className="mt-1 text-sm text-zinc-500">Based on results up to {day(p.as_of)}</p>
      </div>
      {data.decision && (
        <div role="status" className={`rounded-md border p-3 text-sm ${data.decision.status === "approved" ? "border-green-200 bg-green-50 text-green-800" : "border-amber-200 bg-amber-50 text-amber-800"}`}>
          <b>{data.decision.status === "approved" ? "Approved" : "Changes requested"}</b> by {data.decision.name}{data.decided_at && ` on ${day(data.decided_at)}`}. The team can see this.
          {data.decision.comment && <p className="mt-1">{data.decision.comment}</p>}
        </div>
      )}
      <Section title={`Where the ${money(budget, 2)} goes`}>
        <ul className="space-y-3">
          {p.lines.map((l, i) => (
            <li key={i} className="text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="font-medium">{l.ad_name ?? words(l.ad_id)}</b><span className="font-semibold tabular-nums">{money(l.allocation_usd, 2)}</span></div>
              <div className="my-1 h-2 rounded bg-zinc-50"><div className="h-full rounded" style={{ width: `${Math.max(1, Math.min(100, (100 * l.allocation_usd) / budget))}%`, background: "var(--series-1)" }} /></div>
              <p className="text-xs text-zinc-500">
                {l.market}{l.platform && ` · ${l.platform}`}{l.placement && ` · ${l.placement}`} · so far {l.base_outcomes.toLocaleString()} {plural(p.success_event)} from {money(l.base_spend_usd, 2)}
                {l.guardrail_pct != null && p.secondary_metric && ` · ${words(p.secondary_metric)} ${Number(l.guardrail_pct.toFixed(1))}%`}
              </p>
            </li>
          ))}
          {p.unallocated_usd > 0.005 && (
            <li className="text-sm">
              <div className="flex flex-wrap items-baseline justify-between gap-x-4"><b className="font-medium">Held back</b><span className="font-semibold tabular-nums">{money(p.unallocated_usd, 2)}</span></div>
              <div className="my-1 h-2 rounded bg-zinc-50"><div className="h-full rounded" style={{ width: `${Math.min(100, (100 * p.unallocated_usd) / budget)}%`, background: "var(--neutral-fill)" }} /></div>
              <p className="text-xs text-zinc-500">Not enough evidence to spend this yet.</p>
            </li>
          )}
        </ul>
        {p.lines.length > 0 && <p className="mt-4 text-sm text-zinc-600">
          If results continue as they have so far, expect about {p.expected_outcomes.toLocaleString()} {plural(p.success_event)}. This is an estimate, not a promise.
          {p.secondary_metric && ` Every funded ad meets the agreed limit: ${words(p.secondary_metric)} ${LIMIT[p.secondary_operator] ?? p.secondary_operator} ${p.secondary_limit_pct}%.`}
        </p>}
      </Section>
      <Section title="Why this plan">
        {/* links made before the plain summary existed still carry the full rationale */}
        <div className="space-y-2 text-sm text-zinc-700">{(p.summary ?? [p.rationale ?? ""]).map((t, i) => <p key={i}>{t}</p>)}</div>
        {p.waiting.length > 0 && <ul className="mt-3 list-disc pl-5 text-sm text-zinc-600">{p.waiting.map((w, i) => <li key={i}>{w.ad_name ?? words(w.ad_id)} in {w.market}: waiting for results to settle{w.ready_on && `, ready ${day(w.ready_on)}`}</li>)}</ul>}
      </Section>
      {data.can_decide && !data.decision && (
        <Section title="Your decision">
          <form className="space-y-3 text-sm" onSubmit={(e) => { e.preventDefault(); decide("approved"); }}>
            <label className="block">Your name<input required maxLength={80} autoComplete="name" value={name} onChange={(e) => setName(e.target.value)} className="mt-1 w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5" /></label>
            <label className="block">Note for the team (optional)<textarea maxLength={4000} rows={3} value={comment} onChange={(e) => setComment(e.target.value)} className="mt-1 w-full rounded-md border border-zinc-300 bg-white p-2" /></label>
            <div className="flex flex-wrap gap-2">
              <button disabled={busy || !name.trim()} className="rounded-md bg-green-700 px-4 py-2 font-medium text-[#fff] disabled:opacity-50">Approve this plan</button>
              <button type="button" disabled={busy || !name.trim()} onClick={() => decide("changes_requested")} className="rounded-md border border-zinc-300 px-4 py-2 font-medium hover:bg-zinc-50 disabled:opacity-50">Ask for changes</button>
            </div>
            <p className="text-xs text-zinc-500">You can decide once. Approving tells the team to go ahead; it doesn&apos;t spend any money by itself.</p>
            {formErr && <p role="alert" className="text-red-700">{formErr}</p>}
          </form>
        </Section>
      )}
      <p className="text-xs text-zinc-500">This link works until {day(data.expires_at)}.</p>
    </div>
  );
}
