"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  AgentSteps,
  Fact,
  NoticeBox,
  RejectForm,
  StatusPill,
  card,
  type Notice,
  type Step,
  type StepStatus,
} from "@/components/gate";
import { OffcutPicture } from "@/components/offcut-picture";
import { MAX_PHOTO_BYTES } from "@/lib/api";
import {
  LOW_CONFIDENCE,
  MATERIALS,
  MAX_COLOR_CHARS,
  MAX_DESCRIPTION_CHARS,
  MAX_WEIGHT_KG,
  OFFCUT_SAMPLES,
  OFFER_REJECT_REASONS,
  SIZE_CLASSES,
  firstDescription,
  kg,
  mockOffer,
  perKg,
  priceError,
  priceRange,
  repriced,
  sizeClass,
  weightError,
  type Material,
  type Offcut,
  type OfferDraft,
  type Sample,
  type SizeClass,
} from "@/lib/offcut";
import { mockPublishListing, shrinkPhoto } from "@/lib/offcut-store";
import { rupiah } from "@/lib/production-plan";

type Source = { photoUrl: string | null; swatch: string; label: string; sample: Sample | null };
type Fields = { material: Material | ""; color: string; size_class: SizeClass | "" };
type Stage = "input" | "classifying" | "correcting" | "offer";
type Status = "pending" | "redrafting" | "publishing" | "published" | "rejected";
type Mode = "idle" | "rejecting" | "editing";

const AGENT_MS = 1200;
const EMPTY_FIELDS: Fields = { material: "", color: "", size_class: "" };
const inputClass =
  "mt-1 w-full rounded-md border border-neutral-300 bg-white px-3 py-2 text-sm focus:border-neutral-900 focus:outline-none";
const primary =
  "w-full rounded-md bg-neutral-900 px-4 py-3 text-sm font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300";
const secondary =
  "rounded-md border border-neutral-300 px-4 py-2.5 text-sm hover:bg-neutral-100 disabled:cursor-not-allowed disabled:opacity-50";

const approvalStep = (version: number, status: StepStatus = "menunggu"): Step => ({
  tool: "request_approval",
  text: `Minta persetujuan G3 (tawaran ${version})`,
  status,
});

export function OffcutRecorder() {
  const [round, setRound] = useState(0);
  return <Recorder key={round} onRestart={() => setRound(round + 1)} />;
}

