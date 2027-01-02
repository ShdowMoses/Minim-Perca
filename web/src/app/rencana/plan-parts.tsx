"use client";

import { useState } from "react";
import { card } from "@/components/gate";
import { SIZES, type Size } from "@/lib/order-draft";
import { num, pieces, rupiah, type FabricCost, type PlanView } from "@/lib/production-plan";

export type PlanInfo = {
  order_label: string;
  template_label: string;
  fabric_type: string;
  fabric_width_cm: number;
  size_qty: Record<Size, number>;
  price_per_m: number;
  end_allowance_cm: number;
  buffer_pct: number;
};

export function OrderSummary({ plan }: { plan: PlanInfo }) {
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

// null kalau tidak ada pembanding cara manual (BR-06).
export function savingsText(cost: FabricCost) {
  if (cost.baseline_m === null || cost.saved_m === null || cost.saved_rp === null) return null;
  const worse = Number(cost.saved_m) < 0;
  return {
    worse,
    label: worse ? "lebih boros" : "lebih hemat",
    meters: `${num(Math.abs(Number(cost.saved_m)), 2)} m`,
    percent: `${num(Math.abs(Number(cost.saved_m) / Number(cost.baseline_m)) * 100)}%`,
    rupiah: rupiah(Math.abs(cost.saved_rp)),
  };
}

export function ComparisonCard({ plan, option }: { plan: PlanInfo; option: PlanView }) {
  const s = savingsText(option.cost);
  if (!s) return <NoBaselineCard plan={plan} option={option} />;

  const manual = Number(option.cost.baseline_m);
  const agent = Number(option.cost.fabric_m);
  const max = Math.max(manual, agent);
  const total = SIZES.reduce((n, size) => n + plan.size_qty[size], 0);
  const rows = [
    {
      label: "Cara manual",
      m: manual,
      note: `${num(manual / total, 2)} m × ${total} pcs`,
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

function NoBaselineCard({ plan, option }: { plan: PlanInfo; option: PlanView }) {
  return (
    <section className={card}>
      <h2 className="text-sm font-medium">Kebutuhan kain (opsi {option.id})</h2>
      <p className="mt-2 text-lg font-semibold">
        {num(Number(option.cost.fabric_m), 2)} m · {rupiah(option.cost.cost_rp)}
      </p>
      <p className="mt-1 text-xs text-neutral-500">
        Belum ada data pemakaian kain cara manual untuk model ini, jadi penghematannya tidak
        dihitung. Harga kain contoh {rupiah(plan.price_per_m)}/m, sudah termasuk kelonggaran{" "}
        {plan.end_allowance_cm} cm per lapis dan cadangan {plan.buffer_pct}%.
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

export function LaysCard({
  option,
  renderMarker,
}: {
  option: PlanView;
  renderMarker: (markerId: string) => React.ReactNode;
}) {
  const [index, setIndex] = useState(0);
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
            key={i}
            type="button"
            aria-pressed={i === index}
            onClick={() => setIndex(i)}
            className={`rounded-full border px-3 py-1 text-xs ${i === index ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
          >
            Hamparan {i + 1} · {num(lay.marker.length_mm / 1000, 2)} m
          </button>
        ))}
      </div>
      {renderMarker(option.lays[index].marker.marker_id)}
    </section>
  );
}

export function OptionPicker({
  options,
  onChoose,
  onCancel,
}: {
  options: PlanView[];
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
