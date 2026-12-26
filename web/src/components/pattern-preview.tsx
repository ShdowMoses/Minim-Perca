"use client";

import { useState } from "react";
import { SIZES, type Size } from "@/lib/order-draft";
import {
  bounds,
  grainLine,
  pieceLabel,
  toPathD,
  type PatternPiece,
  type PatternSet,
} from "@/lib/pattern-set";
import { num } from "@/lib/production-plan";

const MAX_H_PX = 160;
const MAX_W_PX = 120;

export function PatternPreview({
  set,
  sizeQty,
}: {
  set: PatternSet;
  sizeQty: Record<Size, number>;
}) {
  const sizes = SIZES.filter((s) => sizeQty[s] > 0 && set.pieces.some((p) => p.size === s));
  const [active, setActive] = useState<Size | null>(sizes[0] ?? null);

  if (!active) return null;

  const all = set.pieces.map((p) => bounds(p.polygon_mm));
  const scale = Math.min(
    MAX_H_PX / Math.max(...all.map((b) => b.height)),
    MAX_W_PX / Math.max(...all.map((b) => b.width)),
  );
  const pieces = set.pieces.filter((p) => p.size === active);
  const perGarment = pieces.reduce((n, p) => n + p.qty_per_set, 0);

  return (
    <section className="rounded-lg border border-neutral-200 bg-white p-4">
      <h2 className="text-sm font-medium">Pratinjau potongan pola</h2>
      <p className="mt-0.5 text-xs text-neutral-500">
        Kampuh {set.seam_allowance_cm} cm sudah termasuk. Skala sama untuk semua ukuran.
      </p>

      <div role="tablist" aria-label="Ukuran" className="mt-3 flex flex-wrap gap-2">
        {sizes.map((s) => (
          <button
            key={s}
            type="button"
            role="tab"
            aria-selected={s === active}
            onClick={() => setActive(s)}
            className={`rounded-full border px-3 py-1 text-xs ${s === active ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
          >
            {s} · {sizeQty[s]} pcs
          </button>
        ))}
      </div>

      <p className="mt-3 text-xs text-neutral-600">
        {perGarment} potongan per baju, {perGarment * sizeQty[active]} potongan untuk ukuran{" "}
        {active}.
      </p>

      <ul role="tabpanel" className="mt-3 grid grid-cols-2 gap-3 sm:grid-cols-4">
        {pieces.map((p) => (
          <PieceCard key={p.name} piece={p} scale={scale} garments={sizeQty[active]} />
        ))}
      </ul>

      <p className="mt-3 flex items-center gap-2 text-xs text-neutral-600">
        <svg width="28" height="10" aria-hidden="true">
          <line x1="3" y1="5" x2="25" y2="5" stroke="#dc2626" strokeWidth="1.5" />
          <path d="M0,5 L5,2 L5,8 Z M28,5 L23,2 L23,8 Z" fill="#dc2626" />
        </svg>
        Arah serat: sejajar panjang kain saat dipotong.
      </p>
      {pieces.some((p) => p.name === "rib_leher") && (
        <p className="mt-1 text-xs text-neutral-600">
          Rib leher memakai bahan lain, jadi tidak masuk hitungan kain.
        </p>
      )}
    </section>
  );
}

function PieceCard({
  piece,
  scale,
  garments,
}: {
  piece: PatternPiece;
  scale: number;
  garments: number;
}) {
  const b = bounds(piece.polygon_mm);
  const g = grainLine(b, piece.grain_angle_deg);
  const pad = 6 / scale;
  const label = pieceLabel(piece.name);

  return (
    <li className="flex min-w-0 flex-col rounded-md border border-neutral-100 bg-neutral-50 p-2">
      <div className="flex min-h-24 flex-1 items-center justify-center">
        <svg
          role="img"
          className="h-auto max-w-full"
          aria-label={`${label}, ${num(b.width / 10)} × ${num(b.height / 10)} cm`}
          width={(b.width + 2 * pad) * scale}
          height={(b.height + 2 * pad) * scale}
          viewBox={`${b.minX - pad} ${b.minY - pad} ${b.width + 2 * pad} ${b.height + 2 * pad}`}
        >
          <path
            d={toPathD(piece.polygon_mm)}
            fill="#ffffff"
            stroke="#171717"
            strokeWidth="1.25"
            vectorEffect="non-scaling-stroke"
          />
          <line {...g} stroke="#dc2626" strokeWidth="1.5" vectorEffect="non-scaling-stroke" />
          <path d={arrowHeads(g, 6 / scale)} fill="#dc2626" />
        </svg>
      </div>
      <p className="mt-2 text-xs font-medium">{label}</p>
      <p className="text-xs text-neutral-500">
        {num(b.width / 10)} × {num(b.height / 10)} cm
      </p>
      <p className="text-xs text-neutral-500">
        ×{piece.qty_per_set} per baju · total {piece.qty_per_set * garments} potong
      </p>
    </li>
  );
}

function arrowHeads(g: { x1: number; y1: number; x2: number; y2: number }, size: number) {
  const len = Math.hypot(g.x2 - g.x1, g.y2 - g.y1) || 1;
  const ux = (g.x2 - g.x1) / len;
  const uy = (g.y2 - g.y1) / len;
  const head = (x: number, y: number, dir: number) => {
    const bx = x - dir * ux * size;
    const by = y - dir * uy * size;
    const w = size / 2;
    return `M${x},${y} L${bx - uy * w},${by + ux * w} L${bx + uy * w},${by - ux * w} Z`;
  };
  return `${head(g.x2, g.y2, 1)} ${head(g.x1, g.y1, -1)}`;
}
