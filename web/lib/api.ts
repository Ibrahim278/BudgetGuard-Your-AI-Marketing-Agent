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
  ad_name?: string;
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
  excluded_because?: string | string[];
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
  confidence: Record<string, Confidence>;
  expected: { expected_outcomes: number; expected_value_usd: number };
  evidence?: Record<string, Evidence>;
  settling?: {
    days: number;
    waiting: { ad_id: string; ad_name?: string; market: string; platform: string; mode: "pending" | "skipped"; delivered_to: string | null; counted_on: string | null; ready_on: string | null }[];
  };
};

export type Evidence = {
  funded: boolean;
  cutoff: string;
  settled_outcomes: number | null;
  outcome_status: string;
  guardrail_status: string | null;
  deliveries_from: string | null;
  deliveries_to: string | null;
  outcomes_reported_on: string | null;
  guardrail_reported_on: string | null;
  guardrail_window_days: number | null;
  fresh: boolean;
  issues: string[];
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

export type PlanBody = { case_id: string; budget_usd?: number; secondary_limit_pct?: number; as_of?: string; evidence_guard?: boolean };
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

/** An uploaded ad's own name; demo ads are known by their id. */
export const adName = (ads: Record<string, Ad> | undefined, id: string) => ads?.[id]?.ad_name || id;
/** Where an uploaded ad ran, such as Feed or Stories, when the file says more than the platform. */
export const placement = (s: Scope | undefined) => (s && !s.os && s.channel && s.channel.toLowerCase() !== s.platform.toLowerCase() ? words(s.channel) : "");
/** "fulfilled_order" -> "fulfilled orders"; names that already end in s stay as they are. */
export const plural = (s: string | null | undefined) => words(s).replace(/([^s])$/, "$1s");
export const words = (s: string | null | undefined) => (s ?? "").replace(/_/g, " ");

// ---- product endpoints -------------------------------------------------------
export type Confidence = { secondary_ci: [number, number] | null; outcomes: number; flags: string[]; level: "high" | "medium" | "low" };

export type PortfolioRow = {
  campaign_id: string;
  brand: string;
  case_id: string;
  as_of: string;
  objective: string;
  secondary_metric: string;
  secondary_operator: string;
  secondary_limit_pct: string;
  budget_usd: number;
  funded_usd: number;
  unallocated_usd: number;
  min_cushion_pts: number | null;
  pending_results: number;
  exclusions: Record<string, number>;
  verdict: string;
  funded_ads: string[];
  expected_outcomes: number;
  expected_value_usd: number;
};

export type Portfolio = {
  rule: string;
  totals: { clients: number; budget_usd: number; funded_usd: number; unallocated_usd: number; pending_results: number; expected_outcomes: number };
  top_exclusions: [string, number][];
  closest_to_limit: PortfolioRow[];
  clients: PortfolioRow[];
};

export type CurvePoint = { budget_usd: number; funded_usd: number; unallocated_usd: number; expected_outcomes: number; expected_value_usd: number };
export type Curve = { case_id: string; budget_usd: number; points: CurvePoint[]; saturation_budget_usd: number | null };

export type AbArm = {
  arm_id: string;
  ads: string[];
  spend: number;
  outcomes: number | null;
  cpo: number | null;
  secondary_rate: number | null;
  meets_limit: boolean | null;
  pending: string[];
  ad: Ad | null;
};
export type AbTest = {
  comparison_id: string;
  campaign_id: string;
  brand: string;
  market: string;
  platform: string;
  success_event: string;
  secondary_metric: string;
  secondary_operator: string;
  secondary_limit_pct: string;
  varied: string[];
  held_fixed: string[];
  isolated: boolean;
  randomized: boolean;
  reported_on: string;
  arms: AbArm[];
  winner: string | null;
  cost_change_pct: number | null;
};

export type CaseRow = CaseSummary & { brand: string | null; verdict: string | null };

export const usePortfolio = () => useSWR<Portfolio>("/api/py/portfolio", fetcher);
export const useCases = () => useSWR<CaseRow[]>("/api/py/cases", fetcher);
export const useAbTests = () => useSWR<AbTest[]>("/api/py/ab-tests", fetcher);

async function postJson<T>(url: string, body: unknown, headers: Record<string, string> = {}): Promise<T> {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json", ...headers }, body: JSON.stringify(body) });
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `${res.status}`);
  return res.json();
}

export const postCurve = (body: PlanBody & { points?: number }) => postJson<Curve>("/api/py/curve", body);
export { postJson };

export type AskResponse = PlanResponse & {
  ask: {
    parser: "claude" | "rules";
    based_on: string;
    original_question: string;
    parsed: { campaign_id: string; budget_usd: number | null; secondary_limit_pct: number | null; as_of: string | null; restated_question: string; notes: string };
  };
};
export const postAsk = (body: { question: string; campaign_id?: string }) => postJson<AskResponse>("/api/py/ask", body);
