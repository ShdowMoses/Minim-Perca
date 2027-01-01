// Pengganti sementara database: tawaran yang disetujui disimpan di peramban ini saja.
import { useSyncExternalStore } from "react";
import { MATERIALS, SIZE_CLASSES, type Listing } from "./offcut";

const KEY = "minimperca.listings";
const EMPTY: Listing[] = [];
const listeners = new Set<() => void>();
let cache: { raw: string | null; value: Listing[] } = { raw: null, value: EMPTY };

function isListing(x: Listing | null): x is Listing {
  return (
    typeof x?.public_slug === "string" &&
    MATERIALS.includes(x.material) &&
    SIZE_CLASSES.some((c) => c.id === x.size_class) &&
    typeof x.price_rp === "number" &&
    typeof x.weight_kg === "number"
  );
}

function read(): Listing[] {
  let raw: string | null = null;
  try {
    raw = localStorage.getItem(KEY);
  } catch {
    return EMPTY;
  }
  if (raw !== cache.raw) {
    let value = EMPTY;
    try {
      const parsed: unknown = JSON.parse(raw ?? "[]");
      if (Array.isArray(parsed)) value = parsed.filter(isListing);
    } catch {}
    cache = { raw, value };
  }
  return cache.value;
}

function write(listings: Listing[]): boolean {
  try {
    localStorage.setItem(KEY, JSON.stringify(listings));
  } catch {
    return false;
  }
  listeners.forEach((l) => l());
  return true;
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

export function usePublishedListings(): Listing[] {
  return useSyncExternalStore(subscribe, read, () => EMPTY);
}

export function mockPublishListing(listing: Listing): boolean {
  return write([listing, ...read()]);
}

export function withdrawListing(slug: string): boolean {
  return write(read().filter((l) => l.public_slug !== slug));
}

const PHOTO_MAX_PX = 640;

export async function shrinkPhoto(file: File): Promise<string> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, PHOTO_MAX_PX / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  return canvas.toDataURL("image/jpeg", 0.8);
}
