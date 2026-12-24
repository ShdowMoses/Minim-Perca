// Data tiruan sintetis untuk layar Rencana produksi. Bentuk sementara sampai
// output plan_lays/run_nesting (Sandi) dan API approvals (Annisa) tersedia.
import type { Size } from "./order-draft";

export type Lay = {
  ratio: Partial<Record<Size, number>>;
  layers: number;
  marker_length_m: number;
};

export type PlanOption = {
  id: string;
  marker_id: string;
  title: string;
  reason: string;
  lays: Lay[];
  fabric_m: number;
  efficiency_pct: number;
};

export type ManualBaseline = {
  fabric_m: number;
  efficiency_pct: number;
};

export type ApprovalStatus = "pending" | "approved" | "rejected";

export type ApprovalRequest = {
  approval_id: string;
  gate: "G1";
  tool: "lock_marker";
  target_id: string;
  payload_hash: string;
  status: ApprovalStatus;
};

export type ProductionPlan = {
  order_label: string;
  template_label: string;
  fabric_type: string;
  fabric_width_cm: number;
  size_qty: Record<Size, number>;
  price_per_m: number;
  manual: ManualBaseline;
  options: PlanOption[];
};

export const MOCK_PLAN: ProductionPlan = {
  order_label: "Pesanan #DEMO-001",
  template_label: "Kaos oblong",
  fabric_type: "Combed 30s",
  fabric_width_cm: 180,
  size_qty: { S: 30, M: 45, L: 40, XL: 10, XXL: 0 },
  price_per_m: 45000,
  manual: { fabric_m: 81.2, efficiency_pct: 79.1 },
  options: [
    {
      id: "A",
      marker_id: "mk-demo-001-a",
      title: "Paling hemat kain",
      reason: "Dua hamparan; ukuran besar dan kecil disusun berselang supaya celah terisi.",
      lays: [
        { ratio: { S: 1, M: 1, L: 1, XL: 1 }, layers: 10, marker_length_m: 2.62 },
        { ratio: { S: 4, M: 7, L: 6 }, layers: 5, marker_length_m: 9.68 },
      ],
      fabric_m: 74.6,
      efficiency_pct: 86.1,
    },
    {
      id: "B",
      marker_id: "mk-demo-001-b",
      title: "Marker pendek, muat meja 4 m",
      reason: "Tiga hamparan dengan marker paling panjang 3,05 m. Kain sedikit lebih banyak.",
      lays: [
        { ratio: { S: 1, M: 1, L: 1, XL: 1 }, layers: 10, marker_length_m: 2.7 },
        { ratio: { S: 1, M: 2, L: 2 }, layers: 15, marker_length_m: 3.05 },
        { ratio: { S: 1, M: 1 }, layers: 5, marker_length_m: 1.29 },
      ],
      fabric_m: 79.2,
      efficiency_pct: 81.1,
    },
  ],
};

export const MOCK_APPROVALS: Record<string, ApprovalRequest> = {
  A: {
    approval_id: "apv-demo-g1-a",
    gate: "G1",
    tool: "lock_marker",
    target_id: "mk-demo-001-a",
    payload_hash: "9f2c4e81b07a5d3361e8c0f4a2b97d15e6c3a8f0712d49be5c06a1f38d27e4b9",
    status: "pending",
  },
  B: {
    approval_id: "apv-demo-g1-b",
    gate: "G1",
    tool: "lock_marker",
    target_id: "mk-demo-001-b",
    payload_hash: "4b81d0e7f3a26c59e1047b8d2fa3c6e95d10b7a4e28f63c1a9d5e0742bc8f61d",
    status: "pending",
  },
};

export const REJECT_REASONS = [
  "Marker terlalu panjang untuk meja",
  "Kain masih boros",
  "Terlalu banyak hamparan",
] as const;

export function savings(option: PlanOption, manual: ManualBaseline, pricePerM: number) {
  const meters = manual.fabric_m - option.fabric_m;
  return {
    meters,
    percent: (meters / manual.fabric_m) * 100,
    rupiah: Math.round(meters * pricePerM),
  };
}

export function pieces(lay: Lay): number {
  return Object.values(lay.ratio).reduce((n, r) => n + (r ?? 0), 0) * lay.layers;
}

const rupiahFmt = new Intl.NumberFormat("id-ID", {
  style: "currency",
  currency: "IDR",
  maximumFractionDigits: 0,
});

export function rupiah(n: number): string {
  return rupiahFmt.format(n);
}

export function num(n: number, digits = 1): string {
  return n.toLocaleString("id-ID", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
}
