"use client";
import Link from "next/link";
import { useState } from "react";
import { money, type PortfolioRow } from "@/lib/api";
import { useAuth, useAuthed } from "@/lib/auth";
import { SignInCard } from "@/components/SignIn";
import { WorkspaceSwitcher } from "@/components/Team";
import { ErrorBox, Loading, Section, Stat } from "@/components/ui";

type Decision = { status: string; user_email: string; created_at: string; comment: string | null } | null;
type ClientItem = PortfolioRow & { kind: "client"; review: Decision };
type UploadItem = { kind: "upload"; upload_id: string; case_id: string; brand: string; name: string; source: string; budget_usd: number; review: Decision };
type Item = ClientItem | UploadItem;
type Queue = { items: Item[]; awaiting: number };

const STATUS: Record<string, [string, string]> = {
  approved: ["Approved", "bg-green-50 text-green-800"],
  changes_requested: ["Changes requested", "bg-amber-50 text-amber-800"],
  rejected: ["Rejected", "bg-red-50 text-red-800"],
};

/** Share of the allowed guardrail rate still unused, so an 8% cap and a 90% floor sort together. */
const room = (r: ClientItem) => (r.min_cushion_pts == null ? Infinity : r.min_cushion_pts / Math.max(1, Number(r.secondary_limit_pct)));

const SORTS = {
  awaiting: ["Awaiting a decision first", (a: Item, b: Item) => Number(!!a.review) - Number(!!b.review)],
  limit: ["Closest to its guardrail", (a: Item, b: Item) => (a.kind === "client" ? room(a) : Infinity) - (b.kind === "client" ? room(b) : Infinity)],
  held: ["Most money held back", (a: Item, b: Item) => (b.kind === "client" ? b.unallocated_usd : 0) - (a.kind === "client" ? a.unallocated_usd : 0)],
  pending: ["Most pending results", (a: Item, b: Item) => (b.kind === "client" ? b.pending_results : 0) - (a.kind === "client" ? a.pending_results : 0)],
} as const;

export default function ReviewQueue() {
  const { user, ready } = useAuth();
  const { data, error } = useAuthed<Queue>("/api/py/review-queue");
  const [sort, setSort] = useState<keyof typeof SORTS>("awaiting");
  const [hide, setHide] = useState(false);
  if (!ready) return <Loading />;
  if (!user) return <div className="space-y-4"><h1 className="text-3xl font-semibold tracking-tight">Review queue</h1><SignInCard why="The review queue tracks your team's decisions on every client's latest plan." /></div>;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  const items = [...data.items].filter((i) => !hide || !i.review).sort((a, b) => SORTS[sort][1](a, b) || a.brand.localeCompare(b.brand));
  const decided = data.items.length - data.awaiting;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">Review queue</h1>
        <span className="ml-auto"><WorkspaceSwitcher /></span>
      </div>
      <p className="max-w-3xl text-zinc-600">Every client&apos;s latest plan and every dataset your workspace saved, with the team&apos;s latest decision on each. Open one to approve it, request changes or comment.</p>
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Plans" value={data.items.length} />
        <Stat label="Awaiting a decision" value={data.awaiting} />
        <Stat label="Decided" value={decided} />
      </div>
      <Section
        title="Plans"
        aside={
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="flex items-center gap-1"><input type="checkbox" checked={hide} onChange={(e) => setHide(e.target.checked)} /> Only undecided</label>
            <select aria-label="Sort" className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={sort} onChange={(e) => setSort(e.target.value as keyof typeof SORTS)}>
              {Object.entries(SORTS).map(([k, [label]]) => <option key={k} value={k}>{label}</option>)}
            </select>
          </div>
        }
      >
        <div className="scroll-table overflow-x-auto">
          <table className="w-full min-w-[40rem] text-sm">
            <thead className="text-left text-xs text-zinc-500 [&_th]:whitespace-nowrap [&_th]:pr-3">
              <tr><th className="py-2">Client</th><th>Budget</th><th>Held back</th><th>Guardrail cushion</th><th>Pending</th><th>Decision</th></tr>
            </thead>
            <tbody className="divide-y divide-zinc-100">
              {items.map((i) => {
                const href = i.kind === "client" ? `/cases/${i.case_id}` : `/uploads/${i.upload_id}`;
                const s = i.review ? STATUS[i.review.status] : null;
                return (
                  <tr key={i.case_id}>
                    <td className="py-2">
                      <Link href={href} className="font-medium text-brand hover:underline">{i.brand}</Link>
                      <div className="text-xs text-zinc-500">{i.kind === "client" ? `${i.case_id} · as of ${i.as_of}` : `${i.name} · ${i.source.replace("_", " ")}`}</div>
                    </td>
                    <td>{money(Number(i.budget_usd))}</td>
                    <td>{i.kind === "client" ? money(i.unallocated_usd, 2) : "—"}</td>
                    <td>{i.kind === "client" && i.min_cushion_pts != null ? `${i.min_cushion_pts} pts` : "—"}</td>
                    <td>{i.kind === "client" ? i.pending_results : "—"}</td>
                    <td>
                      {s ? (
                        <span title={i.review?.comment ?? ""} className={`rounded px-2 py-0.5 text-xs ${s[1]}`}>{s[0]}</span>
                      ) : (
                        <span className="rounded bg-zinc-100 px-2 py-0.5 text-xs text-zinc-600">Awaiting</span>
                      )}
                      {i.review && <div className="text-xs text-zinc-500">{i.review.user_email}</div>}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </Section>
    </div>
  );
}
