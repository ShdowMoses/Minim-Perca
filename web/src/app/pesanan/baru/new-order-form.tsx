"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { MAX_PHOTO_BYTES, MAX_TEXT_CHARS, ParseOrderError, ownerAuth, parseOrder } from "@/lib/api";
import {
  FABRIC_WIDTH_MAX_CM,
  FABRIC_WIDTH_MIN_CM,
  FIELD_LABELS,
  PATTERN_TEMPLATES,
  SAMPLE_MESSAGES,
  SIZES,
  deadlineError,
  emptyDraft,
  sampleDraft,
  todayWib,
  totalError,
  totalQty,
  widthError,
  withMissingFields,
  type OrderDraft,
  type PatternTemplateId,
  type Size,
} from "@/lib/order-draft";

type Phase = "input" | "reading" | "review";
type Source = "agent" | "sample" | "manual";

const DEFAULT_INSTRUCTION = "Siapkan produksi pesanan ini";
const WIDTH_OPTIONS = [150, 160, 180];

const card = "rounded-lg border border-neutral-200 bg-white p-4";
const label = "block text-xs font-medium text-neutral-600";
const input =
  "mt-1 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none disabled:bg-neutral-50 disabled:text-neutral-500";

function OwnerSession() {
  const [email, setEmail] = useState<string | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const auth = ownerAuth();
    if (!auth) return;
    const { data } = auth.onAuthStateChange((event, session) => {
      setEmail(session?.user.email ?? null);
      if (event === "SIGNED_OUT") window.location.reload();
    });
    return () => data.subscription.unsubscribe();
  }, []);

  async function submit(form: FormData) {
    const auth = ownerAuth();
    if (!auth) return setMessage("Login pemilik belum dikonfigurasi.");
    setBusy(true);
    setMessage("");
    try {
      const { error } = email
        ? await auth.signOut({ scope: "local" })
        : await auth.signInWithPassword({
            email: String(form.get("email")).trim(),
            password: String(form.get("password")),
          });
      if (error) setMessage(email ? "Gagal keluar." : "Gagal masuk. Periksa email dan kata sandi.");
    } catch {
      setMessage("Layanan login belum tersedia.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <form action={submit} className={card}>
      {email ? <span className="mr-3 break-all text-sm">{email}</span> : (
        <>
          <h2 className="text-sm font-medium">Masuk sebagai pemilik untuk membaca pesanan</h2>
          <div className="my-3 grid gap-3 sm:grid-cols-2">
            <label className={label}>Email<input name="email" type="email" autoComplete="username" className={input} required /></label>
            <label className={label}>Kata sandi<input name="password" type="password" autoComplete="current-password" className={input} required /></label>
          </div>
        </>
      )}
      <button disabled={busy} className="rounded-md bg-neutral-900 px-4 py-2 text-sm text-white disabled:opacity-50">
        {busy ? "Memproses..." : email ? "Keluar" : "Masuk"}
      </button>
      {message && <p role="alert" className="mt-2 text-sm text-red-700">{message}</p>}
    </form>
  );
}

export function NewOrderForm() {
  const router = useRouter();
  const [phase, setPhase] = useState<Phase>("input");
  const [text, setText] = useState("");
  const [instruction, setInstruction] = useState(DEFAULT_INSTRUCTION);
  const [photo, setPhoto] = useState<File | null>(null);
  const [photoUrl, setPhotoUrl] = useState<string | null>(null);
  const [draft, setDraft] = useState<OrderDraft | null>(null);
  const [source, setSource] = useState<Source>("agent");
  const [error, setError] = useState<ParseOrderError | null>(null);
  const [unrecognized, setUnrecognized] = useState(false);
  const [askedWidth, setAskedWidth] = useState(false);

  useEffect(() => {
    return () => {
      if (photoUrl) URL.revokeObjectURL(photoUrl);
    };
  }, [photoUrl]);

  const resultRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (phase !== "input" && window.matchMedia("(max-width: 1023px)").matches) {
      resultRef.current?.scrollIntoView({ block: "start" });
    }
  }, [phase]);

  const photoTooBig = photo !== null && photo.size > MAX_PHOTO_BYTES;
  const sample = photo === null ? sampleDraft(text) : null;
  const locked = phase !== "input";
  const canSend = (text.trim() !== "" || photo !== null) && instruction.trim() !== "" && !photoTooBig;

  function pickPhoto(file: File | null) {
    setPhoto(file);
    setPhotoUrl(file ? URL.createObjectURL(file) : null);
  }

  function review(parsed: OrderDraft, from: Source) {
    setSource(from);
    setUnrecognized(from === "agent" && parsed.missing_fields.length === 5);
    setAskedWidth(from !== "manual" && parsed.fabric_width_cm === null);
    setDraft(parsed);
    setError(null);
    setPhase("review");
  }

  async function send() {
    setError(null);
    setPhase("reading");
    try {
      review(await parseOrder(text, photo), "agent");
    } catch (e) {
      setError(e instanceof ParseOrderError ? e : new ParseOrderError("Pesanan gagal dibaca, coba lagi", true));
      setPhase("input");
    }
  }

  function reset() {
    setPhase("input");
    setDraft(null);
    setUnrecognized(false);
  }

  return (
    <div className="mt-6 grid gap-4 lg:grid-cols-[minmax(0,1fr)_420px]">
      <div className="space-y-4">
        <OwnerSession />
        <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800">
          Pesanan dibaca AI, jadi periksa hasilnya. Halaman Rencana masih memakai pesanan contoh.
        </p>

        <section className={card}>
          <h2 className="text-sm font-medium">Foto nota atau screenshot WhatsApp</h2>
          <label
            className={`mt-3 flex min-h-24 cursor-pointer flex-col items-center justify-center rounded-md border border-dashed border-neutral-400 bg-neutral-50 px-4 py-4 text-center ${locked ? "pointer-events-none opacity-60" : "hover:bg-neutral-100"}`}
          >
            <input
              type="file"
              accept="image/jpeg,image/png"
              className="sr-only"
              disabled={locked}
              onChange={(e) => pickPhoto(e.target.files?.[0] ?? null)}
            />
            {photo ? (
              <span className="text-sm">{photo.name}</span>
            ) : (
              <>
                <span className="text-sm font-medium">Klik untuk memilih foto</span>
                <span className="mt-1 text-xs text-neutral-500">JPG atau PNG</span>
              </>
            )}
          </label>
          {photoTooBig && <p className="mt-2 text-xs text-red-600">Ukuran foto maksimal 10 MB</p>}
          {photoUrl && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={photoUrl} alt="Pratinjau nota" className="mt-3 max-h-48 rounded-md border" />
          )}
        </section>

        <section className={card}>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-medium">Pesan pelanggan</h2>
            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                disabled={locked}
                onClick={() => setText(SAMPLE_MESSAGES.lengkap)}
                className="rounded-full border border-neutral-300 px-3 py-1 text-xs hover:bg-neutral-100 disabled:opacity-50"
              >
                Contoh lengkap
              </button>
              <button
                type="button"
                disabled={locked}
                onClick={() => setText(SAMPLE_MESSAGES.tanpaLebar)}
                className="rounded-full border border-neutral-300 px-3 py-1 text-xs hover:bg-neutral-100 disabled:opacity-50"
              >
                Contoh tanpa lebar kain
              </button>
            </div>
          </div>
          <textarea
            aria-label="Pesan pelanggan"
            value={text}
            disabled={locked}
            onChange={(e) => setText(e.target.value)}
            rows={4}
            maxLength={MAX_TEXT_CHARS}
            placeholder="Tempel pesan WhatsApp dari pelanggan di sini"
            className={input}
          />
        </section>

        <section className={card}>
          <label className={label} htmlFor="instruction">
            Instruksi untuk agen
          </label>
          <input
            id="instruction"
            value={instruction}
            disabled={locked}
            onChange={(e) => setInstruction(e.target.value)}
            className={input}
          />
          <div className="mt-4 flex justify-end">
            {phase === "input" ? (
              <button
                type="button"
                onClick={send}
                disabled={!canSend}
                className="w-full rounded-md bg-neutral-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300 sm:w-auto"
              >
                Kirim ke agen
              </button>
            ) : (
              <button
                type="button"
                onClick={reset}
                disabled={phase === "reading"}
                className="w-full rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100 disabled:opacity-50 sm:w-auto"
              >
                Ubah pesanan
              </button>
            )}
          </div>
          {phase === "input" && error && (
            <div role="alert" className="mt-3 rounded-md bg-red-50 p-3 text-sm text-red-800">
              <p>{error.message}</p>
              {error.serviceDown && (
                <button
                  type="button"
                  onClick={() =>
                    sample ? review(sample, "sample") : review(emptyDraft(), "manual")
                  }
                  className="mt-2 rounded-md border border-red-300 bg-white px-3 py-1.5 text-sm hover:bg-red-100"
                >
                  {sample ? "Pakai hasil contoh" : "Isi manual"}
                </button>
              )}
            </div>
          )}
          {phase === "review" && (
            <p className="mt-2 text-xs text-neutral-500 sm:text-right">
              &quot;Ubah pesanan&quot; akan menghapus koreksi yang sudah kamu isi di hasil baca.
            </p>
          )}
        </section>
      </div>

      <aside ref={resultRef} className="scroll-mt-4 space-y-4">
        {phase === "input" && (
          <div className={`${card} text-sm text-neutral-500`}>
            Hasil baca agen akan muncul di sini setelah pesanan dikirim.
          </div>
        )}
        {phase === "reading" && <AgentSteps parseStatus="jalan" />}
        {phase === "review" && draft && (
          <>
            <AgentSteps
              parseStatus={PARSE_STATUS[source]}
              asked={askedWidth}
              answered={draft.fabric_width_cm !== null}
            />
            <DraftReview
              draft={draft}
              source={source}
              unrecognized={unrecognized}
              onChange={setDraft}
              onSubmit={() => router.push("/rencana")}
            />
          </>
        )}
      </aside>
    </div>
  );
}

