"use client";
import Link from "next/link";
import { useState } from "react";
import { send, useMe, usePrivate, when, type AlertItem } from "@/lib/api";
import { ActionError, Loading, Section, SignInPrompt, useAction } from "@/components/ui";

export default function AlertsPage() {
  const me = useMe();
  const { data, mutate } = usePrivate<AlertItem[]>("alerts", !!me.data?.user);
  const [checked, setChecked] = useState<number | null>(null);
  const { busy, error, run } = useAction();
  if (me.data && !me.data.user) return <Section title="Alerts"><SignInPrompt what="see alerts for your clients" /></Section>;
  if (!data) return <Loading />;
  const refresh = () => Promise.all([mutate(), me.mutate()]);
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-2">
        <h1 className="mr-auto text-3xl font-semibold tracking-tight">Alerts</h1>
        <button className="btn" disabled={busy} onClick={() => run(async () => { setChecked((await send<{ new: number }>("POST", "alerts/check")).new); await refresh(); })}>Check now</button>
        <button className="btn" disabled={busy || !data.some((a) => !a.read)} onClick={() => run(async () => { await send("POST", "alerts/read"); await refresh(); })}>Mark all read</button>
      </div>
      <ActionError error={error} />
      {checked != null && <p role="status" className="text-sm text-zinc-600">{checked ? `${checked} new.` : "Nothing new."}</p>}
      <Section title="Recent">
        {!data.length && (
          <p className="text-sm text-zinc-600">
            Nothing yet. You&apos;ll see an alert when a pending result arrives or is overdue, a client gets close to its limit, or new evidence changes a plan you approved.
          </p>
        )}
        <ul className="divide-y divide-zinc-100">
          {data.map((a) => (
            <li key={a.id} className="py-3 text-sm">
              <Link href={`/cases/${a.case_id}`} className={`text-brand hover:underline ${a.read ? "" : "font-semibold"}`}>{a.title}</Link>
              {!a.read && <span className="ml-2 rounded-full bg-blue-50 px-2 py-0.5 text-xs text-blue-800">new</span>}
              <p className="text-zinc-700">{a.body}</p>
              <p className="text-xs text-zinc-500">{when(a.created_at)}</p>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
