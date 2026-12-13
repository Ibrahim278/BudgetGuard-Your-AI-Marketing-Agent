export const metadata = { title: "Terms of service · BudgetGuard" };

const UPDATED = "December 13, 2026";

export default function Terms() {
  return (
    <article className="mx-auto max-w-3xl space-y-6 text-sm text-zinc-700">
      <div>
        <h1 className="text-3xl font-semibold tracking-tight text-zinc-900">Terms of service</h1>
        <p className="mt-2 text-zinc-500">Last updated {UPDATED}</p>
      </div>
      <p>By using BudgetGuard you agree to these terms. If you do not agree, please do not use the service.</p>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">The service</h2>
        <p>
          BudgetGuard recommends how to split ad budgets based on the campaign data available to it. Its plans are decision support,
          not financial advice or a guarantee of results. You stay responsible for the budgets you approve and spend.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Your account and data</h2>
        <p>
          Keep your sign-in secure and only upload data you have the right to use. You keep ownership of your data; you allow us to
          store and process it only to run the service for you, as described in the{" "}
          <a className="text-brand hover:underline" href="/privacy">privacy policy</a>.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Acceptable use</h2>
        <p>Do not misuse the service, try to break or overload it, access other people&apos;s data, or use it for anything unlawful.</p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Availability and liability</h2>
        <p>
          BudgetGuard is provided &quot;as is&quot; and may change or be unavailable at times. To the extent the law allows, we are
          not liable for indirect losses or for decisions made using its recommendations.
        </p>
      </section>
      <section className="space-y-2">
        <h2 className="text-base font-semibold text-zinc-900">Changes and contact</h2>
        <p>
          We may update these terms and will change the date above when we do. Contact{" "}
          <a className="text-brand hover:underline" href="mailto:ibrahimirfan278@gmail.com">ibrahimirfan278@gmail.com</a>.
        </p>
      </section>
    </article>
  );
}
