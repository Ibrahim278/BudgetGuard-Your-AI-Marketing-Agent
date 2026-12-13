"use client";
import { useState } from "react";
import type { Ad, Allocation, Scope } from "@/lib/api";
import { adName, money, placement } from "@/lib/api";

/** Budget split: one horizontal bar per funded ad and market, plus the unallocated remainder. */
export function AllocationChart({
  allocations,
  unallocated,
  budget,
  scopes,
  ads,
}: {
  allocations: Allocation[];
  unallocated: number;
  budget: number;
  scopes: Record<string, Scope>;
  ads?: Record<string, Ad>;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const rows = [
    ...allocations.map((a) => {
      const s = scopes[a.scope.scope_id];
      return {
        label: adName(ads, a.ad_variant_id),
        sub: s ? [s.region || s.country, s.platform, placement(s)].filter(Boolean).join(" · ") : a.scope.scope_id,
        value: a.allocation_usd,
        funded: true,
        tip: s ? [s.audience, s.channel, s.os, s.max_spend_usd == null ? "no cap given" : `cap ${money(s.max_spend_usd)}`].filter(Boolean).join(" · ") : "",
      };
    }),
    ...(unallocated > 0.005
      ? [{ label: "Unallocated", sub: "no supported option", value: unallocated, funded: false, tip: "Held back: no further option has room backed by settled evidence inside the limit." }]
      : []),
  ];
  const max = Math.max(budget, ...rows.map((r) => r.value), 1);

  return (
    <figure>
      <div className="space-y-2" role="list">
        {rows.map((r, i) => (
          <div
            key={i}
            role="listitem"
            className="relative grid grid-cols-[9rem_1fr_5rem] items-center gap-3 text-sm"
            onMouseEnter={() => setHover(i)}
            onMouseLeave={() => setHover(null)}
          >
            <div className="min-w-0">
              <div className="text-xs font-medium">{r.label}</div>
              <div className="truncate text-xs text-zinc-500">{r.sub}</div>
            </div>
            <div className="h-6 rounded-r bg-zinc-50">
              <div
                className="h-full rounded-r transition-all duration-300"
                style={{
                  width: `${Math.max((r.value / max) * 100, 0.8)}%`,
                  background: r.funded ? "var(--series-1)" : "var(--neutral-fill)",
                  opacity: hover === null || hover === i ? 1 : 0.55,
                }}
              />
            </div>
            <div className="text-right font-medium tabular-nums">{money(r.value, 2)}</div>
            {hover === i && r.tip && (
              <div className="pointer-events-none absolute left-36 top-7 z-10 max-w-sm rounded-md bg-[#18181b] px-2 py-1 text-xs text-[#fff] shadow">
                {r.tip}
              </div>
            )}
          </div>
        ))}
      </div>
      <figcaption className="mt-3 text-xs text-zinc-500">
        Bars share one scale up to the {money(budget)} budget. Blue is funded spend, gray is left unallocated.
      </figcaption>
    </figure>
  );
}
