"use client";

import Link from "next/link";
import { useState } from "react";
import { SIZES } from "@/lib/order-draft";
import {
  MOCK_APPROVALS,
  MOCK_PLAN,
  REJECT_REASONS,
  num,
  pieces,
  rupiah,
  savings,
  type ApprovalRequest,
  type PlanOption,
} from "@/lib/production-plan";

type Mode = "idle" | "rejecting" | "options" | "replanning";
type StepStatus = "selesai" | "jalan" | "menunggu" | "disetujui" | "ditolak" | "diganti";
type Step = { tool: string; text: string; status: StepStatus };

const card = "rounded-lg border border-neutral-200 bg-white p-4";
const plan = MOCK_PLAN;
const REPLAN_MS = 1200;

const INITIAL_STEPS: Step[] = [
  { tool: "parse_order", text: "Membaca pesanan", status: "selesai" },
  { tool: "get_pattern_set", text: "Mengambil pola", status: "selesai" },
  { tool: "plan_lays", text: "Menyusun rencana hamparan", status: "selesai" },
  { tool: "run_nesting", text: "Menyusun marker", status: "selesai" },
  { tool: "request_approval", text: "Minta persetujuan G1 (opsi A)", status: "menunggu" },
];

export function PlanReview() {
  const [currentId, setCurrentId] = useState(plan.options[0].id);
  const [approvals, setApprovals] = useState<Record<string, ApprovalRequest>>(MOCK_APPROVALS);
  const [mode, setMode] = useState<Mode>("idle");
  const [replanReason, setReplanReason] = useState<string | null>(null);
  const [steps, setSteps] = useState<Step[]>(INITIAL_STEPS);

  const current = plan.options.find((o) => o.id === currentId)!;
  const approval = approvals[currentId];
  const remaining = plan.options.filter(
    (o) => o.id !== currentId && approvals[o.id].status !== "rejected",
  );

  function closePendingRequest(status: StepStatus) {
    setSteps((prev) =>
      prev.map((s, i) =>
        i === prev.length - 1 && s.tool === "request_approval" ? { ...s, status } : s,
      ),
    );
  }

  function setStatus(id: string, status: ApprovalRequest["status"]) {
    setApprovals((prev) => ({ ...prev, [id]: { ...prev[id], status } }));
  }

  function approve() {
    setStatus(currentId, "approved");
    closePendingRequest("disetujui");
    setSteps((prev) => [
      ...prev,
      { tool: "lock_marker", text: `Mengunci marker ${current.marker_id}`, status: "selesai" },
    ]);
    setMode("idle");
  }

  function choose(id: string) {
    closePendingRequest("diganti");
    setSteps((prev) => [
      ...prev,
      { tool: "request_approval", text: `Minta persetujuan G1 (opsi ${id})`, status: "menunggu" },
    ]);
    setCurrentId(id);
    setReplanReason(null);
    setMode("idle");
  }

  function reject(reason: string) {
    setStatus(currentId, "rejected");
    closePendingRequest("ditolak");
    const next = remaining[0];
    if (!next) {
      setMode("idle");
      return;
    }
    setMode("replanning");
    setSteps((prev) => [
      ...prev,
      { tool: "plan_lays", text: "Menyusun ulang rencana hamparan", status: "jalan" },
    ]);
    setTimeout(() => {
      setSteps((prev) => [
        ...prev.slice(0, -1),
        { tool: "plan_lays", text: "Menyusun ulang rencana hamparan", status: "selesai" },
        { tool: "run_nesting", text: "Menyusun marker baru", status: "selesai" },
        {
          tool: "request_approval",
          text: `Minta persetujuan G1 (opsi ${next.id})`,
          status: "menunggu",
        },
      ]);
      setCurrentId(next.id);
      setReplanReason(reason);
      setMode("idle");
    }, REPLAN_MS);
  }

  return (
    <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800 lg:col-span-2">
        Mode tiruan: belum tersambung ke agen. {plan.order_label} memakai data contoh sintetis.
      </p>

      <aside className="lg:order-2">
        <div className="lg:sticky lg:top-4">
          <ApprovalCard
            option={current}
            approval={approval}
            mode={mode}
            replanReason={replanReason}
            remaining={remaining}
            onApprove={approve}
            onReject={reject}
            onChoose={choose}
            onMode={setMode}
          />
        </div>
      </aside>

      <div className="space-y-4 lg:order-1">
        <OrderSummary />
        <ComparisonCard option={current} />
        <LaysCard option={current} />
        <AgentSteps steps={steps} />
      </div>
    </div>
  );
}

function OrderSummary() {
  const total = SIZES.reduce((n, s) => n + plan.size_qty[s], 0);
  const sizes = SIZES.filter((s) => plan.size_qty[s] > 0)
    .map((s) => `${s} ${plan.size_qty[s]}`)
    .join(", ");
  return (
    <section className={card}>
      <h2 className="text-sm font-medium">{plan.order_label}</h2>
      <p className="mt-1 text-sm text-neutral-600">
        {plan.template_label} {total} pcs ({sizes}) · {plan.fabric_type} lebar{" "}
        {plan.fabric_width_cm} cm
      </p>
    </section>
  );
}

