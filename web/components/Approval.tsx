"use client";
import { useState } from "react";
import { describeScenario, money, optionName, send, useMe, usePrivate, when, type ActivityItem, type Overrides, type PlanResponse } from "@/lib/api";
import { ActionError, Badge, SignInPrompt, useAction } from "@/components/ui";

export function ActivityEntry({ a }: { a: ActivityItem }) {
  return (
    <div className="text-sm">
      <div className="flex flex-wrap items-center gap-2">
        <Badge status={a.kind} />
        <b>{a.user_name}</b>
        <span className="text-xs text-zinc-500">{when(a.created_at)}</span>
      </div>
      {a.note && <p className="mt-1 whitespace-pre-line">{a.note}</p>}
      {a.kind !== "comment" && (
        <p className="mt-1 text-xs text-zinc-500">
          {a.snapshot.allocations.map((x) => `${optionName(x)} in ${x.market} ${money(x.amount, 2)}`).join(", ") || "Nothing funded"}
          {a.snapshot.unallocated_usd > 0 && `, ${money(a.snapshot.unallocated_usd, 2)} unallocated`}
          {" · "}{describeScenario(a.overrides)}
        </p>
      )}
    </div>
  );
}

export function Approval({ data, overrides, settled }: { data: PlanResponse; overrides: Overrides; settled: boolean }) {
  const { data: me } = useMe();
  const caseId = data.request.case_id;
  const log = usePrivate<ActivityItem[]>(`activity?case_id=${caseId}`, !!me?.user);
  const [note, setNote] = useState("");
  const { busy, error, run } = useAction();
  if (me && !me.user) return <SignInPrompt what="approve this plan, leave comments and keep a history" />;
  if (!me?.user) return null;

  const decision = log.data?.find((a) => a.kind !== "comment");
  const post = (kind: ActivityItem["kind"]) =>
    run(async () => {
      await send("POST", "activity", {
        case_id: caseId,
        kind,
        note,
        overrides,
        seen_split: data.plan.allocations_json.map((a) => [a.ad_variant_id, a.scope.scope_id, a.allocation_usd]),
      });
      setNote("");
      await log.mutate();
    });

  return (
    <div className="space-y-4">
      <p className="text-sm">
        {decision ? <>Latest decision: <b>{decision.kind}</b> by {decision.user_name}, {when(decision.created_at)}.</> : "No decision yet."}
      </p>
      <label className="block text-sm">
        Note
        <textarea className="field" rows={2} maxLength={2000} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Needed for a comment or a rejection" />
      </label>
      <div className="flex flex-wrap gap-2">
        {me.user.role === "owner" && (
          <>
            <button className="btn-primary" disabled={busy || !settled} onClick={() => post("approved")}>Approve this split</button>
            <button className="btn" disabled={busy || !settled || !note.trim()} onClick={() => post("rejected")}>Reject</button>
          </>
        )}
        <button className="btn" disabled={busy || !note.trim()} onClick={() => post("comment")}>Comment</button>
      </div>
      {me.user.role !== "owner" && <p className="text-xs text-zinc-500">Only workspace owners can approve or reject.</p>}
      <p className="text-xs text-zinc-500">Approving records the decision here. It doesn&apos;t change spend on any ad platform.</p>
      <ActionError error={error} />
      {!!log.data?.length && <ol className="space-y-3 border-t border-zinc-100 pt-3">{log.data.map((a) => <li key={a.id}><ActivityEntry a={a} /></li>)}</ol>}
    </div>
  );
}
