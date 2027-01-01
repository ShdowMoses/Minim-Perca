import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { findPlanOption } from "@/lib/purchase-order";
import { PurchaseReview } from "./purchase-review";

export const metadata: Metadata = {
  title: "Pembelian kain · MinimPerca",
};

type SearchParams = Promise<{ [key: string]: string | string[] | undefined }>;

export default function PurchasePage({ searchParams }: { searchParams: SearchParams }) {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <h1 className="text-2xl font-semibold">Pembelian kain</h1>
      <Suspense fallback={<p className="mt-6 text-sm text-neutral-600">Memuat pesanan kain…</p>}>
        <Purchase searchParams={searchParams} />
      </Suspense>
    </main>
  );
}

async function Purchase({ searchParams }: { searchParams: SearchParams }) {
  const { rencana } = await searchParams;
  const option = typeof rencana === "string" ? findPlanOption(rencana) : null;

  if (!option) {
    return (
      <div className="mt-6 rounded-lg border border-dashed border-neutral-300 bg-white p-6 text-sm">
        <p className="font-medium">Belum ada pesanan kain</p>
        <p className="mt-1 text-neutral-600">
          Agen menyusun pesanan kain setelah marker disetujui di Rencana produksi.
        </p>
        <Link
          href="/rencana"
          className="mt-4 inline-block rounded-md bg-neutral-900 px-4 py-2.5 font-medium text-white hover:bg-neutral-700"
        >
          Buka Rencana produksi
        </Link>
      </div>
    );
  }

  return (
    <>
      <p className="mt-1 text-sm text-neutral-600">
        Agen sudah menyusun pesanan kain. Periksa dulu, pesanan baru dikirim ke pemasok setelah kamu
        setujui.
      </p>
      <PurchaseReview key={option.approval.target_id} option={option} />
    </>
  );
}
