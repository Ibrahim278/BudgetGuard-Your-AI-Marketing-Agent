"use client";
import { useEffect, useState } from "react";
import { jsonOrThrow, useAuth, useAuthed } from "@/lib/auth";
import { LoadError, Loading } from "@/components/ui";

export type Workspace = { id: string; name: string; role: "owner" | "admin" | "member"; personal: boolean };
type WorkspaceList = { current: string; header_valid: boolean; workspaces: Workspace[] };
type Members = {
  members: { user_id: string; email: string; role: string; joined_at: string }[];
  invites?: { id: string; email: string | null; role: string; expires_at: string }[];
};

/** Current workspace plus a switcher. Clears a stale saved choice (left or removed workspace). */
export function useWorkspaces() {
  const { workspace, setWorkspace } = useAuth();
  const res = useAuthed<WorkspaceList>("/api/py/workspaces");
  useEffect(() => {
    if (workspace && res.data && !res.data.header_valid) setWorkspace(null);
  }, [workspace, res.data, setWorkspace]);
  const current = res.data?.workspaces.find((w) => w.id === res.data?.current);
  return { ...res, current };
}

export function WorkspaceSwitcher() {
  const { setWorkspace } = useAuth();
  const { data, current } = useWorkspaces();
  if (!data || data.workspaces.length < 2) return current ? <span className="text-sm text-zinc-500">{current.name}</span> : null;
  return (
    <select
      aria-label="Workspace"
      className="rounded-md border border-zinc-300 bg-white px-2 py-1 text-sm"
      value={data.current}
      onChange={(e) => setWorkspace(e.target.value)}
    >
      {data.workspaces.map((w) => (
        <option key={w.id} value={w.id}>
          {w.name}
          {w.personal ? " (personal)" : ""}
        </option>
      ))}
    </select>
  );
}

const when = (iso: string) => new Date(iso).toLocaleDateString(undefined, { dateStyle: "medium" });

