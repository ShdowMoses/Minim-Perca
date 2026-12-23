import type { Metadata } from "next";
import { NewOrderForm } from "./new-order-form";

export const metadata: Metadata = {
  title: "Pesanan baru · MinimPerca",
};

export default function NewOrderPage() {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <h1 className="text-2xl font-semibold">Pesanan baru</h1>
      <p className="mt-1 text-sm text-neutral-600">
        Kirim pesanan dari foto nota atau pesan WhatsApp. Agen membaca pesanan, lalu kamu memeriksa
        hasilnya sebelum agen menyusun rencana produksi.
      </p>
      <NewOrderForm />
    </main>
  );
}