const PARSE_STATUS: Record<Source, string> = {
  agent: "selesai",
  sample: "contoh",
  manual: "gagal",
};

const STATUS_STYLE: Record<string, string> = {
  selesai: "bg-green-50 text-green-700",
  gagal: "bg-red-50 text-red-700",
};

function AgentSteps({
  parseStatus,
  asked = false,
  answered = false,
}: {
  parseStatus: string;
  asked?: boolean;
  answered?: boolean;
}) {
  const steps = [
    { tool: "parse_order", text: "Membaca pesanan", status: parseStatus },
    ...(asked
      ? [
          {
            tool: "ask_user",
            text: "Menanyakan lebar kain",
            status: answered ? "selesai" : "menunggu",
          },
        ]
      : []),
  ];
  return (
    <div className={card}>
      <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">Langkah agen</h2>
      <ol className="mt-2 space-y-1.5 text-sm">
        {steps.map((s) => (
          <li key={s.tool} className="flex items-center justify-between gap-2">
            <span>
              {s.text} <code className="text-xs text-neutral-500">{s.tool}</code>
            </span>
            <span
              className={`rounded px-2 py-0.5 text-xs ${STATUS_STYLE[s.status] ?? "bg-amber-50 text-amber-700"}`}
            >
              {s.status}
            </span>
          </li>
        ))}
      </ol>
    </div>
  );
}

