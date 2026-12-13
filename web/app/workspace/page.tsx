"use client";
import Link from "next/link";
import { useState } from "react";
import { useSWRConfig } from "swr";
import { money, send, useMe, usePrivate, when, type Connection, type OwnClient } from "@/lib/api";
import { ActionError, Badge, Loading, Section, SignInPrompt, useAction } from "@/components/ui";

const OBJECTIVES = { cost_per_outcome: "Lower the cost per outcome", max_confirmed_outcomes: "Get the most outcomes", net_value: "Get the most net value" };
const PROVIDERS = { meta: "Meta", google: "Google Ads", simulated: "Simulated data" };
const full = "sm:col-span-2";

/** Anything that changes client data also changes plans, the review and alerts. */
function useRefresh() {
  const { mutate } = useSWRConfig();
  return () => mutate(() => true);
}

function ClientForm({ client, onDone }: { client?: OwnClient; onDone: () => void }) {
  const s = client?.settings;
  const refresh = useRefresh();
  const [objective, setObjective] = useState(s?.objective ?? "cost_per_outcome");
  const { busy, error, run } = useAction();
  return (
    <form
      className="grid gap-3 text-sm sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        const f = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
        const body: Record<string, unknown> = { ...f };
        for (const k of ["as_of", "decision_deadline", "outcome_value_usd"]) body[k] = f[k] || null;
        const ok = await run(() => send(client ? "PUT" : "POST", client ? `workspace/clients/${client.id}` : "workspace/clients", body));
        if (ok) {
          await refresh();
          onDone();
        }
      }}
    >
      <label>Client name<input className="field" name="brand" required maxLength={80} defaultValue={s?.brand} /></label>
      <label>Campaign goal<input className="field" name="goal" maxLength={160} defaultValue={s?.goal} placeholder="Sell more spring gifts" /></label>
      <label>Budget (USD)<input className="field" name="budget_usd" type="number" min="1" step="0.01" required defaultValue={s?.budget_usd} /></label>
      <label>
        What should improve
        <select className="field" name="objective" value={objective} onChange={(e) => setObjective(e.target.value)}>
          {Object.entries(OBJECTIVES).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      <label>Outcome you count<input className="field" name="outcome" required maxLength={80} defaultValue={s?.outcome} placeholder="fulfilled order" /></label>
      <label>
        Value of one outcome (USD)
        <input className="field" name="outcome_value_usd" type="number" min="0.01" step="0.01" required={objective === "net_value"} defaultValue={s?.outcome_value_usd ?? ""} placeholder={objective === "net_value" ? "" : "Only needed for net value"} />
      </label>
      <label>Metric to protect<input className="field" name="limit_metric" required maxLength={80} defaultValue={s?.limit_metric} placeholder="return rate" /></label>
      <div className="grid grid-cols-2 gap-2">
        <label>
          Keep it
          <select className="field" name="limit_operator" defaultValue={s?.limit_operator ?? "<="}>
            <option value="<=">at or below</option>
            <option value=">=">at or above</option>
          </select>
        </label>
        <label>Limit (%)<input className="field" name="limit_pct" type="number" min="0" max="100" step="0.01" required defaultValue={s?.limit_pct} /></label>
      </div>
      <label>Use evidence up to<input className="field" name="as_of" type="date" defaultValue={s?.as_of ?? ""} /><span className="text-xs text-zinc-500">Blank means today</span></label>
      <label>Decide by<input className="field" name="decision_deadline" type="date" defaultValue={s?.decision_deadline ?? ""} /></label>
      <label className={full}>Question for the agent<textarea className="field" name="question" rows={2} maxLength={2000} defaultValue={s?.question} placeholder="Optional. For example: which ads should get the next $500?" /></label>
      <div className={`${full} space-y-3`}>
        <ActionError error={error} />
        <div className="flex gap-2">
          <button className="btn-primary" disabled={busy}>{client ? "Save" : "Add client"}</button>
          <button type="button" className="btn" onClick={onDone}>Cancel</button>
        </div>
      </div>
    </form>
  );
}

type Imported = { added: number; updated: number; results_arrived: number };

