"use client";
import { useState } from "react";
import { postJson } from "@/lib/api";

export type Inspected = {
  source: "budgetguard" | "meta" | "google_ads" | "store" | "other";
  ready: boolean;
  headers: string[];
  row_count: number;
  mapping: Record<string, string>;
  constants: Record<string, string>;
  samples: Record<string, string>;
  missing: string[];
  date_order: "" | "mdy" | "dmy" | "ambiguous";
};
export type Converted = { csv: string; rows: number; notes: string[] };

/** Google Ads saves its "CSV" as UTF-16, which File.text() would garble. */
export async function readFile(f: File) {
  const b = new Uint8Array(await f.arrayBuffer());
  if (b[0] === 0x50 && b[1] === 0x4b) throw new Error("This is an Excel file. Save or export it as CSV first");
  const enc = b[0] === 0xff && b[1] === 0xfe ? "utf-16le" : b[0] === 0xfe && b[1] === 0xff ? "utf-16be" : "utf-8";
  return new TextDecoder(enc).decode(b);
}

const SOURCE: Record<Inspected["source"], string> = {
  budgetguard: "BudgetGuard's own format",
  meta: "a Meta Ads export",
  google_ads: "a Google Ads export",
  store: "a store report",
  other: "a spreadsheet we don't recognise",
};

const FIELDS: [key: string, label: string, required?: boolean][] = [
  ["ad_id", "Ad", true],
  ["market", "Market", true],
  ["platform", "Platform", true],
  ["spend_usd", "Spend", true],
  ["outcomes", "Outcomes (orders, installs…)", true],
  ["guardrail_numerator", "Returns (or other guardrail count)"],
  ["guardrail_denominator", "Out of (orders…)"],
  ["delivery_date", "First day"],
  ["delivery_end_date", "Last day"],
  ["max_spend_usd", "Room left to spend"],
  ["ad_copy", "Ad copy"],
  ["channel", "Placement"],
  ["audience", "Audience"],
];
const FIXED = "\u0000fixed";

/** Shows how a file's columns were matched, so a person confirms it before anything is planned. */
export function ColumnMatcher({ text, found, onDone, onCancel }: { text: string; found: Inspected; onDone: (r: Converted) => void; onCancel: () => void }) {
  const [map, setMap] = useState(found.mapping);
  const [fixed, setFixed] = useState<Record<string, string>>(found.constants);
  const [order, setOrder] = useState<string>(found.date_order === "ambiguous" ? "mdy" : found.date_order);
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  const inp = "w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  const missing = FIELDS.filter(([k, , req]) => req && !map[k] && !(fixed[k] ?? "").trim());

  return (
    <div className="space-y-3 rounded-md border border-zinc-200 bg-zinc-50 p-3">
      <p className="text-sm">
        <b>Check the columns.</b> This looks like {SOURCE[found.source]} with {found.row_count.toLocaleString()} rows.
        {found.source === "store" && " Store reports have no ad spend: load your ad results first, then add this under “Add returns from your store”."}
      </p>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {FIELDS.map(([k, label, req]) => {
          const canFix = k === "market" || k === "platform";
          const isFixed = canFix && !map[k] && fixed[k] !== undefined;
          return (
            <div key={k} className="text-sm">
              <label>
                {label}{req ? "" : <span className="text-zinc-500"> (optional)</span>}
                <select
                  aria-label={label}
                  className={`${inp} mt-1 ${req && !map[k] && !(fixed[k] ?? "").trim() ? "border-amber-500" : ""}`}
                  value={isFixed ? FIXED : (map[k] ?? "")}
                  onChange={(e) => {
                    const v = e.target.value;
                    setMap({ ...map, [k]: v === FIXED ? "" : v });
                    setFixed(v === FIXED ? { ...fixed, [k]: fixed[k] ?? "" } : Object.fromEntries(Object.entries(fixed).filter(([f]) => f !== k)));
                  }}
                >
                  <option value="">{req ? "Choose a column…" : "Not in this file"}</option>
                  {canFix && <option value={FIXED}>Same for every row…</option>}
                  {found.headers.map((h) => <option key={h} value={h}>{h}</option>)}
                </select>
              </label>
              {isFixed && <input aria-label={`${label} for every row`} className={`${inp} mt-1`} placeholder={k === "market" ? "e.g. California" : "e.g. Meta"} value={fixed[k]} onChange={(e) => setFixed({ ...fixed, [k]: e.target.value })} />}
              {map[k] && found.samples[map[k]] && <span className="mt-0.5 block truncate text-xs text-zinc-500">e.g. {found.samples[map[k]]}</span>}
            </div>
          );
        })}
        {found.date_order === "ambiguous" && (
          <label className="text-sm">
            Dates are written
            <select className={`${inp} mt-1`} value={order} onChange={(e) => setOrder(e.target.value)}>
              <option value="mdy">month/day/year</option>
              <option value="dmy">day/month/year</option>
            </select>
          </label>
        )}
      </div>
      {err && <p role="alert" className="text-sm text-red-700">{err}</p>}
      <div className="flex flex-wrap items-center gap-2">
        <button
          disabled={busy || missing.length > 0}
          className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff] disabled:opacity-50"
          onClick={async () => {
            setBusy(true);
            setErr("");
            try {
              onDone(await postJson<Converted>("/api/py/uploads/convert", { csv: text, mapping: map, constants: fixed, date_order: order }));
            } catch (e) {
              setErr(String((e as Error).message));
              setBusy(false);
            }
          }}
        >
          Use these columns
        </button>
        <button className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-white" onClick={onCancel}>Cancel</button>
        {missing.length > 0 && <span className="text-xs text-zinc-600">Still needed: {missing.map(([, l]) => l).join(", ")}</span>}
      </div>
    </div>
  );
}
