"use client";
import { createClient, type Session, type SupabaseClient } from "@supabase/supabase-js";
import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import useSWR from "swr";
import { fetcher } from "@/lib/api";

const URL_ = process.env.NEXT_PUBLIC_SUPABASE_URL;
const KEY = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY ?? process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY;
export const supabase: SupabaseClient | null = URL_ && KEY ? createClient(URL_, KEY) : null;

export type Provider = "google" | "github";
/** Which OAuth buttons to show: the providers switched on in Supabase, so a button never leads to an error page. */
export function useProviders(): Provider[] {
  const { data } = useSWR<{ external?: Partial<Record<Provider, boolean>> }>(
    URL_ && KEY ? `${URL_}/auth/v1/settings` : null,
    async (u: string) => {
      const r = await fetch(u, { headers: { apikey: KEY! } });
      if (!r.ok) throw new Error(`${r.status}`);
      return r.json();
    },
    { revalidateOnFocus: false },
  );
  return (["google", "github"] as const).filter((p) => data?.external?.[p]);
}

export type Features = { accounts: boolean; auth_provider: "supabase" | "dev" | null; connectors: boolean; database: string };
type User = { id: string; email: string | null };

type AuthCtx = {
  user: User | null;
  ready: boolean;
  features?: Features;
  signInWithEmail: (email: string) => Promise<string>;
  signInWith: (provider: Provider) => Promise<void>;
  signOut: () => Promise<void>;
  /** Workspace the app acts in (null = the user's default, their personal workspace). */
  workspace: string | null;
  setWorkspace: (id: string | null) => void;
  authFetch: (url: string, init?: RequestInit) => Promise<Response>;
};

const Ctx = createContext<AuthCtx | null>(null);
const DEV_KEY = "spendguard-dev-user";
const WS_KEY = "spendguard-workspace";

export function AuthProvider({ children }: { children: ReactNode }) {
  const { data: features } = useSWR<Features>("/api/py/features", fetcher);
  const [session, setSession] = useState<Session | null>(null);
  const [devUser, setDevUser] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [workspace, setWs] = useState<string | null>(null);

  useEffect(() => {
    queueMicrotask(() => setWs(localStorage.getItem(WS_KEY)));
    let unsub = () => {};
    if (supabase) {
      supabase.auth.getSession().then(({ data }) => {
        setSession(data.session);
        setReady(true);
      });
      const { data } = supabase.auth.onAuthStateChange((_e, s) => setSession(s));
      unsub = () => data.subscription.unsubscribe();
    } else {
      queueMicrotask(() => {
        setDevUser(localStorage.getItem(DEV_KEY));
        setReady(true);
      });
    }
    return () => unsub();
  }, []);

  const user = useMemo<User | null>(
    () =>
      session?.user
        ? { id: session.user.id, email: session.user.email ?? null }
        : devUser
          ? { id: `dev:${devUser}`, email: devUser }
          : null,
    [session, devUser],
  );

  const authFetch = useCallback(
    (url: string, init: RequestInit = {}) => {
      const headers = new Headers(init.headers);
      if (session?.access_token) headers.set("Authorization", `Bearer ${session.access_token}`);
      else if (devUser) headers.set("X-Dev-User", devUser);
      if (workspace) headers.set("X-Workspace", workspace);
      if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      return fetch(url, { ...init, headers });
    },
    [session, devUser, workspace],
  );

  const setWorkspace = useCallback((id: string | null) => {
    if (id) localStorage.setItem(WS_KEY, id);
    else localStorage.removeItem(WS_KEY);
    setWs(id);
  }, []);

  const value = useMemo<AuthCtx>(
    () => ({
      user,
      ready,
      features,
      authFetch,
      workspace,
      setWorkspace,
      signInWithEmail: async (email) => {
        if (supabase) {
          const { error } = await supabase.auth.signInWithOtp({ email, options: { emailRedirectTo: `${location.origin}/account` } });
          if (error) throw error;
          return "Check your inbox for a sign-in link.";
        }
        if (features?.auth_provider === "dev") {
          localStorage.setItem(DEV_KEY, email);
          setDevUser(email);
          return "Signed in (local development mode).";
        }
        throw new Error("Sign-in is not configured on this deployment.");
      },
      signInWith: async (provider) => {
        if (!supabase) throw new Error("Sign-in is not configured on this deployment.");
        // Google otherwise signs straight into the last-used account; always offer the account picker.
        const queryParams = provider === "google" ? { prompt: "select_account" } : undefined;
        const { error } = await supabase.auth.signInWithOAuth({ provider, options: { redirectTo: `${location.origin}/account`, queryParams } });
        if (error) throw error;
      },
      signOut: async () => {
        if (supabase) await supabase.auth.signOut();
        localStorage.removeItem(DEV_KEY);
        localStorage.removeItem(WS_KEY);
        setDevUser(null);
        setWs(null);
      },
    }),
    [user, ready, features, authFetch, workspace, setWorkspace],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useAuth() {
  const c = useContext(Ctx);
  if (!c) throw new Error("useAuth outside AuthProvider");
  return c;
}

/** SWR with the user's token; null key while signed out. */
export function useAuthed<T>(url: string | null) {
  const { user, authFetch, workspace } = useAuth();
  return useSWR<T>(user && url ? [url, user.id, workspace] : null, async () => {
    const r = await authFetch(url!);
    if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? `${r.status}`);
    return r.json();
  });
}

export async function jsonOrThrow<T>(r: Response): Promise<T> {
  if (!r.ok) throw new Error((await r.json().catch(() => null))?.detail ?? `${r.status}`);
  return r.json();
}
