"use client";
import Link from "next/link";
import { useState } from "react";
import { money, plural, useClients } from "@/lib/api";
import { jsonOrThrow, useAuth, useAuthed } from "@/lib/auth";
import { BriefForm, EMPTY_BRIEF, type Brief } from "@/components/BriefForm";
import { SignInCard } from "@/components/SignIn";
import { Team, WorkspaceSwitcher } from "@/components/Team";
import { VerdictText, type Verdict } from "@/components/PlanVsActual";
import { LoadError, Loading, Section, Stat } from "@/components/ui";

type Review = { id: string; case_id: string; status: string; comment: string | null; created_at: string; snapshot: { budget_usd: string; unallocated_usd: number } };
type Upload = { id: string; name: string; source: string; created_at: string; row_count: number; brief: { brand: string; budget_usd: number } };
type Alert = { id: string; campaign_id: string; kind: string; threshold: number | null; webhook_url: string | null; firing: boolean; message: string; label: string };
type Platform = "meta" | "google_ads" | "simulated";
type Conn = { id: string; platform: string; account_id: string; created_at: string; last_sync_at: string | null };

const TABS = ["History", "Datasets", "Track record", "Alerts", "Connections", "Team"] as const;
const caseHref = (id: string) => (id.startsWith("upload:") ? `/uploads/${id.slice(7)}` : `/cases/${id}`);
const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });

function History() {
  const { data, error } = useAuthed<Review[]>("/api/py/reviews?mine=true");
  if (error) return <LoadError error={error} />;
  if (!data) return <Loading />;
  if (!data.length) return <p className="text-sm text-zinc-500">Decisions you make on plans appear here.</p>;
  return (
    <ul className="divide-y divide-zinc-100 text-sm">
      {data.map((r) => (
        <li key={r.id} className="flex flex-wrap gap-3 py-2">
          <Link href={caseHref(r.case_id)} className="font-mono text-brand hover:underline">{r.case_id.startsWith("upload:") ? "your dataset" : r.case_id}</Link>
          <span className="capitalize">{r.status.replace("_", " ")}</span>
          <span className="text-zinc-500">budget {money(Number(r.snapshot.budget_usd))}, held back {money(r.snapshot.unallocated_usd, 2)}</span>
          <span className="ml-auto text-zinc-500">{when(r.created_at)}</span>
          {r.comment && <p className="w-full text-zinc-600">{r.comment}</p>}
        </li>
      ))}
    </ul>
  );
}

