"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import {
  AgentSteps,
  Fact,
  NoticeBox,
  RejectForm,
  StatusPill,
  card,
  type Notice,
} from "@/components/gate";
import { MarkerViewer } from "@/components/marker-viewer";
import { PatternPreview } from "@/components/pattern-preview";
import {
  AgentError,
  decideApproval,
  getRun,
  getRunMarker,
  readyOptions,
  retryRun,
  type AgentRun,
  type ReadyOption,
} from "@/lib/agent";
import { API_URL } from "@/lib/api";
import type { NestingResult } from "@/lib/marker";
import { PATTERN_TEMPLATES, SIZES } from "@/lib/order-draft";
import { mockGetPatternSet } from "@/lib/pattern-set";
import { REJECT_REASONS, num } from "@/lib/production-plan";
import {
  ComparisonCard,
  LaysCard,
  OptionPicker,
  OrderSummary,
  savingsText,
  type PlanInfo,
} from "./plan-parts";

const POLL_MS = 1500;
const POLL_ERROR_MS = 5000;

type Mode = "idle" | "rejecting" | "options";

function useAgentRun(runId: string) {
  const [run, setRun] = useState<AgentRun | null>(null);
  const [error, setError] = useState<AgentError | null>(null);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function poll() {
      let delay = POLL_MS;
      try {
        const next = await getRun(runId);
        if (cancelled) return;
        setRun(next);
        setError(null);
        if (["done", "stopped", "failed"].includes(next.status)) return;
      } catch (e) {
        if (cancelled) return;
        const err = toAgentError(e);
        setError(err);
        if (err.status === 404) return;
        delay = POLL_ERROR_MS;
      }
      timer = setTimeout(poll, delay);
    }

    poll();
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [runId, round]);

  return { run, error, refresh: () => setRound((n) => n + 1) };
}

function toAgentError(e: unknown): AgentError {
  return e instanceof AgentError ? e : new AgentError("Permintaan ke agen gagal, coba lagi", null);
}

function planInfo(run: AgentRun): PlanInfo | null {
  const { order, params } = run;
  if (!order || !params) return null;
  return {
    ...params,
    order_label: order.customer_label ? `Pesanan ${order.customer_label}` : "Pesanan",
    template_label:
      PATTERN_TEMPLATES.find((t) => t.id === order.template_id)?.label ?? order.template_id,
    fabric_type: order.fabric_type,
    fabric_width_cm: order.fabric_width_cm,
    size_qty: order.size_qty,
  };
}

