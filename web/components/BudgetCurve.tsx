"use client";
import { useState } from "react";
import useSWR from "swr";
import { money, send, type Curve, type PlanBody } from "@/lib/api";
import { ErrorBox, Loading } from "@/components/ui";

const W = 640, H = 220, L = 56, R = 16, T = 14, B = 34;

function ticks(max: number, n = 4) {
  if (max <= 0) return [0];
  const raw = max / n;
  const mag = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * mag).find((s) => s >= raw)!;
  return Array.from({ length: Math.floor(max / step + 1e-9) + 1 }, (_, i) => +(i * step).toFixed(6));
}

/** Expected result against budget, with a crosshair. One series, so no legend. */
export function BudgetCurve({ body }: { body: PlanBody }) {
  const { data, error } = useSWR<Curve>(["curve", body.case_id, body.budget_usd, body.secondary_limit_pct, body.as_of], () => send<Curve>("POST", "curve", body), {
    keepPreviousData: true,
  });
  const [at, setAt] = useState<number | null>(null);
  const [table, setTable] = useState(false);
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Calculating" />;

  const pts = data.points;
  const xMax = pts[pts.length - 1].budget;
  const yMax = Math.max(...pts.map((p) => p.result));
  if (yMax <= 0) return <p className="text-sm text-zinc-600">Nothing qualifies for funding at any budget under these conditions.</p>;
  const x = (v: number) => L + (v / xMax) * (W - L - R);
  const y = (v: number) => H - B - (v / (yMax * 1.05)) * (H - T - B);
  const fmt = (v: number) => (data.is_money ? money(v, 0) : v.toLocaleString("en-US", { maximumFractionDigits: 1 }));
  const here = pts.reduce((a, p) => (Math.abs(p.budget - data.budget) < Math.abs(a.budget - data.budget) ? p : a));
  const shown = at == null ? here : pts[at];
  const capacity = data.capacity != null && data.capacity <= xMax ? data.capacity : null;
  const summary =
    data.capacity == null
      ? "The best option has no spend cap, so this line never flattens. In practice costs usually rise as spend grows."
      : data.budget >= data.capacity
        ? `The plan can use ${money(data.capacity, 2)}. Budget beyond that stays unallocated.`
        : `More budget keeps helping up to ${money(data.capacity, 2)}. After that every qualifying option is full.`;

  return (
    <div>
      <p className="mb-2 text-sm">{summary}</p>
      {table ? (
        <div className="max-h-64 overflow-y-auto">
          <table className="w-full text-sm tabular-nums">
            <thead className="text-left text-xs text-zinc-500"><tr><th>Budget</th><th>Used</th><th>Expected {data.unit}</th></tr></thead>
            <tbody>{pts.map((p) => <tr key={p.budget}><td>{money(p.budget, 2)}</td><td>{money(p.funded, 2)}</td><td>{fmt(p.result)}</td></tr>)}</tbody>
          </table>
        </div>
      ) : (
        <svg
          viewBox={`0 0 ${W} ${H}`}
          className="w-full touch-pan-y select-none"
          role="img"
          aria-label={`Expected ${data.unit} by budget. ${summary}`}
          onPointerLeave={() => setAt(null)}
          onPointerMove={(e) => {
            const box = e.currentTarget.getBoundingClientRect();
            const v = (((e.clientX - box.left) / box.width) * W - L) / (W - L - R) * xMax;
            setAt(pts.reduce((best, p, i) => (Math.abs(p.budget - v) < Math.abs(pts[best].budget - v) ? i : best), 0));
          }}
        >
          {ticks(yMax).map((t) => (
            <g key={t}>
              <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} stroke="#e4e4e7" />
              <text x={L - 8} y={y(t) + 4} textAnchor="end" fontSize="11" fill="var(--text-secondary)">{fmt(t)}</text>
            </g>
          ))}
          {ticks(xMax).map((t) => (
            <text key={t} x={x(t)} y={H - B + 18} textAnchor="middle" fontSize="11" fill="var(--text-secondary)">{money(t)}</text>
          ))}
          {capacity != null && <line x1={x(capacity)} x2={x(capacity)} y1={T} y2={H - B} stroke="#a1a1aa" strokeDasharray="3 3" />}
          <polyline fill="none" stroke="var(--series-1)" strokeWidth="2" strokeLinejoin="round" points={pts.map((p) => `${x(p.budget)},${y(p.result)}`).join(" ")} />
          {at != null && <line x1={x(shown.budget)} x2={x(shown.budget)} y1={T} y2={H - B} stroke="#71717a" />}
          <circle cx={x(shown.budget)} cy={y(shown.result)} r="5" fill="var(--series-1)" stroke="#fff" strokeWidth="2" />
        </svg>
      )}
      <div className="mt-1 flex flex-wrap items-baseline justify-between gap-2 text-sm">
        <span className="tabular-nums">
          {at == null ? "This plan: " : ""}{money(shown.budget, 2)} budget, about <b>{fmt(shown.result)}</b> {data.unit}
        </span>
        <button className="text-brand hover:underline" onClick={() => setTable((v) => !v)}>{table ? "Show chart" : "Show table"}</button>
      </div>
      <p className="mt-1 text-xs text-zinc-500">A projection that assumes each option repeats its past cost per result.</p>
    </div>
  );
}
