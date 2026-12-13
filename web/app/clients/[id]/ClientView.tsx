"use client";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { money, useClient, words } from "@/lib/api";
import { MediaCarousel } from "@/components/Media";
import { ErrorBox, Loading, Section, Stat } from "@/components/ui";

export default function ClientView() {
  const { id } = useParams<{ id: string }>();
  const { data, error } = useClient(id);
  const [showBrief, setShowBrief] = useState(false);
  const [filter, setFilter] = useState("");

  if (error) return <ErrorBox error={error} />;
  if (!data) return <Loading what="Loading client" />;

  const cases = data.cases.filter((c) => !filter || c.question.toLowerCase().includes(filter.toLowerCase()));

  return (
    <div className="space-y-6">
      <div>
        <Link href="/#clients" className="text-sm text-zinc-500 hover:text-zinc-800">← All clients</Link>
        <h1 className="mt-1 text-3xl font-semibold tracking-tight">{data.brand}</h1>
        <p className="text-zinc-600">{data.title.split("·")[1]?.trim()}</p>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
        <Stat label="Total budget" value={money(data.total_budget_usd)} />
        <Stat label="Testing allowance" value={money(data.testing_allowance_usd)} />
        <Stat label="Ads" value={data.ads.length} />
        <Stat label="Budget requests" value={data.cases.length} />
      </div>

      <Section
        title="Client brief"
        aside={
          <button onClick={() => setShowBrief((v) => !v)} className="text-sm text-brand hover:underline">
            {showBrief ? "Hide full brief" : "Show full brief"}
          </button>
        }
      >
        <dl className="grid gap-3 text-sm md:grid-cols-2">
          <div><dt className="text-zinc-500">Primary metric</dt><dd>{data.primary_metric}</dd></div>
          <div><dt className="text-zinc-500">Qualifying outcome</dt><dd>{data.qualifying_outcome}</dd></div>
        </dl>
        {showBrief && (
          <article className="prose prose-sm prose-zinc mt-4 max-w-none border-t border-zinc-100 pt-4">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{data.text}</ReactMarkdown>
          </article>
        )}
      </Section>

      <Section title={`Creatives (${data.ads.length})`}>
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {data.ads.map((ad) => (
            <figure key={ad.ad_id} className="overflow-hidden rounded-lg border border-zinc-200">
              {ad.media.length > 0 && (
                <div className="aspect-square bg-zinc-100">
                  <MediaCarousel items={ad.media} alt={ad.ad_copy} />
                </div>
              )}
              <figcaption className="space-y-1 p-3 text-sm">
                <div className="flex items-center justify-between">
                  <span className="font-mono text-xs text-zinc-500">{ad.name || ad.ad_id}</span>
                  <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-xs">{ad.cta}</span>
                </div>
                <p className="line-clamp-4 text-zinc-700">{ad.ad_copy}</p>
              </figcaption>
            </figure>
          ))}
        </div>
      </Section>

      <Section
        title="Budget requests"
        aside={
          <input
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Filter questions…"
            className="w-56 rounded-md border border-zinc-300 px-2 py-1 text-sm"
          />
        }
      >
        <ul className="divide-y divide-zinc-100">
          {cases.map((c) => (
            <li key={c.case_id}>
              <Link href={`/cases/${c.case_id}`} className="flex gap-4 py-3 hover:bg-zinc-50">
                <div className="w-24 shrink-0">
                  <div className="font-mono text-xs">{c.case_id}</div>
                  {c.split === "sample" && <div className="text-xs text-violet-700">sample</div>}
                </div>
                <div className="min-w-0 flex-1">
                  <p className="line-clamp-2 text-sm">{c.question}</p>
                  <p className="mt-1 text-xs text-zinc-500">
                    {money(Number(c.budget_usd))} · {words(c.objective)} · {words(c.secondary_metric)} {c.secondary_operator}{" "}
                    {c.secondary_limit_pct}% · as of {c.as_of}
                  </p>
                </div>
              </Link>
            </li>
          ))}
        </ul>
      </Section>
    </div>
  );
}
