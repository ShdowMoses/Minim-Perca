"use client";

import { useState } from "react";
import { splitPieceId, type NestingResult } from "@/lib/marker";
import { SIZES, type Size } from "@/lib/order-draft";
import { bounds, pieceLabel, toPathD } from "@/lib/pattern-set";
import { num } from "@/lib/production-plan";

const HEIGHTS_PX = [160, 280, 440];
const RULER_PX = 18;

const COLORS: Record<Size, string> = {
  S: "#fde68a",
  M: "#bfdbfe",
  L: "#bbf7d0",
  XL: "#fbcfe8",
  XXL: "#ddd6fe",
};

export function MarkerViewer({
  result,
  fabricWidthCm,
}: {
  result: NestingResult;
  fabricWidthCm: number;
}) {
  const [zoom, setZoom] = useState(0);
  const [picked, setPicked] = useState<Size | null>(null);

  const widthMm = fabricWidthCm * 10;
  const mmPerPx = widthMm / HEIGHTS_PX[zoom];
  const rulerMm = RULER_PX * mmPerPx;
  const sizes = SIZES.filter((s) =>
    result.placements.some((p) => splitPieceId(p.piece_id).size === s),
  );
  const active = picked && sizes.includes(picked) ? picked : null;
  const meters = Array.from({ length: Math.floor(result.length_mm / 1000) }, (_, i) => i + 1);

  return (
    <div>
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap gap-2">
          {sizes.map((s) => (
            <button
              key={s}
              type="button"
              aria-pressed={active === s}
              aria-label={`Sorot ukuran ${s}`}
              onClick={() => setPicked(active === s ? null : s)}
              className={`flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs ${active === s ? "border-neutral-900 font-medium" : "border-neutral-300 hover:bg-neutral-100"}`}
            >
              <span
                className="size-3 rounded-sm border border-neutral-500"
                style={{ backgroundColor: COLORS[s] }}
              />
              {s}
            </button>
          ))}
        </div>
        <div className="flex gap-2">
          <ZoomButton label="Perkecil" disabled={zoom === 0} onClick={() => setZoom(zoom - 1)}>
            −
          </ZoomButton>
          <ZoomButton
            label="Perbesar"
            disabled={zoom === HEIGHTS_PX.length - 1}
            onClick={() => setZoom(zoom + 1)}
          >
            +
          </ZoomButton>
        </div>
      </div>

      <div
        tabIndex={0}
        role="region"
        aria-label="Gambar marker, bisa digeser"
        className="mt-3 overflow-x-auto rounded-md border border-neutral-200 bg-white p-2"
      >
        <svg
          role="img"
          aria-label={`Marker ${num(result.length_mm / 1000, 2)} m × ${fabricWidthCm} cm, ${result.placements.length} potongan`}
          className="block max-w-none"
          width={result.length_mm / mmPerPx}
          height={HEIGHTS_PX[zoom] + RULER_PX}
          viewBox={`0 0 ${result.length_mm} ${widthMm + rulerMm}`}
        >
          <rect width={result.length_mm} height={widthMm} fill="#d4d4d4" />
          {result.placements.map((p, i) => {
            const { size, name } = splitPieceId(p.piece_id);
            const b = bounds(p.points);
            return (
              <g key={i} opacity={active && size !== active ? 0.25 : 1}>
                <title>{`${pieceLabel(name)} ukuran ${size ?? "?"}`}</title>
                <path
                  d={toPathD(p.points)}
                  fill={size ? COLORS[size] : "#ffffff"}
                  stroke="#404040"
                  strokeWidth="0.75"
                  vectorEffect="non-scaling-stroke"
                />
                <text
                  x={b.minX + b.width / 2}
                  y={b.minY + b.height / 2}
                  fontSize={(zoom === 0 ? 9 : 12) * mmPerPx}
                  textAnchor="middle"
                  dominantBaseline="central"
                  fill="#171717"
                >
                  {size}
                </text>
              </g>
            );
          })}
          {meters.map((m) => (
            <g key={m}>
              <line
                x1={m * 1000}
                x2={m * 1000}
                y1={widthMm}
                y2={widthMm + 5 * mmPerPx}
                stroke="#737373"
                strokeWidth="1"
                vectorEffect="non-scaling-stroke"
              />
              <text
                x={m * 1000 - 3 * mmPerPx}
                y={widthMm + 14 * mmPerPx}
                fontSize={10 * mmPerPx}
                textAnchor="end"
                fill="#525252"
              >
                {m} m
              </text>
            </g>
          ))}
        </svg>
      </div>

      <p className="mt-2 text-xs text-neutral-500">
        {result.placements.length} potongan · efisiensi {num(result.efficiency_pct)}%. Bagian
        abu-abu adalah sisa kain. Arah serat mengikuti panjang kain (mendatar).
      </p>
    </div>
  );
}

function ZoomButton({
  label,
  disabled,
  onClick,
  children,
}: {
  label: string;
  disabled: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-label={label}
      disabled={disabled}
      onClick={onClick}
      className="size-8 rounded-md border border-neutral-300 text-sm hover:bg-neutral-100 disabled:cursor-not-allowed disabled:opacity-50"
    >
      {children}
    </button>
  );
}
