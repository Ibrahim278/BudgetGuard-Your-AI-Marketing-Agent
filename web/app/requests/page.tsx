"use client";
import Link from "next/link";
import { useMemo, useState } from "react";
import { money, useCases, words } from "@/lib/api";
import { Badge, ErrorBox, Loading } from "@/components/ui";

export default function RequestsPage() {
  const { data, error } = useCases();
  const [q, setQ] = useState("");
  const [brand, setBrand] = useState("");
  const [objective, setObjective] = useState("");
  const [metric, setMetric] = useState("");
  const [split, setSplit] = useState("");
  const [limit, setLimit] = useState(50);

  const opts = useMemo(() => {
    const u = (k: "brand" | "objective" | "secondary_metric") => [...new Set((data ?? []).map((c) => c[k] ?? ""))].filter(Boolean).sort();
    return { brands: u("brand"), objectives: u("objective"), metrics: u("secondary_metric") };
  }, [data]);

  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Loading requests" />;
  const needle = q.trim().toLowerCase();
  const rows = data.filter(
    (c) =>
      (!needle || c.question.toLowerCase().includes(needle) || c.case_id.includes(needle)) &&
      (!brand || c.brand === brand) &&
      (!objective || c.objective === objective) &&
      (!metric || c.secondary_metric === metric) &&
      (!split || c.split === split),
  );
  const sel = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Budget requests</h1>
        <p className="mt-1 text-zinc-600">Search all {data.length} requests across every client.</p>
      </div>
      <div className="flex flex-wrap gap-2">
        <input value={q} onChange={(e) => setQ(e.target.value)} placeholder="Search questions or case id…" className={`${sel} w-full flex-1 sm:w-auto sm:min-w-64`} />
        <select value={brand} onChange={(e) => setBrand(e.target.value)} className={`${sel} max-w-full`}>
          <option value="">All clients</option>
          {opts.brands.map((b) => <option key={b}>{b}</option>)}
        </select>
        <select value={objective} onChange={(e) => setObjective(e.target.value)} className={`${sel} max-w-full`}>
          <option value="">Any goal</option>
          {opts.objectives.map((o) => <option key={o} value={o}>{words(o)}</option>)}
        </select>
        <select value={metric} onChange={(e) => setMetric(e.target.value)} className={`${sel} max-w-full`}>
          <option value="">Any guardrail</option>
          {opts.metrics.map((o) => <option key={o} value={o}>{words(o)}</option>)}
        </select>
        <select value={split} onChange={(e) => setSplit(e.target.value)} className={`${sel} max-w-full`}>
          <option value="">Scored and sample</option>
          <option value="test">Scored only</option>
          <option value="sample">Sample only</option>
        </select>
      </div>
      <p className="text-sm text-zinc-500">{rows.length} matching</p>
      <ul className="card divide-y divide-zinc-100 p-0">
        {rows.slice(0, limit).map((c) => (
          <li key={c.case_id}>
            <Link href={`/cases/${c.case_id}`} className="flex gap-4 px-5 py-3 hover:bg-zinc-50">
              <div className="w-28 shrink-0">
                <div className="font-medium">{c.brand}</div>
                <div className="font-mono text-xs text-zinc-500">{c.case_id}</div>
              </div>
              <div className="min-w-0 flex-1">
                <p className="line-clamp-2 text-sm">{c.question}</p>
                <p className="mt-1 text-xs text-zinc-500">
                  {money(Number(c.budget_usd))} · {words(c.objective)} · {words(c.secondary_metric)} {c.secondary_operator} {c.secondary_limit_pct}% · as of {c.as_of}
                </p>
              </div>
              <div className="hidden shrink-0 sm:block">{c.verdict ? <Badge status={c.verdict} /> : <span className="text-xs text-violet-700">sample</span>}</div>
            </Link>
          </li>
        ))}
      </ul>
      {rows.length > limit && (
        <button onClick={() => setLimit((l) => l + 50)} className="w-full rounded-md border border-zinc-300 py-2 text-sm hover:bg-zinc-50">
          Show more ({rows.length - limit} left)
        </button>
      )}
    </div>
  );
}
