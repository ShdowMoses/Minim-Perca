import { createClient, type SupabaseClient } from "@supabase/supabase-js";
import type { OrderDraft } from "@/lib/order-draft";

const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
const PARSE_TIMEOUT_MS = 60_000;

let client: SupabaseClient | undefined;

export function ownerAuth() {
  const url = process.env.NEXT_PUBLIC_SUPABASE_URL;
  const key = process.env.NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY;
  if (typeof window === "undefined" || !url || !key?.startsWith("sb_publishable_")) return null;
  try {
    const project = new URL(url);
    if (project.protocol !== "https:" || !project.hostname.endsWith(".supabase.co")) return null;
    client ??= createClient(project.origin, key, { auth: { detectSessionInUrl: false } });
    return client.auth;
  } catch {
    return null;
  }
}

async function accessToken() {
  const auth = ownerAuth();
  if (!auth) throw new ParseOrderError("Login pemilik belum dikonfigurasi.", false);
  const { data, error } = await auth.getSession();
  if (error || !data.session?.access_token) {
    throw new ParseOrderError("Masuk dengan akun pemilik untuk membaca pesanan.", false);
  }
  return data.session.access_token;
}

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
  const endpoint = new URL(API_URL + "/orders/parse", window.location.origin);
  if (endpoint.protocol !== "https:" &&
      !(endpoint.protocol === "http:" && ["localhost", "127.0.0.1", "[::1]"].includes(endpoint.hostname))) {
    throw new ParseOrderError("Alamat API perlu menggunakan HTTPS.", false);
  }
  const token = await accessToken();
  const body = new FormData();
  if (text.trim()) body.append("text", text);
  if (photo) body.append("photo", photo);

  let res: Response;
  let data: unknown;
  try {
    res = await fetch(endpoint, {
      headers: { Authorization: "Bearer " + token },
      redirect: "error",
      credentials: "omit",
      method: "POST",
      body,
      signal: AbortSignal.timeout(PARSE_TIMEOUT_MS),
    });
    data = await res.json();
  } catch {
    throw new ParseOrderError("Layanan pembaca pesanan tidak merespons, coba lagi", true);
  }
  if (res.ok) return data as OrderDraft;

  if (res.status === 401) throw new ParseOrderError("Sesi tidak valid. Silakan masuk kembali.", false);
  if (res.status === 403) throw new ParseOrderError("Profil pemilik aktif diperlukan.", false);
  if (res.status === 429) throw new ParseOrderError("Kuota tercapai. Tunggu sebentar sebelum mencoba lagi.", false);
  const detail = (data as { detail?: unknown } | null)?.detail;
  const known = res.status === 400 || res.status === 502;
  throw new ParseOrderError(
    known && typeof detail === "string" ? detail : "Pesanan gagal dibaca, coba lagi",
    res.status !== 400,
  );
}
