import type { Metadata } from "next";
import { Suspense } from "react";
import { AgentRunReview } from "./agent-run";
import { LastRunLink } from "./last-run-link";
import { PlanReview } from "./plan-review";

export const metadata: Metadata = {
  title: "Rencana produksi · MinimPerca",
};

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

export default function PlanPage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <h1 className="text-2xl font-semibold">Rencana produksi</h1>
      <p className="mt-1 text-sm text-neutral-600">
        Periksa rencana potong dari agen, lalu setujui marker sebelum kain dipotong.
      </p>
      <Suspense fallback={<p className="mt-6 text-sm text-neutral-600">Memuat rencana…</p>}>
        <Plan searchParams={searchParams} />
      </Suspense>
    </main>
  );
}

async function Plan({ searchParams }: { searchParams: SearchParams }) {
  const { run } = await searchParams;
  if (typeof run === "string" && run) return <AgentRunReview key={run} runId={run} />;
  return (
    <>
      <LastRunLink />
      <PlanReview />
    </>
  );
}
