"use client";

/** Toggle for the thin-evidence rule (defaults set on the API: 30 outcomes, 20% of budget). */
export function EvidenceGuard({ on, onChange }: { on: boolean; onChange: (on: boolean) => void }) {
  return (
    <label className="mt-4 flex items-start gap-2 text-sm">
      <input type="checkbox" className="mt-1" checked={on} onChange={(e) => onChange(e.target.checked)} />
      <span>
        <b>Limit ads with thin evidence.</b>{" "}
        <span className="text-zinc-600">
          An ad with fewer than 30 settled outcomes gets at most 20% of the budget, so a lucky small sample can&apos;t take most of it.
          The evaluator checks the rule.
        </span>
      </span>
    </label>
  );
}
