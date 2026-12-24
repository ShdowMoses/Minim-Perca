// Mengikuti api/app/schemas/pattern.py (PatternSet).
import fixtures from "./fixtures/pattern-sets.json";
import type { PatternTemplateId, Size } from "./order-draft";

export type PatternPiece = {
  name: string;
  size: Size;
  qty_per_set: number;
  polygon_mm: [number, number][];
  grain_angle_deg: number;
  area_cm2: number;
};

export type PatternSet = {
  style: PatternTemplateId;
  seam_allowance_cm: number;
  pieces: PatternPiece[];
};

// Hasil get_pattern_set(style, semua ukuran, kampuh 1 cm) dari api/, disimpan sebagai data tiruan.
const MOCK_SETS = fixtures as unknown as Record<PatternTemplateId, PatternSet>;

export function mockGetPatternSet(style: PatternTemplateId, sizes: Size[]): PatternSet {
  const set = MOCK_SETS[style];
  return { ...set, pieces: set.pieces.filter((p) => sizes.includes(p.size)) };
}

export type Bounds = { minX: number; minY: number; width: number; height: number };

export function bounds(points: [number, number][]): Bounds {
  const xs = points.map((p) => p[0]);
  const ys = points.map((p) => p[1]);
  const minX = Math.min(...xs);
  const minY = Math.min(...ys);
  return { minX, minY, width: Math.max(...xs) - minX, height: Math.max(...ys) - minY };
}

export function toPathD(points: [number, number][]): string {
  return `M${points.map(([x, y]) => `${x},${y}`).join(" L")} Z`;
}

// Garis serat lewat tengah kotak potongan; 90 derajat = vertikal, sumbu y ke bawah.
export function grainLine(b: Bounds, angleDeg: number, ratio = 0.6) {
  const rad = (angleDeg * Math.PI) / 180;
  const dx = Math.cos(rad);
  const dy = -Math.sin(rad);
  const span = Math.abs(dx) * b.width + Math.abs(dy) * b.height;
  const half = (span * ratio) / 2;
  const cx = b.minX + b.width / 2;
  const cy = b.minY + b.height / 2;
  return { x1: cx - dx * half, y1: cy - dy * half, x2: cx + dx * half, y2: cy + dy * half };
}

export function pieceLabel(name: string): string {
  const text = name.replaceAll("_", " ");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
