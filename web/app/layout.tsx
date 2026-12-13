import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import { Suspense } from "react";
import { Nav } from "@/components/Nav";
import { AuthProvider } from "@/lib/auth";
import { AccountButton } from "@/components/SignIn";
import { themeScript } from "@/components/ThemeToggle";
import "./globals.css";

const geistSans = Geist({ variable: "--font-geist-sans", subsets: ["latin"] });
const geistMono = Geist_Mono({ variable: "--font-geist-mono", subsets: ["latin"] });

export const metadata: Metadata = {
  title: "BudgetGuard · AI budget planner for ad campaigns",
  description:
    "An evidence-first agent that decides which ads to fund, where to run them and how to split the budget, without breaking client guardrails.",
};

export default function RootLayout({ children }: LayoutProps<"/">) {
  return (
    <html lang="en" suppressHydrationWarning className={`${geistSans.variable} ${geistMono.variable} h-full antialiased`}>
      <head>
        <script dangerouslySetInnerHTML={{ __html: themeScript }} />
      </head>
      <body className="flex min-h-full flex-col font-sans">
        <AuthProvider>
        <Suspense fallback={<div className="h-14 border-b border-zinc-200" />}>
          <Nav auth={<AccountButton />} />
        </Suspense>
        <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8">{children}</main>
        <footer className="no-print border-t border-zinc-200 py-6 text-center text-xs text-zinc-500">
          BudgetGuard · evidence-first ad budget planning · every plan checked by an independent evaluator
          <div className="mt-2 space-x-4">
            <a className="hover:underline" href="/privacy">Privacy</a>
            <a className="hover:underline" href="/terms">Terms</a>
          </div>
        </footer>
        </AuthProvider>
      </body>
    </html>
  );
}
