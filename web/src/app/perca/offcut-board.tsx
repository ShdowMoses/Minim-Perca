"use client";

import { useState } from "react";
import { OffcutPicture } from "@/components/offcut-picture";
import {
  MATERIALS,
  SEED_LISTINGS,
  SELLER,
  SIZE_CLASSES,
  kg,
  perKg,
  sizeClass,
  type Listing,
} from "@/lib/offcut";
import { usePublishedListings, withdrawListing } from "@/lib/offcut-store";
import { rupiah } from "@/lib/production-plan";

const select =
  "mt-1 block w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none";

export function OffcutBoard() {
  const published = usePublishedListings();
  const [material, setMaterial] = useState("");
  const [size, setSize] = useState("");

  const shown = [...published, ...SEED_LISTINGS].filter(
    (l) => (!material || l.material === material) && (!size || l.size_class === size),
  );

  return (
    <>
      <p className="mt-6 rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800">
        Mode tiruan: tawaran, harga, dan kontak adalah contoh sintetis. Tawaran yang kamu tayangkan
        hanya terlihat di peramban ini.
      </p>

      <div className="mt-4 grid grid-cols-2 gap-3 sm:max-w-md">
        <label className="text-sm">
          Bahan
          <select value={material} onChange={(e) => setMaterial(e.target.value)} className={select}>
            <option value="">Semua bahan</option>
            {MATERIALS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label className="text-sm">
          Ukuran potongan
          <select value={size} onChange={(e) => setSize(e.target.value)} className={select}>
            <option value="">Semua ukuran</option>
            {SIZE_CLASSES.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label} ({c.hint})
              </option>
            ))}
          </select>
        </label>
      </div>

      <p aria-live="polite" className="mt-4 text-sm text-neutral-600">
        {shown.length > 0 ? `${shown.length} tawaran` : "Belum ada perca yang cocok. Coba ganti filter."}
      </p>
      <ul className="mt-3 grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
        {shown.map((l) => (
          <ListingCard key={l.public_slug} listing={l} own={published.includes(l)} />
        ))}
      </ul>
    </>
  );
}

function ListingCard({ listing: l, own }: { listing: Listing; own: boolean }) {
  const title = `${l.material} ${l.color}`;
  return (
    <li
      id={l.public_slug}
      className="flex flex-col overflow-hidden rounded-lg border border-neutral-200 bg-white target:border-neutral-900"
    >
      <OffcutPicture
        photoUrl={l.photo_url}
        swatch={l.swatch}
        alt={`Perca ${title}`}
        className="h-40 w-full"
      />
      <div className="flex flex-1 flex-col p-4">
        <div className="flex items-start justify-between gap-2">
          <h2 className="min-w-0 break-words font-medium">{title}</h2>
          {own && (
            <span className="shrink-0 rounded bg-green-50 px-2 py-0.5 text-xs text-green-700">
              Milikmu
            </span>
          )}
        </div>
        <p className="mt-1 text-lg font-semibold">{rupiah(l.price_rp)}</p>
        <p className="text-xs text-neutral-600">
          {kg(l.weight_kg)} · {perKg(l.price_rp, l.weight_kg)} · potongan{" "}
          {sizeClass(l.size_class).label.toLowerCase()}
        </p>
        <p className="mt-2 break-words text-sm text-neutral-700">{l.description}</p>
        <div className="mt-auto pt-3 text-xs text-neutral-600">
          <p className="border-t border-neutral-100 pt-3">
            {SELLER.name} · {SELLER.contact}
          </p>
          {own && (
            <button
              type="button"
              onClick={() => withdrawListing(l.public_slug)}
              className="mt-3 rounded-md border border-neutral-300 px-3 py-2 text-sm text-neutral-900 hover:bg-neutral-100"
            >
              Tarik tawaran
            </button>
          )}
        </div>
      </div>
    </li>
  );
}
