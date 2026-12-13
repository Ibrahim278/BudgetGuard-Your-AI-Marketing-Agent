"use client";
import { useRouter } from "next/navigation";
import { useState, useSyncExternalStore } from "react";
import { useSWRConfig } from "swr";
import { send } from "@/lib/api";
import { ActionError, useAction } from "@/components/ui";

// the invite sits after the #, so it never reaches server logs
const subscribe = (f: () => void) => {
  window.addEventListener("hashchange", f);
  return () => window.removeEventListener("hashchange", f);
};
const readInvite = () => new URLSearchParams(window.location.hash.slice(1)).get("invite");

export default function SignInPage() {
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const invite = useSyncExternalStore(subscribe, readInvite, () => null);
  const [choice, setChoice] = useState<"in" | "up" | null>(null);
  const mode = choice ?? (invite ? "up" : "in");
  const { busy, error, run } = useAction();
  return (
    <div className="mx-auto max-w-sm">
      <form
        className="card space-y-4"
        onSubmit={async (e) => {
          e.preventDefault();
          const f = Object.fromEntries(new FormData(e.currentTarget));
          const ok = await run(() => send("POST", mode === "in" ? "auth/signin" : "auth/signup", mode === "up" && invite ? { ...f, invite } : f));
          if (ok) {
            await mutate(() => true, undefined, { revalidate: true });
            router.push(mode === "up" ? "/workspace" : "/review");
          }
        }}
      >
        <h1 className="text-xl font-semibold">{mode === "in" ? "Sign in" : invite ? "Join the workspace" : "Create a workspace"}</h1>
        {mode === "up" && (
          <label className="block text-sm">Your name<input className="field" name="name" required maxLength={120} autoComplete="name" /></label>
        )}
        {mode === "up" && !invite && (
          <label className="block text-sm">Agency or team name<input className="field" name="workspace" maxLength={120} autoComplete="organization" /></label>
        )}
        <label className="block text-sm">Email<input className="field" name="email" type="email" required autoComplete="email" /></label>
        <label className="block text-sm">
          Password
          <input className="field" name="password" type="password" required minLength={mode === "up" ? 10 : undefined} autoComplete={mode === "up" ? "new-password" : "current-password"} />
          {mode === "up" && <span className="text-xs text-zinc-500">At least 10 characters</span>}
        </label>
        <ActionError error={error} />
        <button className="btn-primary w-full" disabled={busy}>{busy ? "One moment…" : mode === "in" ? "Sign in" : "Create account"}</button>
        <button type="button" className="text-sm text-brand hover:underline" onClick={() => setChoice(mode === "in" ? "up" : "in")}>
          {mode === "in" ? "Create an account" : "I already have an account"}
        </button>
      </form>
    </div>
  );
}
