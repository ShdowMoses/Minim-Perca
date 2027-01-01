import type { Metadata } from "next";
import Link from "next/link";
import { OffcutBoard } from "./offcut-board";

export const metadata: Metadata = {
  title: "Papan Perca · MinimPerca",
  description: "Perca kain dari konveksi untuk pengrajin dan pengepul",
};

export default function OffcutBoardPage() {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h1 className="text-2xl font-semibold">Papan Perca</h1>
          <p className="mt-1 text-sm text-neutral-600">
            Sisa kain konveksi untuk pengrajin dan pengepul. Bisa dilihat tanpa login.
          </p>
        </div>
        <Link
          href="/perca/catat"
          className="rounded-md border border-neutral-300 bg-white px-4 py-2.5 text-sm hover:bg-neutral-100"
        >
          Pemilik konveksi: catat perca
        </Link>
      </div>
      <OffcutBoard />
    </main>
  );
}
