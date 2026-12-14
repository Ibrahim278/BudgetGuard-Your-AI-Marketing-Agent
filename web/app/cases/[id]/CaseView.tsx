"use client";
import Link from "next/link";
import { useParams, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useMemo, useState } from "react";
import useSWR from "swr";
import { fetcher, money, postPlan, words, type PlanResponse } from "@/lib/api";
import { AllocationChart } from "@/components/AllocationChart";
import { WhatIf, type WhatIfValues } from "@/components/WhatIf";
import { PlanDetails } from "@/components/PlanDetails";
import { Badge, ErrorBox, Loading, Section } from "@/components/ui";
import { BudgetCurve } from "@/components/BudgetCurve";
import { EvidenceGuard } from "@/components/EvidenceGuard";
import { FundedEvidence } from "@/components/FundedEvidence";
import { ExportButtons } from "@/components/Export";
import { ReviewPanel } from "@/components/ReviewPanel";

function useDebounced<T>(value: T, ms = 250) {
  const [v, setV] = useState(value);
  useEffect(() => {
    const t = setTimeout(() => setV(value), ms);
    return () => clearTimeout(t);
  }, [value, ms]);
  return v;
}

export default function CaseView() {
  const { id } = useParams<{ id: string }>();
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
  const search = useSearchParams();
  const router = useRouter();
  const fromUrl = useMemo<WhatIfValues | null>(() => {
    if (!baseValues || !(search.get("b") || search.get("l") || search.get("d"))) return null;
    return {
      budget_usd: search.get("b") ? Number(search.get("b")) : baseValues.budget_usd,
      secondary_limit_pct: search.get("l") ? Number(search.get("l")) : baseValues.secondary_limit_pct,
      as_of: search.get("d") || baseValues.as_of,
    };
  }, [search, baseValues]);
  const guard = search.get("e") === "1";
  const [values, setValuesState] = useState<WhatIfValues | null>(null);
  const current = values ?? fromUrl ?? baseValues;
  const setValues = (v: WhatIfValues) => {
    setValuesState(v);
    if (!baseValues) return;
    const q = new URLSearchParams();
    if (v.budget_usd !== baseValues.budget_usd) q.set("b", String(v.budget_usd));
    if (v.secondary_limit_pct !== baseValues.secondary_limit_pct) q.set("l", String(v.secondary_limit_pct));
    if (v.as_of !== baseValues.as_of) q.set("d", v.as_of);
    if (guard) q.set("e", "1");
    router.replace(`/cases/${id}${q.size ? `?${q}` : ""}`, { scroll: false });
  };
  const setGuard = (on: boolean) => {
    const q = new URLSearchParams(search.toString());
    if (on) q.set("e", "1");
    else q.delete("e");
    router.replace(`/cases/${id}${q.size ? `?${q}` : ""}`, { scroll: false });
  };
  const debounced = useDebounced(current);
  const isBase =
    !debounced ||
    !baseValues ||
    (debounced.budget_usd === baseValues.budget_usd &&
      debounced.secondary_limit_pct === baseValues.secondary_limit_pct &&
      debounced.as_of === baseValues.as_of &&
      !guard);

  const whatIf = useSWR<PlanResponse>(
    !isBase && debounced ? ["plan", id, debounced.budget_usd, debounced.secondary_limit_pct, debounced.as_of, guard] : null,
    () => postPlan({ case_id: id, ...debounced!, ...(guard ? { evidence_guard: true } : {}) }),
    { keepPreviousData: true },
  );
  const submitted = useSWR<Record<string, unknown>>(`/api/py/submission/${id}`, fetcher, { shouldRetryOnError: false });

  if (base.error) return <ErrorBox error={base.error} />;
  if (!base.data || !baseValues || !current) return <Loading what="Planning" />;

  const data = (!isBase && whatIf.data) || base.data;
  const req = base.data.request;
  const plan = data.plan;
  const budget = Number(data.request.budget_usd);
  const funded = plan.allocations_json.reduce((n, a) => n + a.allocation_usd, 0);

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
          <span className="flex w-full flex-wrap items-center gap-2 sm:ml-auto sm:w-auto">
            <Link
              href={`/compare?case=${id}&a=${baseValues.budget_usd},${baseValues.secondary_limit_pct},${baseValues.as_of}&b=${current.budget_usd},${current.secondary_limit_pct},${current.as_of}`}
              className="no-print whitespace-nowrap rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-zinc-50"
            >
              Compare scenarios
            </Link>
            <ExportButtons data={data} />
          </span>
        </div>
        <p className="mt-3 max-w-4xl text-zinc-700">{req.question}</p>
        <p className="mt-2 text-sm text-zinc-500">
          Goal: {words(req.objective)} of {words(req.success_event)}
          {req.secondary_metric && <> · keep {words(req.secondary_metric)} {req.secondary_operator} {req.secondary_limit_pct}%</>}
          {" "}· decide by {req.decision_deadline}
        </p>
      </div>

      <div className="grid grid-cols-[minmax(0,1fr)] items-start gap-6 lg:grid-cols-[minmax(0,1fr)_18rem]">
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
          />
          <FundedEvidence data={data} />
        </Section>
        <Section title="What if…">
          <WhatIf
            key={`${id}-${fromUrl ? "url" : "base"}`}
            base={baseValues}
            values={current}
            onChange={setValues}
            metric={req.secondary_metric}
            operator={req.secondary_operator}
          />
          <EvidenceGuard on={guard} onChange={setGuard} />
        </Section>
      </div>

      <ReviewPanel
        caseId={id}
        scenario={isBase ? {} : { budget_usd: current.budget_usd, secondary_limit_pct: current.secondary_limit_pct, as_of: current.as_of, ...(guard ? { evidence_guard: true } : {}) }}
      />

      <PlanDetails data={data} submitted={isBase ? submitted.data : undefined} />

      <Section
        title="What more budget would buy"
        aside={<span className="text-xs text-zinc-500">Expected now: about {data.expected.expected_outcomes} outcomes{data.expected.expected_value_usd ? `, ${money(data.expected.expected_value_usd)} value` : ""}</span>}
      >
        <BudgetCurve
          body={{
            case_id: id,
            budget_usd: Number(data.request.budget_usd),
            secondary_limit_pct: data.request.secondary_limit_pct ? Number(data.request.secondary_limit_pct) : undefined,
            as_of: data.request.as_of,
          }}
        />
      </Section>
    </div>
  );
}
