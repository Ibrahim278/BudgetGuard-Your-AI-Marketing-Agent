"use client";
import Link from "next/link";
import { useState, useSyncExternalStore } from "react";

const noop = () => () => {};
import { useAuth, useProviders, type Provider } from "@/lib/auth";

const PROVIDER_NAMES: Record<Provider, string> = { google: "Google", github: "GitHub" };

export function AccountButton() {
  const { user, ready } = useAuth();
  // Hydration uses the server snapshot (false), so the server and first client render match.
  const hydrated = useSyncExternalStore(noop, () => true, () => false);
  if (!hydrated || !ready) return null;
  return (
    <Link href="/account" className="block max-w-[9rem] truncate rounded-md border border-zinc-300 px-2.5 py-1 text-xs font-medium hover:bg-zinc-50 sm:max-w-[16rem]">
      {user ? (user.email ?? "Account") : "Sign in"}
    </Link>
  );
}

export function SignInCard({ why }: { why?: string }) {
  const { features, signInWithEmail, signInWith } = useAuth();
  const providers = useProviders();
  const [email, setEmail] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  if (features && !features.accounts)
    return (
      <div className="card text-sm text-zinc-600">
        Accounts are not switched on for this deployment yet. The owner adds Supabase keys to enable sign-in, reviews, uploads and alerts.
      </div>
    );
  return (
    <div className="card max-w-md space-y-3">
      <h2 className="text-base font-semibold">Sign in</h2>
      {why && <p className="text-sm text-zinc-600">{why}</p>}
      <form
        className="flex gap-2"
        onSubmit={async (e) => {
          e.preventDefault();
          setErr("");
          try {
            setMsg(await signInWithEmail(email));
          } catch (x) {
            setErr(String((x as Error).message));
          }
        }}
      >
        <input type="email" required value={email} onChange={(e) => setEmail(e.target.value)} placeholder="you@agency.com" className="min-w-0 flex-1 rounded-md border border-zinc-300 bg-white px-2 py-1.5 text-sm" />
        <button className="shrink-0 whitespace-nowrap rounded-md bg-brand px-3 py-1.5 text-sm font-medium text-[#fff]">Email me a link</button>
      </form>
      {features?.auth_provider === "supabase" && providers.map((p) => (
        <button key={p} onClick={() => signInWith(p).catch((x) => setErr(String(x.message)))} className="w-full rounded-md border border-zinc-300 px-3 py-1.5 text-sm font-medium hover:bg-zinc-50">
          Continue with {PROVIDER_NAMES[p]}
        </button>
      ))}
      {features?.auth_provider === "dev" && <p className="text-xs text-amber-700">Local development mode: any email signs you in, no link is sent.</p>}
      {msg && <p className="text-sm text-green-700">{msg}</p>}
      {err && <p className="text-sm text-red-700">{err}</p>}
    </div>
  );
}