function Recorder({ onRestart }: { onRestart: () => void }) {
  const [source, setSource] = useState<Source | null>(null);
  const [photoError, setPhotoError] = useState<string | null>(null);
  const [weight, setWeight] = useState("");
  const [fields, setFields] = useState<Fields>(EMPTY_FIELDS);
  const [stage, setStage] = useState<Stage>("input");
  const [offer, setOffer] = useState<OfferDraft | null>(null);
  const [slug, setSlug] = useState("");
  const [status, setStatus] = useState<Status>("pending");
  const [mode, setMode] = useState<Mode>("idle");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [steps, setSteps] = useState<Step[]>([]);

  const offerRef = useRef<HTMLElement>(null);

  useEffect(() => {
    if (stage === "offer") offerRef.current?.scrollIntoView({ block: "nearest" });
  }, [stage]);

  const wError = weightError(Number(weight));
  const { material, color, size_class } = fields;
  const offcut: Offcut | null =
    material && size_class && color.trim() && !wError
      ? { material, size_class, color: color.trim(), weight_kg: Number(weight) }
      : null;

  function finishLastStep(result: StepStatus, ...added: Step[]) {
    setSteps((prev) => [
      ...prev.slice(0, -1),
      { ...prev[prev.length - 1], status: result },
      ...added,
    ]);
  }

  function changeSource(next: Source) {
    setSource(next);
    setPhotoError(null);
    setFields(EMPTY_FIELDS);
    setStage("input");
    setSteps((prev) => prev.filter((s) => s.tool !== "classify_offcut"));
  }

  async function pickPhoto(file: File) {
    if (file.size > MAX_PHOTO_BYTES) {
      setPhotoError("Ukuran foto maksimal 10 MB");
      return;
    }
    try {
      const photoUrl = await shrinkPhoto(file);
      changeSource({ photoUrl, swatch: "#a3a3a3", label: file.name, sample: null });
    } catch {
      setPhotoError("Foto tidak bisa dibuka. Pakai JPG, PNG, atau WebP.");
    }
  }

  function classify() {
    const sample = source?.sample;
    if (!sample) {
      setStage("correcting");
      return;
    }
    setStage("classifying");
    setSteps([{ tool: "classify_offcut", text: "Membaca foto perca", status: "jalan" }]);
    setTimeout(() => {
      setFields({
        material: sample.material,
        color: sample.color,
        size_class: sample.size_class,
      });
      setStage("correcting");
      finishLastStep("selesai");
    }, AGENT_MS);
  }

  function makeOffer(o: Offcut) {
    const id = slug || `perca-${Date.now().toString(36)}`;
    const version = (offer?.version ?? 0) + 1;
    setSlug(id);
    setOffer(mockOffer(id, version, priceRange(o).suggested, firstDescription(o)));
    setStatus("pending");
    setNotice(null);
    setMode("idle");
    setStage("offer");
    setSteps((prev) => [...prev, approvalStep(version)]);
  }

  function correctData() {
    if (status === "pending") finishLastStep("diganti");
    setMode("idle");
    setStage("correcting");
  }

  function redraft(current: OfferDraft, price: number, description: string, reply: string) {
    const version = current.version + 1;
    setMode("idle");
    setStatus("redrafting");
    setSteps((prev) => [...prev, approvalStep(version, "jalan")]);
    setTimeout(() => {
      setOffer(mockOffer(slug, version, price, description));
      setStatus("pending");
      setNotice({ tone: "info", text: reply });
      finishLastStep("menunggu");
    }, AGENT_MS);
  }

  function edit(current: OfferDraft, price: number, description: string) {
    if (status === "pending") finishLastStep("diganti");
    redraft(
      current,
      price,
      description,
      "Tawaran diperbarui sesuai perubahanmu. Persetujuan untuk tawaran lama tidak berlaku.",
    );
  }

  function reject(current: OfferDraft, o: Offcut, reason: string) {
    finishLastStep("ditolak");
    setMode("idle");
    const code = OFFER_REJECT_REASONS.find((r) => r.label === reason)?.code;
    const price = code ? repriced(code, o, current.price_rp) : null;
    if (price !== null) {
      redraft(current, price, current.description, `Harga disesuaikan karena: ${reason}`);
      return;
    }
    setStatus("rejected");
    setNotice({
      tone: "warning",
      text: code
        ? "Harga sudah di batas tabel referensi, jadi agen tidak bisa mengubahnya lagi. Kamu tetap bisa mengisi harga sendiri."
        : `Alasanmu: "${reason}". Mode tiruan belum bisa menyusun ulang dari alasan yang ditulis sendiri.`,
    });
  }

  function approve(current: OfferDraft, o: Offcut, from: Source) {
    setStatus("publishing");
    setNotice(null);
    finishLastStep("disetujui", {
      tool: "publish_offcut_listing",
      text: "Menayangkan tawaran di Papan Perca",
      status: "jalan",
    });
    setTimeout(() => {
      const saved = mockPublishListing({
        ...o,
        public_slug: slug,
        price_rp: current.price_rp,
        description: current.description,
        photo_url: from.photoUrl,
        swatch: from.swatch,
      });
      if (saved) {
        setStatus("published");
        finishLastStep("selesai");
        return;
      }
      const version = current.version + 1;
      setOffer(mockOffer(slug, version, current.price_rp, current.description));
      setStatus("pending");
      setNotice({
        tone: "warning",
        text: "Tawaran gagal tayang karena penyimpanan peramban penuh atau diblokir. Setujui lagi untuk mencoba ulang.",
      });
      finishLastStep("gagal", approvalStep(version));
    }, AGENT_MS);
  }

  return (
    <div className="mt-6 grid grid-cols-1 gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
      <p className="rounded-md bg-blue-50 px-3 py-2 text-xs text-blue-800 lg:col-span-2">
        Mode tiruan: harga dari tabel contoh sintetis. Foto yang kamu pilih tidak dikirim ke mana pun,
        hanya disimpan di peramban ini.
      </p>

      <div className="min-w-0 space-y-4">
        <section className={card}>
          <h2 className="text-sm font-medium">1. Foto dan berat</h2>
          {stage === "input" ? (
            <div className="mt-3 space-y-3 text-sm">
              <label className="block cursor-pointer rounded-md border border-dashed border-neutral-300 px-4 py-5 text-center focus-within:border-neutral-900 hover:bg-neutral-50">
                <span className="font-medium">Pilih foto perca</span>
                <span className="mt-1 block text-xs text-neutral-500">
                  Maksimal 10 MB. Jangan sertakan orang atau data pribadi.
                </span>
                <input
                  type="file"
                  accept="image/jpeg,image/png,image/webp"
                  className="sr-only"
                  onChange={(e) => {
                    const file = e.target.files?.[0];
                    if (file) pickPhoto(file);
                    e.target.value = "";
                  }}
                />
              </label>
              <div role="group" aria-label="Contoh foto" className="flex flex-wrap gap-2">
                {OFFCUT_SAMPLES.map((s) => (
                  <button
                    key={s.id}
                    type="button"
                    aria-pressed={source?.sample?.id === s.id}
                    onClick={() => {
                      changeSource({ photoUrl: null, swatch: s.swatch, label: s.label, sample: s });
                      setWeight(String(s.weight_kg));
                    }}
                    className={`rounded-full border px-3 py-1 text-xs ${source?.sample?.id === s.id ? "border-neutral-900 bg-neutral-900 text-white" : "border-neutral-300 hover:bg-neutral-100"}`}
                  >
                    Contoh: {s.label}
                  </button>
                ))}
              </div>
              {photoError && (
                <p role="alert" className="text-xs text-red-700">
                  {photoError}
                </p>
              )}
              {source && <SourcePicture source={source} />}
              <label className="block">
                Berat (kg)
                <input
                  type="number"
                  inputMode="decimal"
                  min={0.1}
                  max={MAX_WEIGHT_KG}
                  step={0.1}
                  value={weight}
                  onChange={(e) => setWeight(e.target.value)}
                  className={inputClass}
                />
                {weight !== "" && wError && (
                  <span className="mt-1 block text-xs text-red-700">{wError}</span>
                )}
              </label>
              <button
                type="button"
                onClick={classify}
                disabled={!source || wError !== null}
                className={primary}
              >
                {source && !source.sample ? "Lanjut isi data" : "Baca foto dengan AI"}
              </button>
            </div>
          ) : (
            source && (
              <div className="mt-3 space-y-3 text-sm">
                <SourcePicture source={source} />
                <div className="flex items-center justify-between gap-2">
                  <p>Berat {kg(Number(weight))}</p>
                  {stage === "correcting" && (
                    <button type="button" onClick={() => setStage("input")} className={secondary}>
                      Ganti foto atau berat
                    </button>
                  )}
                </div>
              </div>
            )
          )}
        </section>

        {stage === "classifying" && (
          <section className={card} aria-live="polite">
            <p className="text-sm text-neutral-700">AI membaca foto perca…</p>
          </section>
        )}

        {source && stage === "correcting" && (
          <DataForm
            fields={fields}
            sample={source.sample}
            offcut={offcut}
            onChange={setFields}
            onSubmit={makeOffer}
          />
        )}

        {offcut && stage === "offer" && (
          <section className={card}>
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-medium">2. Data perca</h2>
              {(status === "pending" || status === "rejected") && (
                <button type="button" onClick={correctData} className={secondary}>
                  Koreksi data
                </button>
              )}
            </div>
            <p className="mt-2 break-words text-sm text-neutral-600">
              {offcut.material} · {offcut.color} · potongan{" "}
              {sizeClass(offcut.size_class).label.toLowerCase()} · {kg(offcut.weight_kg)}
            </p>
          </section>
        )}

        {steps.length > 0 && <AgentSteps steps={steps} />}
      </div>

      <aside
        ref={offerRef}
        className={stage === "offer" ? "order-first scroll-mt-4 lg:order-none" : ""}
      >
        <div className="lg:sticky lg:top-4">
          {offer && offcut && source && stage === "offer" ? (
            <OfferCard
              key={offer.version}
              offer={offer}
              offcut={offcut}
              slug={slug}
              status={status}
              mode={mode}
              notice={notice}
              onApprove={() => approve(offer, offcut, source)}
              onReject={(reason) => reject(offer, offcut, reason)}
              onEdit={(price, description) => edit(offer, price, description)}
              onMode={setMode}
              onRestart={onRestart}
            />
          ) : (
            <section className="rounded-lg border border-dashed border-neutral-300 bg-white p-4 text-sm text-neutral-600">
              <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
                Gerbang G3 · Tayangkan perca
              </h2>
              <p className="mt-2">Tawaran muncul di sini setelah data perca lengkap.</p>
            </section>
          )}
        </div>
      </aside>
    </div>
  );
}

