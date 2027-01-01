// Mengikuti tabel offcuts dan offcut_listings di SRS. Bentuk sementara sampai classify_offcut
// dan publish_offcut_listing (Annisa) ada di API.
import { rupiah } from "./production-plan";

export const SIZE_CLASSES = [
  { id: "kecil", label: "Kecil", hint: "di bawah 10 cm", use: "isian bantal dan kain lap" },
  { id: "sedang", label: "Sedang", hint: "10–30 cm", use: "kerajinan patchwork dan pouch" },
  { id: "besar", label: "Besar", hint: "di atas 30 cm", use: "tas kecil dan baju anak" },
] as const;
export type SizeClass = (typeof SIZE_CLASSES)[number]["id"];

type PriceRange = { min: number; suggested: number; max: number };

export const PRICE_PER_KG = {
  "Combed 30s": {
    kecil: { min: 3000, suggested: 4000, max: 5000 },
    sedang: { min: 7000, suggested: 9000, max: 11000 },
    besar: { min: 13000, suggested: 16000, max: 19000 },
  },
  "Katun drill": {
    kecil: { min: 3000, suggested: 4500, max: 6000 },
    sedang: { min: 8000, suggested: 10000, max: 12000 },
    besar: { min: 15000, suggested: 18000, max: 21000 },
  },
  "Katun poplin": {
    kecil: { min: 3500, suggested: 5000, max: 6500 },
    sedang: { min: 9000, suggested: 11000, max: 13000 },
    besar: { min: 16000, suggested: 19000, max: 22000 },
  },
} satisfies Record<string, Record<SizeClass, PriceRange>>;
export type Material = keyof typeof PRICE_PER_KG;
export const MATERIALS = Object.keys(PRICE_PER_KG) as Material[];

export type Offcut = {
  material: Material;
  color: string;
  size_class: SizeClass;
  weight_kg: number;
};

export type OfferDraft = {
  listing_id: string;
  approval_id: string;
  version: number;
  price_rp: number;
  description: string;
};

export type Listing = Offcut & {
  public_slug: string;
  price_rp: number;
  description: string;
  photo_url: string | null;
  swatch: string;
};

export type Sample = Offcut & { id: string; label: string; swatch: string; ai_confidence: number };

export const OFFCUT_SAMPLES: Sample[] = [
  {
    id: "contoh-1",
    label: "Perca kaos navy",
    material: "Combed 30s",
    color: "Navy",
    size_class: "sedang",
    weight_kg: 6.5,
    swatch: "#1e3a5f",
    ai_confidence: 0.93,
  },
  {
    id: "contoh-2",
    label: "Perca krem kurang jelas",
    material: "Katun poplin",
    color: "Krem",
    size_class: "kecil",
    weight_kg: 3,
    swatch: "#d9c7a0",
    ai_confidence: 0.58,
  },
];
export const LOW_CONFIDENCE = 0.7;

export const SELLER = { name: "Konveksi Contoh", contact: "perca@konveksi.example" };
export const MAX_WEIGHT_KG = 1000;
export const MAX_PRICE_RP = 100_000_000;
export const MAX_COLOR_CHARS = 30;
export const MAX_DESCRIPTION_CHARS = 300;

export const OFFER_REJECT_REASONS = [
  { code: "too_cheap", label: "Harga terlalu murah" },
  { code: "too_expensive", label: "Harga terlalu mahal" },
] as const;
export type OfferRejectCode = (typeof OFFER_REJECT_REASONS)[number]["code"];

export function sizeClass(id: SizeClass) {
  return SIZE_CLASSES.find((c) => c.id === id)!;
}

export function kg(n: number): string {
  return `${n.toLocaleString("id-ID", { maximumFractionDigits: 1 })} kg`;
}

export function priceRange(o: Offcut): PriceRange {
  const r = PRICE_PER_KG[o.material][o.size_class];
  const total = (perKg: number) => Math.round(perKg * o.weight_kg);
  return { min: total(r.min), suggested: total(r.suggested), max: total(r.max) };
}

export function perKg(priceRp: number, weightKg: number): string {
  return `${rupiah(Math.round(priceRp / weightKg))}/kg`;
}

export function weightError(weight: number): string | null {
  return weight >= 0.1 && weight <= MAX_WEIGHT_KG
    ? null
    : `Isi berat 0,1–${MAX_WEIGHT_KG.toLocaleString("id-ID")} kg`;
}

export function priceError(price: number): string | null {
  return Number.isInteger(price) && price >= 1 && price <= MAX_PRICE_RP
    ? null
    : `Isi harga bulat ${rupiah(1)}–${rupiah(MAX_PRICE_RP)}`;
}

export function firstDescription(o: Offcut): string {
  const size = sizeClass(o.size_class);
  return `Perca ${o.material} warna ${o.color.trim().toLowerCase()}, potongan ${size.label.toLowerCase()} (${size.hint}). Cocok untuk ${size.use}.`;
}

export function mockOffer(
  id: string,
  version: number,
  price_rp: number,
  description: string,
): OfferDraft {
  return {
    listing_id: `prc-${id}`,
    approval_id: `apv-g3-${id}-v${version}`,
    version,
    price_rp,
    description,
  };
}

// Harga baru tetap di dalam rentang tabel referensi (BR-07).
export function repriced(code: OfferRejectCode, o: Offcut, current: number): number | null {
  const { min, suggested, max } = priceRange(o);
  if (code === "too_cheap") return [suggested, max].find((p) => p > current) ?? null;
  return [suggested, min].find((p) => p < current) ?? null;
}

const seed = (slug: string, swatch: string, price_rp: number, o: Offcut): Listing => ({
  ...o,
  public_slug: slug,
  price_rp,
  description: firstDescription(o),
  photo_url: null,
  swatch,
});

export const SEED_LISTINGS: Listing[] = [
  seed("contoh-drill-khaki", "#a58a5b", 144000, {
    material: "Katun drill",
    color: "Khaki",
    size_class: "besar",
    weight_kg: 8,
  }),
  seed("contoh-combed-merah", "#b3392f", 108000, {
    material: "Combed 30s",
    color: "Merah",
    size_class: "sedang",
    weight_kg: 12,
  }),
  seed("contoh-poplin-putih", "#eceae4", 25000, {
    material: "Katun poplin",
    color: "Putih",
    size_class: "kecil",
    weight_kg: 5,
  }),
];
