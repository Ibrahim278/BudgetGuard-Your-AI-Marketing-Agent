"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useSWRConfig } from "swr";
import { send, useMe } from "@/lib/api";

const LINKS = [
  ["/review", "Budget review"],
  ["/#clients", "Clients"],
  ["/evaluation", "Evaluation"],
];
const PRIVATE = [
  ["/workspace", "Workspace"],
  ["/history", "History"],
];

export function Nav() {
  const path = usePathname();
  const router = useRouter();
  const { mutate } = useSWRConfig();
  const { data: me } = useMe();
  const link = (href: string, label: string) => (
    <Link
      key={href}
      href={href}
      aria-current={path === href ? "page" : undefined}
      className={`whitespace-nowrap hover:text-zinc-900 ${path === href ? "font-medium text-zinc-900" : "text-zinc-600"}`}
    >
      {label}
    </Link>
  );
  return (
    <header className="sticky top-0 z-20 border-b border-zinc-200 bg-white/85 backdrop-blur">
      <nav className="mx-auto flex min-h-14 max-w-6xl flex-wrap items-center gap-x-5 gap-y-2 px-4 py-2 text-sm">
        <Link href="/" className="flex items-center gap-2 font-semibold">
          <span className="grid h-7 w-7 place-items-center rounded-md bg-brand text-white">$</span>
          SpendGuard
        </Link>
        {LINKS.map(([h, l]) => link(h, l))}
        {me?.user && PRIVATE.map(([h, l]) => link(h, l))}
        <span className="ml-auto flex items-center gap-4">
          {me?.user ? (
            <>
              <Link href="/alerts" className="text-zinc-600 hover:text-zinc-900">
                Alerts
                {!!me.unread_alerts && (
                  <span className="ml-1 rounded-full bg-brand px-1.5 py-0.5 text-xs font-medium text-white">
                    {me.unread_alerts}<span className="sr-only"> unread</span>
                  </span>
                )}
              </Link>
              <button
                title={me.user.email}
                className="text-zinc-600 hover:text-zinc-900"
                onClick={async () => {
                  await send("POST", "auth/signout");
                  // drop everything the last person loaded
                  await mutate(() => true, undefined, { revalidate: true });
                  router.push("/");
                }}
              >
                Sign out
              </button>
            </>
          ) : (
            me && link("/signin", "Sign in")
          )}
        </span>
      </nav>
    </header>
  );
}