function SourcePicture({ source }: { source: Source }) {
  return (
    <figure>
      <OffcutPicture
        photoUrl={source.photoUrl}
        swatch={source.swatch}
        alt={source.label}
        className="h-44 w-full rounded-md"
      />
      <figcaption className="mt-1 truncate text-xs text-neutral-500">{source.label}</figcaption>
    </figure>
  );
}

function DataForm({
  fields,
  sample,
  offcut,
  onChange,
  onSubmit,
}: {
  fields: Fields;
  sample: Sample | null;
  offcut: Offcut | null;
  onChange: (f: Fields) => void;
  onSubmit: (o: Offcut) => void;
}) {
  const confidence = sample && Math.round(sample.ai_confidence * 100);
  const unsure = sample !== null && sample.ai_confidence < LOW_CONFIDENCE;
  return (
    <form
      noValidate
      className={card}
      onSubmit={(e) => {
        e.preventDefault();
        if (offcut) onSubmit(offcut);
      }}
    >
      <h2 className="text-sm font-medium">2. Data perca</h2>
      <NoticeBox
        notice={
          confidence === null
            ? {
                tone: "info",
                text: "Mode tiruan belum bisa membaca foto sendiri. Isi datanya manual.",
              }
            : unsure
              ? { tone: "warning", text: `AI kurang yakin (${confidence}%). Cek datanya baik-baik.` }
              : { tone: "info", text: `Hasil baca AI, keyakinan ${confidence}%. Koreksi kalau salah.` }
        }
      />
      <div className="mt-3 space-y-3 text-sm">
        <label className="block">
          Bahan
          <select
            value={fields.material}
            onChange={(e) => onChange({ ...fields, material: e.target.value as Material | "" })}
            className={inputClass}
          >
            <option value="">Pilih bahan</option>
            {MATERIALS.map((m) => (
              <option key={m}>{m}</option>
            ))}
          </select>
        </label>
        <label className="block">
          Warna
          <input
            type="text"
            value={fields.color}
            maxLength={MAX_COLOR_CHARS}
            onChange={(e) => onChange({ ...fields, color: e.target.value })}
            className={inputClass}
          />
        </label>
        <label className="block">
          Ukuran potongan
          <select
            value={fields.size_class}
            onChange={(e) => onChange({ ...fields, size_class: e.target.value as SizeClass | "" })}
            className={inputClass}
          >
            <option value="">Pilih ukuran</option>
            {SIZE_CLASSES.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label} ({c.hint})
              </option>
            ))}
          </select>
        </label>
        <button type="submit" disabled={!offcut} className={primary}>
          Susun tawaran
        </button>
      </div>
    </form>
  );
}

