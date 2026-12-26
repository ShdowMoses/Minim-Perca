// Mengikuti hasil verify() di worker/app/nesting.py. Koordinat mm, x = panjang kain, y = lebar kain.
import fixtures from "./fixtures/markers.json";
import { SIZES, type Size } from "./order-draft";

export type Placement = {
  piece_id: string;
  rotation: number;
  points: [number, number][];
};

export type NestingResult = {
  length_mm: number;
  efficiency_pct: number;
  placements: Placement[];
};

const MOCK_MARKERS = fixtures as unknown as Record<string, NestingResult>;

export function mockGetNestingResult(markerId: string): NestingResult | null {
  return MOCK_MARKERS[markerId] ?? null;
}

// piece_id berbentuk "<ukuran>-<nama potongan>", misalnya "M-badan_depan".
export function splitPieceId(pieceId: string): { size: Size | null; name: string } {
  const i = pieceId.indexOf("-");
  const size = SIZES.find((s) => s === pieceId.slice(0, i)) ?? null;
  return { size, name: pieceId.slice(i + 1) };
}
