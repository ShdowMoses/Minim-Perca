"use client";

import Link from "next/link";
import { useState } from "react";
import { MarkerViewer } from "@/components/marker-viewer";
import { PatternPreview } from "@/components/pattern-preview";
import { mockGetNestingResult } from "@/lib/marker";
import { SIZES } from "@/lib/order-draft";
import { mockGetPatternSet } from "@/lib/pattern-set";
import {
  MOCK_PLAN,
  REJECT_REASONS,
  answersRejection,
  num,
  pieces,
  rupiah,
  type ApprovalStatus,
  type FabricCost,
  type PlanOption,
  type RejectCode,
  type Rejection,
} from "@/lib/production-plan";

type Mode = "idle" | "rejecting" | "options" | "replanning";
type StepStatus = "selesai" | "jalan" | "menunggu" | "disetujui" | "ditolak" | "diganti";
type Step = { tool: string; text: string; status: StepStatus };
type Notice = { tone: "info" | "warning"; text: string };

const card = "rounded-lg border border-neutral-200 bg-white p-4";
const plan = MOCK_PLAN;
const patternSet = mockGetPatternSet(
  plan.template_id,
  SIZES.filter((s) => plan.size_qty[s] > 0),
);
const REPLAN_MS = 1200;

const INITIAL_STEPS: Step[] = [
  { tool: "parse_order", text: "Membaca pesanan", status: "selesai" },
  { tool: "get_pattern_set", text: "Mengambil pola", status: "selesai" },
  { tool: "plan_lays", text: "Menyusun rencana hamparan", status: "selesai" },
  { tool: "run_nesting", text: "Menyusun marker", status: "selesai" },
  { tool: "estimate_manual_baseline", text: "Menghitung kain cara manual", status: "selesai" },
  { tool: "calc_fabric_cost", text: "Menghitung kain dan biaya", status: "selesai" },
  { tool: "request_approval", text: "Minta persetujuan G1 (opsi A)", status: "menunggu" },
];

const approvalStep = (id: string): Step => ({
  tool: "request_approval",
  text: `Minta persetujuan G1 (opsi ${id})`,
  status: "menunggu",
});