function OfferCard({
  offer,
  offcut,
  slug,
  status,
  mode,
  notice,
  onApprove,
  onReject,
  onEdit,
  onMode,
  onRestart,
}: {
  offer: OfferDraft;
  offcut: Offcut;
  slug: string;
  status: Status;
  mode: Mode;
  notice: Notice | null;
  onApprove: () => void;
  onReject: (reason: string) => void;
  onEdit: (price: number, description: string) => void;
  onMode: (m: Mode) => void;
  onRestart: () => void;
}) {
  const range = priceRange(offcut);
  const working = status === "redrafting" || status === "publishing";
  const idle = () => onMode("idle");

  return (
    <section className="rounded-lg border-2 border-neutral-900 bg-white p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xs font-medium uppercase tracking-wide text-neutral-500">
          Gerbang G3 · Tayangkan perca
        </h2>
        <StatusPill status={working ? "jalan" : status} />
      </div>

      <p className="mt-3 text-2xl font-semibold">{rupiah(offer.price_rp)}</p>
      <dl className="mt-3 grid grid-cols-2 gap-2 text-sm">
        <Fact label="Berat" value={kg(offcut.weight_kg)} />
        <Fact label="Harga per kg" value={perKg(offer.price_rp, offcut.weight_kg)} />
      </dl>
      <p className="mt-2 text-xs text-neutral-500">
        Rentang tabel referensi (contoh): {rupiah(range.min)}–{rupiah(range.max)}
      </p>
      <p className="mt-3 break-words rounded-md bg-neutral-50 p-3 text-sm">{offer.description}</p>

      <div aria-live="polite">
        {notice && !working && <NoticeBox notice={notice} />}
        {working && (
          <p className="mt-4 text-sm text-neutral-700">
            {status === "publishing" ? "Menayangkan tawaran…" : "Agen menyusun ulang tawaran…"}
          </p>
        )}
        {status === "published" && (
          <div className="mt-4 rounded-md bg-green-50 p-3 text-sm text-green-900">
            <p className="font-medium">Tawaran tayang di Papan Perca.</p>
            <Link href={`/perca#${slug}`} className={`mt-3 block text-center ${primary}`}>
              Lihat di Papan Perca
            </Link>
            <button type="button" onClick={onRestart} className={`mt-2 w-full bg-white ${secondary}`}>
              Catat perca lain
            </button>
          </div>
        )}
      </div>

      {working || status === "published" ? null : mode === "editing" ? (
        <OfferEditForm offer={offer} onSubmit={onEdit} onCancel={idle} />
      ) : mode === "rejecting" ? (
        <RejectForm reasons={OFFER_REJECT_REASONS} onSubmit={onReject} onCancel={idle} />
      ) : status === "rejected" ? (
        <div className="mt-4 text-sm">
          <p>Tawaran tidak ditayangkan.</p>
          <button
            type="button"
            onClick={() => onMode("editing")}
            className={`mt-2 w-full ${secondary}`}
          >
            Ubah tawaran
          </button>
        </div>
      ) : (
        <div className="mt-4 space-y-2">
          <button type="button" onClick={onApprove} className={primary}>
            Setujui dan tayangkan
          </button>
          <div className="grid grid-cols-2 gap-2">
            <button type="button" onClick={() => onMode("rejecting")} className={secondary}>
              Tolak
            </button>
            <button type="button" onClick={() => onMode("editing")} className={secondary}>
              Ubah tawaran
            </button>
          </div>
        </div>
      )}

      <p className="mt-3 break-all text-[11px] text-neutral-400">
        {offer.approval_id} · target {offer.listing_id} · tawaran {offer.version}
      </p>
    </section>
  );
}

