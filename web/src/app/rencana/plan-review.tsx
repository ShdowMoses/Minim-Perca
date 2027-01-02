"use client";

import Link from "next/link";
import { useState } from "react";
import {
  AgentSteps,
  Fact,
  NoticeBox,
  RejectForm,
  StatusPill,
  type Notice,
  type Step,
  type StepStatus,
} from "@/components/gate";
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
  type ApprovalStatus,
  type PlanOption,
  type RejectCode,
  type Rejection,
} from "@/lib/production-plan";
import { ComparisonCard, LaysCard, OptionPicker, OrderSummary, savingsText } from "./plan-parts";

type Mode = "idle" | "rejecting" | "options" | "replanning";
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
        <OrderSummary plan={plan} />
        <ComparisonCard plan={plan} option={current} />
        <PatternPreview set={patternSet} sizeQty={plan.size_qty} />
        <LaysCard
          key={currentId}
          option={current}
          renderMarker={(markerId) => <MockMarker markerId={markerId} />}
        />
        <AgentSteps steps={steps} />
      </div>
    </div>
  );
}

function MockMarker({ markerId }: { markerId: string }) {
  const result = mockGetNestingResult(markerId);
  return result ? (
    <MarkerViewer result={result} fabricWidthCm={plan.fabric_width_cm} />
  ) : (
    <p className="text-xs text-neutral-500">Gambar marker belum tersedia.</p>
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
            {s && <Fact label={s.worse ? "Lebih boros" : "Hemat"} value={s.rupiah} />}
          </dl>

          {status === "approved" ? (
            <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
              <p className="font-medium">Marker dikunci. Siap dicetak.</p>
              <p className="mt-1 text-xs">Agen sudah menyiapkan draf pesanan kain (G2).</p>
              <Link
                href={`/pembelian?rencana=${approval.target_id}`}
                className="mt-3 block rounded-md bg-neutral-900 px-4 py-3 text-center font-medium text-white hover:bg-neutral-700"
              >
                Periksa pesanan kain
              </Link>
            </div>
          ) : mode === "rejecting" ? (
            <RejectForm
              reasons={REJECT_REASONS}
              onSubmit={onReject}
              onCancel={() => onMode("idle")}
            />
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
