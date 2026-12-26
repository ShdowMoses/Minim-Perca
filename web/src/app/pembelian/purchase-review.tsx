"use client";

import Link from "next/link";
import { useState } from "react";
import {
  AgentSteps,
  Fact,
  NoticeBox,
  RejectForm,
  StatusPill,
  card,
  type Notice,
  type Step,
  type StepStatus,
} from "@/components/gate";
import { todayWib } from "@/lib/order-draft";
import { MOCK_PLAN, num, rupiah, type PlanOption } from "@/lib/production-plan";
import {
  MAX_METERS,
  MOCK_SUPPLIERS,
  ORDER_DEADLINE,
  PO_REJECT_REASONS,
  findSupplier,
  firstPoInput,
  longDate,
  metersError,
  mockDraftPurchaseOrder,
  neededByError,
  nextSupplier,
  supplierMessage,
  type PoInput,
  type PurchaseOrder,
} from "@/lib/purchase-order";

type Option = Omit<PlanOption, "id">;
type Status = "pending" | "redrafting" | "sending" | "sent" | "rejected";
type Mode = "idle" | "rejecting" | "editing";

const plan = MOCK_PLAN;
const AGENT_MS = 1200;

const approvalStep = (version: number): Step => ({
  tool: "request_approval",
  text: `Minta persetujuan G2 (draf ${version})`,
  status: "menunggu",
});

const INITIAL_STEPS: Step[] = [
  { tool: "lock_marker", text: "Mengunci marker", status: "selesai" },
  { tool: "list_suppliers", text: "Mencari pemasok dan harga", status: "selesai" },
  { tool: "draft_purchase_order", text: "Menyusun pesanan kain", status: "selesai" },
  approvalStep(1),
];

