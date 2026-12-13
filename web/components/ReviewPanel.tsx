"use client";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { jsonOrThrow, useAuth, useAuthed } from "@/lib/auth";
import { money } from "@/lib/api";
import { Section } from "@/components/ui";

type Review = { id: string; user_email: string; status: string; comment: string | null; created_at: string; snapshot: { budget_usd: string; unallocated_usd: number; verdict: string } };
type Comment = { id: string; user_email: string; body: string; created_at: string };

const LABEL: Record<string, [string, string]> = {
  approved: ["Approved", "text-green-700"],
  rejected: ["Rejected", "text-red-700"],
  changes_requested: ["Changes requested", "text-amber-700"],
};

const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });

export function ReviewPanel({ caseId, scenario }: { caseId: string; scenario: Record<string, unknown> }) {
  const { user, features, authFetch } = useAuth();
  const reviews = useAuthed<Review[]>(`/api/py/reviews?case_id=${encodeURIComponent(caseId)}`);
  const comments = useAuthed<Comment[]>(`/api/py/comments?case_id=${encodeURIComponent(caseId)}`);
  const { mutate } = useSWRConfig();
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  if (!features?.accounts) return null;
  if (!user)
    return (
      <Section title="Review and discussion">
        <p className="text-sm text-zinc-600"><a href="/account" className="text-brand hover:underline">Sign in</a> to approve this plan, request changes or comment.</p>
      </Section>
    );

  const act = async (status?: string) => {
    setBusy(true);
    setErr("");
    try {
      if (status) await jsonOrThrow(await authFetch("/api/py/reviews", { method: "POST", body: JSON.stringify({ case_id: caseId, status, comment: note || null, scenario }) }));
      else await jsonOrThrow(await authFetch("/api/py/comments", { method: "POST", body: JSON.stringify({ case_id: caseId, body: note }) }));
      setNote("");
      await Promise.all([reviews.mutate(), comments.mutate()]);
      // an approval opens "Plan vs. actual" on the same page
      if (status) mutate((k) => Array.isArray(k) && typeof k[0] === "string" && k[0].endsWith("/results"));
    } catch (e) {
      setErr(String((e as Error).message));
    } finally {
      setBusy(false);
    }
  };

  const feed = [
    ...(reviews.data ?? []).map((r) => ({ t: r.created_at, el: (
      <li key={r.id} className="text-sm">
        <b className={LABEL[r.status]?.[1]}>{LABEL[r.status]?.[0]}</b> by {r.user_email} · <span className="text-zinc-500">{when(r.created_at)}</span>
        <div className="text-xs text-zinc-500">Plan at the time: budget {money(Number(r.snapshot.budget_usd))}, held back {money(r.snapshot.unallocated_usd, 2)}, evaluator {r.snapshot.verdict.toLowerCase()}</div>
        {r.comment && <p className="mt-1">{r.comment}</p>}
      </li>
    ) })),
    ...(comments.data ?? []).map((c) => ({ t: c.created_at, el: (
      <li key={c.id} className="text-sm"><b>{c.user_email}</b> · <span className="text-zinc-500">{when(c.created_at)}</span><p>{c.body}</p></li>
    ) })),
  ].sort((a, b) => b.t.localeCompare(a.t));

  return (
    <Section title="Review and discussion" aside={<span className="text-xs text-zinc-500">signed in as {user.email}</span>}>
      <textarea value={note} onChange={(e) => setNote(e.target.value)} rows={2} placeholder="Add a note for the team (optional for a decision)" className="w-full rounded-md border border-zinc-300 bg-white p-2 text-sm" />
      <div className="mt-2 flex flex-wrap gap-2">
        <button disabled={busy} onClick={() => act("approved")} className="rounded-md bg-green-700 px-3 py-1.5 text-sm font-medium text-[#fff] disabled:opacity-50">Approve plan</button>
        <button disabled={busy} onClick={() => act("changes_requested")} className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm font-medium hover:bg-zinc-50 disabled:opacity-50">Request changes</button>
        <button disabled={busy} onClick={() => act("rejected")} className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-zinc-50 disabled:opacity-50">Reject</button>
        <button disabled={busy || !note.trim()} onClick={() => act()} className="ml-auto rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-zinc-50 disabled:opacity-50">Comment</button>
      </div>
      {err && <p className="mt-2 text-sm text-red-700">{err}</p>}
      <ul className="mt-4 space-y-3 border-t border-zinc-100 pt-3">{feed.length ? feed.map((f) => f.el) : <li className="text-sm text-zinc-500">No decisions or comments yet.</li>}</ul>
    </Section>
  );
}
