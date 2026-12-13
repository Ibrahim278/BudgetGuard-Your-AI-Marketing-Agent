"use client";
import type { PlanResponse } from "@/lib/api";

function csvCell(v: unknown) {
  const s = v == null ? "" : String(v);
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export function exportCsv(data: PlanResponse) {
  const { plan, request, scopes } = data;
  const funded = new Map(plan.allocations_json.map((a) => [`${a.ad_variant_id}|${a.scope.scope_id}`, a.allocation_usd]));
  const head = ["case_id", "client", "ad", "market", "platform", "allocation_usd", "spend_to_date_usd", "qualifying_outcomes", "primary_metric", "primary_value", "guardrail", "guardrail_value_pct", "guardrail_limit_pct", "meets_limit", "confidence", "excluded_because"];
  const rows = plan.decision_metrics_json.map((m) => {
    const k = `${m.ad_variant_id}|${m.scope.scope_id}`;
    const s = scopes[m.scope.scope_id];
    return [request.case_id, data.client?.brand, m.ad_variant_id, s ? s.region || s.country : m.scope.scope_id, s?.platform, funded.get(k) ?? 0,
      m.spend_usd, m.qualifying_outcomes, m.primary.name, m.primary.value, m.secondary.name, m.secondary.value, m.secondary.limit,
      m.secondary.meets_limit, data.confidence?.[k]?.level, Array.isArray(m.excluded_because) ? m.excluded_because.join("; ") : m.excluded_because ?? ""];
  });
  const meta = [["unallocated_usd", plan.unallocated_budget_usd], ["budget_usd", request.budget_usd], ["rationale", plan.rationale]];
  const text = [head, ...rows].map((r) => r.map(csvCell).join(",")).join("\n") + "\n\n" + meta.map((r) => r.map(csvCell).join(",")).join("\n") + "\n";
  const url = URL.createObjectURL(new Blob([text], { type: "text/csv" }));
  const a = Object.assign(document.createElement("a"), { href: url, download: `spendguard-${request.case_id}.csv` });
  a.click();
  URL.revokeObjectURL(url);
}

export function ExportButtons({ data }: { data: PlanResponse }) {
  const btn = "rounded-md border border-zinc-300 bg-white px-2.5 py-1 text-xs font-medium hover:bg-zinc-50";
  return (
    <span className="no-print flex gap-2">
      <button className={btn} onClick={() => exportCsv(data)}>Export CSV</button>
      <button className={btn} onClick={() => window.print()}>Save as PDF</button>
    </span>
  );
}
