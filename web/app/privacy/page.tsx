export const metadata = { title: "Privacy policy · BudgetGuard" };

const UPDATED = "December 13, 2026";

export default function Privacy() {
  return (
    <article className="mx-auto max-w-3xl space-y-6 text-sm text-zinc-700">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">Privacy policy</h1>
        <p className="mt-2 text-zinc-500">Last updated {UPDATED}</p>
      </div>
      <p>
        BudgetGuard is an evidence-first budget planner for ad campaigns. This page explains what we collect,
        why, and what you can do about it.
      </p>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">What we collect</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>
            <strong>Account details.</strong> When you sign in with Google, GitHub or an email link, we receive your email address,
            name and profile picture from that provider. We do not receive your password, and we do not ask for access to your
            Gmail, Drive, repositories or any other data.
          </li>
          <li>
            <strong>Data you add.</strong> Campaign files you upload, plans you save, real results you enter, approvals, comments and workspace invites.
          </li>
          <li>
            <strong>Client links.</strong> If you share a plan by link, anyone with the link can see that plan until it expires or you
            switch it off. If they approve it or ask for changes, we store the name and note they enter and show them to your workspace.
          </li>
          <li>
            <strong>Questions you type.</strong> If you use the plain-English question box or ask for a rewritten explanation, the text
            and the related campaign evidence are sent to Anthropic&apos;s Claude API to produce the answer.
          </li>
          <li>
            <strong>Technical logs.</strong> Our hosting provider keeps standard request logs (such as IP address and time) for
            security and debugging.
          </li>
        </ul>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">How we use it</h2>
        <p>
          Only to run BudgetGuard: signing you in, storing and planning your campaigns, sharing them with the people you invite and
          sending alerts you turn on. We do not sell your data, use it for advertising, or share it with anyone except the service
          providers below.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Service providers</h2>
        <ul className="list-disc space-y-1 pl-5">
          <li>Supabase: sign-in and database (United States).</li>
          <li>Vercel: website and API hosting.</li>
          <li>Anthropic: language features, only when you use them.</li>
          <li>Google and GitHub: only to confirm who you are when you sign in with them.</li>
        </ul>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Google user data</h2>
        <p>
          BudgetGuard requests only the basic sign-in scopes (email, profile and OpenID). That information is used solely to create
          and identify your account. Our use of information received from Google APIs adheres to the{" "}
          <a className="text-brand hover:underline" href="https://developers.google.com/terms/api-services-user-data-policy">
            Google API Services User Data Policy
          </a>
          , including the Limited Use requirements.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Keeping and deleting data</h2>
        <p>
          We keep your account and data while your account is open. You can delete uploads, with their client links and entered results, from the app at any time. To delete your
          account and everything in it, or to get a copy of your data, email{" "}
          <a className="text-brand hover:underline" href="mailto:ibrahimirfan278@gmail.com">ibrahimirfan278@gmail.com</a> and we
          will act within 30 days.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Changes and contact</h2>
        <p>
          If this policy changes, we will update the date above. Questions go to{" "}
          <a className="text-brand hover:underline" href="mailto:ibrahimirfan278@gmail.com">ibrahimirfan278@gmail.com</a>.
        </p>
      </section>
    </article>
  );
}
