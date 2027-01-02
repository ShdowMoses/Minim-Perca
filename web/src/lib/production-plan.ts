// Lay dan FabricCost mengikuti api/app/schemas/plan.py. MOCK_PLAN hanya untuk rencana contoh;
// rencana dari agen ada di lib/agent.ts.
import fixture from "./fixtures/production-plan.json";
import type { PatternTemplateId, Size } from "./order-draft";

export type Marker = {
  marker_id: string;
  length_mm: number;
  efficiency_pct: number;
};

export type Lay = {
  ratio: Partial<Record<Size, number>>;
  layers: number;
  marker: Marker;
};

// Decimal dari Pydantic dikirim sebagai string.
export type FabricCost = {
  fabric_m: string;
  cost_rp: number;
  baseline_m: string | null;
  saved_m: string | null;
  saved_rp: number | null;
};

export type ApprovalStatus = "pending" | "approved" | "rejected";

export type ApprovalRequest = {
  approval_id: string;
  gate: "G1";
  tool: "lock_marker";
  target_id: string;
  payload_hash: string;
};

export type PlanOption = {
  id: string;
  title: string;
  lays: Lay[];
  efficiency_pct: number;
  cost: FabricCost;
  approval: ApprovalRequest;
};

export type PlanView = Pick<PlanOption, "id" | "title" | "lays" | "efficiency_pct" | "cost">;

export type RejectCode = "too_long" | "wasteful" | "too_many_lays";

export type Replan = {
  steps: { tool: string; text: string }[];
  option: Omit<PlanOption, "id">;
};

export type ProductionPlan = {
  order_label: string;
  template_id: PatternTemplateId;
  template_label: string;
  fabric_type: string;
  fabric_width_cm: number;
  size_qty: Record<Size, number>;
  price_per_m: number;
  end_allowance_cm: number;
  buffer_pct: number;
  consumption_m_per_piece: number;
  options: PlanOption[];
  replans: Partial<Record<RejectCode, Replan>>;
};

export const MOCK_PLAN = fixture as ProductionPlan;

export const REJECT_REASONS: { code: RejectCode; label: string }[] = [
  { code: "too_long", label: "Marker terlalu panjang untuk meja" },
  { code: "wasteful", label: "Kain masih boros" },
  { code: "too_many_lays", label: "Terlalu banyak hamparan" },
];

export type Rejection = { code: RejectCode; option: Omit<PlanOption, "id"> };

function longestMarker(option: Rejection["option"]): number {
  return Math.max(...option.lays.map((l) => l.marker.length_mm));
}

export function answersRejection(option: Rejection["option"], { code, option: old }: Rejection) {
  // Selisih tipis tidak menjawab "terlalu panjang", jadi minimal 20% lebih pendek.
  if (code === "too_long") return longestMarker(option) <= longestMarker(old) * 0.8;
  if (code === "wasteful") return Number(option.cost.fabric_m) < Number(old.cost.fabric_m);
  return option.lays.length < old.lays.length;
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