export function AgentRunReview({ runId }: { runId: string }) {
  const { run, error, refresh } = useAgentRun(runId);
  const [pickedId, setPickedId] = useState<string | null>(null);
  // approval_id dari permintaan yang sudah dijawab, supaya tombolnya tidak muncul lagi sebelum status baru tiba.
  const [answeredId, setAnsweredId] = useState<string | null>(null);
  const [mode, setMode] = useState<Mode>("idle");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [retrying, setRetrying] = useState(false);

  const plan = run && planInfo(run);

  if (!run || !plan) {
    return (
      <div className={`${card} mt-6 text-sm`}>
        {error?.status === 404 ? (
          <>
            <p className="font-medium">Pesanan ini tidak ditemukan</p>
            <p className="mt-1 text-neutral-600">Tautannya salah, atau datanya sudah dihapus.</p>
            <EditOrderLink>Buat pesanan baru</EditOrderLink>
          </>
        ) : run?.status === "failed" ? (
          <>
            <p role="alert">{run.error}</p>
            <EditOrderLink>Buat pesanan baru</EditOrderLink>
          </>
        ) : error ? (
          <p role="alert">{error.message}. Mencoba lagi otomatis…</p>
        ) : (
          <p role="status">Menghubungi agen…</p>
        )}
      </div>
    );
  }

  const options = readyOptions(run.options);
  const wantedId = run.locked?.target_id ?? pickedId;
  const option =
    options.find((o) => o.target_id === wantedId) ??
    options.find((o) => o.target_id === run.recommended) ??
    options[0] ??
    null;
  const answered = options.some((o) => o.approval && o.approval.approval_id === answeredId);
  const gateOpen = run.status === "waiting_approval" && run.gate === "G1" && !answered;

  async function decide(decision: "approve" | "reject", note?: string) {
    const approval = option?.approval;
    if (!approval) return;
    // Server menyimpan keputusan untuk satu permintaan, jadi semua opsi ikut tertutup.
    setAnsweredId(approval.approval_id);
    setMode("idle");
    setNotice(null);
    try {
      await decideApproval(approval.approval_id, decision, note);
      if (decision === "reject") {
        setPickedId(null);
        setNotice({ tone: "info", text: `Alasanmu: ${note}` });
      }
    } catch (e) {
      const err = toAgentError(e);
      if (err.status !== 409) setAnsweredId(null);
      setNotice({ tone: "warning", text: err.message });
    }
    refresh();
  }

  async function retry() {
    setRetrying(true);
    setNotice(null);
    try {
      await retryRun(runId);
      refresh();
    } catch (e) {
      setNotice({ tone: "warning", text: toAgentError(e).message });
    }
    setRetrying(false);
  }

  return (
    <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      {error && (
        <p
          role="alert"
          className="rounded-md bg-amber-50 px-3 py-2 text-xs text-amber-900 lg:col-span-2"
        >
          {error.message}. Mencoba lagi otomatis…
        </p>
      )}

      <aside className="lg:order-2">
        <section className="rounded-lg border-2 border-neutral-900 bg-white p-4 lg:sticky lg:top-4">
          <div className="flex items-center justify-between gap-2">
            <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
              Gerbang G1 · Kunci marker
            </h2>
            {run.locked ? (
              <StatusPill status="approved" />
            ) : gateOpen ? (
              <StatusPill status="pending" />
            ) : run.status === "running" || answered ? (
              <StatusPill status="jalan" />
            ) : null}
          </div>

          {run.locked && option ? (
            <>
              <OptionFacts option={option} />
              <LockedBox prints={run.locked.prints} />
              <AfterLock run={run} />
            </>
          ) : gateOpen && option ? (
            <>
              <OptionFacts option={option} recommended={option.target_id === run.recommended} />
              {notice && <NoticeBox notice={notice} />}
              {run.summary && (
                <p className="mt-3 break-words text-sm text-neutral-700">
                  <span className="font-medium">Kata agen:</span> {run.summary}
                </p>
              )}
              {mode === "rejecting" ? (
                <RejectForm
                  reasons={REJECT_REASONS}
                  onSubmit={(reason) => decide("reject", reason)}
                  onCancel={() => setMode("idle")}
                />
              ) : mode === "options" ? (
                <OptionPicker
                  options={options.filter((o) => o.approval && o.id !== option.id)}
                  onChoose={(id) => {
                    setPickedId(options.find((o) => o.id === id)?.target_id ?? null);
                    setMode("idle");
                  }}
                  onCancel={() => setMode("idle")}
                />
              ) : (
                <GateButtons
                  hasOthers={options.some((o) => o.approval && o.id !== option.id)}
                  onApprove={() => decide("approve")}
                  onMode={setMode}
                />
              )}
              {option.approval && (
                <p className="mt-3 break-all text-[11px] text-neutral-400">
                  {option.approval.approval_id} · target {option.target_id} · sidik{" "}
                  {option.approval.payload_hash.slice(0, 12)}…
                </p>
              )}
            </>
          ) : run.status === "stopped" ? (
            <div className="mt-3 text-sm">
              <p className="break-words">{run.message || "Agen tidak bisa melanjutkan pesanan ini."}</p>
              <EditOrderLink>Buat pesanan baru</EditOrderLink>
            </div>
          ) : run.status !== "failed" ? (
            <div className="mt-3">
              {notice && <NoticeBox notice={notice} />}
              <p role="status" className="mt-3 text-sm text-neutral-700">
                Agen bekerja: {run.steps.at(-1)?.text ?? "menyiapkan rencana"}…
              </p>
              {run.progress !== null && (
                <progress
                  aria-label="Kemajuan penyusunan marker"
                  value={run.progress}
                  max={100}
                  className="mt-2 h-2 w-full accent-blue-700"
                />
              )}
            </div>
          ) : null}

          {run.status === "failed" && (
            <div role="alert" className="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-800">
              <p>{run.error}</p>
              {notice && <NoticeBox notice={notice} />}
              <button
                type="button"
                onClick={retry}
                disabled={retrying}
                className="mt-2 rounded-md border border-red-300 bg-white px-3 py-1.5 hover:bg-red-100 disabled:opacity-50"
              >
                Coba lagi
              </button>
            </div>
          )}
        </section>
      </aside>

      <div className="min-w-0 space-y-4 lg:order-1">
        <OrderSummary plan={plan} />
        {option && (
          <>
            <ComparisonCard plan={plan} option={option} />
            <LaysCard
              key={option.target_id}
              option={option}
              renderMarker={(id) => (
                <RunMarker key={id} runId={runId} markerId={id} widthCm={plan.fabric_width_cm} />
              )}
            />
          </>
        )}
        {/* Pola masih dari salinan get_pattern_set, karena belum ada endpoint-nya. */}
        <PatternPreview
          set={mockGetPatternSet(
            run.order!.template_id,
            SIZES.filter((s) => plan.size_qty[s] > 0),
          )}
          sizeQty={plan.size_qty}
        />
        <AgentSteps steps={run.steps} />
      </div>
    </div>
  );
}