export function Team() {
  const { user, authFetch, setWorkspace } = useAuth();
  const ws = useWorkspaces();
  const members = useAuthed<Members>("/api/py/workspace/members");
  const [newName, setNewName] = useState("");
  const [invite, setInvite] = useState({ email: "", role: "member" });
  const [link, setLink] = useState("");
  const [err, setErr] = useState("");
  const inp = "rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm";
  if (ws.error || members.error) return <LoadError error={ws.error ?? members.error} />;
  if (!ws.current || !members.data) return <Loading />;
  const admin = ws.current.role !== "member";
  const run = async (fn: () => Promise<unknown>) => {
    setErr("");
    try {
      await fn();
    } catch (x) {
      setErr(String((x as Error).message));
    }
  };

  return (
    <div className="space-y-6 text-sm">
      <div>
        <p>
          You are working in <b>{ws.current.name}</b> as {ws.current.role === "owner" ? "the owner" : `a ${ws.current.role}`}. Approvals, comments,
          datasets, alerts and connections made here are shared with everyone in it.
        </p>
      </div>

      <div>
        <h3 className="mb-2 font-medium">Members</h3>
        <ul className="divide-y divide-zinc-100">
          {members.data.members.map((m) => (
            <li key={m.user_id} className="flex flex-wrap items-center gap-3 py-2">
              <span>{m.email}</span>
              {admin && m.role !== "owner" && m.user_id !== user?.id ? (
                <select
                  className="rounded-md border border-zinc-300 bg-white px-1 py-0.5 text-xs"
                  value={m.role}
                  onChange={(e) =>
                    run(async () => {
                      await jsonOrThrow(await authFetch(`/api/py/workspace/members/${encodeURIComponent(m.user_id)}`, { method: "PATCH", body: JSON.stringify({ role: e.target.value }) }));
                      members.mutate();
                    })
                  }
                >
                  <option value="member">member</option>
                  <option value="admin">admin</option>
                </select>
              ) : (
                <span className="text-xs text-zinc-500">{m.role}</span>
              )}
              <span className="ml-auto text-xs text-zinc-500">joined {when(m.joined_at)}</span>
              {m.role !== "owner" && (admin || m.user_id === user?.id) && (
                <button
                  className="text-xs text-red-700 hover:underline"
                  onClick={() =>
                    run(async () => {
                      await jsonOrThrow(await authFetch(`/api/py/workspace/members/${encodeURIComponent(m.user_id)}`, { method: "DELETE" }));
                      if (m.user_id === user?.id) setWorkspace(null);
                      members.mutate();
                      ws.mutate();
                    })
                  }
                >
                  {m.user_id === user?.id ? "Leave" : "Remove"}
                </button>
              )}
            </li>
          ))}
        </ul>
      </div>

      {admin && (
        <div>
          <h3 className="mb-2 font-medium">Invite a teammate</h3>
          <form
            className="flex flex-wrap items-end gap-2"
            onSubmit={(e) => {
              e.preventDefault();
              run(async () => {
                const r = await jsonOrThrow<{ token: string }>(
                  await authFetch("/api/py/workspace/invites", { method: "POST", body: JSON.stringify({ role: invite.role, email: invite.email || null }) }),
                );
                setLink(`${location.origin}/join?token=${r.token}`);
                setInvite({ email: "", role: "member" });
                members.mutate();
              });
            }}
          >
            <input type="email" placeholder="Their email (optional: locks the link to it)" className={`${inp} min-w-72 flex-1`} value={invite.email} onChange={(e) => setInvite({ ...invite, email: e.target.value })} />
            <select className={inp} value={invite.role} onChange={(e) => setInvite({ ...invite, role: e.target.value })}>
              <option value="member">Member</option>
              <option value="admin">Admin (can invite)</option>
            </select>
            <button className="rounded-md bg-brand px-3 py-1.5 font-medium text-[#fff]">Create invite link</button>
          </form>
          {link && (
            <div className="mt-2 rounded-md bg-zinc-50 p-3">
              <p className="text-xs text-zinc-600">Send this link. It works once, for 7 days, and is not shown again.</p>
              <div className="mt-1 flex gap-2">
                <input readOnly value={link} className={`${inp} flex-1 font-mono text-xs`} onFocus={(e) => e.target.select()} />
                <button type="button" className="rounded-md border border-zinc-300 px-2 text-xs" onClick={() => navigator.clipboard?.writeText(link)}>Copy</button>
              </div>
            </div>
          )}
          {!!members.data.invites?.length && (
            <ul className="mt-3 divide-y divide-zinc-100">
              {members.data.invites.map((i) => (
                <li key={i.id} className="flex items-center gap-3 py-1.5 text-xs text-zinc-600">
                  Pending {i.role} invite{i.email ? ` for ${i.email}` : ""}, expires {when(i.expires_at)}
                  <button
                    className="ml-auto text-red-700 hover:underline"
                    onClick={() =>
                      run(async () => {
                        await authFetch(`/api/py/workspace/invites/${i.id}`, { method: "DELETE" });
                        members.mutate();
                      })
                    }
                  >
                    Revoke
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      <div>
        <h3 className="mb-2 font-medium">New workspace</h3>
        <form
          className="flex flex-wrap gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              const w = await jsonOrThrow<Workspace>(await authFetch("/api/py/workspaces", { method: "POST", body: JSON.stringify({ name: newName }) }));
              setNewName("");
              setWorkspace(w.id);
              ws.mutate();
            });
          }}
        >
          <input required maxLength={120} placeholder="Agency or team name" className={`${inp} min-w-64`} value={newName} onChange={(e) => setNewName(e.target.value)} />
          <button className="rounded-md border border-zinc-300 px-3 py-1.5 hover:bg-zinc-50">Create and switch</button>
        </form>
      </div>
      {err && <p className="text-red-700">{err}</p>}
    </div>
  );
}
