"use client";
import Link from "next/link";
import { useState } from "react";
import { money, usePortfolio, words, type PortfolioRow } from "@/lib/api";
import { Badge, ErrorBox, Loading, Section, Stat } from "@/components/ui";

type SortKey = "brand" | "budget_usd" | "unallocated_usd" | "min_cushion_pts" | "expected_outcomes";

function cushionText(r: PortfolioRow) {
  if (r.min_cushion_pts == null) return "n/a";
  if (r.min_cushion_pts === 0) return "at the limit";
  return `${r.min_cushion_pts} pts`;
}

export default function Dashboard() {
  const { data, error } = usePortfolio();
  const [sort, setSort] = useState<SortKey>("brand");
  const [hover, setHover] = useState<string | null>(null);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Building the budget review" />;
  const t = data.totals;
  const rows = [...data.clients].sort((a, b) => {
    if (sort === "brand") return a.brand.localeCompare(b.brand);
    const av = a[sort] ?? Infinity;
    const bv = b[sort] ?? Infinity;
    return sort === "min_cushion_pts" ? Number(av) - Number(bv) : Number(bv) - Number(av);
  });
  const max = Math.max(...rows.map((r) => r.budget_usd), 1);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Budget review</h1>
        <p className="mt-1 text-zinc-600">All clients on one screen. {data.rule}</p>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-5">
        <Stat label="Budget under review" value={money(t.budget_usd)} />
        <Stat label="Funded" value={money(t.funded_usd)} hint={`${Math.round((100 * t.funded_usd) / (t.budget_usd || 1))}% of budget`} />
        <Stat label="Held back" value={money(t.unallocated_usd)} hint="no supported option" />
        <Stat label="Expected outcomes" value={t.expected_outcomes.toLocaleString()} hint="at observed rates" />
        <Stat label="Pending results" value={t.pending_results} hint="options waiting on data" />
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        <Section title="Closest to their guardrail">
          <ul className="space-y-2 text-sm">
            {data.closest_to_limit.map((r) => (
              <li key={r.campaign_id} className="flex items-center justify-between gap-3">
                <Link href={`/cases/${r.case_id}`} className="hover:text-brand">
                  <b>{r.brand}</b> <span className="text-zinc-500">· {words(r.secondary_metric)} {r.secondary_operator} {r.secondary_limit_pct}%</span>
                </Link>
                <span className="shrink-0 tabular-nums text-amber-700">
                  {"! "}
                  {cushionText(r)}
                </span>
              </li>
            ))}
          </ul>
          <p className="mt-3 text-xs text-zinc-500">Cushion is how far the funded ad&apos;s guardrail rate sits inside the client&apos;s limit, in percentage points. At the limit still passes, but one more bad result would break it.</p>
        </Section>
        <Section title="Why options were not funded">
          {data.top_exclusions.length === 0 ? (
            <p className="text-sm text-zinc-500">Every option considered was funded or ranked behind a better one.</p>
          ) : (
            <ul className="space-y-2 text-sm">
              {data.top_exclusions.map(([reason, n]) => (
                <li key={reason} className="flex justify-between"><span>{reason}</span><span className="tabular-nums text-zinc-500">{n}</span></li>
              ))}
            </ul>
          )}
        </Section>
      </div>

      <Section
        title="Every client"
        aside={
          <label className="text-sm text-zinc-500">
            Sort by{" "}
            <select value={sort} onChange={(e) => setSort(e.target.value as SortKey)} className="rounded-md border border-zinc-300 bg-white px-1 py-0.5">
              <option value="brand">client</option>
              <option value="budget_usd">budget</option>
              <option value="unallocated_usd">held back</option>
              <option value="min_cushion_pts">closest to limit</option>
              <option value="expected_outcomes">expected outcomes</option>
            </select>
          </label>
        }
      >
        <div className="space-y-1.5">
          {rows.map((r) => (
            <Link
              key={r.campaign_id}
              href={`/cases/${r.case_id}`}
              onMouseEnter={() => setHover(r.campaign_id)}
              onMouseLeave={() => setHover(null)}
              className="grid grid-cols-[8rem_1fr_6rem] items-center gap-3 rounded-md px-1 py-1 text-sm hover:bg-zinc-50 md:grid-cols-[9rem_1fr_7rem_7rem_6rem]"
            >
              <span className="truncate font-medium">{r.brand}</span>
              <span className="relative flex h-5 overflow-hidden rounded-r bg-zinc-50" title={`${money(r.funded_usd)} funded, ${money(r.unallocated_usd)} held back of ${money(r.budget_usd)}`}>
                <span className="h-full" style={{ width: `${(100 * r.funded_usd) / max}%`, background: "var(--series-1)", opacity: hover && hover !== r.campaign_id ? 0.55 : 1 }} />
                {r.unallocated_usd > 0 && <span className="ml-[2px] h-full" style={{ width: `${(100 * r.unallocated_usd) / max}%`, background: "var(--neutral-fill)" }} />}
              </span>
              <span className="text-right tabular-nums">{money(r.funded_usd)} <span className="text-zinc-400">/ {money(r.budget_usd)}</span></span>
              <span className="hidden text-right tabular-nums text-zinc-600 md:block">{cushionText(r)}</span>
              <span className="hidden justify-end md:flex"><Badge status={r.verdict} label={r.verdict === "PASS" ? "pass" : undefined} /></span>
            </Link>
          ))}
        </div>
        <p className="mt-3 text-xs text-zinc-500">Blue is funded, gray is held back. Columns: funded of budget, guardrail cushion, evaluator verdict.</p>
      </Section>
    </div>
  );
}
