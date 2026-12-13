"use client";
import { money, type PlanResponse } from "@/lib/api";

const d = (s: string | null) => (s ? new Date(`${s}T00:00:00`).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" }) : "—");

/** The evidence behind each funded dollar: settled outcomes, guardrail data date and the cutoff, beside the amount. */
export function FundedEvidence({ data }: { data: PlanResponse }) {
  const ev = data.evidence;
  if (!ev || !data.plan.allocations_json.length) return null;
  const rows = data.plan.allocations_json.map((a) => {
    const k = `${a.ad_variant_id}|${a.scope.scope_id}`;
    const s = data.scopes[a.scope.scope_id];
    return { a, e: ev[k], market: s ? s.region || s.country || a.scope.scope_id : a.scope.scope_id, conf: data.confidence?.[k]?.level };
  });
  const stale = rows.filter((r) => r.e && !r.e.fresh);
  return (
    <div className="mt-4">
      {stale.length > 0 && (
        <div role="alert" className="mb-3 rounded-md border border-red-300 bg-red-50 p-3 text-sm text-red-800">
          <b>Guardrail data doesn&apos;t match the results it is checked against.</b> Don&apos;t act on this plan until it is refreshed.
          <ul className="mt-1 list-disc pl-5">{stale.flatMap((r) => r.e.issues.map((i) => <li key={i}>{r.a.ad_variant_id}: {i}</li>))}</ul>
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full text-sm">
          <caption className="mb-1 text-left text-xs text-zinc-500">Evidence behind each funded amount · cutoff {d(rows[0]?.e?.cutoff ?? null)}</caption>
          <thead className="text-left text-xs text-zinc-500 [&_th]:px-2">
            <tr>
              <th className="py-1.5">Ad · market</th>
              <th className="text-right">Amount</th>
              <th className="text-right">Settled outcomes</th>
              <th>Deliveries</th>
              <th>Outcomes reported</th>
              <th>Guardrail reported</th>
              <th>Confidence</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-zinc-100 tabular-nums [&_td]:px-2 [&_td]:whitespace-nowrap">
            {rows.map(({ a, e, market, conf }) => (
              <tr key={`${a.ad_variant_id}|${a.scope.scope_id}`}>
                <td className="py-1.5"><span className="font-mono">{a.ad_variant_id}</span> · {market}</td>
                <td className="text-right font-medium">{money(a.allocation_usd, 2)}</td>
                <td className={`text-right ${e && (e.outcomes_past_window ?? e.settled_outcomes ?? 0) < 30 ? "text-amber-700" : ""}`}>
                  {e?.settled_outcomes ?? "pending"}
                  {e?.outcomes_past_window != null && e.settled_outcomes != null && e.outcomes_past_window < e.settled_outcomes ? (
                    <span className="block text-xs text-zinc-500">{e.outcomes_past_window} past the guardrail window</span>
                  ) : null}
                </td>
                <td>{e ? `${d(e.deliveries_from)} – ${d(e.deliveries_to)}` : "—"}</td>
                <td>{d(e?.outcomes_reported_on ?? null)}</td>
                <td className={e && !e.fresh ? "font-medium text-red-700" : ""}>
                  {d(e?.guardrail_reported_on ?? null)}
                  {e?.guardrail_window_days ? <span className="text-xs text-zinc-500"> ({e.guardrail_window_days}-day window)</span> : null}
                  {e && !e.fresh ? " ⚠" : ""}
                </td>
                <td className="capitalize">{conf ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
