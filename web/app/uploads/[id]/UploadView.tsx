"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import useSWR from "swr";
import type { PlanResponse } from "@/lib/api";
import { jsonOrThrow, useAuth } from "@/lib/auth";
import { AllocationChart } from "@/components/AllocationChart";
import { ExportButtons } from "@/components/Export";
import { EvidenceGuard } from "@/components/EvidenceGuard";
import { FundedEvidence } from "@/components/FundedEvidence";
import { PlanDetails } from "@/components/PlanDetails";
import { PlanVsActual } from "@/components/PlanVsActual";
import { ReviewPanel } from "@/components/ReviewPanel";
import { ShareLinks } from "@/components/ShareLinks";
import { SettlingNotice } from "@/components/SettlingNotice";
import { SignInCard } from "@/components/SignIn";
import { ErrorBox, Loading, Section } from "@/components/ui";

type UploadPlan = PlanResponse & { upload: { id: string; name: string; source: string; created_at: string } };

export default function UploadView() {
  const { id } = useParams<{ id: string }>();
  const { user, ready, authFetch } = useAuth();
  const [budget, setBudget] = useState<number | "">("");
  const [limit, setLimit] = useState<number | "">("");
  const [guard, setGuard] = useState(true);
  const { data, error, isValidating } = useSWR<UploadPlan>(user ? ["upload", id, budget, limit, guard, user.id] : null, async () =>
    jsonOrThrow(await authFetch(`/api/py/uploads/${id}/plan`, { method: "POST", body: JSON.stringify({ budget_usd: budget === "" ? null : budget, secondary_limit_pct: limit === "" ? null : limit, evidence_guard: guard }) })),
    { keepPreviousData: true },
  );
  if (!ready) return <Loading />;
  if (!user) return <SignInCard why="Saved datasets belong to your account." />;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Planning" />;
  const scenario = { budget_usd: budget === "" ? null : budget, secondary_limit_pct: limit === "" ? null : limit, evidence_guard: guard };
  const inp = "w-28 rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm";
  return (
    <div className="space-y-6">
      <div>
        <Link href="/account" className="text-sm text-zinc-500 hover:text-zinc-800">← Workspace</Link>
        <div className="mt-1 flex flex-wrap items-center gap-3">
          <h1 className="text-2xl font-semibold tracking-tight">{data.upload.name}</h1>
          <span className="text-xs text-zinc-500">from {data.upload.source.replace("_", " ")} · {new Date(data.upload.created_at).toLocaleDateString()}</span>
          <span className="ml-auto"><ExportButtons
            data={data}
            download={(fmt) => authFetch(`/api/py/uploads/${id}/export/${fmt}`, { method: "POST", body: JSON.stringify(scenario) })}
          /></span>
        </div>
      </div>
      <Section title="What if…" aside={isValidating ? <span className="text-xs text-zinc-500">updating…</span> : null}>
        <div className="flex flex-wrap gap-4 text-sm">
          <label>Budget ($) <input type="number" className={inp} placeholder={data.request.budget_usd} value={budget} onChange={(e) => setBudget(e.target.value === "" ? "" : Number(e.target.value))} /></label>
          <label>Guardrail limit (%) <input type="number" step={0.1} className={inp} placeholder={data.request.secondary_limit_pct} value={limit} onChange={(e) => setLimit(e.target.value === "" ? "" : Number(e.target.value))} /></label>
        </div>
        <EvidenceGuard on={guard} onChange={setGuard} />
      </Section>
      <Section title="Recommended budget split" aside={<span className="text-sm text-zinc-500">about {data.expected.expected_outcomes} expected outcomes</span>}>
        <AllocationChart allocations={data.plan.allocations_json} unallocated={data.plan.unallocated_budget_usd} budget={Number(data.request.budget_usd)} scopes={data.scopes} ads={data.ads} />
        <FundedEvidence data={data} />
        <SettlingNotice data={data} />
      </Section>
      <ReviewPanel caseId={`upload:${id}`} scenario={scenario} />
      <ShareLinks uploadId={id} scenario={scenario} />
      <PlanVsActual uploadId={id} />
      <PlanDetails data={data} />
    </div>
  );
}
