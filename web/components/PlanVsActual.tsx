"use client";
import { useState } from "react";
import { money, plural, words } from "@/lib/api";
import { jsonOrThrow, useAuth, useAuthed } from "@/lib/auth";
import { LoadError, Section } from "@/components/ui";

export type Verdict = "better" | "in_line" | "worse" | "unknown";
type Base = { ad_id: string; ad_name?: string; placement?: string; market: string; platform: string; allocation_usd: number; guardrail_pct: number | null };
type Line = Base & {
  line: number;
  ran: boolean;
  spend_usd?: number;
  outcomes?: number;
  expected_outcomes?: number;
  cost_per_outcome?: number | null;
  expected_cost?: number | null;
  verdict?: Verdict;
  actual_guardrail_pct?: number | null;
  guardrail_kept?: boolean | null;
  guardrail_status?: "missing" | "settled" | "too_early";
};
type Report = { lines: Line[]; spend_usd: number; outcomes: number; expected_outcomes: number; verdict: Verdict; guardrail_kept: number; guardrail_judged: number; guardrail_settled: boolean; days_settled: number };
type Entry = { line: number; spend_usd: number; outcomes: number; guardrail_numerator: number | null; guardrail_denominator: number | null };
type Plan = {
  review_id: string;
  approved_by: string;
  approved_at: string;
  snapshot: { as_of: string; success_event: string; secondary_metric: string; secondary_operator: string; secondary_limit_pct: string; settle_days: number; lines: Base[] };
  result: { delivered_from: string; delivered_to: string; counted_on: string; lines: Entry[] } | null;
  report: Report | null;
};

const VERDICT: Record<Verdict, [string, string]> = {
  better: ["▲ Better than expected", "text-green-700"],
  in_line: ["● In line", "text-zinc-700"],
  worse: ["▼ Worse than expected", "text-red-700"],
  unknown: ["– Too little to judge", "text-zinc-500"],
};
export const VerdictText = ({ v }: { v: Verdict }) => <span className={`whitespace-nowrap font-medium ${VERDICT[v][1]}`}>{VERDICT[v][0]}</span>;