function EditOrderLink({ children }: { children: React.ReactNode }) {
  return (
    <Link
      href="/pesanan/baru"
      className="mt-3 inline-block rounded-md border border-neutral-300 px-4 py-2 text-sm hover:bg-neutral-100"
    >
      {children}
    </Link>
  );
}

function OptionFacts({ option, recommended }: { option: ReadyOption; recommended?: boolean }) {
  const s = savingsText(option.cost);
  return (
    <>
      <p className="mt-3 text-base font-semibold">
        Opsi {option.id}: {option.title}
      </p>
      {recommended && <p className="text-xs text-neutral-500">Rekomendasi agen</p>}
      <dl className="mt-3 grid grid-cols-3 gap-2 text-sm">
        <Fact label="Kain" value={`${num(Number(option.cost.fabric_m), 2)} m`} />
        <Fact label="Efisiensi" value={`${num(option.efficiency_pct)}%`} />
        {s && <Fact label={s.worse ? "Lebih boros" : "Hemat"} value={s.rupiah} />}
      </dl>
    </>
  );
}

function GateButtons({
  hasOthers,
  onApprove,
  onMode,
}: {
  hasOthers: boolean;
  onApprove: () => void;
  onMode: (m: Mode) => void;
}) {
  const secondary =
    "rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100 disabled:cursor-not-allowed disabled:opacity-50";
  return (
    <div className="mt-4 space-y-2">
      <button
        type="button"
        onClick={onApprove}
        className="w-full rounded-md bg-neutral-900 px-4 py-3 text-sm font-medium text-white hover:bg-neutral-700"
      >
        Setujui marker
      </button>
      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={() => onMode("rejecting")} className={secondary}>
          Tolak
        </button>
        <button
          type="button"
          onClick={() => onMode("options")}
          disabled={!hasOthers}
          className={secondary}
        >
          Opsi lain
        </button>
      </div>
    </div>
  );
}

function LockedBox({ prints }: { prints: NonNullable<AgentRun["locked"]>["prints"] }) {
  return (
    <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
      <p className="font-medium">Marker dikunci. Siap dicetak.</p>
      <ul className="mt-2 space-y-1 text-xs">
        {prints.map((p, i) => (
          <li key={p.pdf} className="flex flex-wrap gap-x-3">
            <span>Hamparan {i + 1}</span>
            <a
              href={`${API_URL}${p.pdf}?paper=A0`}
              target="_blank"
              rel="noreferrer"
              className="underline"
            >
              PDF A0
            </a>
            <a href={`${API_URL}${p.dxf}`} className="underline">
              DXF
            </a>
          </li>
        ))}
      </ul>
    </div>
  );
}

function AfterLock({ run }: { run: AgentRun }) {
  if (run.status === "failed") return null;
  const text =
    run.status === "running"
      ? `Agen bekerja: ${run.steps.at(-1)?.text ?? "menyiapkan pesanan kain"}…`
      : run.status === "waiting_approval"
        ? "Draf pesanan kain sudah siap dan menunggu persetujuan (G2). Halaman Pembelian belum tersambung ke pesanan ini."
        : run.message;
  return text ? <p className="mt-3 break-words text-sm text-neutral-700">{text}</p> : null;
}

function RunMarker({
  runId,
  markerId,
  widthCm,
}: {
  runId: string;
  markerId: string;
  widthCm: number;
}) {
  const [marker, setMarker] = useState<NestingResult | null>(null);
  const [failed, setFailed] = useState(false);
  const [round, setRound] = useState(0);

  useEffect(() => {
    let cancelled = false;
    getRunMarker(runId, markerId).then(
      (m) => !cancelled && setMarker(m),
      () => !cancelled && setFailed(true),
    );
    return () => {
      cancelled = true;
    };
  }, [runId, markerId, round]);

  if (marker) return <MarkerViewer result={marker} fabricWidthCm={widthCm} />;
  if (!failed) return <p className="text-xs text-neutral-500">Memuat gambar marker…</p>;
  return (
    <p className="text-xs text-neutral-600">
      Gambar marker gagal dimuat.{" "}
      <button
        type="button"
        className="underline"
        onClick={() => {
          setFailed(false);
          setRound((n) => n + 1);
        }}
      >
        Muat ulang
      </button>
    </p>
  );
}
