"use client";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { jsonOrThrow, useAuth } from "@/lib/auth";
import { SignInCard } from "@/components/SignIn";
import { Loading, Section } from "@/components/ui";

export default function JoinView() {
  const token = useSearchParams().get("token") ?? "";
  const { user, ready, authFetch, setWorkspace } = useAuth();
  const router = useRouter();
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);
  if (!ready) return <Loading />;
  if (!token) return <p className="text-sm text-zinc-600">This invite link is missing its code. Ask for a new link.</p>;
  if (!user) return <div className="space-y-4"><h1 className="text-3xl font-semibold tracking-tight">Join a workspace</h1><SignInCard why="Sign in, then come back to this link to join your team's workspace." /></div>;
  return (
    <div className="mx-auto max-w-lg space-y-4">
      <h1 className="text-3xl font-semibold tracking-tight">Join a workspace</h1>
      <Section title="You have been invited">
        <p className="text-sm text-zinc-600">Joining shares this team&apos;s clients, approvals, datasets and alerts with you. You are signed in as {user.email}.</p>
        <button
          disabled={busy}
          className="mt-3 rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff] disabled:opacity-50"
          onClick={async () => {
            setBusy(true);
            setErr("");
            try {
              const r = await jsonOrThrow<{ workspace_id: string }>(await authFetch("/api/py/invites/accept", { method: "POST", body: JSON.stringify({ token }) }));
              setWorkspace(r.workspace_id);
              router.push("/account");
            } catch (x) {
              setErr(String((x as Error).message));
              setBusy(false);
            }
          }}
        >
          Join workspace
        </button>
        {err && <p className="mt-2 text-sm text-red-700">{err} <Link href="/account" className="text-brand hover:underline">Go to your account</Link></p>}
      </Section>
    </div>
  );
}
