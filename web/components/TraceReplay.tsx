"use client";
import { useEffect, useState } from "react";
import type { PlanResponse } from "@/lib/api";

const PHASE: Record<string, string> = {
  get_brief: "Retrieve", list_case_scopes: "Retrieve", get_ad_limits: "Retrieve", campaign_ads: "Retrieve",
  query_performance: "Measure", get_outcomes: "Measure", get_secondary: "Measure",
  get_ab_tests: "Compare", get_video_segments: "Compare", inspect_creative: "Inspect",
};
const phaseOf = (tool: string) => PHASE[tool] ?? (tool.startsWith("llm") ? "Claude" : tool.includes("perform") ? "Measure" : "Reason");

/** Replays the agent's tool calls in order so the reasoning path is visible. */
export function TraceReplay({ trace }: { trace: PlanResponse["trace"] }) {
  const calls = trace.tool_calls;
  const [shown, setShown] = useState(calls.length);
  const playing = shown < calls.length;
  useEffect(() => {
    if (!playing) return;
    const t = setTimeout(() => setShown((n) => n + 1), 220);
    return () => clearTimeout(t);
  }, [shown, playing]);

  return (
    <div>
      <div className="mb-2 flex items-center gap-3 text-xs">
        <button className="rounded-md border border-zinc-300 px-2 py-0.5 hover:bg-zinc-50" onClick={() => setShown(0)}>
          {playing ? "Restart" : "▶ Replay the agent"}
        </button>
        <span className="text-zinc-500">{Math.min(shown, calls.length)} / {calls.length} tool calls</span>
      </div>
      <ol className="max-h-96 space-y-1 overflow-y-auto font-mono text-xs">
        {calls.slice(0, shown).map((t, i) => (
          <li key={i} className="flex gap-2 rounded bg-zinc-50 px-2 py-1 transition-opacity duration-300" style={{ animation: "fadein .3s" }}>
            <span className="w-16 shrink-0 text-brand">{phaseOf(t.tool)}</span>
            <span className="min-w-0">
              <b>{t.tool}</b>({Object.values(t.args).join(", ")})
              <span className="text-zinc-500"> → {t.returned.length} records{t.note ? ` · ${t.note}` : ""}</span>
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}