export function PurchaseReview({ option }: { option: Option }) {
  const targetId = option.approval.target_id;
  const [po, setPo] = useState(() => mockDraftPurchaseOrder(targetId, firstPoInput(option), 1));
  const [status, setStatus] = useState<Status>("pending");
  const [mode, setMode] = useState<Mode>("idle");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [rejectedIds, setRejectedIds] = useState<string[]>([]);
  const [steps, setSteps] = useState<Step[]>(INITIAL_STEPS);

  function finishLastStep(result: StepStatus, ...added: Step[]) {
    setSteps((prev) => [
      ...prev.slice(0, -1),
      { ...prev[prev.length - 1], status: result },
      ...added,
    ]);
  }

  function approve() {
    setStatus("sending");
    setNotice(null);
    finishLastStep("disetujui", {
      tool: "send_purchase_order",
      text: "Mengirim pesanan ke pemasok tiruan",
      status: "jalan",
    });
    setTimeout(() => {
      setStatus("sent");
      finishLastStep("selesai");
    }, AGENT_MS);
  }

  function redraft(input: PoInput, reply: string) {
    const version = po.version + 1;
    setStatus("redrafting");
    setTimeout(() => {
      setPo(mockDraftPurchaseOrder(targetId, input, version));
      setStatus("pending");
      setNotice({ tone: "info", text: reply });
      finishLastStep("selesai", approvalStep(version));
    }, AGENT_MS);
  }

  function edit(input: PoInput) {
    setMode("idle");
    // Setelah ditolak, permintaan lama sudah tertutup sehingga cukup menambah langkah baru.
    const step: Step = {
      tool: "draft_purchase_order",
      text: "Menyusun ulang dengan perubahanmu",
      status: "jalan",
    };
    if (status === "rejected") setSteps((prev) => [...prev, step]);
    else finishLastStep("diganti", step);
    redraft(input, "Draf diperbarui sesuai perubahanmu. Persetujuan untuk draf lama tidak berlaku.");
  }

  function reject(reason: string) {
    setMode("idle");
    const code = PO_REJECT_REASONS.find((r) => r.label === reason)?.code;
    if (!code) {
      setStatus("rejected");
      finishLastStep("ditolak");
      setNotice({
        tone: "warning",
        text: `Alasanmu: "${reason}". Mode tiruan belum bisa menyusun ulang dari alasan yang ditulis sendiri.`,
      });
      return;
    }

    const rejected = [...rejectedIds, po.supplier_id];
    setRejectedIds(rejected);
    const next = nextSupplier(code, findSupplier(po.supplier_id), rejected);
    if (!next) {
      setStatus("rejected");
      finishLastStep("ditolak", {
        tool: "list_suppliers",
        text: "Tidak ada pemasok lain yang sesuai",
        status: "selesai",
      });
      setNotice({
        tone: "warning",
        text: `Agen tidak menemukan pemasok lain yang sesuai alasanmu: ${reason}`,
      });
      return;
    }
    finishLastStep(
      "ditolak",
      { tool: "list_suppliers", text: "Mencari pemasok lain", status: "selesai" },
      { tool: "draft_purchase_order", text: "Menyusun ulang pesanan kain", status: "jalan" },
    );
    redraft(
      { supplier_id: next.id, meters: po.meters, needed_by: po.needed_by },
      `Diganti ke ${next.name} karena: ${reason}`,
    );
  }

  return (
    <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800 lg:col-span-2">
        Mode tiruan: tidak ada pesanan yang benar-benar dikirim. Pemasok dan harga adalah data contoh
        sintetis.
      </p>

      <aside className="lg:order-2">
        <div className="lg:sticky lg:top-4">
          <PoApprovalCard
            key={po.version}
            po={po}
            fabricM={Number(option.cost.fabric_m)}
            status={status}
            mode={mode}
            notice={notice}
            onApprove={approve}
            onReject={reject}
            onEdit={edit}
            onMode={setMode}
          />
        </div>
      </aside>

      <div className="min-w-0 space-y-4 lg:order-1">
        <FabricNeed option={option} meters={po.meters} />
        <SupplierTable
          po={po}
          rejected={status === "rejected"}
          rejectedIds={rejectedIds}
        />
        <section className={card}>
          <h2 className="text-sm font-medium">
            {status === "sent" ? "Pesan yang dikirim ke pemasok" : "Pesan untuk pemasok"}
          </h2>
          <p className="mt-3 whitespace-pre-line break-words rounded-md bg-neutral-50 p-3 text-sm">
            {supplierMessage(po)}
          </p>
        </section>
        <AgentSteps steps={steps} />
      </div>
    </div>
  );
}

