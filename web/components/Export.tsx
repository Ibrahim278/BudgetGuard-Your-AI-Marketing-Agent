"use client";
import { useState } from "react";
import type { PlanResponse } from "@/lib/api";

type Fmt = "pdf" | "csv";

/** Plan downloads come from the API: a one-page client PDF and a spreadsheet-safe CSV (no formula injection). */
async function save(res: Response, fallback: string) {
  if (!res.ok) throw new Error((await res.json().catch(() => null))?.detail ?? `${res.status}`);
  const name = /filename="([^"]+)"/.exec(res.headers.get("Content-Disposition") ?? "")?.[1] ?? fallback;
  const url = URL.createObjectURL(await res.blob());
  const a = Object.assign(document.createElement("a"), { href: url, download: name });
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

export function ExportButtons({ data, download }: { data: PlanResponse; download?: (fmt: Fmt) => Promise<Response> }) {
  const [busy, setBusy] = useState<Fmt | null>(null);
  const [err, setErr] = useState("");
  const get =
    download ??
    ((fmt: Fmt) =>
      fetch(`/api/py/export/${fmt}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ case_id: data.request.case_id, ...data.overrides }),
      }));
  const run = async (fmt: Fmt) => {
    setBusy(fmt);
    setErr("");
    try {
      await save(await get(fmt), `budgetguard-${data.request.case_id}.${fmt}`);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(null);
    }
  };
  const btn = "whitespace-nowrap rounded-md border border-zinc-300 bg-white px-2.5 py-1.5 text-xs font-medium hover:bg-zinc-50 disabled:opacity-50";
  return (
    <span className="no-print flex flex-wrap items-center gap-2">
      <button className={btn} disabled={!!busy} onClick={() => run("csv")}>{busy === "csv" ? "Preparing…" : "Export CSV"}</button>
      <button className={btn} disabled={!!busy} onClick={() => run("pdf")}>{busy === "pdf" ? "Preparing…" : "Download PDF"}</button>
      <button className={btn} onClick={() => window.print()}>Print</button>
      {err && <span className="text-xs text-red-700">{err}</span>}
    </span>
  );
}
