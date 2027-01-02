import type { OrderDraft } from "@/lib/order-draft";

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const PARSE_TIMEOUT_MS = 60_000;

// Sama dengan batas di api/app/tools/parse_order.py
export const MAX_TEXT_CHARS = 5000;
export const MAX_PHOTO_BYTES = 10 * 1024 * 1024;

export class ParseOrderError extends Error {
  constructor(
    message: string,
    readonly serviceDown: boolean,
  ) {
    super(message);
  }
}

export async function parseOrder(text: string, photo: File | null): Promise<OrderDraft> {
  const body = new FormData();
  if (text.trim()) body.append("text", text);
  if (photo) body.append("photo", photo);

  let res: Response;
  let data: unknown;
  try {
    res = await fetch(`${API_URL}/orders/parse`, {
      method: "POST",
      body,
      signal: AbortSignal.timeout(PARSE_TIMEOUT_MS),
    });
    data = await res.json();
  } catch {
    throw new ParseOrderError("Layanan pembaca pesanan tidak merespons, coba lagi", true);
  }
  if (res.ok) return data as OrderDraft;

  const detail = (data as { detail?: unknown } | null)?.detail;
  const known = res.status === 400 || res.status === 502;
  throw new ParseOrderError(
    known && typeof detail === "string" ? detail : "Pesanan gagal dibaca, coba lagi",
    res.status !== 400,
  );
}
