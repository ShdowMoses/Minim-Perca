import type { Metadata } from "next";
import { OffcutRecorder } from "./offcut-recorder";

export const metadata: Metadata = {
  title: "Catat perca · MinimPerca",
};

export default function RecordOffcutPage() {
  return (
    <main className="mx-auto max-w-6xl px-4 py-6">
      <h1 className="text-2xl font-semibold">Catat perca</h1>
      <p className="mt-1 text-sm text-neutral-600">
        Foto dan timbang sisa kain. Agen menyusun tawarannya, lalu tayang di Papan Perca setelah kamu
        setujui.
      </p>
      <OffcutRecorder />
    </main>
  );
}