function PoApprovalCard({
  po,
  fabricM,
  status,
  mode,
  notice,
  onApprove,
  onReject,
  onEdit,
  onMode,
}: {
  po: PurchaseOrder;
  fabricM: number;
  status: Status;
  mode: Mode;
  notice: Notice | null;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onEdit: (input: PoInput) => void;
  onMode: (m: Mode) => void;
}) {
  const supplier = findSupplier(po.supplier_id);
  const working = status === "redrafting" || status === "sending";
  const idle = () => onMode("idle");

  return (
    <section className="rounded-lg border-2 border-neutral-900 bg-white p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
          Gerbang G2 · Kirim pesanan kain
        </h2>
        <StatusPill status={working ? "jalan" : status} />
      </div>

      <p className="mt-3 text-base font-semibold">{supplier.name}</p>
      <p className="text-sm text-neutral-600">
        {supplier.fabric_type} lebar {supplier.width_cm} cm
      </p>
      <p className="mt-2 text-2xl font-semibold">{rupiah(po.total_rp)}</p>
      <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
        <Fact label="Jumlah" value={`${num(po.meters, 0)} m`} />
        <Fact label="Harga/m" value={rupiah(supplier.price_per_m)} />
        <Fact label="Paling lambat" value={longDate(po.needed_by)} />
      </dl>

      <div aria-live="polite">
        {notice && !working && <NoticeBox notice={notice} />}
        {po.meters < fabricM && (
          <NoticeBox
            notice={{
              tone: "warning",
              text: `Kurang ${num(fabricM - po.meters, 2)} m dari kebutuhan. Pastikan sisanya sudah ada di stokmu.`,
            }}
          />
        )}
        {working && (
          <p className="mt-4 text-sm text-neutral-700">
            {status === "sending" ? "Mengirim pesanan ke pemasok…" : "Agen menyusun ulang pesanan…"}
          </p>
        )}
        {status === "sent" && (
          <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
            <p className="font-medium">Pesanan terkirim ke pemasok tiruan.</p>
            <p className="mt-1 text-xs">Persetujuan ini sudah dipakai dan tidak bisa dipakai lagi.</p>
            <Link
              href="/perca/catat"
              className="mt-3 block rounded-md bg-neutral-900 px-4 py-3 text-center font-medium text-white hover:bg-neutral-700"
            >
              Selesai potong? Catat perca
            </Link>
          </div>
        )}
      </div>

      {working || status === "sent" ? null : mode === "editing" ? (
        <EditForm po={po} onSubmit={onEdit} onCancel={idle} />
      ) : mode === "rejecting" ? (
        <RejectForm reasons={PO_REJECT_REASONS} onSubmit={onReject} onCancel={idle} />
      ) : status === "rejected" ? (
        <div className="mt-4 text-sm">
          <p>Pesanan tidak dikirim.</p>
          <button
            type="button"
            onClick={() => onMode("editing")}
            className="mt-2 w-full rounded-md border border-neutral-300 px-4 py-2.5 hover:bg-neutral-100"
          >
            Ubah draf
          </button>
        </div>
      ) : (
        <div className="mt-4 space-y-2">
          <button
            type="button"
            onClick={onApprove}
            className="w-full rounded-md bg-neutral-900 px-4 py-3 text-sm font-medium text-white hover:bg-neutral-700"
          >
            Setujui dan kirim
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
              onClick={() => onMode("editing")}
              className="rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100"
            >
              Ubah draf
            </button>
          </div>
        </div>
      )}

      <p className="mt-3 break-all text-[11px] text-neutral-400">
        {po.approval_id} · target {po.po_id} · draf {po.version}
      </p>
    </section>
  );
}

function EditForm({
  po,
  onSubmit,
  onCancel,
}: {
  po: PurchaseOrder;
  onSubmit: (input: PoInput) => void;
  onCancel: () => void;
}) {
  const [supplierId, setSupplierId] = useState(po.supplier_id);
  const [meters, setMeters] = useState(String(po.meters));
  const [neededBy, setNeededBy] = useState(po.needed_by);

  const mError = metersError(Number(meters));
  const dError = neededByError(neededBy);
  const changed =
    supplierId !== po.supplier_id || Number(meters) !== po.meters || neededBy !== po.needed_by;
  const input =
    "mt-1 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none";

  return (
    <form
      noValidate
      className="mt-4 space-y-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit({ supplier_id: supplierId, meters: Number(meters), needed_by: neededBy });
      }}
    >
      <label className="block">
        Pemasok
        <select value={supplierId} onChange={(e) => setSupplierId(e.target.value)} className={input}>
          {MOCK_SUPPLIERS.map((s) => (
            <option key={s.id} value={s.id}>
              {s.name} · {rupiah(s.price_per_m)}/m
            </option>
          ))}
        </select>
      </label>
      <label className="block">
        Jumlah (meter)
        <input
          type="number"
          inputMode="numeric"
          min={1}
          max={MAX_METERS}
          value={meters}
          onChange={(e) => setMeters(e.target.value)}
          aria-invalid={mError !== null}
          className={input}
        />
        {mError && <span className="mt-1 block text-xs text-red-700">{mError}</span>}
      </label>
      <label className="block">
        Kain tiba paling lambat
        <input
          type="date"
          min={todayWib()}
          max={ORDER_DEADLINE}
          value={neededBy}
          onChange={(e) => setNeededBy(e.target.value)}
          aria-invalid={dError !== null}
          className={input}
        />
        {dError && <span className="mt-1 block text-xs text-red-700">{dError}</span>}
      </label>
      <div className="grid grid-cols-2 gap-2">
        <button
          type="button"
          onClick={onCancel}
          className="rounded-md border border-neutral-300 px-4 py-2.5 hover:bg-neutral-100"
        >
          Batal
        </button>
        <button
          type="submit"
          disabled={!changed || mError !== null || dError !== null}
          className="rounded-md bg-neutral-900 px-4 py-2.5 font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300"
        >
          Perbarui draf
        </button>
      </div>
    </form>
  );
}