function OfferEditForm({
  offer,
  onSubmit,
  onCancel,
}: {
  offer: OfferDraft;
  onSubmit: (price: number, description: string) => void;
  onCancel: () => void;
}) {
  const [price, setPrice] = useState(String(offer.price_rp));
  const [description, setDescription] = useState(offer.description);
  const pError = priceError(Number(price));
  const text = description.trim();
  const changed = Number(price) !== offer.price_rp || text !== offer.description;

  return (
    <form
      noValidate
      className="mt-4 space-y-3 text-sm"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(Number(price), text);
      }}
    >
      <label className="block">
        Harga total (Rp)
        <input
          type="number"
          inputMode="numeric"
          min={1}
          value={price}
          onChange={(e) => setPrice(e.target.value)}
          aria-invalid={pError !== null}
          className={inputClass}
        />
        {pError && <span className="mt-1 block text-xs text-red-700">{pError}</span>}
      </label>
      <label className="block">
        Deskripsi
        <textarea
          rows={4}
          maxLength={MAX_DESCRIPTION_CHARS}
          value={description}
          onChange={(e) => setDescription(e.target.value)}
          className={inputClass}
        />
      </label>
      <div className="grid grid-cols-2 gap-2">
        <button type="button" onClick={onCancel} className={secondary}>
          Batal
        </button>
        <button
          type="submit"
          disabled={!changed || pError !== null || text === ""}
          className="rounded-md bg-neutral-900 px-4 py-2.5 font-medium text-white hover:bg-neutral-700 disabled:cursor-not-allowed disabled:bg-neutral-300"
        >
          Perbarui tawaran
        </button>
      </div>
    </form>
  );
}
