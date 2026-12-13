"use client";
import Link from "next/link";
import { money, useClients, useEvaluation } from "@/lib/api";
import { MediaItem } from "@/components/Media";
import { ErrorBox, Loading, Stat } from "@/components/ui";

export default function Home() {
  const { data: clients, error } = useClients();
  const { data: ev } = useEvaluation();
  const totalCases = clients?.reduce((n, c) => n + c.case_count, 0);

  return (
    <div className="space-y-12">
      <section className="grid grid-cols-1 gap-8 pt-6 md:grid-cols-[1.3fr_1fr] md:items-center">
        <div>
          <p className="text-sm font-medium text-brand">AI budget planning for ad campaigns</p>
          <h1 className="mt-2 text-4xl font-semibold tracking-tight md:text-5xl">
            Fund the ads the evidence supports. Leave the rest unspent.
          </h1>
          <p className="mt-4 max-w-xl text-zinc-600">
            SpendGuard reads each client&apos;s brief, queries delivery and outcome reports, inspects the creative,
            and recommends which ads to fund, where to run them and how to split the budget, while keeping every
            client&apos;s guardrail metric inside its limit. Every plan is scored by an independent evaluator.
          </p>
          <div className="mt-6 flex gap-3">
            <Link href="/review" className="rounded-lg bg-brand px-4 py-2 text-sm font-medium text-white hover:opacity-90">
              Open the budget review
            </Link>
            <Link href="/workspace" className="rounded-lg border border-zinc-300 bg-white px-4 py-2 text-sm font-medium hover:bg-zinc-50">
              Use your own data
            </Link>
          </div>
        </div>
        <ol className="card space-y-3 text-sm">
          {[
            ["Retrieve", "Brief, eligible markets, spend caps and limits as of the decision date."],
            ["Compare", "Cost per outcome or net value per ad and market, A/B tests that isolate one change."],
            ["Guard", "Drop options that break the secondary limit or lack settled evidence."],
            ["Allocate", "Split the budget across what qualifies, and explain what would change the plan."],
          ].map(([t, d], i) => (
            <li key={t} className="flex gap-3">
              <span className="grid h-6 w-6 shrink-0 place-items-center rounded-full bg-blue-50 text-xs font-semibold text-brand">{i + 1}</span>
              <span><b>{t}.</b> <span className="text-zinc-600">{d}</span></span>
            </li>
          ))}
        </ol>
      </section>

      <section className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Clients" value={clients?.length ?? "…"} />
        <Stat label="Budget requests" value={totalCases ?? "…"} hint="500 scored + 37 sample" />
        <Stat label="Evaluator verdicts" value={ev ? `${ev.verdicts.PASS ?? 0}/${ev.cases} pass` : "…"} hint="on the submitted output" />
        <Stat
          label="Sample agreement"
          value={ev ? `${ev.sample_gold.alloc_exact}/${ev.sample_gold.cases}` : "…"}
          hint="exact allocations vs. gold"
        />
      </section>

      <section id="clients" className="scroll-mt-20">
        <h2 className="mb-4 text-xl font-semibold">Demo clients</h2>
        {error && <ErrorBox error={error} />}
        {!clients && !error && <Loading what="Loading clients" />}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {clients?.map((c) => (
            <Link key={c.campaign_id} href={`/clients/${c.campaign_id}`} className="card group flex gap-4 transition hover:border-brand">
              <div className="h-16 w-16 shrink-0 overflow-hidden rounded-lg bg-zinc-100">
                {c.thumbnail ? (
                  <MediaItem path={c.thumbnail} className="h-full w-full object-cover" />
                ) : (
                  <div className="grid h-full place-items-center text-xl font-semibold text-zinc-400">{c.brand[0]}</div>
                )}
              </div>
              <div className="min-w-0">
                <div className="font-semibold group-hover:text-brand">{c.brand}</div>
                <div className="truncate text-sm text-zinc-600">{c.title.split("·")[1]?.trim() ?? c.title}</div>
                <div className="mt-1 text-xs text-zinc-500">
                  {money(c.total_budget_usd)} budget · {c.ad_count} ads · {c.case_count} requests
                </div>
              </div>
            </Link>
          ))}
        </div>
      </section>
    </div>
  );
}
