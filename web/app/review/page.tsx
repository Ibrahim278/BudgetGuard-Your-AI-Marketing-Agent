"use client";
import Link from "next/link";
import { useState } from "react";
import useSWR from "swr";
import { fetcher, money, optionName, useMe, words, type Portfolio, type PortfolioRow } from "@/lib/api";
import { ErrorBox, Loading, Section, Stat } from "@/components/ui";

const SORTS = {
  brand: ["Client name", (a, b) => a.brand.localeCompare(b.brand)],
  limit: ["Closest to limit", (a, b) => margin(a) - margin(b)],
  left: ["Most unallocated", (a, b) => b.unallocated_usd - a.unallocated_usd],
  pending: ["Most pending results", (a, b) => b.pending.length - a.pending.length],
} satisfies Record<string, [string, (a: PortfolioRow, b: PortfolioRow) => number]>;

/** Share of the allowed failure rate still unused, so an 8% cap and a 90% floor sort together. */
const margin = (r: PortfolioRow) => r.closest?.room_share ?? Infinity;

function Table({ rows }: { rows: PortfolioRow[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[54rem] text-sm">
        <thead className="text-left text-xs text-zinc-500">
          <tr className="border-b border-zinc-200">
            <th className="py-2 pr-4 font-medium">Client</th>
            <th className="pr-4 text-right font-medium">Budget</th>
            <th className="w-40 pr-4 font-medium">Funded</th>
            <th className="pr-4 text-right font-medium">Unallocated</th>
            <th className="pr-4 font-medium">Closest to limit</th>
            <th className="pr-4 font-medium">Waiting for</th>
            <th className="font-medium">Decide by</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {rows.map((r) => {
            const share = r.budget_usd ? r.funded_usd / r.budget_usd : 0;
            const near = margin(r) <= 0.15;
            const due = r.pending.map((p) => p.due).filter(Boolean).sort()[0];
            return (
              <tr key={r.campaign_id}>
                <td className="py-2.5 pr-4">
                  <Link href={`/cases/${r.case_id}`} className="font-medium text-brand hover:underline">{r.brand}</Link>
                  <div className="text-xs text-zinc-500">{r.case_id} · evidence to {r.as_of}</div>
                </td>
                <td className="pr-4 text-right tabular-nums">{money(r.budget_usd, 2)}</td>
                <td className="pr-4 tabular-nums">
                  {money(r.funded_usd, 2)} <span className="text-xs text-zinc-500">({Math.round(share * 100)}%)</span>
                  <div className="mt-1 h-1.5 rounded bg-zinc-200" aria-hidden><div className="h-full rounded bg-brand" style={{ width: `${share * 100}%` }} /></div>
                </td>
                <td className="pr-4 text-right tabular-nums">{money(r.unallocated_usd, 2)}</td>
                <td className="pr-4">
                  {r.closest ? (
                    <>
                      <span className={near ? "font-medium text-amber-800" : ""}>{near && <span aria-hidden>! </span>}{r.closest.gap_points} points left</span>
                      <div className="text-xs text-zinc-500">{optionName(r.closest)}: {r.closest.rate}% {words(r.closest.metric)} ({r.closest.operator} {r.closest.limit}%)</div>
                    </>
                  ) : <span className="text-zinc-500">Nothing funded</span>}
                  {r.low_confidence > 0 && <div className="text-xs text-amber-800">! {r.low_confidence} low confidence</div>}
                </td>
                <td className="pr-4">
                  {r.pending.length ? (
                    <>
                      {r.pending.length} result{r.pending.length > 1 && "s"}
                      <div className="text-xs text-zinc-500">{due ? `first due ${due}` : "no date given"}</div>
                    </>
                  ) : <span className="text-zinc-500">Nothing</span>}
                </td>
                <td className="whitespace-nowrap">{r.deadline || "–"}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export default function ReviewPage() {
  const { data: me } = useMe();
  const { data, error } = useSWR<Portfolio>("/api/py/portfolio", fetcher);
  const [sort, setSort] = useState<keyof typeof SORTS>("limit");
  const [group, setGroup] = useState<"own" | "demo" | null>(null);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Planning every client" />;
  const view = group ?? (data.own.length ? "own" : "demo");
  const rows = [...data[view]].sort(SORTS[sort][1]);
  const sum = (f: (r: PortfolioRow) => number) => rows.reduce((n, r) => n + f(r), 0);
  const budget = sum((r) => r.budget_usd);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Budget review</h1>
        <p className="mt-2 max-w-3xl text-zinc-600">Where every client stands. {data.rule}</p>
      </div>
      {me?.user && (
        <div className="flex gap-2" role="group" aria-label="Which clients">
          {([["own", `Your clients (${data.own.length})`], ["demo", `Demo clients (${data.demo.length})`]] as const).map(([k, l]) => (
            <button key={k} aria-pressed={view === k} className={view === k ? "btn-primary" : "btn"} onClick={() => setGroup(k)}>{l}</button>
          ))}
        </div>
      )}
      {rows.length === 0 ? (
        <Section title="No clients yet"><p className="text-sm"><Link href="/workspace" className="text-brand hover:underline">Add your first client</Link> to see it here.</p></Section>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
            <Stat label="Total budget" value={money(budget)} hint={`${rows.length} client${rows.length === 1 ? "" : "s"}`} />
            <Stat label="Funded" value={money(sum((r) => r.funded_usd))} hint={`${budget ? Math.round((sum((r) => r.funded_usd) / budget) * 100) : 0}% of budget`} />
            <Stat label="Close to the limit" value={rows.filter((r) => margin(r) <= 0.15).length} hint="less than 15% of their room left" />
            <Stat label="Pending results" value={sum((r) => r.pending.length)} hint={`across ${rows.filter((r) => r.pending.length).length} clients`} />
          </div>
          <Section
            title="Clients"
            aside={
              <label className="text-sm text-zinc-600">
                Sort by{" "}
                <select className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={sort} onChange={(e) => setSort(e.target.value as keyof typeof SORTS)}>
                  {Object.entries(SORTS).map(([k, [l]]) => <option key={k} value={k}>{l}</option>)}
                </select>
              </label>
            }
          >
            <Table rows={rows} />
          </Section>
        </>
      )}
    </div>
  );
}