function ReportView({ p }: { p: Plan }) {
  const r = p.report!;
  const s = p.snapshot;
  return (
    <div className="space-y-2">
      <p className="text-sm">
        <VerdictText v={r.verdict} />: {r.outcomes.toLocaleString()} {plural(s.success_event)} for {money(r.spend_usd, 2)}, against about {r.expected_outcomes.toLocaleString()} expected for that spend.
        {s.secondary_metric && r.guardrail_judged > 0 && <> The {words(s.secondary_metric)} met its limit for {r.guardrail_kept} of {r.guardrail_judged} ads.</>}
      </p>
      <div className="scroll-table overflow-x-auto">
        <table className="w-full text-sm">
          <thead className="text-left text-xs text-zinc-500 [&_th]:px-2">
            <tr><th className="py-1.5">Ad · market</th><th className="text-right">Planned</th><th className="text-right">Spent</th><th className="text-right">Expected</th><th className="text-right">Actual</th><th className="text-right">Cost each</th>{s.secondary_metric && <th className="text-right">{words(s.secondary_metric)}</th>}<th>Result</th></tr>
          </thead>
          <tbody className="divide-y divide-zinc-100 tabular-nums [&_td]:whitespace-nowrap [&_td]:px-2">
            {r.lines.map((l) => (
              <tr key={l.line}>
                <td className="py-1.5">{l.ad_name ?? l.ad_id} · {l.market}{l.placement && ` · ${l.placement}`}</td>
                <td className="text-right">{money(l.allocation_usd, 2)}</td>
                {!l.ran ? <td colSpan={s.secondary_metric ? 6 : 5} className="text-zinc-500">did not run</td> : (
                  <>
                    <td className="text-right">{money(l.spend_usd, 2)}</td>
                    <td className="text-right">{l.expected_outcomes}</td>
                    <td className="text-right font-medium">{l.outcomes}</td>
                    <td className="text-right">{money(l.cost_per_outcome, 2)} <span className="text-xs text-zinc-500">vs {money(l.expected_cost, 2)}</span></td>
                    {s.secondary_metric && (
                      <td className={`text-right ${l.guardrail_kept === false ? "font-medium text-red-700" : ""}`}>
                        {l.actual_guardrail_pct == null ? "—" : `${l.actual_guardrail_pct}%`}
                        {l.guardrail_status === "too_early" ? <span className="text-xs text-amber-700"> too early</span> : l.guardrail_kept === false ? " over the limit" : ""}
                      </td>
                    )}
                    <td><VerdictText v={l.verdict ?? "unknown"} /></td>
                  </>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="text-xs text-zinc-500">
        “In line” means the gap is small enough to be chance. Results from {p.result!.delivered_from} to {p.result!.delivered_to}, counted {p.result!.counted_on}.
        {s.secondary_metric && !r.guardrail_settled && ` Returns need ${s.settle_days} days to arrive and have had ${r.days_settled}, so the limit isn't judged yet. Update the counts later.`}
      </p>
    </div>
  );
}

const today = () => new Date().toISOString().slice(0, 10);
const num = (v: string) => (v.trim() === "" ? null : Number(v));

function EntryForm({ p, url, onSaved, onCancel }: { p: Plan; url: string; onSaved: () => void; onCancel: () => void }) {
  const { authFetch } = useAuth();
  const [rows, setRows] = useState(() =>
    p.snapshot.lines.map((_, i) => {
      const e = p.result?.lines.find((x) => x.line === i);
      const t = (v: number | null | undefined) => (v == null ? "" : String(v));
      return [t(e?.spend_usd), t(e?.outcomes), t(e?.guardrail_numerator), t(e?.guardrail_denominator)];
    }),
  );
  const [dates, setDates] = useState([p.result?.delivered_from ?? "", p.result?.delivered_to ?? "", today()]);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const s = p.snapshot;
  const inp = "rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm";
  const heads = ["Spent ($)", plural(s.success_event), ...(s.secondary_metric ? [`${words(s.secondary_metric)}: count`, "out of"] : [])];
  return (
    <form
      className="space-y-3 rounded-md bg-zinc-50 p-3"
      onSubmit={async (e) => {
        e.preventDefault();
        setBusy(true);
        setErr("");
        try {
          const lines = rows.flatMap((r, line) => (r.every((v) => v.trim() === "") ? [] : [{ line, spend_usd: num(r[0]) ?? 0, outcomes: num(r[1]) ?? 0, guardrail_numerator: num(r[2]), guardrail_denominator: num(r[3]) }]));
          if (!lines.length) throw new Error("Enter spend for at least one ad");
          await jsonOrThrow(await authFetch(url, { method: "POST", body: JSON.stringify({ review_id: p.review_id, delivered_from: dates[0], delivered_to: dates[1], counted_on: dates[2], lines }) }));
          onSaved();
        } catch (x) {
          setErr(String((x as Error).message));
          setBusy(false);
        }
      }}
    >
      <p className="text-sm text-zinc-600">Enter what really happened after {s.as_of}. Leave a row empty if that ad didn&apos;t run.</p>
      <div className="flex flex-wrap gap-3 text-sm">
        {["First day", "Last day", "Counted on"].map((l, i) => (
          <label key={l}>{l} <input required type="date" className={inp} min={i === 0 ? s.as_of : dates[i - 1] || s.as_of} value={dates[i]} onChange={(e) => setDates(dates.map((d, j) => (j === i ? e.target.value : d)))} /></label>
        ))}
      </div>
      <div className="scroll-table overflow-x-auto">
        <table className="text-sm">
          <thead className="text-left text-xs text-zinc-500"><tr><th className="pr-3">Ad · market</th>{heads.map((h) => <th key={h} className="px-1 font-medium">{h}</th>)}</tr></thead>
          <tbody>
            {s.lines.map((l, i) => (
              <tr key={i}>
                <td className="whitespace-nowrap py-1 pr-3">{l.ad_name ?? l.ad_id} · {l.market}{l.placement && ` · ${l.placement}`}</td>
                {heads.map((h, j) => (
                  <td key={h} className="px-1"><input type="number" min={0} step={j === 0 ? 0.01 : 1} aria-label={`${h}, ${l.ad_name ?? l.ad_id} in ${l.market}`} className={`${inp} w-28`} value={rows[i][j]} onChange={(e) => setRows(rows.map((r, a) => (a === i ? r.map((v, b) => (b === j ? e.target.value : v)) : r)))} /></td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {err && <p role="alert" className="text-sm text-red-700">{err}</p>}
      <div className="flex gap-2">
        <button disabled={busy} className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff] disabled:opacity-50">Compare with the plan</button>
        <button type="button" onClick={onCancel} className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-white">Cancel</button>
      </div>
    </form>
  );
}

/** After an approved plan has run: enter the real numbers and see how the plan held up. */
export function PlanVsActual({ uploadId }: { uploadId: string }) {
  const url = `/api/py/uploads/${uploadId}/results`;
  const { data, error, mutate } = useAuthed<{ plans: Plan[]; approved_before_tracking: number }>(url);
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section title="Plan vs. actual">
      {error ? <LoadError error={error} /> : !data ? <p className="text-sm text-zinc-500">Loading…</p> : (
        <div className="space-y-5">
          {!data.plans.length && (
            <p className="text-sm text-zinc-600">
              {data.approved_before_tracking ? "The approval on this plan was made before BudgetGuard saved what it expected. Approve the plan again to track it." : "Approve a plan that funds at least one ad. Once it has run, come back here to compare the real results with what was expected."}
            </p>
          )}
          {data.plans.map((p) => (
            <div key={p.review_id} className="space-y-3">
              <div className="flex flex-wrap items-center gap-3 text-sm">
                <span className="text-zinc-600">Approved {new Date(p.approved_at).toLocaleDateString(undefined, { dateStyle: "medium" })} by {p.approved_by}</span>
                {open !== p.review_id && <button className="rounded-md border border-zinc-300 px-3 py-1 text-sm hover:bg-zinc-50" onClick={() => setOpen(p.review_id)}>{p.report ? "Update results" : "Enter results"}</button>}
              </div>
              {open === p.review_id ? <EntryForm p={p} url={url} onCancel={() => setOpen(null)} onSaved={() => { setOpen(null); mutate(); }} /> : p.report && <ReportView p={p} />}
            </div>
          ))}
        </div>
      )}
    </Section>
  );
}
