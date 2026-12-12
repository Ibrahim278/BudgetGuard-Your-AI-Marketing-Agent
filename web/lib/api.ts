"use client";
import useSWR from "swr";

export type Client = {
  campaign_id: string;
  file: string;
  title: string;
  brand: string;
  total_budget_usd: number | null;
  testing_allowance_usd: number | null;
  primary_metric: string | null;
  qualifying_outcome: string | null;
  ad_count: number;
  case_count: number;
  thumbnail: string | null;
};

export type Ad = {
  ad_id: string;
  campaign_id: string;
  ad_copy: string;
  cta: string;
  media_path: string | null;
  media: string[];
  ad_source: string;
  brand: string;
};

export type CaseSummary = {
  case_id: string;
  campaign_id: string;
  question: string;
  as_of: string;
  budget_usd: string;
  objective: string;
  success_event: string;
  secondary_metric: string;
  secondary_operator: string;
  secondary_limit_pct: string;
  split: "test" | "sample";
};

export type ClientDetail = Client & { text: string; ads: Ad[]; cases: CaseSummary[] };

export type Scope = {
  scope_id: string;
  country: string;
  region: string;
  audience: string;
  platform: string;
  channel: string;
  device: string;
  os: string;
  language: string;
  age_band: string;
  eligible: number;
  max_spend_usd: number | null;
};

export type Allocation = { ad_variant_id: string; scope: { scope_id: string }; allocation_usd: number };

export type DecisionMetric = {
  ad_variant_id: string;
  scope: { scope_id: string };
  spend_usd: number;
  qualifying_outcomes: number;
  excluded_because?: string;
  unit_value_usd?: number;
  primary: { name: string; value: number | null; unit: string; status: string };
  secondary: {
    name: string;
    value: number | null;
    unit: string;
    numerator?: number;
    denominator?: number;
    status: string;
    operator: string;
    limit: number;
    meets_limit: boolean | null;
  };
};

export type Comparison = {
  status: "analyzed" | "proposed" | string;
  comparison_id: string | null;
  arms: string[];
  varied: string[];
  held_fixed: string[];
  finding?: string;
  [k: string]: unknown;
};

export type CreativeRec = {
  ad_variant_id: string;
  element: string;
  reference?: string;
  proposed_change: string;
  reason: string;
  brief?: { draft_variant?: { opening_line?: string; full_copy?: string }; [k: string]: unknown };
};

export type Plan = {
  case_id: string;
  allocations_json: Allocation[];
  unallocated_budget_usd: number;
  decision_metrics_json: DecisionMetric[];
  creative_recommendations_json: CreativeRec[];
  comparisons_json: Comparison[];
  evidence_refs_json: { source_id: string; detail: string }[];
  rationale: string;
};

export type Check = { area: string; name: string; ok: boolean; detail: string };

export type PlanResponse = {
  request: CaseSummary & Record<string, string>;
  overrides: Record<string, number | string>;
  client: Client | null;
  scopes: Record<string, Scope>;
  ads: Record<string, Ad>;
  plan: Plan;
  trace: { tool_calls: { tool: string; args: Record<string, unknown>; returned: string[]; note: string }[] };
  evaluation: { verdict: string; checks: Check[] };
};

export type EvaluationSummary = {
  cases: number;
  verdicts: Record<string, number>;
  areas: Record<string, { passed: number; total: number }>;
  sample_gold: Record<string, number>;
  per_case: { case_id: string; verdict: string; failed: string[] }[];
};

export async function fetcher<T>(url: string): Promise<T> {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

export type PlanBody = { case_id: string; budget_usd?: number; secondary_limit_pct?: number; as_of?: string };
export type Health = { ok: boolean; llm: { enabled: boolean; model: string | null } };
export const useHealth = () => useSWR<Health>("/api/py/health", fetcher);

export async function postExplain(body: PlanBody): Promise<PlanResponse & { llm: { model: string; cost_usd: number } }> {
  const res = await fetch("/api/py/explain", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `${res.status}`);
  return res.json();
}

export async function postPlan(body: PlanBody): Promise<PlanResponse> {
  const res = await fetch("/api/py/plan", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json();
}

export const useClients = () => useSWR<Client[]>("/api/py/clients", fetcher);
export const useClient = (id: string) => useSWR<ClientDetail>(`/api/py/clients/${id}`, fetcher);
export const useEvaluation = () => useSWR<EvaluationSummary>("/api/py/evaluation", fetcher);

export const mediaUrl = (path: string) => `/api/py/media/${path}`;
export const isVideo = (path: string | null) => !!path && /\.(mp4|webm|mov)$/i.test(path);

export function money(x: number | null | undefined, digits = 0) {
  if (x == null) return "n/a";
  const whole = Number.isInteger(x);
  return x.toLocaleString("en-US", {
    style: "currency",
    currency: "USD",
    maximumFractionDigits: digits,
    minimumFractionDigits: whole ? 0 : digits,
  });
}

export const words = (s: string | null | undefined) => (s ?? "").replace(/_/g, " ");