function ComparisonCard({ option }: { option: PlanOption }) {
  const s = savings(option, plan.manual, plan.price_per_m);
  const max = Math.max(plan.manual.fabric_m, option.fabric_m);
  const rows = [
    { label: "Cara manual", m: plan.manual.fabric_m, eff: plan.manual.efficiency_pct, ai: false },
    { label: `Agen (opsi ${option.id})`, m: option.fabric_m, eff: option.efficiency_pct, ai: true },
  ];

  return (
    <section className={card}>
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-sm font-medium">Kain agen vs cara manual</h2>
        <span className="shrink-0 rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
          Simulasi
        </span>
      </div>

      <div className="mt-3 grid grid-cols-3 gap-2 text-center">
        <Stat value={`${num(s.meters)} m`} label="kain lebih hemat" />
        <Stat value={`${num(s.percent)}%`} label="dari kebutuhan manual" />
        <Stat value={rupiah(s.rupiah)} label="perkiraan biaya hemat" />
      </div>

      <ul className="mt-4 space-y-3">
        {rows.map((r) => (
          <li key={r.label}>
            <div className="flex justify-between text-xs">
              <span className={r.ai ? "font-medium" : "text-neutral-600"}>{r.label}</span>
              <span className="text-neutral-600">
                {num(r.m)} m · efisiensi {num(r.eff)}%
              </span>
            </div>
            <div className="mt-1 h-2.5 rounded-full bg-neutral-100">
              <div
                className={`h-full rounded-full ${r.ai ? "bg-green-600" : "bg-neutral-400"}`}
                style={{ width: `${(r.m / max) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>

      <p className="mt-3 text-xs text-neutral-500">
        Angka ilustrasi dari data sintetis, bukan hasil ukur di lapangan. Harga kain contoh{" "}
        {rupiah(plan.price_per_m)}/m. Cara manual = marker per ukuran tanpa nesting.
      </p>
    </section>
  );
}

function Stat({ value, label }: { value: string; label: string }) {
  return (
    <div className="rounded-md bg-green-50 px-2 py-2">
      <p className="text-base font-semibold text-green-800 sm:text-lg">{value}</p>
      <p className="text-[11px] leading-tight text-green-900/70">{label}</p>
    </div>
  );
}

function LaysCard({ option }: { option: PlanOption }) {
  return (
    <section className={card}>
      <h2 className="text-sm font-medium">Rencana hamparan (opsi {option.id})</h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full min-w-[300px] text-sm">
          <thead className="text-xs text-neutral-600">
            <tr className="border-b border-neutral-200">
              <th className="py-2 pr-2 text-left font-medium">Hamparan</th>
              <th className="px-2 py-2 text-left font-medium">Isi marker</th>
              <th className="px-2 py-2 text-right font-medium">Lapis</th>
              <th className="py-2 pl-2 text-right font-medium">Panjang</th>
            </tr>
          </thead>
          <tbody>
            {option.lays.map((lay, i) => (
              <tr key={i} className="border-b border-neutral-100">
                <td className="py-2 pr-2">{i + 1}</td>
                <td className="px-2 py-2">
                  {SIZES.filter((s) => lay.ratio[s])
                    .map((s) => `${s}×${lay.ratio[s]}`)
                    .join(" ")}
                  <span className="block text-xs text-neutral-500">{pieces(lay)} pcs</span>
                </td>
                <td className="px-2 py-2 text-right">{lay.layers}</td>
                <td className="py-2 pl-2 text-right">{num(lay.marker_length_m, 2)} m</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="mt-3 rounded-md border border-dashed border-neutral-300 px-3 py-2 text-xs text-neutral-500">
        Gambar marker menyusul setelah format hasil nesting siap.
      </p>
    </section>
  );
}

function ApprovalCard({
  option,
  approval,
  mode,
  replanReason,
  remaining,
  onApprove,
  onReject,
  onChoose,
  onMode,
}: {
  option: PlanOption;
  approval: ApprovalRequest;
  mode: Mode;
  replanReason: string | null;
  remaining: PlanOption[];
  onApprove: () => void;
  onReject: (reason: string) => void;
  onChoose: (id: string) => void;
  onMode: (m: Mode) => void;
}) {
  const s = savings(option, plan.manual, plan.price_per_m);
  const exhausted = approval.status === "rejected" && remaining.length === 0;

  return (
    <section className="rounded-lg border-2 border-neutral-900 bg-white p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
          Gerbang G1 · Kunci marker
        </h2>
        <StatusPill status={mode === "replanning" ? "jalan" : approval.status} />
      </div>

      {mode === "replanning" ? (
        <p className="mt-4 text-sm text-neutral-700">Agen menyusun ulang rencana…</p>
      ) : exhausted ? (
        <div className="mt-3 text-sm">
          <p>Semua opsi sudah ditolak. Ubah pesanan atau lebar kain, lalu kirim ulang ke agen.</p>
          <Link
            href="/pesanan/baru"
            className="mt-3 inline-block rounded-md border border-neutral-300 px-4 py-2 hover:bg-neutral-100"
          >
            Ubah pesanan
          </Link>
        </div>
      ) : (
        <>
          <p className="mt-3 text-base font-semibold">
            Opsi {option.id}: {option.title}
          </p>
          <p className="mt-1 text-sm text-neutral-600">{option.reason}</p>
          {replanReason && (
            <p className="mt-2 rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900">
              Disusun ulang karena: {replanReason}
            </p>
          )}
          <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
            <Fact label="Kain" value={`${num(option.fabric_m)} m`} />
            <Fact label="Efisiensi" value={`${num(option.efficiency_pct)}%`} />
            <Fact label="Hemat" value={rupiah(s.rupiah)} />
          </dl>

          {approval.status === "approved" ? (
            <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
              <p className="font-medium">Marker dikunci. Siap dipotong.</p>
              <p className="mt-1 text-xs">
                Langkah berikutnya: agen menyiapkan draf pesanan kain (G2).
              </p>
            </div>
          ) : mode === "rejecting" ? (
            <RejectForm onSubmit={onReject} onCancel={() => onMode("idle")} />
          ) : mode === "options" ? (
            <OptionPicker options={remaining} onChoose={onChoose} onCancel={() => onMode("idle")} />
          ) : (
            <div className="mt-4 space-y-2">
              <button
                type="button"
                onClick={onApprove}
                className="w-full rounded-md bg-neutral-900 px-4 py-3 text-sm font-medium text-white hover:bg-neutral-700"
              >
                Setujui marker
              </button>
              <div className="grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => onMode("rejecting")}
                  className="rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100"
                >
                  Tolak
                </button>
                <button
                  type="button"
                  onClick={() => onMode("options")}
                  disabled={remaining.length === 0}
                  className="rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100 disabled:cursor-not-allowed disabled:opacity-50"
                >
                  Opsi lain
                </button>
              </div>
            </div>
          )}

          <p className="mt-3 break-all text-[11px] text-neutral-400">
            {approval.approval_id} · target {approval.target_id} · sidik{" "}
            {approval.payload_hash.slice(0, 12)}…
          </p>
        </>
      )}
    </section>
  );
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md bg-neutral-50 px-2 py-1.5">
      <dt className="text-[11px] text-neutral-500">{label}</dt>
      <dd className="font-medium">{value}</dd>
    </div>
  );
}

function RejectForm({
  onSubmit,
  onCancel,
}: {
  onSubmit: (reason: string) => void;
  onCancel: () => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <div className="mt-4">
      <p className="text-sm font-medium">Kenapa ditolak?</p>
      <div className="mt-2 flex flex-wrap gap-2">
        {REJECT_REASONS.map((r) => (
          <button
            key={r}
            type="button"
            onClick={() => setReason(r)}
            className={`rounded-full border px-3 py-1 text-xs ${reason === r ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
          >
            {r}
          </button>
        ))}
      </div>
      <textarea
        aria-label="Alasan penolakan"
        value={reason}
        onChange={(e) => setReason(e.target.value)}
        rows={2}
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

function OptionPicker({
  options,
  onChoose,
  onCancel,
}: {
  options: PlanOption[];
  onChoose: (id: string) => void;
  onCancel: () => void;
}) {
  return (
    <div className="mt-4 space-y-2">
      <p className="text-sm font-medium">Pilih opsi lain</p>
      {options.map((o) => (
        <button
          key={o.id}
          type="button"
          onClick={() => onChoose(o.id)}
          className="w-full rounded-md border border-neutral-300 px-3 py-2 text-left hover:bg-neutral-100"
        >
          <span className="block text-sm font-medium">
            Opsi {o.id}: {o.title}
          </span>
          <span className="block text-xs text-neutral-600">
            {num(o.fabric_m)} m · efisiensi {num(o.efficiency_pct)}% · {o.lays.length} hamparan
          </span>
        </button>
      ))}
      <button
        type="button"
        onClick={onCancel}
        className="w-full rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100"
      >
        Batal
      </button>
    </div>
  );
}

const PILL: Record<string, { text: string; className: string }> = {
  pending: { text: "Menunggu kamu", className: "bg-amber-50 text-amber-700" },
  approved: { text: "Disetujui", className: "bg-green-50 text-green-700" },
  rejected: { text: "Ditolak", className: "bg-red-50 text-red-700" },
  jalan: { text: "Agen bekerja", className: "bg-blue-50 text-blue-700" },
};

function StatusPill({ status }: { status: keyof typeof PILL }) {
  const p = PILL[status];
  return <span className={`shrink-0 rounded px-2 py-0.5 text-xs ${p.className}`}>{p.text}</span>;
}

function AgentSteps({ steps }: { steps: Step[] }) {
  const tone: Record<StepStatus, string> = {
    selesai: "bg-green-50 text-green-700",
    disetujui: "bg-green-50 text-green-700",
    jalan: "bg-blue-50 text-blue-700",
    menunggu: "bg-amber-50 text-amber-700",
    ditolak: "bg-red-50 text-red-700",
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