function Import({ client }: { client: OwnClient }) {
  const refresh = useRefresh();
  const { busy, error, run } = useAction();
  const [replace, setReplace] = useState(false);
  const [done, setDone] = useState<Imported | null>(null);
  return (
    <div className="space-y-2 rounded-md bg-zinc-50 p-3 text-sm">
      <div className="flex flex-wrap items-center gap-3">
        <label>
          <span className="mr-2">Upload results (CSV)</span>
          <input
            type="file"
            accept=".csv,text/csv"
            disabled={busy}
            onChange={async (e) => {
              const input = e.currentTarget;
              const file = input.files?.[0];
              if (!file) return;
              setDone(null);
              await run(async () => {
                setDone(await send<Imported>("POST", `workspace/clients/${client.id}/import`, { csv: await file.text(), replace }));
                await refresh();
              });
              input.value = ""; // lets the same file be chosen again
            }}
          />
        </label>
        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={replace} onChange={(e) => setReplace(e.target.checked)} />
          Replace existing rows
        </label>
        <a href="/api/py/workspace/template.csv" className="text-brand hover:underline">Download the template</a>
      </div>
      <p className="text-xs text-zinc-500">
        Each row is one ad in one market. Leave a result blank while it&apos;s pending, then upload just the ad, market and new numbers when it arrives.
      </p>
      <ActionError error={error} />
      {done && <p role="status">{done.added} rows added, {done.updated} updated{done.results_arrived > 0 && `, ${done.results_arrived} pending results filled in`}.</p>}
    </div>
  );
}

function Clients({ clients, isOwner }: { clients: OwnClient[]; isOwner: boolean }) {
  const refresh = useRefresh();
  const [form, setForm] = useState<"new" | number | null>(null);
  const [confirming, setConfirming] = useState<number | null>(null);
  const { busy, error, run } = useAction();
  return (
    <Section title="Clients" aside={form !== "new" && <button className="btn-primary" onClick={() => setForm("new")}>Add client</button>}>
      {form === "new" && <ClientForm onDone={() => setForm(null)} />}
      {!clients.length && form !== "new" && <p className="text-sm text-zinc-600">Add a client, then upload its ad results to get a plan.</p>}
      <ActionError error={error} />
      <ul className="divide-y divide-zinc-100">
        {clients.map((c) => (
          <li key={c.id} className="space-y-3 py-4">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
              <div className="min-w-48 flex-1">
                <b>{c.settings.brand}</b>
                <div className="text-xs text-zinc-500">
                  {money(c.settings.budget_usd, 2)} budget · {c.row_count} rows{c.pending > 0 && ` · ${c.pending} waiting for results`} · updated {when(c.updated_at)}
                </div>
              </div>
              {c.row_count > 0 && <Link className="btn" href={`/cases/${c.campaign_id}`}>View plan</Link>}
              <button className="btn" onClick={() => setForm(form === c.id ? null : c.id)}>Edit</button>
              {isOwner && (confirming === c.id ? (
                <>
                  <button className="btn text-red-700" disabled={busy} onClick={() => run(async () => { await send("DELETE", `workspace/clients/${c.id}`); setConfirming(null); await refresh(); })}>
                    Delete its data for good
                  </button>
                  <button className="btn" onClick={() => setConfirming(null)}>Keep</button>
                </>
              ) : <button className="btn" onClick={() => setConfirming(c.id)}>Delete</button>)}
            </div>
            {form === c.id && <ClientForm client={c} onDone={() => setForm(null)} />}
            <Import client={c} />
          </li>
        ))}
      </ul>
    </Section>
  );
}

