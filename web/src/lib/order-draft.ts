// Mengikuti api/app/schemas/order.py (OrderDraft).

export const SIZES = ["S", "M", "L", "XL", "XXL"] as const;
export type Size = (typeof SIZES)[number];

export const PATTERN_TEMPLATES = [
  { id: "kaos", label: "Kaos oblong" },
  { id: "kemeja", label: "Kemeja pendek" },
  { id: "rok", label: "Rok kerja" },
] as const;
export type PatternTemplateId = (typeof PATTERN_TEMPLATES)[number]["id"];

export const FABRIC_WIDTH_MIN_CM = 50;
export const FABRIC_WIDTH_MAX_CM = 320;
export const MAX_TOTAL_QTY = 5000; // sama dengan MAX_TOTAL di plan_lays

export type RequiredField =
  | "template_id"
  | "fabric_type"
  | "fabric_width_cm"
  | "needed_by"
  | "size_qty";

export type OrderDraft = {
  customer_label: string | null;
  template_id: PatternTemplateId | null;
  fabric_type: string | null;
  fabric_width_cm: number | null;
  needed_by: string | null;
  size_qty: Record<Size, number>;
  stated_total: number | null;
  warnings: string[];
  missing_fields: RequiredField[];
};

export const FIELD_LABELS: Record<RequiredField, string> = {
  template_id: "Model pola",
  fabric_type: "Jenis kain",
  fabric_width_cm: "Lebar kain",
  needed_by: "Tenggat",
  size_qty: "Rincian ukuran",
};

export function totalQty(sizeQty: Record<Size, number>): number {
  return SIZES.reduce((sum, s) => sum + sizeQty[s], 0);
}

export function missingFields(d: Omit<OrderDraft, "missing_fields">): RequiredField[] {
  const missing: RequiredField[] = [];
  if (!d.template_id) missing.push("template_id");
  if (!d.fabric_type?.trim()) missing.push("fabric_type");
  if (!d.fabric_width_cm) missing.push("fabric_width_cm");
  if (!d.needed_by) missing.push("needed_by");
  if (totalQty(d.size_qty) === 0) missing.push("size_qty");
  return missing;
}

export function withMissingFields(d: Omit<OrderDraft, "missing_fields">): OrderDraft {
  return { ...d, missing_fields: missingFields(d) };
}

export function emptyDraft(): OrderDraft {
  return withMissingFields({
    customer_label: null,
    template_id: null,
    fabric_type: null,
    fabric_width_cm: null,
    needed_by: null,
    size_qty: { S: 0, M: 0, L: 0, XL: 0, XXL: 0 },
    stated_total: null,
    warnings: [],
  });
}

export function widthError(width: number | null): string | null {
  if (width === null) return null;
  if (width < FABRIC_WIDTH_MIN_CM || width > FABRIC_WIDTH_MAX_CM) {
    return `Lebar kain harus ${FABRIC_WIDTH_MIN_CM}–${FABRIC_WIDTH_MAX_CM} cm`;
  }
  return null;
}

export function todayWib(): string {
  return new Date(Date.now() + 7 * 60 * 60 * 1000).toISOString().slice(0, 10);
}

export function deadlineError(neededBy: string | null): string | null {
  return neededBy !== null && neededBy < todayWib() ? "Tenggat sudah lewat" : null;
}

export function totalError(total: number): string | null {
  return total > MAX_TOTAL_QTY
    ? `Total maksimal ${MAX_TOTAL_QTY.toLocaleString("id-ID")} pcs per pesanan`
    : null;
}

export const SAMPLE_MESSAGES = {
  lengkap:
    "Kak, kaos polos 120 pcs ya. S 30, M 50, L 40. Bahan combed 30s lebar 180. Tambah 10 XL, yang M kurangi 5. Butuh 15 Februari.",
  tanpaLebar:
    "Siang kak, pesan kemeja pendek seragam 80 pcs: M 30, L 35, XL 15. Kain katun drill warna navy. Bisa jadi tanggal 20 Februari?",
} as const;

const MOCK_DRAFTS: Record<keyof typeof SAMPLE_MESSAGES, Omit<OrderDraft, "missing_fields">> = {
  lengkap: {
    customer_label: null,
    template_id: "kaos",
    fabric_type: "Combed 30s",
    fabric_width_cm: 180,
    needed_by: "2027-02-15",
    size_qty: { S: 30, M: 45, L: 40, XL: 10, XXL: 0 },
    stated_total: 120,
    warnings: [],
  },
  tanpaLebar: {
    customer_label: null,
    template_id: "kemeja",
    fabric_type: "Katun drill navy",
    fabric_width_cm: null,
    needed_by: "2027-02-20",
    size_qty: { S: 0, M: 30, L: 35, XL: 15, XXL: 0 },
    stated_total: 80,
    warnings: [],
  },
};

export function mockParseOrder(text: string): OrderDraft {
  const trimmed = text.trim();
  for (const key of Object.keys(SAMPLE_MESSAGES) as (keyof typeof SAMPLE_MESSAGES)[]) {
    if (trimmed === SAMPLE_MESSAGES[key]) {
      const d = MOCK_DRAFTS[key];
      return withMissingFields({ ...d, size_qty: { ...d.size_qty } });
    }
  }
  return emptyDraft();
}
