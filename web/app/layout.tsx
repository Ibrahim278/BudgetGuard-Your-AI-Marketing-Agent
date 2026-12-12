import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import Link from "next/link";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "SpendGuard · AI budget planner for ad campaigns",
  description:
    "An evidence-first agent that decides which ads to fund, where to run them and how to split the budget, without breaking client guardrails.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <body className="flex min-h-full flex-col font-sans">
        <header className="sticky top-0 z-20 border-b border-zinc-200 bg-white/85 backdrop-blur">
          <nav className="mx-auto flex h-14 max-w-6xl items-center gap-6 px-4 text-sm">
            <Link href="/" className="flex items-center gap-2 font-semibold">
              <span className="grid h-7 w-7 place-items-center rounded-md bg-brand text-white">$</span>
              SpendGuard
            </Link>
            <Link href="/#clients" className="text-zinc-600 hover:text-zinc-900">Clients</Link>
            <Link href="/evaluation" className="text-zinc-600 hover:text-zinc-900">Evaluation</Link>
            <a
              href="https://github.com/Ibrahim278/Spendgaurd-Your-AI-Marketing-Agent"
              className="ml-auto text-zinc-600 hover:text-zinc-900"
              target="_blank"
              rel="noreferrer"
            >
              GitHub
            </a>
          </nav>
        </header>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">{children}</main>
        <footer className="border-t border-zinc-200 py-6 text-center text-xs text-zinc-500">
          SpendGuard · built for HackerRank Orchestrate (Dec 2026) · deterministic planner, evaluator-checked
        </footer>
      </body>
    </html>
  );
}
