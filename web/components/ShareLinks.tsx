"use client";
import { useState } from "react";
import { jsonOrThrow, useAuth, useAuthed } from "@/lib/auth";
import { LoadError, Section } from "@/components/ui";

type Share = { id: string; created_at: string; expires_at: string; decided_at: string | null; can_decide: boolean; decision: { status: string; name: string } | null };
const day = (s: string) => new Date(s).toLocaleDateString(undefined, { dateStyle: "medium" });

/** Private links that show a client this plan, frozen as it is now, without an account. */
export function ShareLinks({ uploadId, scenario }: { uploadId: string; scenario: Record<string, unknown> }) {
  const { authFetch } = useAuth();
  const url = `/api/py/uploads/${uploadId}/shares`;
  const { data, error, mutate } = useAuthed<Share[]>(url);
  const [link, setLink] = useState("");
  const [copied, setCopied] = useState(false);
  const [canDecide, setCanDecide] = useState(true);
  const [days, setDays] = useState(30);
  const [now] = useState(() => Date.now());
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <Section title="Share with your client">
      <p className="text-sm text-zinc-600">Make a private link to this plan exactly as it is now. Your client needs no account. Anyone with the link can open it, so send it only to them.</p>
      <div className="mt-3 flex flex-wrap items-center gap-4 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={canDecide} onChange={(e) => setCanDecide(e.target.checked)} /> Let them approve or ask for changes</label>
        <label>Works for{" "}
          <select className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={days} onChange={(e) => setDays(Number(e.target.value))}>{[7, 30, 90].map((d) => <option key={d} value={d}>{d} days</option>)}</select>
        </label>
        <button
          disabled={busy}
          className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff] disabled:opacity-50"
          onClick={async () => {
            setBusy(true);
            setErr("");
            setCopied(false);
            try {
              const s = await jsonOrThrow<{ token: string }>(await authFetch(url, { method: "POST", body: JSON.stringify({ ...scenario, can_decide: canDecide, days }) }));
              setLink(`${location.origin}/share#${s.token}`);
              mutate();
            } catch (e) {
              setErr(String((e as Error).message));
            } finally {
              setBusy(false);
            }
          }}
        >
          Create client link
        </button>
      </div>
      {link && (
        <div className="mt-3 rounded-md bg-zinc-50 p-3">
          <div className="flex gap-2">
            <input readOnly aria-label="Client link" value={link} onFocus={(e) => e.target.select()} className="w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 font-mono text-xs" />
            <button className="rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-white" onClick={() => navigator.clipboard.writeText(link).then(() => setCopied(true), () => setErr("Couldn't copy. Select the link and copy it."))}>{copied ? "Copied" : "Copy"}</button>
          </div>
          <p className="mt-1 text-xs text-zinc-500">Copy it now: it is shown once. If you change the plan, make a new link.</p>
        </div>
      )}
      {err && <p role="alert" className="mt-2 text-sm text-red-700">{err}</p>}
      {error && <div className="mt-2"><LoadError error={error} /></div>}
      {!!data?.length && (
        <ul className="mt-3 divide-y divide-zinc-100 border-t border-zinc-100 text-sm">
          {data.map((s) => (
            <li key={s.id} className="flex flex-wrap items-center gap-3 py-2">
              <span>Made {day(s.created_at)}</span>
              <span className={s.decision?.status === "approved" ? "text-green-700" : s.decision ? "text-amber-700" : "text-zinc-500"}>
                {s.decision ? `${s.decision.status === "approved" ? "Approved" : "Changes requested"} by ${s.decision.name}` : s.can_decide ? "Waiting for a decision" : "View only"}
              </span>
              <span className="text-zinc-500">{Date.parse(s.expires_at) < now ? "expired" : `until ${day(s.expires_at)}`}</span>
              <button className="ml-auto text-xs text-red-700 hover:underline" onClick={async () => { await authFetch(`/api/py/shares/${s.id}`, { method: "DELETE" }); mutate(); }}>Switch off</button>
            </li>
          ))}
        </ul>
      )}
    </Section>
  );
}
