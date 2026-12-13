"use client";

/** Toggle for the evidence rules (SPENDGUARD_EVIDENCE_FULL_OUTCOMES on the API, default 30). */
export function EvidenceGuard({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="mt-4 flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1" checked={on} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <b>Limit ads with thin evidence.</b>{" "}
        <span className="text-zinc-600">
          Ranks ads on a cautious estimate of cost per outcome, and an ad with n settled outcomes gets at most n/30 of the budget
          (6 outcomes: 20%, 15: 50%, 30 or more: no limit). The evaluator checks the rule.
        </span>
      </span>
    </label>
  );
}