function FabricNeed({ option, meters }: { option: Option; meters: number }) {
  const endM = plan.end_allowance_cm / 100;
  const rows = option.lays.map((l) => ({
    length: l.marker.length_mm / 1000,
    layers: l.layers,
    total: (l.marker.length_mm / 1000 + endM) * l.layers,
  }));
  const need = Number(option.cost.fabric_m);
  const buffer = need - rows.reduce((n, r) => n + r.total, 0);

  return (
    <section className={card}>
      <div className="flex items-start justify-between gap-2">
        <h2 className="text-sm font-medium">Kebutuhan kain</h2>
        <span className="shrink-0 rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-800">
          Simulasi
        </span>
      </div>
      <p className="mt-1 text-sm text-neutral-600">
        {plan.order_label} · marker disetujui: {option.title}
      </p>
      <dl className="mt-3 divide-y divide-neutral-100 text-sm">
        {rows.map((r, i) => (
          <Row
            key={i}
            label={`Hamparan ${i + 1}`}
            note={`(${num(r.length, 2)} m + ${plan.end_allowance_cm} cm) × ${r.layers} lapis`}
            value={`${num(r.total, 2)} m`}
          />
        ))}
        <Row label="Cadangan" note={`${plan.buffer_pct}%`} value={`${num(buffer, 2)} m`} />
        <Row label="Total kebutuhan" value={`${num(need, 2)} m`} strong />
        <Row label="Dipesan" note="dalam meter utuh" value={`${num(meters, 0)} m`} strong />
      </dl>
    </section>
  );
}

function Row({
  label,
  note,
  value,
  strong,
}: {
  label: string;
  note?: string;
  value: string;
  strong?: boolean;
}) {
  return (
    <div className={`flex justify-between gap-3 py-2 ${strong ? "font-medium" : ""}`}>
      <dt>
        {label} {note && <span className="text-xs font-normal text-neutral-500">{note}</span>}
      </dt>
      <dd className="shrink-0">{value}</dd>
    </div>
  );
}

function SupplierTable({
  po,
  rejected,
  rejectedIds,
}: {
  po: PurchaseOrder;
  rejected: boolean;
  rejectedIds: string[];
}) {
  return (
    <section className={card}>
      <h2 className="text-sm font-medium">Perbandingan pemasok</h2>
      <p className="mt-1 text-xs text-neutral-500">
        Agen mendahulukan pemasok langganan. Harga diambil dari tabel pemasok, bukan perkiraan AI.
      </p>
      <ul className="mt-3 divide-y divide-neutral-100 text-sm">
        {MOCK_SUPPLIERS.map((s) => {
          const tag =
            s.id === po.supplier_id && !rejected ? "Dipilih" : rejectedIds.includes(s.id) ? "Ditolak" : null;
          return (
            <li key={s.id} className="flex items-start justify-between gap-3 py-2">
              <div className="min-w-0">
                <p className={tag === "Dipilih" ? "font-medium" : ""}>
                  {s.name}
                  {tag && (
                    <span
                      className={`ml-2 rounded px-1.5 py-0.5 text-xs font-normal ${tag === "Dipilih" ? "bg-green-50 text-green-700" : "bg-red-50 text-red-700"}`}
                    >
                      {tag}
                    </span>
                  )}
                </p>
                <p className="text-xs text-neutral-500">
                  {s.is_regular && "Langganan · "}
                  {rupiah(s.price_per_m)}/m
                </p>
              </div>
              <p className="shrink-0">{rupiah(s.price_per_m * po.meters)}</p>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
