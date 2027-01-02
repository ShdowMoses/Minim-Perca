"use client";

import { useState } from "react";

export type StepStatus = "selesai" | "jalan" | "menunggu" | "disetujui" | "ditolak" | "diganti" | "gagal";
export type Step = { tool: string; text: string; status: StepStatus };
export type Notice = { tone: "info" | "warning"; text: string };

export const card = "rounded-lg border border-neutral-200 bg-white p-4";

export function NoticeBox({ notice }: { notice: Notice }) {
  const tone =
    notice.tone === "warning" ? "bg-amber-50 text-amber-900" : "bg-blue-50 text-blue-900";
  return (
    <p className={`mt-2 break-words rounded-md px-3 py-2 text-xs ${tone}`}>{notice.text}</p>
  );
}

export function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md bg-neutral-50 px-2 py-1.5">
      <dt className="text-[11px] text-neutral-500">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

export function RejectForm({
  reasons,
  onSubmit,
  onCancel,
}: {
  reasons: readonly { code: string; label: string }[];
  onSubmit: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <div className="mt-4">
      <p className="text-sm font-medium">Kenapa ditolak?</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {reasons.map((r) => (
          <button
            key={r.code}
            type="button"
            onClick={() => setReason(r.label)}
            className={`rounded-full border px-3 py-1 text-xs ${reason === r.label ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
          >
            {r.label}
          </button>
        ))}
      </div>
      <textarea
        aria-label="Alasan penolakan"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        rows={2}
        maxLength={500}
        placeholder="Atau tulis alasan untuk agen"
        className="mt-2 w-full rounded-md border border-neutral-300 px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none"
      />
      <div className="mt-2 grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100"
        >
          Batal
        </button>
        <button
          type="button"
          onClick={() => onSubmit(reason.trim())}
          disabled={reason.trim() === ""}
          className="rounded-md bg-neutral-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300"
        >
          Kirim ke agen
        </button>
      </div>
    </div>
  );
}

const PILL: Record<string, { text: string; className: string }> = {
  pending: { text: "Menunggu kamu", className: "bg-amber-50 text-amber-700" },
  approved: { text: "Disetujui", className: "bg-green-50 text-green-700" },
  sent: { text: "Terkirim", className: "bg-green-50 text-green-700" },
  published: { text: "Tayang", className: "bg-green-50 text-green-700" },
  rejected: { text: "Ditolak", className: "bg-red-50 text-red-700" },
  jalan: { text: "Agen bekerja", className: "bg-blue-50 text-blue-700" },
};

export function StatusPill({ status }: { status: keyof typeof PILL }) {
  const p = PILL[status];
  return <span className={`shrink-0 rounded px-2 py-0.5 text-xs ${p.className}`}>{p.text}</span>;
}

export function AgentSteps({ steps }: { steps: Step[] }) {
  const tone: Record<StepStatus, string> = {
    selesai: "bg-green-50 text-green-700",
    disetujui: "bg-green-50 text-green-700",
    jalan: "bg-blue-50 text-blue-700",
    menunggu: "bg-amber-50 text-amber-700",
    ditolak: "bg-red-50 text-red-700",
    gagal: "bg-red-50 text-red-700",
    diganti: "bg-neutral-100 text-neutral-600",
  };
  return (
    <section className={card}>
      <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">Langkah agen</h2>
      <ol className="mt-2 space-y-1.5 text-sm">
        {steps.map((s, i) => (
          <li key={i} className="flex items-center justify-between gap-2">
            <span className="min-w-0">
              {s.text} <code className="text-xs text-neutral-500">{s.tool}</code>
            </span>
            <span className={`shrink-0 rounded px-2 py-0.5 text-xs ${tone[s.status]}`}>
              {s.status}
            </span>
          </li>
        ))}
      </ol>
    </section>
  );
}
