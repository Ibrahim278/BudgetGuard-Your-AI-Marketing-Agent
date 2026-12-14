"use client";
import { useState } from "react";
import type { Comparison, DecisionMetric, PlanBody, PlanResponse } from "@/lib/api";
import { adName, money, placement, postExplain, useHealth, words } from "@/lib/api";
import { Badge, Section } from "@/components/ui";
import { TraceReplay } from "@/components/TraceReplay";

function fmtPrimary(m: DecisionMetric) {
  const p = m.primary;
  if (p.value == null) return "n/a";
  return p.unit === "USD" ? money(p.value, 2) : `${p.value}${p.unit === "percent" ? "%" : ""}`;
}

function Candidates({ data }: { data: PlanResponse }) {
  const funded = new Set(data.plan.allocations_json.map((a) => `${a.ad_variant_id}|${a.scope.scope_id}`));
  const rows = data.plan.decision_metrics_json;
  if (!rows.length) return <p className="text-sm text-zinc-500">No candidate metrics for this request.</p>;
  return (
    <div className="scroll-table overflow-x-auto">
      <table className="w-full min-w-[46rem] text-sm">
        <thead className="text-left text-xs uppercase tracking-wide text-zinc-500">
          <tr>
            <th className="py-2 pr-3">Ad</th>
            <th className="pr-3">Market</th>
            <th className="pr-3 text-right">Spend</th>
            <th className="pr-3 text-right">Outcomes</th>
            <th className="pr-3 text-right">{words(rows[0].primary.name)}</th>
            <th className="pr-3">{words(rows[0].secondary.name)}</th>
            <th className="pr-3">Confidence</th>
            <th>Decision</th>
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          {rows.map((m, i) => {
            const s = data.scopes[m.scope.scope_id];
            const isFunded = funded.has(`${m.ad_variant_id}|${m.scope.scope_id}`);
            const sec = m.secondary;
            return (
              <tr key={i} className={isFunded ? "bg-blue-50/50" : ""}>
                <td className="py-2 pr-3 text-xs">{adName(data.ads, m.ad_variant_id)}</td>
                <td className="pr-3">
                  <div>{s ? s.region || s.country : m.scope.scope_id}</div>
                  <div className="text-xs text-zinc-500">{s && [s.platform, placement(s), s.os, s.language].filter(Boolean).join(" · ")}</div>
                </td>
                <td className="pr-3 text-right tabular-nums">{money(m.spend_usd, 2)}</td>
                <td className="pr-3 text-right tabular-nums">{m.qualifying_outcomes}</td>
                <td className="pr-3 text-right tabular-nums">
                  {fmtPrimary(m)}
                  {m.primary.status !== "confirmed" && (
                    <div><Badge status={m.primary.status} /></div>
                  )}
                </td>
                <td className="pr-3 tabular-nums">
                  {sec.value == null ? "n/a" : `${sec.value}%`}
                  {sec.numerator != null && <span className="text-xs text-zinc-500"> ({sec.numerator}/{sec.denominator})</span>}
                  <div className="text-xs">
                    {sec.meets_limit === true && <span className="text-green-700">✓ within {sec.operator} {sec.limit}%</span>}
                    {sec.meets_limit === false && <span className="text-red-700">✕ breaks {sec.operator} {sec.limit}%</span>}
                    {sec.meets_limit == null && <span className="text-zinc-500">– not settled</span>}
                  </div>
                </td>
                <td className="pr-3 text-xs">
                  <ConfidenceCell c={data.confidence?.[`${m.ad_variant_id}|${m.scope.scope_id}`]} />
                </td>
                <td className="text-xs">
                  {isFunded ? <span className="font-medium text-brand">Funded</span> : <span className="text-zinc-500">{m.excluded_because ? [m.excluded_because].flat().join("; ") : "Ranked behind"}</span>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function ConfidenceCell({ c }: { c?: PlanResponse["confidence"][string] }) {
  if (!c) return <span className="text-zinc-400">n/a</span>;
  const cls = c.level === "high" ? "text-green-700" : c.level === "medium" ? "text-amber-700" : "text-red-700";
  return (
    <div title={c.flags.join("\n") || "Large enough sample; the range stays on one side of the limit."}>
      <span className={`font-medium ${cls}`}>{c.level === "high" ? "● high" : c.level === "medium" ? "◐ medium" : "○ low"}</span>
      {c.secondary_ci && <div className="text-zinc-500">95%: {c.secondary_ci[0]}–{c.secondary_ci[1]}%</div>}
      {c.flags.length > 0 && (
        <div className="max-w-48 text-zinc-500">{c.flags[0].includes("straddles") ? "range crosses the limit" : c.flags[0]}</div>
      )}
    </div>
  );
}

function ComparisonCard({ c }: { c: Comparison }) {
  return (
    <div className="rounded-lg border border-zinc-200 p-4 text-sm">
      <div className="mb-2 flex items-center gap-2">
        <Badge status={c.status} />
        <span className="font-mono text-xs text-zinc-500">{c.comparison_id ?? "new test"}</span>
      </div>
      <p><b>Varied:</b> {c.varied.join(", ")}</p>
      <p className="text-zinc-600"><b>Held fixed:</b> {c.held_fixed.join(", ")}</p>
      <p className="text-zinc-600"><b>Arms:</b> {c.arms.join(" vs. ")}</p>
      {c.finding && <p className="mt-2">{c.finding}</p>}
      {typeof c.design === "string" && <p className="mt-2">{c.design}</p>}
    </div>
  );
}

function ClaudeRewrite({ body, onText }: { body: PlanBody; onText: (t: string, note: string) => void }) {
  const { data: health } = useHealth();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  if (!health?.llm.enabled) return null;
  return (
    <span className="flex items-center gap-2">
      {err && <span className="text-xs text-red-700">{err}</span>}
      <button
        disabled={busy}
        className="rounded-md bg-zinc-900 px-2.5 py-1 text-xs font-medium text-white disabled:opacity-50"
        onClick={async () => {
          setBusy(true);
          setErr("");
          try {
            const r = await postExplain(body);
            onText(r.plan.rationale, `Rewritten by ${r.llm.model} · numbers checked against the evidence · $${r.llm.cost_usd.toFixed(4)}`);
          } catch (e) {
            setErr(String((e as Error).message));
          } finally {
            setBusy(false);
          }
        }}
      >
        {busy ? "Asking Claude…" : "Rewrite with Claude"}
      </button>
    </span>
  );
}

export function PlanDetails({ data, submitted }: { data: PlanResponse; submitted?: Record<string, unknown> }) {
  const [showClaude, setShowClaude] = useState(false);
  const [live, setLive] = useState<{ key: string; text: string; note: string } | null>(null);
  const body: PlanBody = {
    case_id: data.request.case_id,
    budget_usd: Number(data.request.budget_usd),
    secondary_limit_pct: data.request.secondary_limit_pct ? Number(data.request.secondary_limit_pct) : undefined,
    as_of: data.request.as_of,
  };
  const key = JSON.stringify(body);
  const liveText = live?.key === key ? live : null;
  const [showTrace, setShowTrace] = useState(false);
  const plan = data.plan;
  const claudeRationale = typeof submitted?.rationale === "string" ? submitted.rationale : null;
  const failing = data.evaluation.checks.filter((c) => !c.ok);

  return (
    <>
      <Section
        title="Why this plan"
        aside={
          <span className="flex items-center gap-3">
            {claudeRationale && claudeRationale !== plan.rationale && !liveText && (
              <button className="text-sm text-brand hover:underline" onClick={() => setShowClaude((v) => !v)}>
                {showClaude ? "Show deterministic rationale" : "Show submitted (Claude-edited) rationale"}
              </button>
            )}
            {!claudeRationale && <ClaudeRewrite body={body} onText={(text, note) => setLive({ key, text, note })} />}
          </span>
        }
      >
        <p className="whitespace-pre-line text-sm leading-relaxed text-zinc-800">
          {liveText ? liveText.text : showClaude && claudeRationale ? claudeRationale : plan.rationale}
        </p>
        {liveText && <p className="mt-2 text-xs text-zinc-500">{liveText.note}</p>}
      </Section>

      <Section title="Options considered" aside={<span className="text-xs text-zinc-500">Confidence uses a 95% range on the guardrail rate and the outcome count</span>}>
        <Candidates data={data} />
      </Section>

      {(plan.comparisons_json.length > 0 || plan.creative_recommendations_json.length > 0) && (
        <div className="grid gap-6 lg:grid-cols-2">
          {plan.comparisons_json.length > 0 && (
            <Section title="Comparisons and tests">
              <div className="space-y-3">
                {plan.comparisons_json.map((c, i) => <ComparisonCard key={i} c={c} />)}
              </div>
            </Section>
          )}
          {plan.creative_recommendations_json.length > 0 && (
            <Section title="Creative recommendations">
              <div className="space-y-3 text-sm">
                {plan.creative_recommendations_json.map((r, i) => (
                  <div key={i} className="rounded-lg border border-zinc-200 p-4">
                    <div className="font-mono text-xs text-zinc-500">{adName(data.ads, r.ad_variant_id)} · {r.element}</div>
                    {r.reference && <p className="mt-1 text-zinc-600">Now: “{r.reference}”</p>}
                    <p className="mt-1 font-medium">{r.proposed_change}</p>
                    {r.brief?.draft_variant?.opening_line && (
                      <p className="mt-1 text-brand">Draft: “{r.brief.draft_variant.opening_line}”</p>
                    )}
                    <p className="mt-1 text-zinc-600">{r.reason}</p>
                  </div>
                ))}
              </div>
            </Section>
          )}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <Section
          title="Evaluator checks"
          aside={<span className="text-sm text-zinc-500">{data.evaluation.checks.length - failing.length}/{data.evaluation.checks.length} pass</span>}
        >
          <ul className="space-y-1 text-sm">
            {data.evaluation.checks.map((c, i) => (
              <li key={i} className="flex gap-2">
                <span className={c.ok ? "text-green-700" : "text-red-700"} aria-label={c.ok ? "pass" : "fail"}>{c.ok ? "✓" : "✕"}</span>
                <span><span className="text-zinc-500">{c.area}:</span> {c.name}{c.detail && !c.ok ? ` (${c.detail})` : ""}</span>
              </li>
            ))}
          </ul>
        </Section>
        <Section
          title="Evidence"
          aside={
            <button className="text-sm text-brand hover:underline" onClick={() => setShowTrace((v) => !v)}>
              {showTrace ? "Show cited records" : `Show tool trace (${data.trace.tool_calls.length} calls)`}
            </button>
          }
        >
          {!showTrace ? (
            <ul className="max-h-96 space-y-2 overflow-y-auto text-sm">
              {plan.evidence_refs_json.map((e, i) => (
                <li key={i}>
                  <span className="font-mono text-xs text-brand">{adName(data.ads, e.source_id)}</span>
                  <p className="text-zinc-700">{e.detail}</p>
                </li>
              ))}
            </ul>
          ) : (
            <TraceReplay trace={data.trace} />
          )}
        </Section>
      </div>
    </>
  );
}
