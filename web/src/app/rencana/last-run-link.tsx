"use client";

import Link from "next/link";
import { useSyncExternalStore } from "react";
import { readLastRun } from "@/lib/agent";

const noSubscribe = () => () => {};

export function LastRunLink() {
  const runId = useSyncExternalStore(noSubscribe, readLastRun, () => null);
  if (!runId) return null;
  return (
    <Link
      href={`/rencana?run=${encodeURIComponent(runId)}`}
      className="mt-4 inline-block rounded-md border border-neutral-300 bg-white px-4 py-2 text-sm hover:bg-neutral-100"
    >
      Buka pesanan terakhirmu
    </Link>
  );
}