function DraftReview({
  draft,
  source,
  unrecognized,
  onChange,
  onSubmit,
}: {
  draft: OrderDraft;
  source: Source;
  unrecognized: boolean;
  onChange: (d: OrderDraft) => void;
  onSubmit: () => void;
}) {
  const missing = draft.missing_fields;
  const total = totalQty(draft.size_qty);
  const wError = widthError(draft.fabric_width_cm);
  const totalMismatch = draft.stated_total !== null && draft.stated_total !== total;
  const dError = deadlineError(draft.needed_by);
  const tError = totalError(total);
  const canSubmit = missing.length === 0 && !wError && !dError && !tError;

  function set<K extends keyof OrderDraft>(key: K, value: OrderDraft[K]) {
    onChange(withMissingFields({ ...draft, [key]: value }));
  }

  function setText(key: "customer_label" | "fabric_type" | "needed_by", value: string) {
    set(key, value === "" ? null : value);
  }

  function setQty(size: Size, raw: string) {
    const n = Math.max(0, Math.floor(Number(raw) || 0));
    onChange(withMissingFields({ ...draft, size_qty: { ...draft.size_qty, [size]: n } }));
  }

  return (
    <section className={card}>
      <h2 className="text-sm font-medium">
        {source === "manual" ? "Data pesanan" : "Hasil baca agen"}
      </h2>
      <p className="mt-0.5 text-xs text-neutral-500">
        {source === "manual"
          ? "Isi sesuai pesanan pelanggan."
          : "Periksa dan koreksi sebelum agen melanjutkan."}
      </p>

      {source === "sample" && (
        <p className="mt-3 rounded-md bg-neutral-100 px-3 py-2 text-xs text-neutral-700">
          Ini hasil contoh yang sudah disiapkan, bukan bacaan AI.
        </p>
      )}

      {unrecognized && (
        <p className="mt-3 rounded-md bg-neutral-100 px-3 py-2 text-xs text-neutral-700">
          Agen tidak menemukan data pesanan di kiriman ini. Isi datanya langsung di bawah.
        </p>
      )}

      {draft.warnings.length > 0 && (
        <div className="mt-3 rounded-md bg-amber-50 p-3 text-xs text-amber-900">
          <p className="font-medium">Catatan agen</p>
          <ul className="mt-1 space-y-1">
            {draft.warnings.map((w, i) => (
              <li key={i} className="break-words">
                {w}
              </li>
            ))}
          </ul>
        </div>
      )}

      {source !== "manual" && draft.fabric_width_cm === null && (
        <div className="mt-3 rounded-md border border-amber-200 bg-amber-50 p-3">
          <p className="text-sm font-medium text-amber-900">Agen bertanya: lebar kainnya berapa cm?</p>
          <div className="mt-2 flex flex-wrap gap-2">
            {WIDTH_OPTIONS.map((w) => (
              <button
                key={w}
                type="button"
                onClick={() => set("fabric_width_cm", w)}
                className="rounded-md border border-amber-300 bg-white px-3 py-1.5 text-sm hover:bg-amber-100"
              >
                {w} cm
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-amber-800">Atau isi angka lain di kolom Lebar kain.</p>
        </div>
      )}

      <div className="mt-4 grid gap-3 sm:grid-cols-2">
        <div className="sm:col-span-2">
          <label className={label} htmlFor="customer">
            Pelanggan
          </label>
          <input
            id="customer"
            value={draft.customer_label ?? ""}
            placeholder="Tidak disebut di pesanan"
            onChange={(e) => setText("customer_label", e.target.value)}
            className={input}
          />
        </div>
        <div className="sm:col-span-2">
          <label className={label} htmlFor="template">
            Model pola
          </label>
          <select
            id="template"
            value={draft.template_id ?? ""}
            onChange={(e) =>
              set("template_id", e.target.value === "" ? null : (e.target.value as PatternTemplateId))
            }
            className={input}
          >
            <option value="">Pilih model</option>
            {PATTERN_TEMPLATES.map((t) => (
              <option key={t.id} value={t.id}>
                {t.label}
              </option>
            ))}
          </select>
        </div>
        <div>
          <label className={label} htmlFor="fabric">
            Jenis kain
          </label>
          <input
            id="fabric"
            value={draft.fabric_type ?? ""}
            onChange={(e) => setText("fabric_type", e.target.value)}
            className={input}
          />
        </div>
        <div>
          <label className={label} htmlFor="width">
            Lebar kain (cm)
          </label>
          <input
            id="width"
            type="number"
            inputMode="numeric"
            min={FABRIC_WIDTH_MIN_CM}
            max={FABRIC_WIDTH_MAX_CM}
            value={draft.fabric_width_cm ?? ""}
            onChange={(e) =>
              set("fabric_width_cm", e.target.value === "" ? null : Number(e.target.value))
            }
            className={input}
          />
          {wError && <p className="mt-1 text-xs text-red-600">{wError}</p>}
        </div>
        <div className="sm:col-span-2">
          <label className={label} htmlFor="needed-by">
            Tenggat
          </label>
          <input
            id="needed-by"
            type="date"
            min={todayWib()}
            value={draft.needed_by ?? ""}
            onChange={(e) => setText("needed_by", e.target.value)}
            className={input}
          />
          {dError && <p className="mt-1 text-xs text-red-600">{dError}</p>}
        </div>
      </div>

      <table className="mt-4 w-full overflow-hidden rounded-md border border-neutral-200 text-sm">
        <thead className="bg-neutral-50 text-xs text-neutral-600">
          <tr>
            <th className="px-3 py-2 text-left font-medium">Ukuran</th>
            <th className="px-3 py-2 text-right font-medium">Jumlah</th>
          </tr>
        </thead>
        <tbody>
          {SIZES.map((s) => (
            <tr key={s} className="border-t border-neutral-100">
              <td className="px-3 py-1.5">{s}</td>
              <td className="px-3 py-1.5 text-right">
                <input
                  aria-label={`Jumlah ukuran ${s}`}
                  type="number"
                  inputMode="numeric"
                  min={0}
                  value={String(draft.size_qty[s])}
                  onChange={(e) => setQty(s, e.target.value)}
                  className="w-20 rounded border border-neutral-300 px-2 py-1 text-right"
                />
              </td>
            </tr>
          ))}
          <tr className="border-t border-neutral-200 font-semibold">
            <td className="px-3 py-2">Total</td>
            <td className="px-3 py-2 text-right">{total}</td>
          </tr>
        </tbody>
      </table>

      {tError && <p className="mt-2 text-xs text-red-600">{tError}</p>}

      {totalMismatch && (
        <div className="mt-3 rounded-md bg-amber-50 p-3 text-xs text-amber-900">
          <p className="font-medium">Perlu dicek</p>
          <p className="mt-1">
            Total di pesanan {draft.stated_total}, hasil hitung rincian ukuran {total}. Pastikan
            jumlahnya benar sebelum lanjut.
          </p>
        </div>
      )}

      {missing.length > 0 && (
        <p className="mt-3 text-xs text-red-600">
          Masih kosong: {missing.map((f) => FIELD_LABELS[f]).join(", ")}
        </p>
      )}

      <button
        type="button"
        onClick={onSubmit}
        disabled={!canSubmit}
        className="mt-4 w-full rounded-md bg-neutral-900 px-4 py-2.5 text-sm font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300"
      >
        Lanjutkan perencanaan
      </button>
    </section>
  );
}
