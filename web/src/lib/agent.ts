// Mengikuti GET /agent/runs/{run_id} di api/app/agent/runner.py.
import type { StepStatus } from "@/components/gate";
import { API_URL } from "./api";
import type { NestingResult } from "./marker";
import type { OrderDraft, PatternTemplateId, Size } from "./order-draft";
import type { FabricCost, Marker, PlanView } from "./production-plan";

const TIMEOUT_MS = 20_000;

export type RunApproval = {
  approval_id: string;
  gate: "G1" | "G2";
  tool: string;
  target_id: string;
  payload_hash: string;
  status: "pending" | "approved" | "rejected" | "superseded";
};

export type RunOption = {
  id: string;
  title: string;
  target_id: string;
  error: string | null;
  efficiency_pct: number | null;
  cost: FabricCost | null;
  lays: { ratio: Partial<Record<Size, number>>; layers: number; marker: Marker | null }[];
  approval: RunApproval | null;
};

export type RunStep = {
  tool: string;
  text: string;
  status: StepStatus;
};

export type AgentRun = {
  run_id: string;
  status: "running" | "waiting_approval" | "done" | "stopped" | "failed";
  error: string | null;
  gate: "G1" | "G2" | null;
  progress: number | null;
  recommended: string | null;
  summary: string | null;
  message: string | null;
  // Kosong sesaat setelah run dibuat, sebelum checkpoint pertama tersimpan.
  order: {
    customer_label: string | null;
    template_id: PatternTemplateId;
    fabric_type: string;
    fabric_width_cm: number;
    size_qty: Record<Size, number>;
  } | null;
  params: { price_per_m: number; end_allowance_cm: number; buffer_pct: number } | null;
  options: RunOption[];
  locked: { target_id: string; prints: { title: string; pdf: string; dxf: string }[] } | null;
  steps: RunStep[];
};

export type ReadyOption = PlanView & { target_id: string; approval: RunApproval | null };

export class AgentError extends Error {
  constructor(
    message: string,
    readonly status: number | null,
  ) {
    super(message);
  }
}

async function call<T>(path: string, body?: unknown, method = body ? "POST" : "GET"): Promise<T> {
  let res: Response;
  let data: unknown;
  try {
    res = await fetch(`${API_URL}/agent${path}`, {
      method,
      headers: body ? { "Content-Type": "application/json" } : undefined,
      body: body ? JSON.stringify(body) : undefined,
      cache: "no-store",
      signal: AbortSignal.timeout(TIMEOUT_MS),
    });
    data = await res.json();
  } catch {
    throw new AgentError("Layanan agen tidak merespons, coba lagi", null);
  }
  if (res.ok) return data as T;
  const detail = (data as { detail?: unknown } | null)?.detail;
  const known = [409, 429, 503].includes(res.status) && typeof detail === "string";
  throw new AgentError(known ? detail : "Permintaan ke agen gagal, coba lagi", res.status);
}

export async function startRun(order: OrderDraft): Promise<string> {
  return (await call<{ run_id: string }>("/runs", { order })).run_id;
}

export function getRun(runId: string): Promise<AgentRun> {
  return call(`/runs/${encodeURIComponent(runId)}`);
}

export function getRunMarker(runId: string, markerId: string): Promise<NestingResult> {
  return call(`/runs/${encodeURIComponent(runId)}/markers/${encodeURIComponent(markerId)}`);
}

export async function retryRun(runId: string): Promise<void> {
  await call(`/runs/${encodeURIComponent(runId)}/retry`, undefined, "POST");
}

export async function decideApproval(
  approvalId: string,
  decision: "approve" | "reject",
  note?: string,
): Promise<void> {
  await call(`/approvals/${encodeURIComponent(approvalId)}/decision`, { decision, note });
}

// Opsi yang nesting dan biayanya sudah lengkap, jadi aman ditampilkan.
export function readyOptions(options: RunOption[]): ReadyOption[] {
  return options.flatMap((o) => {
    const lays = o.lays.flatMap((l) => (l.marker ? [{ ...l, marker: l.marker }] : []));
    if (!o.cost || o.efficiency_pct === null || lays.length !== o.lays.length) return [];
    return [{ ...o, lays, cost: o.cost, efficiency_pct: o.efficiency_pct }];
  });
}

const LAST_RUN_KEY = "minimperca.lastRun";

export function saveLastRun(runId: string): void {
  try {
    localStorage.setItem(LAST_RUN_KEY, runId);
  } catch {
    // Penyimpanan diblokir: run tetap bisa dibuka dari URL.
  }
}

export function readLastRun(): string | null {
  try {
    return localStorage.getItem(LAST_RUN_KEY);
  } catch {
    return null;
  }
}
