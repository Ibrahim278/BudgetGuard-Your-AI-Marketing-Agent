"use client";
import Link from "next/link";
import { useState } from "react";
import { money, useAbTests, words, type AbTest } from "@/lib/api";
import { MediaCarousel } from "@/components/Media";
import { Badge, ErrorBox, Loading } from "@/components/ui";

function TestCard({ t }: { t: AbTest }) {
  return (
    <article className="card space-y-3">
      <header className="flex flex-wrap items-center gap-2">
        <Link href={`/clients/${t.campaign_id}`} className="font-semibold hover:text-brand">{t.brand}</Link>
        <span className="text-sm text-zinc-500">{t.market} · {t.platform} · read {t.reported_on}</span>
        <span className="ml-auto flex gap-1">
          {t.isolated ? <Badge status="confirmed" label="one change isolated" /> : <Badge status="pending" label="several changes" />}
          {t.randomized && <Badge status="analyzed" label="randomized" />}
        </span>
      </header>
      <p className="text-sm"><b>What changed:</b> {t.varied.join(", ")}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {t.arms.map((a) => (
          <div key={a.arm_id} className={`overflow-hidden rounded-lg border ${t.winner === a.arm_id ? "border-brand ring-1 ring-brand" : "border-zinc-200"}`}>
            <div className="aspect-video bg-zinc-100">{a.ad && <MediaCarousel items={a.ad.media} alt={a.ad.ad_copy} />}</div>
            <div className="space-y-1 p-3 text-sm">
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs text-zinc-500">{a.arm_id} · {a.ads.join(", ")}</span>
                {t.winner === a.arm_id && <span className="text-xs font-medium text-brand">Best inside the limit</span>}
              </div>
              {a.ad && <p className="line-clamp-2 text-zinc-700">{a.ad.ad_copy}</p>}
              <dl className="grid grid-cols-3 gap-2 pt-1 text-xs">
                <div><dt className="text-zinc-500">Spend</dt><dd className="tabular-nums">{money(a.spend, 2)}</dd></div>
                <div><dt className="text-zinc-500">Cost / outcome</dt><dd className="tabular-nums">{a.cpo != null ? money(a.cpo, 2) : "pending"}</dd></div>
                <div>
                  <dt className="text-zinc-500">{words(t.secondary_metric).split(" ").slice(0, 2).join(" ")}</dt>
                  <dd className={`tabular-nums ${a.meets_limit === false ? "text-red-700" : ""}`}>
                    {a.secondary_rate != null ? `${a.secondary_rate}%` : "pending"} {a.meets_limit === false ? "✕" : a.meets_limit ? "✓" : ""}
                  </dd>
                </div>
              </dl>
            </div>
          </div>
        ))}
      </div>
      {t.cost_change_pct != null && (
        <p className="text-sm text-zinc-600">
          The second arm&apos;s cost per outcome was {Math.abs(t.cost_change_pct)}% {t.cost_change_pct > 0 ? "lower" : "higher"}.{" "}
          {t.isolated ? "Only one element differed, so the change can take the credit." : "More than one element differed, so the result supports the whole ad, not one change."}
        </p>
      )}
    </article>
  );
}

export default function TestsPage() {
  const { data, error } = useAbTests();
  const [brand, setBrand] = useState("");
  const [onlyIsolated, setOnlyIsolated] = useState(false);
  const [limit, setLimit] = useState(12);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Rebuilding A/B tests" />;
  const brands = [...new Set(data.map((t) => t.brand))].sort();
  const rows = data.filter((t) => (!brand || t.brand === brand) && (!onlyIsolated || t.isolated));
  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">A/B test gallery</h1>
        <p className="mt-1 max-w-3xl text-zinc-600">
          Every completed test, rebuilt arm by arm from delivery and outcome reports. BudgetGuard checks the served ads to see
          what really changed, and only credits a single element when nothing else differed.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <select value={brand} onChange={(e) => setBrand(e.target.value)} className="rounded-md border border-zinc-300 bg-white px-2 py-1.5">
          <option value="">All clients ({data.length} tests)</option>
          {brands.map((b) => <option key={b}>{b}</option>)}
        </select>
        <label className="flex items-center gap-2">
          <input type="checkbox" checked={onlyIsolated} onChange={(e) => setOnlyIsolated(e.target.checked)} /> Only tests that isolate one change
        </label>
        <span className="text-zinc-500">{rows.length} shown</span>
      </div>
      <div className="grid gap-5 lg:grid-cols-2">{rows.slice(0, limit).map((t) => <TestCard key={t.comparison_id} t={t} />)}</div>
      {rows.length > limit && (
        <button onClick={() => setLimit((l) => l + 12)} className="w-full rounded-md border border-zinc-300 py-2 text-sm hover:bg-zinc-50">Show more</button>
      )}
    </div>
  );
}
