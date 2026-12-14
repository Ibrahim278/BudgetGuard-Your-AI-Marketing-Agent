"use client";
import { useEffect, useRef, useState } from "react";
import { money, postCurve, type Curve, type PlanBody } from "@/lib/api";

/** Funded spend against budget: where the line flattens, extra money has nowhere supported to go. */
export function BudgetCurve({ body }: { body: PlanBody }) {
  const [curve, setCurve] = useState<Curve | null>(null);
  const [err, setErr] = useState("");
  const [hover, setHover] = useState<number | null>(null);
  // Draw at the figure's real width, so labels keep their size on a phone instead of shrinking with the chart.
  const box = useRef<HTMLElement>(null);
  const [width, setWidth] = useState(960);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => setWidth(Math.round(e.contentRect.width) || 960));
    ro.observe(el);
    return () => ro.disconnect();
  }, [curve]);
  const key = JSON.stringify(body);
  useEffect(() => {
    let live = true;
    postCurve({ ...body, points: 32 })
      .then((c) => live && setCurve(c))
      .catch((e) => live && setErr(String(e.message)));
    return () => {
      live = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);

  if (err) return <p className="text-sm text-red-700">{err}</p>;
  if (!curve) return <div className="h-48 animate-pulse rounded bg-zinc-50" />;

  const W = Math.max(280, width), H = W < 640 ? 200 : 260, L = 56, R = 12, T = 14, B = 28;
  const xs = curve.points.map((p) => p.budget_usd);
  const xMax = Math.max(...xs, 1);
  const yMax = Math.max(...curve.points.map((p) => p.funded_usd), 1) * 1.1;
  const x = (v: number) => L + ((W - L - R) * v) / xMax;
  const y = (v: number) => H - B - ((H - T - B) * v) / yMax;
  const line = curve.points.map((p, i) => `${i ? "L" : "M"}${x(p.budget_usd).toFixed(1)},${y(p.funded_usd).toFixed(1)}`).join(" ");
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) => f * xMax);
  const yt = [0, 0.5, 1].map((f) => (f * yMax) / 1.1);
  const h = hover != null ? curve.points[hover] : null;
  // Pointer events cover mouse hover and a tap or drag on a phone.
  const pick = (e: React.PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const vx = ((e.clientX - r.left) / r.width) * W;
    let best = 0;
    curve.points.forEach((p, i) => {
      if (Math.abs(x(p.budget_usd) - vx) < Math.abs(x(curve.points[best].budget_usd) - vx)) best = i;
    });
    setHover(best);
  };

  return (
    <figure ref={box}>
      <svg
        viewBox={`0 0 ${W} ${H}`}
        role="img"
        aria-label="Funded spend as the budget grows"
        className="w-full touch-pan-y"
        onPointerLeave={() => setHover(null)}
        onPointerMove={pick}
        onPointerDown={pick}
      >
        {yt.map((v) => (
          <g key={v}>
            <line x1={L} x2={W - R} y1={y(v)} y2={y(v)} stroke="currentColor" className="text-zinc-200" strokeWidth={1} />
            <text x={L - 6} y={y(v) + 4} textAnchor="end" className="fill-zinc-500 text-[11px]">{money(v)}</text>
          </g>
        ))}
        {ticks.map((v, i) => (
          <text key={v} x={x(v)} y={H - 8} textAnchor={i === ticks.length - 1 ? "end" : "middle"} className="fill-zinc-500 text-[11px]">{money(v)}</text>
        ))}
        <line x1={x(0)} y1={y(0)} x2={x(Math.min(xMax, yMax / 1.1))} y2={y(Math.min(xMax, yMax / 1.1))} stroke="currentColor" className="text-zinc-300" strokeDasharray="4 4" />
        <line x1={x(curve.budget_usd)} x2={x(curve.budget_usd)} y1={T} y2={H - B} stroke="currentColor" className="text-zinc-400" strokeDasharray="2 3" />
        <text x={x(curve.budget_usd) + 4} y={T + 10} className="fill-zinc-500 text-[11px]">current budget</text>
        <path d={line} fill="none" stroke="var(--series-1)" strokeWidth={2} />
        {curve.saturation_budget_usd != null && (
          <circle cx={x(curve.saturation_budget_usd)} cy={y(curve.points.at(-1)!.funded_usd)} r={4} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
        )}
        {h && (
          <g>
            <line x1={x(h.budget_usd)} x2={x(h.budget_usd)} y1={T} y2={H - B} stroke="currentColor" className="text-zinc-400" />
            <circle cx={x(h.budget_usd)} cy={y(h.funded_usd)} r={4} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
          </g>
        )}
      </svg>
      <figcaption className="mt-1 flex flex-wrap justify-between gap-2 text-xs text-zinc-500">
        <span>
          {h
            ? `Budget ${money(h.budget_usd)}: funds ${money(h.funded_usd)}, about ${h.expected_outcomes} outcomes${h.expected_value_usd ? `, ${money(h.expected_value_usd)} value` : ""}`
            : "Hover or tap to read a point. The dashed diagonal is where every dollar would be used."}
        </span>
        {curve.saturation_budget_usd != null && (
          <span>Extra money stops helping at about <b className="text-zinc-700">{money(curve.saturation_budget_usd)}</b> ({money(curve.points.at(-1)!.funded_usd)} fundable).</span>
        )}
      </figcaption>
    </figure>
  );
}
