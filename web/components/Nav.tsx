"use client";
import Image from "next/image";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { ThemeToggle } from "./ThemeToggle";

const LINKS = [
  ["/dashboard", "Dashboard"],
  ["/requests", "Requests"],
  ["/review", "Review"],
  ["/ask", "Ask"],
  ["/compare", "Compare"],
  ["/tests", "A/B tests"],
  ["/upload", "Upload"],
  ["/evaluation", "Evaluation"],
  ["/about", "How it works"],
] as const;

export function Nav({ auth }: { auth?: React.ReactNode }) {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const link = (href: string, label: string) => (
    <Link
      key={href}
      href={href}
      onClick={() => setOpen(false)}
      className={`rounded-md px-2 py-1 ${path?.startsWith(href) ? "text-zinc-900 font-medium" : "text-zinc-600 hover:text-zinc-900"}`}
    >
      {label}
    </Link>
  );
  // A client opening a shared plan has no account: show the name, not the app's menus.
  const bare = path === "/share";
  return (
    <header className="no-print sticky top-0 z-20 border-b border-zinc-200 bg-white/85 backdrop-blur">
      <nav className="mx-auto flex h-14 max-w-6xl items-center gap-2 px-4 text-sm">
        <Link href="/" className="mr-3 flex items-center gap-2 font-semibold">
          <Image src="/icon.svg" alt="" width={28} height={28} unoptimized />
          BudgetGuard
        </Link>
        {!bare && <div className="hidden items-center gap-1 lg:flex">{LINKS.map(([h, l]) => link(h, l))}</div>}
        <div className="ml-auto flex items-center gap-2">
          {!bare && auth}
          <ThemeToggle />
          {!bare && <button className="rounded-md px-3 py-2 lg:hidden" aria-label="Menu" aria-expanded={open} onClick={() => setOpen((v) => !v)}>
            ☰
          </button>}
        </div>
      </nav>
      {open && !bare && <div className="flex flex-col border-t border-zinc-200 px-2 py-2 lg:hidden [&>a]:py-2.5">{LINKS.map(([h, l]) => link(h, l))}</div>}
    </header>
  );
}
