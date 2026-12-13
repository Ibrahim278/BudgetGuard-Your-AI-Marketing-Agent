"use client";
import Link from "next/link";
import { useParams, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { fetcher, money, postPlan, scenarioQuery, words, type Overrides, type PlanResponse } from "@/lib/api";
import { AllocationChart } from "@/components/AllocationChart";
import { Approval } from "@/components/Approval";
import { AskBox } from "@/components/AskBox";
import { BudgetCurve } from "@/components/BudgetCurve";
import { PlanDetails } from "@/components/PlanDetails";
import { Scenarios } from "@/components/Scenarios";
import { Badge, ErrorBox, Loading, Section } from "@/components/ui";
import { WhatIf, type WhatIfValues } from "@/components/WhatIf";

function useDebounced<T>(value: T, ms = 250) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

/** Read a shared scenario link, ignoring anything malformed. */
function fromQuery(q: URLSearchParams): Overrides {
  const num = (k: string, max: number) => {
    const raw = q.get(k);
    const n = Number(raw);
    return raw && Number.isFinite(n) && n >= 0 && n <= max ? n : undefined;
  };
  const asOf = q.get("as_of");
  return {
    budget_usd: num("budget_usd", 1e7),
    secondary_limit_pct: num("secondary_limit_pct", 100),
    as_of: asOf && /^\d{4}-\d{2}-\d{2}$/.test(asOf) ? asOf : undefined,
  };
}

export default function CaseView() {
  const { id } = useParams<{ id: string }>();
  const query = useSearchParams();
  const base = useSWR<PlanResponse>(["plan", id], () => postPlan({ case_id: id }));
  const baseValues = useMemo<WhatIfValues | null>(
    () =>
      base.data
        ? {
            budget_usd: Number(base.data.request.budget_usd),
            secondary_limit_pct: Number(base.data.request.secondary_limit_pct || 0),
            as_of: base.data.request.as_of,
          }
        : null,
    [base.data],
  );
  const [overrides, setOverrides] = useState<Overrides>(() => fromQuery(new URLSearchParams(query.toString())));
  const [revision, setRevision] = useState(0); // remounts the sliders when something else sets the values
  const debounced = useDebounced(overrides);
  const search = scenarioQuery(debounced);
  const isBase = search === "";

  useEffect(() => {
    // keep the address shareable without adding history entries
    if (window.location.search !== search) window.history.replaceState(null, "", window.location.pathname + search);
  }, [search]);

  const whatIf = useSWR<PlanResponse>(isBase ? null : ["plan", id, search], () => postPlan({ case_id: id, ...debounced }), { keepPreviousData: true });
  const submitted = useSWR<Record<string, unknown>>(id.startsWith("custom_") ? null : `/api/py/submission/${id}`, fetcher, { shouldRetryOnError: false });

  if (base.error) return <ErrorBox error={base.error} />;
  if (!base.data || !baseValues) return <Loading what="Planning" />;

  const values: WhatIfValues = {
    budget_usd: overrides.budget_usd ?? baseValues.budget_usd,
    secondary_limit_pct: overrides.secondary_limit_pct ?? baseValues.secondary_limit_pct,
    as_of: overrides.as_of ?? baseValues.as_of,
  };
  /** Keep only the values that differ from the client's request. */
  const apply = (next: Overrides) =>
    setOverrides({
      budget_usd: next.budget_usd === baseValues.budget_usd ? undefined : next.budget_usd,
      secondary_limit_pct: next.secondary_limit_pct === baseValues.secondary_limit_pct ? undefined : next.secondary_limit_pct,
      as_of: next.as_of === baseValues.as_of ? undefined : next.as_of,
    });
  const applyFromOutside = (next: Overrides) => {
    apply(next);
    setRevision((r) => r + 1);
  };

  const data = (!isBase && whatIf.data) || base.data;
  // true once the plan on screen is the one for the current values
  const settled = scenarioQuery(overrides) === search && (isBase || (!!whatIf.data && !whatIf.isLoading && !whatIf.isValidating && !whatIf.error));
  const req = base.data.request;
  const plan = data.plan;
  const budget = Number(data.request.budget_usd);
  const funded = plan.allocations_json.reduce((n, a) => n + a.allocation_usd, 0);
  const low = data.confidence.filter((c) => c.funded && c.level === "low");

  return (
    <div className="space-y-6">
      <div>
        <Link href={`/clients/${req.campaign_id}`} className="text-sm text-zinc-500 hover:text-zinc-800">
          ← {base.data.client?.brand ?? req.campaign_id}
        </Link>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">Budget request {req.case_id}</h1>
          <Badge status={data.evaluation.verdict} label={`evaluator: ${data.evaluation.verdict.replace(/_/g, " ").toLowerCase()}`} />
          {!isBase && <span className="rounded-full bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900">what-if scenario</span>}
          <span className="ml-auto flex gap-2">
            <a className="btn" href={`/api/py/export/${id}.pdf${search}`}>Download PDF</a>
            <a className="btn" href={`/api/py/export/${id}.csv${search}`}>Download CSV</a>
          </span>
        </div>
        <p className="mt-3 max-w-4xl text-zinc-700">{req.question}</p>
        <p className="mt-2 text-sm text-zinc-500">
          Goal: {words(req.objective)} of {words(req.success_event)}
          {req.secondary_metric && <> · keep {words(req.secondary_metric)} {req.secondary_operator} {req.secondary_limit_pct}%</>}
          {req.decision_deadline && <> · decide by {req.decision_deadline}</>}
        </p>
      </div>

      <Section title="Ask what if">
        <AskBox caseId={id} onApply={applyFromOutside} />
      </Section>

      {whatIf.error && !isBase && <ErrorBox error={whatIf.error} />}

      <div className="grid items-start gap-6 lg:grid-cols-[1fr_18rem]">
        <Section
          title="Recommended budget split"
          aside={
            <span className="text-sm text-zinc-500 tabular-nums">
              {money(funded, 2)} funded of {money(budget, 2)}
              {whatIf.isValidating && " · updating…"}
            </span>
          }
        >
          {plan.allocations_json.length === 0 && (
            <p className="mb-3 text-sm text-zinc-600">Nothing qualifies for funding under these conditions.</p>
          )}
          <AllocationChart
            allocations={plan.allocations_json}
            unallocated={plan.unallocated_budget_usd}
            budget={budget}
            scopes={data.scopes}
            ads={data.ads}
          />
          {low.length > 0 && (
            <p className="mt-3 rounded-md bg-amber-50 px-3 py-2 text-sm text-amber-900">
              <b>{low.length === 1 ? "One funded option has" : `${low.length} funded options have`} low confidence.</b>{" "}
              {low[0].ad_name || low[0].ad_id} in {low[0].market}: {low[0].note}.
            </p>
          )}
        </Section>
        <Section title="Adjust">
          <WhatIf
            key={`${id}-${revision}`}
            base={baseValues}
            values={values}
            onChange={apply}
            metric={req.secondary_metric}
            operator={req.secondary_operator}
          />
        </Section>
      </div>

      <Section title="Compare scenarios">
        <Scenarios caseId={id} current={debounced} onApply={applyFromOutside} />
      </Section>

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Section title="What more budget would buy">
          <BudgetCurve body={{ case_id: id, ...debounced }} />
        </Section>
        <Section title="Approval and history">
          <Approval data={data} overrides={debounced} settled={settled} />
        </Section>
      </div>

      <PlanDetails data={data} submitted={isBase ? submitted.data : undefined} />
    </div>
  );
}
