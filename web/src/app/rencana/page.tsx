import type { Metadata } from "next";
import { PlanReview } from "./plan-review";

export const metadata: Metadata = {
  title: "Rencana produksi · MinimPerca",
};

export default function PlanPage() {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <h1 className="text-2xl font-semibold">Rencana produksi</h1>
      <p className="mt-1 text-sm text-neutral-600">
        Agen sudah menyusun rencana potong. Periksa penghematannya, lalu setujui marker sebelum kain
        dipotong.
      </p>
      <PlanReview />
    </main>
  );
}
