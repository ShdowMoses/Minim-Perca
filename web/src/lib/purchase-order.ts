// Mengikuti tabel suppliers dan purchase_orders di SRS. Bentuk sementara sampai list_suppliers,
// draft_purchase_order, dan send_purchase_order (Annisa) ada di API.
import { todayWib } from "./order-draft";
import { MOCK_PLAN, num, rupiah, type PlanOption } from "./production-plan";

export type Supplier = {
  id: string;
  name: string;
  fabric_type: string;
  width_cm: number;
  price_per_m: number;
  is_regular: boolean;
};

export type PurchaseOrder = {
  po_id: string;
  approval_id: string;
  version: number;
  supplier_id: string;
  meters: number;
  needed_by: string;
  total_rp: number;
};

export type PoInput = Pick<PurchaseOrder, "supplier_id" | "meters" | "needed_by">;
export type PoRejectCode = "too_expensive" | "other_supplier";

export const PO_REJECT_REASONS: { code: PoRejectCode; label: string }[] = [
  { code: "too_expensive", label: "Harga terlalu mahal" },
  { code: "other_supplier", label: "Jangan pesan ke pemasok ini" },
];

export const ORDER_DEADLINE = "2027-02-15";
const FABRIC_NEEDED_BY = "2027-02-01";
export const MAX_METERS = 10_000;

const fabric = { fabric_type: MOCK_PLAN.fabric_type, width_cm: MOCK_PLAN.fabric_width_cm };

export const MOCK_SUPPLIERS: Supplier[] = [
  {
    id: "sup-demo-1",
    name: "Toko Kain Contoh A",
    ...fabric,
    price_per_m: MOCK_PLAN.price_per_m,
    is_regular: true,
  },
  { id: "sup-demo-2", name: "Toko Kain Contoh B", ...fabric, price_per_m: 43500, is_regular: false },
  { id: "sup-demo-3", name: "Toko Kain Contoh C", ...fabric, price_per_m: 46500, is_regular: false },
];

export function findSupplier(id: string): Supplier {
  return MOCK_SUPPLIERS.find((s) => s.id === id)!;
}

export function findPlanOption(targetId: string): Omit<PlanOption, "id"> | null {
  const all = [...MOCK_PLAN.options, ...Object.values(MOCK_PLAN.replans).map((r) => r.option)];
  return all.find((o) => o.approval.target_id === targetId) ?? null;
}

export function mockDraftPurchaseOrder(
  planTargetId: string,
  input: PoInput,
  version: number,
): PurchaseOrder {
  const slug = planTargetId.replace("opsi-", "");
  return {
    ...input,
    po_id: `po-${slug}`,
    approval_id: `apv-g2-${slug}-v${version}`,
    version,
    total_rp: input.meters * findSupplier(input.supplier_id).price_per_m,
  };
}

export function firstPoInput(option: Omit<PlanOption, "id">): PoInput {
  return {
    supplier_id: MOCK_SUPPLIERS.find((s) => s.is_regular)!.id,
    meters: Math.ceil(Number(option.cost.fabric_m)),
    needed_by: FABRIC_NEEDED_BY,
  };
}

export function nextSupplier(
  code: PoRejectCode,
  current: Supplier,
  rejectedIds: string[],
): Supplier | null {
  const candidates = MOCK_SUPPLIERS.filter(
    (s) =>
      !rejectedIds.includes(s.id) &&
      (code === "other_supplier" || s.price_per_m < current.price_per_m),
  );
  return candidates.sort((a, b) => a.price_per_m - b.price_per_m)[0] ?? null;
}

export function metersError(meters: number): string | null {
  return Number.isInteger(meters) && meters >= 1 && meters <= MAX_METERS
    ? null
    : `Isi angka bulat 1–${MAX_METERS.toLocaleString("id-ID")} meter`;
}

export function neededByError(date: string): string | null {
  if (!date) return "Isi tanggal kain harus tiba";
  if (date < todayWib()) return "Tanggal sudah lewat";
  if (date > ORDER_DEADLINE) return `Melewati tenggat pesanan (${longDate(ORDER_DEADLINE)})`;
  return null;
}

export function longDate(iso: string): string {
  return new Date(`${iso}T00:00:00Z`).toLocaleDateString("id-ID", {
    day: "numeric",
    month: "long",
    year: "numeric",
    timeZone: "UTC",
  });
}

export function supplierMessage(po: PurchaseOrder): string {
  const s = findSupplier(po.supplier_id);
  return [
    `Halo ${s.name}, kami mau pesan kain:`,
    `- ${s.fabric_type}, lebar ${s.width_cm} cm`,
    `- ${num(po.meters, 0)} meter × ${rupiah(s.price_per_m)} = ${rupiah(po.total_rp)}`,
    `- Tiba paling lambat ${longDate(po.needed_by)}`,
    `No. pesanan: ${po.po_id}`,
    "Mohon konfirmasi stok dan lebar kainnya. Terima kasih.",
  ].join("\n");
}