export function PlanReview() {
  const [options, setOptions] = useState(plan.options);
  const [currentId, setCurrentId] = useState(plan.options[0].id);
  const [statuses, setStatuses] = useState<Record<string, ApprovalStatus>>({});
  const [rejections, setRejections] = useState<Rejection[]>([]);
  const [mode, setMode] = useState<Mode>("idle");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [steps, setSteps] = useState<Step[]>(INITIAL_STEPS);

  const current = options.find((o) => o.id === currentId)!;
  const remaining = options.filter((o) => o.id !== currentId && statuses[o.id] !== "rejected");

  function closePendingRequest(status: StepStatus) {
    setSteps((prev) =>
      prev.map((s, i) =>
        i === prev.length - 1 && s.tool === "request_approval" ? { ...s, status } : s,
      ),
    );
  }

  function addSteps(...added: Step[]) {
    setSteps((prev) => [...prev, ...added]);
  }

  function approve() {
    setStatuses((prev) => ({ ...prev, [currentId]: "approved" }));
    closePendingRequest("disetujui");
    addSteps({
      tool: "lock_marker",
      text: `Mengunci ${current.lays.length} marker opsi ${currentId}`,
      status: "selesai",
    });
    setMode("idle");
  }

  function choose(id: string) {
    closePendingRequest("diganti");
    addSteps(approvalStep(id));
    setCurrentId(id);
    setNotice(null);
    setMode("idle");
  }

  function reject(reason: string) {
    const code = REJECT_REASONS.find((r) => r.label === reason)?.code;
    setStatuses((prev) => ({ ...prev, [currentId]: "rejected" }));
    closePendingRequest("ditolak");

    if (!code) {
      setNotice({
        tone: "warning",
        text: `Alasanmu: "${reason}". Mode tiruan belum bisa menyusun ulang dari alasan yang ditulis sendiri.`,
      });
      setMode("idle");
      return;
    }

    const all = [...rejections, { code, option: current }];
    setRejections(all);
    setMode("replanning");
    addSteps({ tool: "plan_lays", text: "Mencari rencana sesuai alasan", status: "jalan" });
    setTimeout(() => finishReplan(code, reason, all), REPLAN_MS);
  }

  function finishReplan(code: RejectCode, reason: string, all: Rejection[]) {
    const fits = (o: Rejection["option"]) => all.every((r) => answersRejection(o, r));
    const replan = plan.replans[code];
    const isNew =
      replan &&
      !options.some((o) => o.approval.approval_id === replan.option.approval.approval_id) &&
      fits(replan.option);
    const existing = remaining.find(fits);

    if (isNew) {
      const id = String.fromCharCode(65 + options.length);
      setOptions([...options, { ...replan.option, id }]);
      setSteps((prev) => [
        ...prev.slice(0, -1),
        ...replan.steps.map((s) => ({ ...s, status: "selesai" as const })),
        { tool: "calc_fabric_cost", text: "Menghitung kain dan biaya", status: "selesai" },
        approvalStep(id),
      ]);
      setCurrentId(id);
      setNotice({ tone: "info", text: `Disusun ulang karena: ${reason}` });
    } else if (existing) {
      setSteps((prev) => [
        ...prev.slice(0, -1),
        { ...prev[prev.length - 1], status: "selesai" },
        approvalStep(existing.id),
      ]);
      setCurrentId(existing.id);
      setNotice({
        tone: "info",
        text: `Opsi ${existing.id} sudah ada sebelumnya dan sesuai alasanmu: ${reason}`,
      });
    } else {
      setSteps((prev) => [
        ...prev.slice(0, -1),
        { tool: "plan_lays", text: "Tidak ada rencana yang sesuai alasan", status: "selesai" },
      ]);
      setNotice({
        tone: "warning",
        text: `Agen tidak menemukan rencana yang sesuai alasanmu: ${reason}`,
      });
    }
    setMode("idle");
  }

  return (
    <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800 lg:col-span-2">
        Mode tiruan: belum tersambung ke agen. {plan.order_label} memakai data contoh sintetis.
      </p>

      <aside className="lg:order-2">
        <div className="lg:sticky lg:top-4">
          <ApprovalCard
            option={current}
            status={statuses[currentId] ?? "pending"}
            mode={mode}
            notice={notice}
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
        <PatternPreview set={patternSet} sizeQty={plan.size_qty} />
        <LaysCard key={currentId} option={current} />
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

function savingsText(cost: FabricCost) {
  const worse = Number(cost.saved_m) < 0;
  return {
    worse,
    label: worse ? "lebih boros" : "lebih hemat",
    meters: `${num(Math.abs(Number(cost.saved_m)), 2)} m`,
    percent: `${num(Math.abs(Number(cost.saved_m) / Number(cost.baseline_m)) * 100)}%`,
    rupiah: rupiah(Math.abs(cost.saved_rp)),
  };
}

function ComparisonCard({ option }: { option: PlanOption }) {
  const s = savingsText(option.cost);
  const manual = Number(option.cost.baseline_m);
  const agent = Number(option.cost.fabric_m);
  const max = Math.max(manual, agent);
  const total = SIZES.reduce((n, size) => n + plan.size_qty[size], 0);
  const rows = [
    {
      label: "Cara manual",
      m: manual,
      note: `${num(plan.consumption_m_per_piece, 2)} m × ${total} pcs`,
      bar: "bg-neutral-400",
    },
    {
      label: `Agen (opsi ${option.id})`,
      m: agent,
      note: `efisiensi ${num(option.efficiency_pct)}%`,
      bar: s.worse ? "bg-red-500" : "bg-green-600",
    },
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
        <Stat worse={s.worse} value={s.meters} label={`kain ${s.label}`} />
        <Stat worse={s.worse} value={s.percent} label={`${s.label} dari cara manual`} />
        <Stat worse={s.worse} value={s.rupiah} label={`perkiraan biaya ${s.label}`} />
      </div>

      <ul className="mt-4 space-y-3">
        {rows.map((r) => (
          <li key={r.label}>
            <div className="flex justify-between gap-2 text-xs">
              <span className="font-medium">{r.label}</span>
              <span className="text-right text-neutral-600">
                {num(r.m, 2)} m · {r.note}
              </span>
            </div>
            <div className="mt-1 h-2.5 rounded-full bg-neutral-100">
              <div
                className={`h-full rounded-full ${r.bar}`}
                style={{ width: `${(r.m / max) * 100}%` }}
              />
            </div>
          </li>
        ))}
      </ul>

      <p className="mt-3 text-xs text-neutral-500">
        Angka ilustrasi dari data sintetis, bukan hasil ukur di lapangan. Harga kain contoh{" "}
        {rupiah(plan.price_per_m)}/m. Cara manual = pemakaian per potong × jumlah potong. Kain agen
        sudah termasuk kelonggaran {plan.end_allowance_cm} cm per lapis dan cadangan{" "}
        {plan.buffer_pct}%.
      </p>
    </section>
  );
}

function Stat({ value, label, worse }: { value: string; label: string; worse: boolean }) {
  return (
    <div className={`rounded-md px-2 py-2 ${worse ? "bg-red-50" : "bg-green-50"}`}>
      <p
        className={`text-base font-semibold sm:text-lg ${worse ? "text-red-700" : "text-green-800"}`}
      >
        {value}
      </p>
      <p className={`text-[11px] leading-tight ${worse ? "text-red-900/70" : "text-green-900/70"}`}>
        {label}
      </p>
    </div>
  );
}

function LaysCard({ option }: { option: PlanOption }) {
  const [index, setIndex] = useState(0);
  const result = mockGetNestingResult(option.lays[index].marker.marker_id);
  return (
    <section className={card}>
      <h2 className="text-sm font-medium">Rencana hamparan (opsi {option.id})</h2>
      <div className="mt-3 overflow-x-auto">
        <table className="w-full text-sm">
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
                <td className="py-2 pl-2 text-right">{num(lay.marker.length_mm / 1000, 2)} m</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <h3 className="mt-5 text-sm font-medium">Gambar marker</h3>
      <div role="group" aria-label="Pilih hamparan" className="mt-2 mb-3 flex flex-wrap gap-2">
        {option.lays.map((lay, i) => (
          <button
            key={lay.marker.marker_id}
            type="button"
            aria-pressed={i === index}
            onClick={() => setIndex(i)}
            className={`rounded-full border px-3 py-1 text-xs ${i === index ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
          >
            Hamparan {i + 1} · {num(lay.marker.length_mm / 1000, 2)} m
          </button>
        ))}
      </div>
      {result ? (
        <MarkerViewer result={result} fabricWidthCm={plan.fabric_width_cm} />
      ) : (
        <p className="text-xs text-neutral-500">Gambar marker belum tersedia.</p>
      )}
    </section>
  );
}

function ApprovalCard({
  option,
  status,
  mode,
  notice,
  remaining,
  onApprove,
  onReject,
  onChoose,
  onMode,
}: {
  option: PlanOption;
  status: ApprovalStatus;
  mode: Mode;
  notice: Notice | null;
  remaining: PlanOption[];
  onApprove: () => void;
  onReject: (reason: string) => void;
  onChoose: (id: string) => void;
  onMode: (m: Mode) => void;
}) {
  const s = savingsText(option.cost);
  const { approval } = option;

  return (
    <section className="rounded-lg border-2 border-neutral-900 bg-white p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
          Gerbang G1 · Kunci marker
        </h2>
        <StatusPill status={mode === "replanning" ? "jalan" : status} />
      </div>

      {mode === "replanning" ? (
        <p className="mt-4 text-sm text-neutral-700">Agen menyusun ulang rencana…</p>
      ) : status === "rejected" ? (
        <div className="mt-3 text-sm">
          {notice && <NoticeBox notice={notice} />}
          {remaining.length > 0 ? (
            <OptionPicker options={remaining} onChoose={onChoose} />
          ) : (
            <p className="mt-3">Semua opsi sudah ditolak.</p>
          )}
          <p className="mt-3 text-neutral-600">
            Atau ubah pesanan dan lebar kain, lalu kirim ulang ke agen.
          </p>
          <Link
            href="/pesanan/baru"
            className="mt-2 inline-block rounded-md border border-neutral-300 px-4 py-2 hover:bg-neutral-100"
          >
            Ubah pesanan
          </Link>
        </div>
      ) : (
        <>
          <p className="mt-3 text-base font-semibold">
            Opsi {option.id}: {option.title}
          </p>
          {notice && <NoticeBox notice={notice} />}
          <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
            <Fact label="Kain" value={`${num(Number(option.cost.fabric_m), 2)} m`} />
            <Fact label="Efisiensi" value={`${num(option.efficiency_pct)}%`} />
            <Fact label={s.worse ? "Lebih boros" : "Hemat"} value={s.rupiah} />
          </dl>

          {status === "approved" ? (
            <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
              <p className="font-medium">Marker dikunci. Siap dicetak.</p>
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

function NoticeBox({ notice }: { notice: Notice }) {
  const tone =
    notice.tone === "warning" ? "bg-amber-50 text-amber-900" : "bg-blue-50 text-blue-900";
  return (
    <p className={`mt-2 break-words rounded-md px-3 py-2 text-xs ${tone}`}>{notice.text}</p>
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
  onCancel?: () => void;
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
            {num(Number(o.cost.fabric_m), 2)} m · efisiensi {num(o.efficiency_pct)}% · {o.lays.length} hamparan
          </span>
        </button>
      ))}
      {onCancel && (
        <button
          type="button"
          onClick={onCancel}
          className="w-full rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100"
        >
          Batal
        </button>
      )}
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
