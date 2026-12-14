"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import { money, postPlan, type PlanResponse } from "@/lib/api";
import { AllocationChart } from "@/components/AllocationChart";
import { Badge, ErrorBox, Loading, Section } from "@/components/ui";

type Scn = { budget_usd?: number; secondary_limit_pct?: number; as_of?: string };

function parse(v: string | null): Scn {
  if (!v) return {};
  const [b, l, d] = v.split(",");
  return { budget_usd: b ? Number(b) : undefined, secondary_limit_pct: l ? Number(l) : undefined, as_of: d || undefined };
}
const ser = (s: Scn) => [s.budget_usd ?? "", s.secondary_limit_pct ?? "", s.as_of ?? ""].join(",");

function ScenarioEditor({ label, s, onChange }: { label: string; s: Scn; onChange: (s: Scn) => void }) {
  const inp = "w-full rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm";
  return (
    <div className="grid grid-cols-2 gap-2 text-xs sm:grid-cols-3">
      <label>Budget ($)<input type="number" min={0} className={inp} value={s.budget_usd ?? ""} onChange={(e) => onChange({ ...s, budget_usd: e.target.value === "" ? undefined : Number(e.target.value) })} placeholder={`${label} budget`} /></label>
      <label>Limit (%)<input type="number" min={0} step={0.1} className={inp} value={s.secondary_limit_pct ?? ""} onChange={(e) => onChange({ ...s, secondary_limit_pct: e.target.value === "" ? undefined : Number(e.target.value) })} /></label>
      <label className="col-span-2 sm:col-span-1">As of<input type="date" className={inp} value={s.as_of ?? ""} onChange={(e) => onChange({ ...s, as_of: e.target.value || undefined })} /></label>
    </div>
  );
}

function diff(a: PlanResponse, b: PlanResponse) {
  const key = (x: { ad_variant_id: string; scope: { scope_id: string } }) => `${x.ad_variant_id}|${x.scope.scope_id}`;
  const am = new Map(a.plan.allocations_json.map((x) => [key(x), x.allocation_usd]));
  const bm = new Map(b.plan.allocations_json.map((x) => [key(x), x.allocation_usd]));
  const label = (k: string, d: PlanResponse) => {
    const [ad, sc] = k.split("|");
    const s = d.scopes[sc];
    return `${ad} in ${s ? s.region || s.country : sc}`;
  };
  const out: string[] = [];
  for (const [k, v] of bm) {
    if (!am.has(k)) out.push(`Adds ${label(k, b)} at ${money(v, 2)}.`);
    else if (Math.abs((am.get(k) ?? 0) - v) > 0.005) out.push(`${label(k, b)} moves from ${money(am.get(k), 2)} to ${money(v, 2)}.`);
  }
  for (const [k, v] of am) if (!bm.has(k)) out.push(`Drops ${label(k, a)} (was ${money(v, 2)}).`);
  const du = b.plan.unallocated_budget_usd - a.plan.unallocated_budget_usd;
  if (Math.abs(du) > 0.005) out.push(`Held-back money ${du > 0 ? "rises" : "falls"} by ${money(Math.abs(du), 2)}.`);
  const dout = b.expected.expected_outcomes - a.expected.expected_outcomes;
  if (Math.abs(dout) >= 0.1) out.push(`Expected outcomes ${dout > 0 ? "rise" : "fall"} by about ${Math.abs(dout).toFixed(1)}.`);
  if (!out.length) out.push("Both scenarios give the same split.");
  return out;
}

export default function CompareView() {
  const search = useSearchParams();
  const router = useRouter();
  const [caseId, setCaseId] = useState(search.get("case") ?? "case_37");
  const [a, setA] = useState<Scn>(parse(search.get("a")));
  const [b, setB] = useState<Scn>(() => {
    const p = parse(search.get("b"));
    return Object.keys(p).some((k) => p[k as keyof Scn] != null) ? p : {};
  });
  const sync = (c: string, sa: Scn, sb: Scn) => router.replace(`/compare?case=${c}&a=${ser(sa)}&b=${ser(sb)}`, { scroll: false });

  const pa = useSWR(["cmp", caseId, ser(a)], () => postPlan({ case_id: caseId, ...a }), { keepPreviousData: true });
  const pb = useSWR(["cmp", caseId, ser(b)], () => postPlan({ case_id: caseId, ...b }), { keepPreviousData: true });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Compare scenarios</h1>
        <p className="mt-1 text-zinc-600">Two plans for the same request, side by side. The link in your address bar reopens this comparison.</p>
      </div>
      <div className="flex flex-wrap items-end gap-2">
        <label className="text-sm">
          Request
          <input
            className="ml-2 rounded-md border border-zinc-300 bg-white px-2 py-1 font-mono text-sm"
            value={caseId}
            onChange={(e) => setCaseId(e.target.value.trim())}
            onBlur={() => sync(caseId, a, b)}
          />
        </label>
        <Link href={`/cases/${caseId}`} className="whitespace-nowrap text-sm text-brand hover:underline">Open request</Link>
      </div>
      {(pa.error || pb.error) && <ErrorBox error={pa.error || pb.error} />}
      {pa.data && pb.data && (
        <Section title="What changes from A to B">
          <ul className="list-disc space-y-1 pl-5 text-sm">{diff(pa.data, pb.data).map((d) => <li key={d}>{d}</li>)}</ul>
        </Section>
      )}
      <div className="grid gap-6 lg:grid-cols-2">
        {([["A", a, setA, pa], ["B", b, setB, pb]] as const).map(([label, s, set, p]) => (
          <Section key={label} title={`Scenario ${label}`} aside={p.data && <Badge status={p.data.evaluation.verdict} />}>
            <ScenarioEditor
              label={label}
              s={s}
              onChange={(n) => {
                set(n);
                if (label === "A") sync(caseId, n, b);
                else sync(caseId, a, n);
              }}
            />
            {!p.data ? (
              <Loading what="Planning" />
            ) : (
              <div className="mt-4 space-y-4">
                <p className="text-sm text-zinc-600">
                  Budget {money(Number(p.data.request.budget_usd))} · limit {p.data.request.secondary_operator} {p.data.request.secondary_limit_pct}% · as of {p.data.request.as_of}
                </p>
                <AllocationChart allocations={p.data.plan.allocations_json} unallocated={p.data.plan.unallocated_budget_usd} budget={Number(p.data.request.budget_usd)} scopes={p.data.scopes} />
                <p className="text-sm">About <b>{p.data.expected.expected_outcomes}</b> expected outcomes{p.data.expected.expected_value_usd ? `, ${money(p.data.expected.expected_value_usd)} value` : ""}.</p>
                <details className="text-sm text-zinc-700">
                  <summary className="cursor-pointer text-brand">Rationale</summary>
                  <p className="mt-2 whitespace-pre-line">{p.data.plan.rationale}</p>
                </details>
              </div>
            )}
          </Section>
        ))}
      </div>
    </div>
  );
}
