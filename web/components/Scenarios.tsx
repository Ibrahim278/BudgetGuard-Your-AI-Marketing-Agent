"use client";
import { useState } from "react";
import useSWR from "swr";
import {
  describeScenario, money, optionName, scenarioQuery, send, useMe, usePrivate, words,
  type CompareResponse, type Overrides, type SavedScenario, type ScenarioResult,
} from "@/lib/api";
import { ActionError, ErrorBox, Loading, SignInPrompt, useAction } from "@/components/ui";

const same = (a: Overrides, b: Overrides) => scenarioQuery(a) === scenarioQuery(b);

function Row({ label, items, render }: { label: string; items: ScenarioResult[]; render: (s: ScenarioResult) => React.ReactNode }) {
  return (
    <tr>
      <th scope="row" className="py-2 pr-4 text-left align-top font-normal text-zinc-500">{label}</th>
      {items.map((s, i) => <td key={i} className="py-2 pr-4 align-top tabular-nums">{render(s)}</td>)}
    </tr>
  );
}

function Comparison({ caseId, items }: { caseId: string; items: { name: string; overrides: Overrides }[] }) {
  const { data, error } = useSWR<CompareResponse>(["compare", caseId, JSON.stringify(items)], () => send("POST", "compare", { case_id: caseId, scenarios: items }), {
    keepPreviousData: true,
  });
  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Comparing" />;
  const s = data.scenarios;
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[36rem] text-sm">
        <thead>
          <tr className="border-b border-zinc-200 text-left">
            <td />
            {s.map((x, i) => (
              <th key={i} scope="col" className="max-w-56 py-2 pr-4 align-top font-semibold">
                {x.name}
                <div className="text-xs font-normal text-zinc-500">{describeScenario(x.overrides)}</div>
              </th>
            ))}
          </tr>
        </thead>
        <tbody className="divide-y divide-zinc-100">
          <Row label="Funded" items={s} render={(x) => `${money(x.funded_usd, 2)} of ${money(x.budget_usd, 2)}`} />
          <Row label="Unallocated" items={s} render={(x) => money(x.unallocated_usd, 2)} />
          <Row label={`Expected ${data.unit}`} items={s} render={(x) => (data.is_money ? money(x.projected, 2) : x.projected.toLocaleString("en-US", { maximumFractionDigits: 1 }))} />
          <Row
            label="Closest to limit"
            items={s}
            render={(x) => (x.closest ? `${x.closest.rate}% ${words(x.closest.metric)}, ${x.closest.gap_points} points inside ${x.closest.limit}%` : "Nothing funded")}
          />
          <Row label="Low-confidence options" items={s} render={(x) => x.low_confidence} />
          <Row
            label="Budget split"
            items={s}
            render={(x) => (
              <ul className="space-y-1">
                {x.allocations.map((a, i) => <li key={i}>{optionName(a)} in {a.market}: <b>{money(a.amount, 2)}</b></li>)}
                {!x.allocations.length && <li className="text-zinc-500">Nothing funded</li>}
              </ul>
            )}
          />
          <Row
            label={`What changed from “${s[0].name}”`}
            items={s}
            render={(x) =>
              x === s[0] ? <span className="text-zinc-400">Starting point</span> : x.changes.length ? (
                <ul className="space-y-1">
                  {x.changes.map((c, i) => (
                    <li key={i}>
                      {optionName(c)} in {c.market}: {money(c.before, 2)} → <b>{money(c.after, 2)}</b>
                      <div className="text-xs text-zinc-500">{c.reason}</div>
                    </li>
                  ))}
                </ul>
              ) : "Same split"
            }
          />
        </tbody>
      </table>
    </div>
  );
}

export function Scenarios({ caseId, current, onApply }: { caseId: string; current: Overrides; onApply: (o: Overrides) => void }) {
  const { data: me } = useMe();
  const saved = usePrivate<SavedScenario[]>(`scenarios/${caseId}`, !!me?.user);
  const [picked, setPicked] = useState<number[]>([]);
  const [name, setName] = useState("");
  const [copied, setCopied] = useState(false);
  const { busy, error, run } = useAction();
  const list = saved.data ?? [];
  const isBase = scenarioQuery(current) === "";
  const chosen = list.filter((s) => picked.includes(s.id) && !same(s.overrides, current));
  const items = [
    { name: "Client's request", overrides: {} },
    ...(isBase ? [] : [{ name: "What you're viewing", overrides: current }]),
    ...chosen.map((s) => ({ name: s.name, overrides: s.overrides })),
  ].slice(0, 5);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-end gap-2">
        {me?.user && !isBase && (
          <form
            className="flex items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                const s = await send<SavedScenario>("POST", "scenarios", { case_id: caseId, name: name.trim(), overrides: current });
                setPicked((p) => [...p, s.id]);
                setName("");
                await saved.mutate();
              });
            }}
          >
            <label className="text-sm">
              Save this what-if as
              <input className="field w-56" maxLength={80} value={name} onChange={(e) => setName(e.target.value)} placeholder="Tighter return limit" />
            </label>
            <button className="btn" disabled={busy || !name.trim()}>Save</button>
          </form>
        )}
        {!isBase && (
          <button
            className="btn"
            onClick={async () => {
              await navigator.clipboard.writeText(window.location.href);
              setCopied(true);
              setTimeout(() => setCopied(false), 2000);
            }}
          >
            {copied ? "Link copied" : "Copy link"}
          </button>
        )}
      </div>
      <ActionError error={error} />
      {me && !me.user && <SignInPrompt what="save scenarios and compare them later" />}
      {list.length > 0 && (
        <ul className="flex flex-wrap gap-2">
          {list.map((s) => (
            <li key={s.id} className="flex items-center gap-2 rounded-md border border-zinc-200 px-2 py-1 text-sm">
              <label className="flex items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={picked.includes(s.id)}
                  disabled={!picked.includes(s.id) && chosen.length >= 3}
                  onChange={(e) => setPicked((p) => (e.target.checked ? [...p, s.id] : p.filter((i) => i !== s.id)))}
                />
                <span title={describeScenario(s.overrides)}>{s.name}</span>
              </label>
              <button className="text-brand hover:underline" onClick={() => onApply(s.overrides)}>View</button>
              <button
                className="text-zinc-400 hover:text-red-700"
                aria-label={`Delete ${s.name}`}
                onClick={() => run(async () => { await send("DELETE", `scenarios/${s.id}`); await saved.mutate(); })}
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      )}
      {items.length > 1 ? (
        <Comparison caseId={caseId} items={items} />
      ) : (
        <p className="text-sm text-zinc-600">
          Change the budget, limit or cutoff above{list.length > 0 && ", or tick a saved scenario,"} to see it beside the client&apos;s request.
        </p>
      )}
    </div>
  );
}