function Datasets() {
  const { authFetch } = useAuth();
  const { data, error, mutate } = useAuthed<Upload[]>("/api/py/uploads");
  if (error) return <LoadError error={error} />;
  if (!data) return <Loading />;
  return (
    <div className="space-y-3">
      <Link href="/upload" className="inline-block rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff]">Plan a new client</Link>
      {!data.length ? (
        <p className="text-sm text-zinc-500">No saved datasets yet. Upload a CSV or sync an ad account.</p>
      ) : (
        <ul className="divide-y divide-zinc-100 text-sm">
          {data.map((u) => (
            <li key={u.id} className="flex flex-wrap items-center gap-3 py-2">
              <Link href={`/uploads/${u.id}`} className="font-medium text-brand hover:underline">{u.name}</Link>
              <span className="text-zinc-500">{u.brief.brand} · {u.row_count} rows · {u.source.replace("_", " ")} · budget {money(u.brief.budget_usd)}</span>
              <span className="ml-auto text-zinc-500">{when(u.created_at)}</span>
              <button className="text-xs text-red-700 hover:underline" onClick={async () => { await authFetch(`/api/py/uploads/${u.id}`, { method: "DELETE" }); mutate(); }}>Delete</button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

type Tracked = { case_id: string; brand: string; success_event: string; delivered_from: string; delivered_to: string; spend_usd: number; outcomes: number; expected_outcomes: number; verdict: Verdict; guardrail_kept: number; guardrail_judged: number };
type Track = { items: Tracked[]; plans: number; spend_usd: number; verdicts: Record<Verdict, number>; guardrail_kept: number; guardrail_judged: number };

function TrackRecord() {
  const { data, error } = useAuthed<Track>("/api/py/track-record");
  if (error) return <LoadError error={error} />;
  if (!data) return <Loading />;
  if (!data.plans) return <p className="text-sm text-zinc-500">No results yet. Approve a plan on one of your datasets, let it run, then enter the real numbers under “Plan vs. actual” on that page.</p>;
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Stat label="Plans with results" value={data.plans} hint={`${money(data.spend_usd)} spent`} />
        <Stat label="In line or better" value={`${data.verdicts.in_line + data.verdicts.better} of ${data.plans - data.verdicts.unknown}`} hint={data.verdicts.unknown ? `${data.verdicts.unknown} with too little data to judge` : "compared with what each plan expected"} />
        <Stat label="Within the guardrail" value={data.guardrail_judged ? `${data.guardrail_kept} of ${data.guardrail_judged}` : "—"} hint="funded ads whose results have settled" />
      </div>
      <ul className="divide-y divide-zinc-100 text-sm">
        {data.items.map((t, i) => (
          <li key={i} className="flex flex-wrap items-center gap-3 py-2">
            <Link href={caseHref(t.case_id)} className="font-medium text-brand hover:underline">{t.brand}</Link>
            <span className="text-zinc-500">{t.delivered_from} to {t.delivered_to} · {money(t.spend_usd)}</span>
            <span>{t.outcomes.toLocaleString()} {plural(t.success_event)}, {t.expected_outcomes.toLocaleString()} expected</span>
            <span className="ml-auto"><VerdictText v={t.verdict} /></span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Alerts() {
  const { authFetch } = useAuth();
  const { data: clients } = useClients();
  const { data, error, mutate } = useAuthed<Alert[]>("/api/py/alerts");
  const { data: uploads } = useAuthed<Upload[]>("/api/py/uploads");
  const [f, setF] = useState({ campaign_id: "", kind: "cushion_below", threshold: 1, webhook_url: "" });
  const [err, setErr] = useState("");
  const inp = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  const brand = (cid: string) =>
    cid.startsWith("upload:") ? (uploads?.find((u) => `upload:${u.id}` === cid)?.name ?? "Deleted dataset") : (clients?.find((c) => c.campaign_id === cid)?.brand ?? cid);
  const own = f.campaign_id.startsWith("upload:");
  const noThreshold = f.kind === "pending_results" || f.kind === "plan_changed";
  return (
    <div className="space-y-4">
      <form
        className="flex flex-wrap items-end gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setErr("");
          try {
            await jsonOrThrow(await authFetch("/api/py/alerts", { method: "POST", body: JSON.stringify({ ...f, webhook_url: f.webhook_url || null, threshold: noThreshold ? null : f.threshold }) }));
            mutate();
          } catch (x) {
            setErr(String((x as Error).message));
          }
        }}
      >
        <select
          required
          className={inp}
          value={f.campaign_id}
          onChange={(e) => {
            const v = e.target.value;
            setF({ ...f, campaign_id: v, kind: v.startsWith("upload:") ? "plan_changed" : f.kind === "plan_changed" ? "cushion_below" : f.kind });
          }}
        >
          <option value="">Client…</option>
          {!!uploads?.length && (
            <optgroup label="Your datasets">
              {uploads.map((u) => <option key={u.id} value={`upload:${u.id}`}>{u.name}</option>)}
            </optgroup>
          )}
          <optgroup label="Demo clients">
            {clients?.map((c) => <option key={c.campaign_id} value={c.campaign_id}>{c.brand}</option>)}
          </optgroup>
        </select>
        <select className={inp} value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
          {own ? (
            <option value="plan_changed">New results change the approved plan</option>
          ) : (
            <>
              <option value="cushion_below">Guardrail cushion below (points)</option>
              <option value="held_back_above">Held-back money above ($)</option>
              <option value="pending_results">Results still pending</option>
            </>
          )}
        </select>
        {!noThreshold && <input type="number" step={0.1} className={`${inp} w-24`} value={f.threshold} onChange={(e) => setF({ ...f, threshold: Number(e.target.value) })} />}
        <input type="url" placeholder="Slack webhook URL (optional)" className={`${inp} min-w-64 flex-1`} value={f.webhook_url} onChange={(e) => setF({ ...f, webhook_url: e.target.value })} />
        <button className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff]">Add alert</button>
      </form>
      {own && <p className="text-xs text-zinc-500">Approve a plan on the dataset&apos;s page first. When a sync brings new results that would move money, this alert fires.</p>}
      {err && <p className="text-sm text-red-700">{err}</p>}
      {error ? <LoadError error={error} /> : !data ? <Loading /> : (
        <ul className="divide-y divide-zinc-100 text-sm">
          {data.map((a) => (
            <li key={a.id} className="flex flex-wrap items-center gap-3 py-2">
              <span className={a.firing ? "text-red-700" : "text-green-700"}>{a.firing ? "● firing" : "○ quiet"}</span>
              <b>{brand(a.campaign_id)}</b>
              <span className="text-zinc-600">{a.label}</span>
              {a.webhook_url && <span className="text-xs text-zinc-500">→ webhook</span>}
              <button className="ml-auto text-xs text-red-700 hover:underline" onClick={async () => { await authFetch(`/api/py/alerts/${a.id}`, { method: "DELETE" }); mutate(); }}>Remove</button>
              {a.firing && <p className="w-full text-xs text-zinc-500">{a.message}</p>}
            </li>
          ))}
          {!data.length && <li className="py-2 text-zinc-500">No alerts yet. Alerts are checked daily and post to Slack when they start firing.</li>}
        </ul>
      )}
    </div>
  );
}

function Connections() {
  const { authFetch, features } = useAuth();
  const { data, error, mutate } = useAuthed<Conn[]>("/api/py/connections");
  const [platform, setPlatform] = useState<Platform>(features && !features.connectors ? "simulated" : "meta");
  const [googleAuth, setGoogleAuth] = useState<"service_account" | "oauth">("service_account");
  const [account, setAccount] = useState("");
  const [creds, setCreds] = useState<Record<string, string>>({});
  const { data: uploads } = useAuthed<Upload[]>("/api/py/uploads");
  const [sync, setSync] = useState<{ id: string; since: string; until: string; brief: Brief; action: string; target: string; settle: number } | null>(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const inp = "w-full rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  const realOk = !features || features.connectors;
  const fields =
    platform === "meta"
      ? [["access_token", "Access token (ads_read)"]]
      : platform === "google_ads"
        ? googleAuth === "oauth"
          ? [["client_id", "OAuth client ID"], ["client_secret", "OAuth client secret"], ["refresh_token", "Refresh token"], ["login_customer_id", "Manager account ID (optional)"]]
          : [["login_customer_id", "Manager account ID (optional)"]]
        : [];
  return (
    <div className="space-y-5">
      <form
        className="grid gap-2 sm:grid-cols-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setErr("");
          try {
            await jsonOrThrow(await authFetch("/api/py/connections", { method: "POST", body: JSON.stringify({ platform, account_id: account, credentials: creds }) }));
            setCreds({});
            setAccount("");
            mutate();
          } catch (x) {
            setErr(String((x as Error).message));
          }
        }}
      >
        <select className={inp} value={platform} onChange={(e) => setPlatform(e.target.value as Platform)}>
          <option value="meta" disabled={!realOk}>Meta (Facebook and Instagram)</option>
          <option value="google_ads" disabled={!realOk}>Google Ads</option>
          <option value="simulated">Simulated feed (demo, no ad account)</option>
        </select>
        <input required className={inp} placeholder={platform === "meta" ? "Ad account ID (act_…)" : platform === "google_ads" ? "Customer ID (123-456-7890)" : "Any name, e.g. demo-shop"} value={account} onChange={(e) => setAccount(e.target.value)} />
        {platform === "google_ads" && (
          <select className={inp} value={googleAuth} onChange={(e) => { setGoogleAuth(e.target.value as "service_account" | "oauth"); setCreds({}); }}>
            <option value="service_account">Sign in with a service account key</option>
            <option value="oauth">Sign in with an OAuth refresh token</option>
          </select>
        )}
        {platform === "google_ads" && googleAuth === "service_account" && (
          <textarea rows={3} autoComplete="off" className={`${inp} font-mono text-xs sm:col-span-2`} placeholder="Paste the service account JSON key (add its email as a user on the Google Ads account)" value={creds.service_account_json ?? ""} onChange={(e) => setCreds({ ...creds, service_account_json: e.target.value })} />
        )}
        {fields.map(([k, label]) => (
          <input key={k} type="password" autoComplete="off" className={inp} placeholder={label} value={creds[k] ?? ""} onChange={(e) => setCreds({ ...creds, [k]: e.target.value })} />
        ))}
        <button className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff] sm:col-span-2">Connect account</button>
        {!realOk && <p className="text-xs text-amber-700 sm:col-span-2">Meta and Google Ads need SPENDGUARD_SECRET_KEY on the API so credentials can be stored encrypted. The simulated feed works without it.</p>}
        <p className="text-xs text-zinc-500 sm:col-span-2">Credentials are encrypted before they are stored and are never sent back to the browser. Guardrail metrics such as returns usually live outside ad platforms; add them with a CSV upload.</p>
      </form>
      {err && <p className="text-sm text-red-700">{err}</p>}
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      <ul className="divide-y divide-zinc-100 text-sm">
        {error && <li><LoadError error={error} /></li>}
        {data?.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 py-2">
            <b>{c.platform === "meta" ? "Meta" : c.platform === "google_ads" ? "Google Ads" : "Simulated"}</b> <span className="font-mono">{c.account_id}</span>
            <span className="text-zinc-500">{c.last_sync_at ? `synced ${when(c.last_sync_at)}` : "never synced"}</span>
            <button className="ml-auto text-xs text-brand hover:underline" onClick={() => setSync({ id: c.id, since: new Date(Date.now() - 30 * 864e5).toISOString().slice(0, 10), until: new Date().toISOString().slice(0, 10), brief: EMPTY_BRIEF, action: "offsite_conversion.fb_pixel_purchase", target: "", settle: 14 })}>Sync results</button>
            <button className="text-xs text-red-700 hover:underline" onClick={async () => { await authFetch(`/api/py/connections/${c.id}`, { method: "DELETE" }); mutate(); }}>Disconnect</button>
            {sync?.id === c.id && (
              <div className="w-full space-y-3 rounded-md bg-zinc-50 p-3">
                <div className="flex flex-wrap gap-2">
                  <label>From <input type="date" className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={sync.since} onChange={(e) => setSync({ ...sync, since: e.target.value })} /></label>
                  <label>To <input type="date" className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={sync.until} onChange={(e) => setSync({ ...sync, until: e.target.value })} /></label>
                  <label>Skip last <input type="number" min={0} max={90} className="w-14 rounded-md border border-zinc-300 bg-white px-2 py-1" value={sync.settle} onChange={(e) => setSync({ ...sync, settle: Number(e.target.value) })} /> days (still settling)</label>
                  <label>Save to{" "}
                    <select className="rounded-md border border-zinc-300 bg-white px-2 py-1" value={sync.target} onChange={(e) => setSync({ ...sync, target: e.target.value })}>
                      <option value="">a new dataset</option>
                      {uploads?.filter((u) => u.source === c.platform).map((u) => <option key={u.id} value={u.id}>refresh {u.name}</option>)}
                    </select>
                  </label>
                  {c.platform === "meta" && <label className="flex-1">Outcome action <input className="w-full rounded-md border border-zinc-300 bg-white px-2 py-1 font-mono text-xs" value={sync.action} onChange={(e) => setSync({ ...sync, action: e.target.value })} /></label>}
                </div>
                {!sync.target && <BriefForm value={sync.brief} onChange={(b) => setSync({ ...sync, brief: b })} hideDate />}
                <button
                  className="rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff]"
                  onClick={async () => {
                    setErr("");
                    setMsg("");
                    try {
                      const body = { since: sync.since, until: sync.until, outcome_action: sync.action, settle_days: sync.settle, ...(sync.target ? { upload_id: sync.target } : { brief: sync.brief }) };
                      const u = await jsonOrThrow<{ id: string; name: string; settled_until: string; skipped_settling_days: boolean }>(await authFetch(`/api/py/connections/${c.id}/sync`, { method: "POST", body: JSON.stringify(body) }));
                      setMsg(`${sync.target ? "Refreshed" : "Saved"} ${u.name} with results up to ${u.settled_until}${u.skipped_settling_days ? " (newer days are still settling)" : ""}. Open it under Datasets.`);
                      setSync(null);
                      mutate();
                    } catch (x) {
                      setErr(String((x as Error).message));
                    }
                  }}
                >
                  Pull results and plan
                </button>
              </div>
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

export default function AccountPage() {
  const { user, ready, signOut } = useAuth();
  const [tab, setTab] = useState<(typeof TABS)[number]>("History");
  if (!ready) return <Loading />;
  if (!user) return <div className="space-y-4"><h1 className="text-3xl font-semibold tracking-tight">Your account</h1><SignInCard why="Sign in to approve plans, keep a history, save your own client data, set alerts and connect ad accounts." /></div>;
  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="text-3xl font-semibold tracking-tight">Your account</h1>
        <span className="text-sm text-zinc-500">{user.email}</span>
        <span className="ml-auto"><WorkspaceSwitcher /></span>
        <button onClick={signOut} className=" rounded-md border border-zinc-300 px-3 py-1.5 text-sm hover:bg-zinc-50">Sign out</button>
      </div>
      <div className="flex gap-1 overflow-x-auto border-b border-zinc-200">
        {TABS.map((t) => (
          <button key={t} onClick={() => setTab(t)} className={`-mb-px whitespace-nowrap border-b-2 px-3 py-2 text-sm ${tab === t ? "border-brand font-medium" : "border-transparent text-zinc-500 hover:text-zinc-800"}`}>{t}</button>
        ))}
      </div>
      <Section title={tab}>
        {tab === "History" && <History />}
        {tab === "Datasets" && <Datasets />}
        {tab === "Track record" && <TrackRecord />}
        {tab === "Alerts" && <Alerts />}
        {tab === "Connections" && <Connections />}
        {tab === "Team" && <Team />}
      </Section>
    </div>
  );
}
