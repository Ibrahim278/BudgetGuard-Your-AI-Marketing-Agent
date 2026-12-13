"use client";
import { useState } from "react";
import { send, useHealth, type Overrides } from "@/lib/api";
import { ActionError, useAction } from "@/components/ui";

type Answer = { overrides: Overrides; summary: string; interpreter: "claude" | "rules" };

/** Turns a typed what-if into scenario values. The planner then recalculates as usual. */
export function AskBox({ caseId, onApply }: { caseId: string; onApply: (o: Overrides) => void }) {
  const { data: health } = useHealth();
  const [text, setText] = useState("");
  const [got, setGot] = useState<Answer | null>(null);
  const { busy, error, run } = useAction();
  return (
    <form
      className="space-y-2"
      onSubmit={(e) => {
        e.preventDefault();
        setGot(null);
        run(async () => {
          const a = await send<Answer>("POST", "ask", { case_id: caseId, text });
          setGot(a);
          onApply(a.overrides);
        });
      }}
    >
      <div className="flex gap-2">
        <label className="flex-1">
          <span className="sr-only">Ask a what-if question</span>
          <input className="field mt-0" value={text} maxLength={500} onChange={(e) => setText(e.target.value)} placeholder="What if returns must stay under 6%? What if we cut the budget by 20%?" />
        </label>
        <button className="btn-primary" disabled={busy || text.trim().length < 3}>{busy ? "Reading…" : "Ask"}</button>
      </div>
      <ActionError error={error} />
      {got && <p className="text-sm">Applied: <b>{got.summary}</b>. The plan below is recalculated.</p>}
      <p className="text-xs text-zinc-500">
        {health?.llm.enabled
          ? "Claude reads the question. The planner does all the maths."
          : "Simple questions about the budget, limit or cutoff date. Claude is switched off on this server, so wording matters more."}
      </p>
    </form>
  );
}
