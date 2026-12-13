import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Privacy policy · BudgetGuard",
  description: "What BudgetGuard collects, why, who processes it and how to have it deleted.",
};

const CONTACT = { label: "Ibrahim278 on GitHub", href: "https://github.com/Ibrahim278" };

const SECTIONS: [string, string[]][] = [
  ["What we collect", [
    "When you sign in: your email address and the basic public profile (such as your name and picture) that Google or GitHub shares. If you use an email link, only your email address. We never see your Google or GitHub password.",
    "What you add: client briefs, uploaded ad results, approvals, comments, alert settings (including any webhook address) and workspace invites.",
    "If you connect an ad account: its account ID, the access credentials you provide, which are stored encrypted, and the ad results you sync.",
    "Our hosting providers may keep standard technical logs, such as IP addresses and request times.",
  ]],
  ["How we use Google user data", [
    "We use your Google email address and basic profile only to sign you in, show which account you are using, and label your activity and team membership. We don't ask for access to your Gmail, Drive, contacts or calendar.",
    "We don't sell Google user data, use it for advertising, or use it to train AI models.",
  ]],
  ["How we use everything else", [
    "To build and check budget plans, keep your history, share work with the teammates you invite, and send the alerts you set up. We don't sell your data or show ads.",
  ]],
  ["Who can see it", [
    "Work you save belongs to a workspace. Only that workspace's members can see it in the app, along with the email address of whoever added it.",
    "Supabase provides sign-in and the database, and Vercel hosts the website and API. They process data for us.",
    "When AI features are switched on, the question you type, or the plan details you ask to have explained, are sent to Anthropic's Claude to produce the answer. Your sign-in details are not included.",
    "If you add an alert webhook or connect Meta or Google Ads, data is exchanged with those services as you set up.",
    "We may also disclose data where the law requires it.",
  ]],
  ["Browser storage", [
    "We store your sign-in session, chosen workspace and light or dark theme in your browser so the app works. We don't use advertising or analytics trackers.",
  ]],
  ["Keeping and deleting data", [
    "We keep your data while your account is active. You can delete saved datasets, alerts and ad connections yourself on your account page. To delete your account and everything else, contact us.",
    "You can also remove BudgetGuard's access at any time in your Google or GitHub account settings.",
  ]],
  ["Changes", ["If this policy changes, we will update this page and the date above."]],
];

export default function Privacy() {
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight">Privacy policy</h1>
        <p className="mt-2 text-sm text-zinc-500">Last updated December 13, 2026</p>
        <p className="mt-3 text-zinc-600">BudgetGuard helps marketing teams decide how to split ad budgets. This page explains what data it handles and why.</p>
      </div>
      {SECTIONS.map(([title, items]) => (
        <section key={title} className="space-y-2 text-sm text-zinc-700">
          <h2 className="text-base font-semibold text-zinc-900">{title}</h2>
          <ul className="list-disc space-y-1.5 pl-5">{items.map((t) => <li key={t}>{t}</li>)}</ul>
        </section>
      ))}
      <section className="space-y-2 text-sm text-zinc-700">
        <h2 className="text-base font-semibold text-zinc-900">Contact</h2>
        <p>
          Questions or deletion requests: <a className="text-brand hover:underline" href={CONTACT.href}>{CONTACT.label}</a>, or the
          support email shown when you sign in with Google.
        </p>
      </section>
    </div>
  );
}
