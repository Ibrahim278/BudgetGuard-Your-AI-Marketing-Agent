"use client";
import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ApiError } from "@/lib/api";

export function Stat({ label, value, hint }: { label: string; value: ReactNode; hint?: string }) {
  return (
    <div className="card">
      <div className="text-xs font-medium uppercase tracking-wide text-zinc-500">{label}</div>
      <div className="mt-1 text-2xl font-semibold tabular-nums">{value}</div>
      {hint && <div className="mt-1 text-xs text-zinc-500">{hint}</div>}
    </div>
  );
}

const STATUS: Record<string, { cls: string; icon: string }> = {
  PASS: { cls: "bg-green-50 text-green-800 ring-green-200", icon: "✓" },
  PASS_WITH_WARNINGS: { cls: "bg-amber-50 text-amber-800 ring-amber-200", icon: "!" },
  FAIL: { cls: "bg-red-50 text-red-800 ring-red-200", icon: "✕" },
  confirmed: { cls: "bg-green-50 text-green-800 ring-green-200", icon: "✓" },
  pending: { cls: "bg-amber-50 text-amber-800 ring-amber-200", icon: "…" },
  unavailable: { cls: "bg-zinc-100 text-zinc-700 ring-zinc-200", icon: "–" },
  analyzed: { cls: "bg-blue-50 text-blue-800 ring-blue-200", icon: "✓" },
  approved: { cls: "bg-green-50 text-green-800 ring-green-200", icon: "✓" },
  rejected: { cls: "bg-red-50 text-red-800 ring-red-200", icon: "✕" },
  comment: { cls: "bg-zinc-100 text-zinc-700 ring-zinc-200", icon: "“" },
  proposed: { cls: "bg-violet-50 text-violet-800 ring-violet-200", icon: "→" },
};

export function Badge({ status, label }: { status: string; label?: string }) {
  const s = STATUS[status] ?? STATUS.unavailable;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ${s.cls}`}>
      <span aria-hidden>{s.icon}</span>
      {label ?? status.replace(/_/g, " ").toLowerCase()}
    </span>
  );
}

export function Section({ title, children, aside }: { title: string; children: ReactNode; aside?: ReactNode }) {
  return (
    <section className="card">
      <div className="mb-3 flex items-baseline justify-between gap-4">
        <h2 className="text-base font-semibold">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function Loading({ what = "Loading" }: { what?: string }) {
  return <div className="animate-pulse py-10 text-center text-sm text-zinc-500">{what}…</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      {String((error as Error)?.message ?? error)}
    </div>
  );
}

const LEVEL = { high: "PASS", medium: "unavailable", low: "pending" } as const;
export const ConfidenceBadge = ({ level }: { level: keyof typeof LEVEL }) => <Badge status={LEVEL[level]} label={`${level} confidence`} />;

export function SignInPrompt({ what }: { what: string }) {
  return (
    <p className="text-sm text-zinc-600">
      <Link href="/signin" className="font-medium text-brand hover:underline">Sign in</Link> to {what}.
    </p>
  );
}

/** Runs an async action, tracking busy state and the last error. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<ApiError | null>(null);
  const run = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      return true;
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError("Couldn't reach the server. Try again.", 0));
      return false;
    } finally {
      setBusy(false);
    }
  };
  return { busy, error, run };
}

export function ActionError({ error }: { error: ApiError | null }) {
  if (!error) return null;
  return (
    <div role="alert" className="rounded-md bg-red-50 px-3 py-2 text-sm text-red-800">
      {error.message}
      {error.problems.length > 0 && (
        <ul className="mt-1 list-disc pl-5">{error.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>
      )}
    </div>
  );
}