function ConnectionForm({ clients, onDone }: { clients: OwnClient[]; onDone: () => void }) {
  const refresh = useRefresh();
  const [provider, setProvider] = useState<keyof typeof PROVIDERS>("simulated");
  const { busy, error, run } = useAction();
  return (
    <form
      className="grid gap-3 text-sm sm:grid-cols-2"
      onSubmit={async (e) => {
        e.preventDefault();
        const { client_id, secret, ...config } = Object.fromEntries(new FormData(e.currentTarget)) as Record<string, string>;
        const ok = await run(() => send("POST", "connections", { client_id: Number(client_id), provider, config, secret: secret ?? "" }));
        if (ok) {
          await refresh();
          onDone();
        }
      }}
    >
      <label>Client<select className="field" name="client_id" required>{clients.map((c) => <option key={c.id} value={c.id}>{c.settings.brand}</option>)}</select></label>
      <label>
        Ad platform
        <select className="field" value={provider} onChange={(e) => setProvider(e.target.value as keyof typeof PROVIDERS)}>
          {Object.entries(PROVIDERS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}
        </select>
      </label>
      <label>Days of results to use<input className="field" name="window_days" type="number" min="1" max="90" defaultValue={30} /></label>
      <label>Days to let results settle<input className="field" name="settle_days" type="number" min="0" max="60" defaultValue={7} /></label>
      {provider === "simulated" && <p className={`${full} text-zinc-600`}>Made-up numbers for trying the workflow without an ad account.</p>}
      {provider === "meta" && (
        <>
          <label>Ad account ID<input className="field" name="account_id" required placeholder="act_123456789" /></label>
          <label>Action to count<input className="field" name="action_type" required defaultValue="purchase" /></label>
          <label className={full}>
            Access token
            <input className="field" name="secret" type="password" required autoComplete="off" />
            <span className="text-xs text-zinc-500">Use a system user token with only the ads_read permission.</span>
          </label>
        </>
      )}
      {provider === "google" && (
        <>
          <label>Customer ID<input className="field" name="account_id" required placeholder="123-456-7890" /></label>
          <label>Manager account ID<input className="field" name="manager_id" placeholder="Only if you use one" /></label>
          <label className={full}>
            Service account key (JSON)
            <textarea className="field font-mono" name="secret" rows={4} required autoComplete="off" spellCheck={false} />
            <span className="text-xs text-zinc-500">Give the service account read-only access to the Google Ads account. Campaigns are used as markets, because Google doesn&apos;t report countries per ad.</span>
          </label>
        </>
      )}
      <div className={`${full} space-y-3`}>
        <ActionError error={error} />
        <div className="flex gap-2">
          <button className="btn-primary" disabled={busy}>{busy ? "Connecting…" : "Connect and sync"}</button>
          <button type="button" className="btn" onClick={onDone}>Cancel</button>
        </div>
      </div>
    </form>
  );
}

function Connections({ clients, isOwner }: { clients: OwnClient[]; isOwner: boolean }) {
  const { data } = usePrivate<Connection[]>("connections", true);
  const refresh = useRefresh();
  const [adding, setAdding] = useState(false);
  const { busy, error, run } = useAction();
  return (
    <Section title="Ad platform connections" aside={isOwner && !adding && clients.length > 0 && <button className="btn" onClick={() => setAdding(true)}>Connect</button>}>
      <p className="mb-3 text-sm text-zinc-600">
        Read-only: SpendGuard pulls results and never changes your campaigns. Platforms don&apos;t report things like returns, so upload the metric you protect by CSV.
      </p>
      {adding && <ConnectionForm clients={clients} onDone={() => setAdding(false)} />}
      <ActionError error={error} />
      {data && !data.length && !adding && <p className="text-sm text-zinc-500">{clients.length ? "No connections yet." : "Add a client first."}</p>}
      <ul className="divide-y divide-zinc-100">
        {data?.map((c) => (
          <li key={c.id} className="flex flex-wrap items-center gap-3 py-3 text-sm">
            <div className="min-w-48 flex-1">
              <b>{PROVIDERS[c.provider]}</b> for {clients.find((x) => x.id === c.client_id)?.settings.brand}
              <div className="text-xs text-zinc-500">Last sync {when(c.last_sync_at)}. {c.last_result}</div>
            </div>
            <Badge status={c.last_ok ? "PASS" : "FAIL"} label={c.last_ok ? "synced" : "sync failed"} />
            <button className="btn" disabled={busy} onClick={() => run(async () => { await send("POST", `connections/${c.id}/sync`); await refresh(); })}>Sync now</button>
            {isOwner && <button className="btn" disabled={busy} onClick={() => run(async () => { await send("DELETE", `connections/${c.id}`); await refresh(); })}>Disconnect</button>}
          </li>
        ))}
      </ul>
    </Section>
  );
}

function Team({ isOwner }: { isOwner: boolean }) {
  const { data } = usePrivate<{ id: number; name: string; email: string; role: string }[]>("team", true);
  const [role, setRole] = useState("member");
  const [link, setLink] = useState("");
  const { busy, error, run } = useAction();
  return (
    <Section title="Team">
      <ul className="space-y-1 text-sm">{data?.map((u) => <li key={u.id}><b>{u.name}</b> <span className="text-zinc-500">{u.email} · {u.role}</span></li>)}</ul>
      {isOwner && (
        <div className="mt-4 space-y-2 text-sm">
          <div className="flex flex-wrap items-end gap-2">
            <label>
              Invite as
              <select className="field" value={role} onChange={(e) => setRole(e.target.value)}>
                <option value="member">Member: can plan and comment</option>
                <option value="owner">Owner: can also approve and connect accounts</option>
              </select>
            </label>
            <button className="btn" disabled={busy} onClick={() => run(async () => {
              const r = await send<{ path: string }>("POST", "team/invite", { role });
              setLink(window.location.origin + r.path);
            })}>Create invite link</button>
          </div>
          <ActionError error={error} />
          {link && <label className="block">Send this to one person. It works once and expires in 7 days.<input className="field font-mono text-xs" readOnly value={link} onFocus={(e) => e.currentTarget.select()} /></label>}
        </div>
      )}
    </Section>
  );
}

export default function WorkspacePage() {
  const { data: me } = useMe();
  const clients = usePrivate<OwnClient[]>("workspace/clients", !!me?.user);
  if (me && !me.user) return <Section title="Workspace"><SignInPrompt what="add your own clients" /></Section>;
  if (!me || !clients.data) return <Loading />;
  const isOwner = me.user?.role === "owner";
  return (
    <div className="space-y-6">
      <h1 className="text-3xl font-semibold tracking-tight">{me.workspace}</h1>
      <Clients clients={clients.data} isOwner={isOwner} />
      <Connections clients={clients.data} isOwner={isOwner} />
      <Team isOwner={isOwner} />
    </div>
  );
}
