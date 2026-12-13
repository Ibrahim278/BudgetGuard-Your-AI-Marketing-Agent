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
  name?: string | null;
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
  split: "test" | "sample" | "custom";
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
  qualifying_outcomes: number | null;
  excluded_because?: string[];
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
  confidence: Confidence[];
  evaluation: { verdict: string; checks: Check[] };
};

type Option = { ad_id: string; ad_name: string | null; scope_id: string; market: string; platform: string };

export type Confidence = Option & {
  funded: boolean;
  level: "high" | "medium" | "low";
  limit_side: "inside" | "outside" | "unclear";
  rate_low: number;
  rate_high: number;
  cost_low: number;
  cost_high: number | null;
  outcomes: number;
  note: string;
};

export type Overrides = { budget_usd?: number; secondary_limit_pct?: number; as_of?: string };

export type Curve = {
  points: { budget: number; result: number; funded: number; options: number }[];
  budget: number;
  capacity: number | null;
  unit: string;
  is_money: boolean;
};

export type Closest = Option & { rate: number; limit: number; operator: string; metric: string; gap_points: number; room_share: number };

export type ScenarioResult = {
  name: string;
  overrides: Overrides;
  budget_usd: number;
  secondary_limit_pct: number;
  as_of: string;
  funded_usd: number;
  unallocated_usd: number;
  projected: number;
  closest: Closest | null;
  low_confidence: number;
  allocations: (Option & { amount: number; limited_by: string | null })[];
  changes: (Option & { before: number; after: number; reason: string })[];
};
export type CompareResponse = { scenarios: ScenarioResult[]; is_money: boolean; unit: string };

export type PortfolioRow = {
  campaign_id: string;
  brand: string;
  title: string;
  case_id: string;
  as_of: string;
  deadline: string | null;
  requests: number;
  budget_usd: number;
  funded_usd: number;
  unallocated_usd: number;
  funded_options: number;
  closest: Closest | null;
  pending: (Option & { waiting_for: string; metric: string; due: string | null })[];
  low_confidence: number;
};
export type Portfolio = { rule: string; own: PortfolioRow[]; demo: PortfolioRow[] };

export type Me = {
  user: { id: number; name: string; email: string; role: "owner" | "member" } | null;
  workspace?: string;
  unread_alerts?: number;
};

export type SavedScenario = { id: number; case_id: string; name: string; overrides: Overrides; created_at: string };

export type ActivityItem = {
  id: number;
  case_id: string;
  kind: "approved" | "rejected" | "comment";
  note: string;
  user_name: string;
  overrides: Overrides;
  snapshot: {
    budget_usd: number;
    unallocated_usd: number;
    as_of: string;
    limit_pct: number;
    allocations: { ad_id: string; ad_name: string | null; scope_id: string; market: string; amount: number }[];
  };
  created_at: string;
};

export type ClientSettings = {
  brand: string;
  goal: string;
  question: string;
  budget_usd: number;
  testing_allowance_usd: number;
  objective: string;
  outcome: string;
  outcome_value_usd: number | null;
  limit_metric: string;
  limit_operator: string;
  limit_pct: number;
  as_of: string | null;
  decision_deadline: string | null;
};
export type OwnClient = { id: number; campaign_id: string; settings: ClientSettings; row_count: number; pending: number; updated_at: string };

export type Connection = {
  id: number;
  client_id: number;
  provider: "meta" | "google" | "simulated";
  config: Record<string, string | number>;
  last_sync_at: string | null;
  last_result: string;
  last_ok: boolean;
};

export type AlertItem = { id: number; kind: string; title: string; body: string; case_id: string; created_at: string; read: boolean };

export type EvaluationSummary = {
  cases: number;
  verdicts: Record<string, number>;
  areas: Record<string, { passed: number; total: number }>;
  sample_gold: Record<string, number>;
  per_case: { case_id: string; verdict: string; failed: string[] }[];
};

/** Carries the HTTP status and, for imports, the list of problems found. */
export class ApiError extends Error {
  constructor(message: string, public status: number, public problems: string[] = []) {
    super(message);
  }
}

async function read<T>(res: Response): Promise<T> {
  if (res.ok) return res.json();
  const detail = (await res.json().catch(() => null))?.detail;
  if (detail?.problems) throw new ApiError("The file needs a few fixes.", res.status, detail.problems);
  // FastAPI reports invalid fields as a list
  if (Array.isArray(detail))
    throw new ApiError(
      detail.map((d: { loc: string[]; msg: string }) => {
        const field = words(String(d.loc[d.loc.length - 1] ?? ""));
        const msg = d.msg.replace(/^Value error, /, "");
        return field && field !== "body" ? `${field}: ${msg}` : msg;
      }).join(". "),
      res.status,
    );
  throw new ApiError(typeof detail === "string" ? detail : `The server returned an error (${res.status}).`, res.status);
}

export const fetcher = async <T>(url: string): Promise<T> => read<T>(await fetch(url));

export async function send<T>(method: "POST" | "PUT" | "DELETE", path: string, body?: unknown): Promise<T> {
  return read<T>(
    await fetch(`/api/py/${path}`, {
      method,
      headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  );
}

export type PlanBody = { case_id: string; budget_usd?: number; secondary_limit_pct?: number; as_of?: string };
export type Health = { ok: boolean; llm: { enabled: boolean; model: string | null } };
export const useHealth = () => useSWR<Health>("/api/py/health", fetcher);

export const postExplain = (body: PlanBody) => send<PlanResponse & { llm: { model: string; cost_usd: number } }>("POST", "explain", body);
export const postPlan = (body: PlanBody) => send<PlanResponse>("POST", "plan", body);

export const useMe = () => useSWR<Me>("/api/py/me", fetcher);
/** Signed-in data: pass the user so nothing is requested for visitors. */
export const usePrivate = <T>(path: string, on: boolean) => useSWR<T>(on ? `/api/py/${path}` : null, fetcher);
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

export const optionName = (o: { ad_id: string; ad_name?: string | null }) => o.ad_name || o.ad_id;

export function when(iso: string | null) {
  return iso ? new Date(iso).toLocaleString("en-US", { dateStyle: "medium", timeStyle: "short" }) : "never";
}

export function scenarioQuery(o: Overrides) {
  const q = new URLSearchParams();
  if (o.budget_usd != null) q.set("budget_usd", String(o.budget_usd));
  if (o.secondary_limit_pct != null) q.set("secondary_limit_pct", String(o.secondary_limit_pct));
  if (o.as_of) q.set("as_of", o.as_of);
  const s = q.toString();
  return s ? `?${s}` : "";
}

export function describeScenario(o: Overrides) {
  const bits = [
    o.budget_usd != null && `${money(o.budget_usd, 2)} budget`,
    o.secondary_limit_pct != null && `${o.secondary_limit_pct}% limit`,
    o.as_of && `evidence to ${o.as_of}`,
  ].filter(Boolean);
  return bits.join(", ") || "as requested";
}

export const words = (s: string | null | undefined) => (s ?? "").replace(/_/g, " ");
