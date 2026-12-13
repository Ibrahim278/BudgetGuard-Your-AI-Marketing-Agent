import type { PlanResponse } from "@/lib/api";

const d = (s: string) => new Date(`${s}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" });

/** Results left out of a plan because their guardrail counts (returns etc.) haven't had time to arrive. */
export function SettlingNotice({ data }: { data: PlanResponse }) {
  const s = data.settling;
  if (!s?.waiting.length) return null;
  const shown = s.waiting.slice(0, 6);
  return (
    <div role="status" className="mt-4 rounded-md border border-amber-300 bg-amber-50 p-3 text-sm text-amber-900">
      <b>Some results are too new to fund.</b> {data.request.secondary_metric.replaceAll("_", " ")} counts need {s.days} days after the last
      delivery day before they can be trusted.
      <ul className="mt-1 list-disc pl-5">
        {shown.map((w, i) => (
          <li key={i}>
            <b className="font-medium">{w.ad_name ?? w.ad_id}</b> in {w.market}:{" "}
            {!w.delivered_to ? "no delivery date, so its age is unknown. Add delivery_date to the CSV."
              : <>delivered to {d(w.delivered_to)}, counted {w.counted_on ? d(w.counted_on) : "on an unknown date"}. Upload counts from {d(w.ready_on!)} or later.</>}{" "}
            {w.mode === "skipped" ? "Planned on its older, settled results only." : "Nothing is spent on it there yet."}
          </li>
        ))}
        {s.waiting.length > shown.length && <li>and {s.waiting.length - shown.length} more</li>}
      </ul>
    </div>
  );
}
