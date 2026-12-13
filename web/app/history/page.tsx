"use client";
import Link from "next/link";
import { useMe, usePrivate, type ActivityItem } from "@/lib/api";
import { ActivityEntry } from "@/components/Approval";
import { ErrorBox, Loading, Section, SignInPrompt } from "@/components/ui";

export default function HistoryPage() {
  const { data: me } = useMe();
  const { data, error } = usePrivate<ActivityItem[]>("activity", !!me?.user);
  if (me && !me.user) return <Section title="History"><SignInPrompt what="see approvals and comments" /></Section>;
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-semibold tracking-tight">History</h1>
      <Section title="Approvals, rejections and comments">
        {!data.length && <p className="text-sm text-zinc-600">Nothing yet. Open a plan to approve it or leave a comment.</p>}
        <ul className="divide-y divide-zinc-100">
          {data.map((a) => (
            <li key={a.id} className="grid gap-1 py-3 sm:grid-cols-[8rem_1fr]">
              <Link href={`/cases/${a.case_id}`} className="font-mono text-xs text-brand hover:underline">{a.case_id}</Link>
              <ActivityEntry a={a} />
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
