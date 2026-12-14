"use client";
import type { ReactNode } from "react";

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
      <div className="mb-3 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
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

/** Shown when a signed-in request fails, so a page never sits on "Loading…" forever. */
export function LoadError({ error }: { error: unknown }) {
  const msg = String((error as Error)?.message ?? error);
  return (
    <p role="alert" className="rounded-md border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      Couldn&apos;t load this: {msg}. {/^5\d\d$|database|reach/i.test(msg) ? "The server or database had a problem; try again shortly." : "Try signing out and in again."}
    </p>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  return (
    <div className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
      Could not reach the BudgetGuard API. {String((error as Error)?.message ?? error)}
    </div>
  );
}
