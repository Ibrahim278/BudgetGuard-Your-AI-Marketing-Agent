"use client";
import { useState } from "react";

export type WhatIfValues = { budget_usd: number; secondary_limit_pct: number; as_of: string };

export function WhatIf({
  base,
  values,
  onChange,
  metric,
  operator,
}: {
  base: WhatIfValues;
  values: WhatIfValues;
  onChange: (v: WhatIfValues) => void;
  metric: string;
  operator: string;
}) {
  const [draft, setDraft] = useState(values);
  const changed =
    values.budget_usd !== base.budget_usd || values.secondary_limit_pct !== base.secondary_limit_pct || values.as_of !== base.as_of;
  const maxBudget = Math.max(base.budget_usd * 4, 100);

  const set = (patch: Partial<WhatIfValues>) => {
    const next = { ...draft, ...patch };
    setDraft(next);
    onChange(next);
  };

  return (
    <div className="space-y-4 text-sm">
      <label className="block">
        <div className="flex justify-between">
          <span className="font-medium">Budget</span>
          <span className="tabular-nums">${draft.budget_usd.toLocaleString()}</span>
        </div>
        <input
          type="range"
          min={0}
          max={maxBudget}
          step={maxBudget <= 2000 ? 1 : Math.round(maxBudget / 500)}
          value={draft.budget_usd}
          onChange={(e) => set({ budget_usd: Number(e.target.value) })}
          className="w-full accent-[var(--series-1)]"
        />
      </label>
      {metric && (
        <label className="block">
          <div className="flex justify-between">
            <span className="font-medium">Guardrail: {metric.replace(/_/g, " ")} {operator}</span>
            <span className="tabular-nums">{draft.secondary_limit_pct}%</span>
          </div>
          <input
            type="range"
            min={0}
            max={Math.max(base.secondary_limit_pct * 3, 20)}
            step={0.1}
            value={draft.secondary_limit_pct}
            onChange={(e) => set({ secondary_limit_pct: Number(e.target.value) })}
            className="w-full accent-[var(--series-1)]"
          />
        </label>
      )}
      <label className="block">
        <span className="font-medium">Evidence cutoff (as of)</span>
        <input
          type="date"
          value={draft.as_of}
          onChange={(e) => e.target.value && set({ as_of: e.target.value })}
          className="mt-1 block w-full rounded-md border border-zinc-300 px-2 py-1"
        />
      </label>
      <button
        disabled={!changed}
        onClick={() => {
          setDraft(base);
          onChange(base);
        }}
        className="w-full rounded-md border border-zinc-300 px-3 py-1.5 font-medium enabled:hover:bg-zinc-50 disabled:opacity-40"
      >
        Reset to the client&apos;s request
      </button>
    </div>
  );
}
