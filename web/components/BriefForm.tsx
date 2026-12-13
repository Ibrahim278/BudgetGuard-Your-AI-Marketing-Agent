"use client";

export type Brief = {
  brand: string;
  goal: string;
  budget_usd: number;
  objective: "cost_per_outcome" | "net_value";
  outcome_value_usd?: number;
  success_event: string;
  secondary_metric: string;
  secondary_operator: string;
  secondary_limit_pct: number;
  as_of: string;
  settle_days: number;
};

export const EMPTY_BRIEF: Brief = {
  // left empty on purpose: example details here ended up on a page a client could see
  brand: "",
  goal: "",
  budget_usd: 300,
  objective: "cost_per_outcome",
  success_event: "fulfilled order",
  secondary_metric: "return rate",
  secondary_operator: "<=",
  secondary_limit_pct: 8,
  as_of: new Date().toISOString().slice(0, 10),
  settle_days: 14,
};

export function BriefForm({ value, onChange, hideDate }: { value: Brief; onChange: (b: Brief) => void; hideDate?: boolean }) {
  const inp = "mt-1 w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  const set = (p: Partial<Brief>) => onChange({ ...value, ...p });
  return (
    <div className="grid gap-3 text-sm sm:grid-cols-2 lg:grid-cols-4">
      <label>Client<input className={inp} placeholder="e.g. Acme Shoes" value={value.brand} onChange={(e) => set({ brand: e.target.value })} /></label>
      <label className="sm:col-span-2 lg:col-span-1">Goal<input className={inp} placeholder="e.g. Sell more trainers online" value={value.goal} onChange={(e) => set({ goal: e.target.value })} /></label>
      <label>Budget ($)<input type="number" min={1} className={inp} value={value.budget_usd} onChange={(e) => set({ budget_usd: Number(e.target.value) })} /></label>
      <label>
        Optimize for
        <select className={inp} value={value.objective} onChange={(e) => set({ objective: e.target.value as Brief["objective"] })}>
          <option value="cost_per_outcome">Lowest cost per outcome</option>
          <option value="net_value">Highest net value</option>
        </select>
      </label>
      {value.objective === "net_value" && (
        <label>Value per outcome ($)<input type="number" className={inp} value={value.outcome_value_usd ?? ""} onChange={(e) => set({ outcome_value_usd: Number(e.target.value) })} /></label>
      )}
      <label>Outcome counted<input className={inp} value={value.success_event} onChange={(e) => set({ success_event: e.target.value })} /></label>
      <label>Guardrail metric<input className={inp} value={value.secondary_metric} onChange={(e) => set({ secondary_metric: e.target.value })} /></label>
      <label>
        Guardrail limit
        <span className="mt-1 flex gap-1">
          <select className="rounded-md border border-zinc-300 bg-white px-1 text-sm" value={value.secondary_operator} onChange={(e) => set({ secondary_operator: e.target.value })}>
            {["<=", "<", ">=", ">"].map((o) => <option key={o}>{o}</option>)}
          </select>
          <input type="number" step={0.1} className="w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm" value={value.secondary_limit_pct} onChange={(e) => set({ secondary_limit_pct: Number(e.target.value) })} />
          <span className="self-center">%</span>
        </span>
      </label>
      {!hideDate && (
        <label title="Days returns, cancellations and the like get to arrive before the guardrail counts as settled">
          Days for returns to arrive
          <input type="number" min={0} max={90} className={inp} value={value.settle_days} onChange={(e) => set({ settle_days: Number(e.target.value) })} />
        </label>
      )}
      {!hideDate && <label>Results as of<input type="date" className={inp} value={value.as_of} onChange={(e) => set({ as_of: e.target.value })} /></label>}
    </div>
  );
}
