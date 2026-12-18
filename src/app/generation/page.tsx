"use client";

// Страница генерации: промпт + фото + модель → стрелка → прогресс → видео.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import {
  ArrowRight,
  AudioLines,
  Clock,
  Download,
  ImagePlus,
  Loader2,
  RefreshCw,
  Sparkles,
  Trash2,
  TriangleAlert,
  Video,
  X,
} from "lucide-react";
import { SiteHeader } from "@/components/site/header";
import { SiteFooter } from "@/components/site/footer";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Progress } from "@/components/ui/progress";
import { Textarea } from "@/components/ui/textarea";
import { Label } from "@/components/ui/label";
import {
  DAILY_QUOTA,
  DEFAULT_MODEL_ID,
  MODELS,
  MODEL_IDS,
  formatRenderEstimate,
  pluralQuota,
  type ModelId,
} from "@/lib/models";

type JobState = {
  id: string;
  status: "queued" | "rendering" | "succeeded" | "failed";
  progress: number;
  phase: string;
  error: string | null;
  style: string | null;
  hasImage: boolean;
  modelId: ModelId;
  durationS: number;
  width: number;
  height: number;
  fps: number;
  quotaCost: number;
  renderMs: number | null;
  createdAt: string;
  videoUrl: string | null;
};

const EXAMPLES = [
  "Ночной неоновый город, отражения в лужах",
  "Космос: туманность, звёзды и далёкая планета",
  "Океан на рассвете, мерные волны",
  "Лес в тумане, светлячки среди деревьев",
  "Полярное сияние над горами",
  "Снежная вьюга в свете фонаря",
];

export default function GenerationPage() {
  const [prompt, setPrompt] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [preview, setPreview] = useState<string | null>(null);
  const [modelId, setModelId] = useState<ModelId>(DEFAULT_MODEL_ID);
  const [remaining, setRemaining] = useState<number | null>(null);
  const [job, setJob] = useState<JobState | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [now, setNow] = useState(() => Date.now());
  const inputRef = useRef<HTMLInputElement>(null);

  const model = MODELS[modelId];
  const active = job !== null && (job.status === "queued" || job.status === "rendering");
  const notEnough = remaining !== null && remaining < model.quotaCost;
  const canSubmit =
    !submitting && !active && prompt.trim().length >= 3 && !notEnough;

  const refreshQuota = useCallback(async () => {
    try {
      const res = await fetch("/api/quota", { cache: "no-store" });
      if (res.ok) {
        const q = await res.json();
        setRemaining(q.remaining);
      }
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect
    void refreshQuota();
  }, [refreshQuota]);

  // таймер для «прошло времени»
  useEffect(() => {
    if (!active) return;
    const t = setInterval(() => setNow(Date.now()), 1000);
    return () => clearInterval(t);
  }, [active]);

  // поллинг статуса задачи
  useEffect(() => {
    if (!job || (job.status !== "queued" && job.status !== "rendering")) return;
    let stop = false;
    const tick = async () => {
      try {
        const res = await fetch(`/api/jobs/${job.id}`, { cache: "no-store" });
        if (res.ok) {
          const data = await res.json();
          if (!stop) setJob(data.job);
          if (data.job.status === "succeeded" || data.job.status === "failed") {
            window.dispatchEvent(new Event("quota:changed"));
            void refreshQuota();
          }
        }
      } catch {
        /* следующая итерация повторит */
      }
    };
    const t = setInterval(tick, 1200);
    void tick();
    return () => {
      stop = true;
      clearInterval(t);
    };
  }, [job, refreshQuota]);

  const elapsedSec = useMemo(() => {
    if (!job) return 0;
    return Math.max(0, Math.floor((now - new Date(job.createdAt).getTime()) / 1000));
  }, [job, now]);

  const pickFile = useCallback(
    (f: File | undefined | null) => {
      setError(null);
      if (!f || f.size === 0) return;
      if (!["image/jpeg", "image/png", "image/webp"].includes(f.type)) {
        setError("Фото должно быть JPEG, PNG или WebP");
        return;
      }
      if (f.size > 8 * 1024 * 1024) {
        setError("Фото слишком большое — максимум 8 МБ");
        return;
      }
      setFile(f);
      setPreview(URL.createObjectURL(f));
    },
    []
  );

  const removeFile = useCallback(() => {
    if (preview) URL.revokeObjectURL(preview);
    setFile(null);
    setPreview(null);
    if (inputRef.current) inputRef.current.value = "";
  }, [preview]);

  const submit = useCallback(async () => {
    setError(null);
    setSubmitting(true);
    try {
      const fd = new FormData();
      fd.set("prompt", prompt.trim());
      fd.set("model", modelId);
      if (file) fd.set("image", file);
      const res = await fetch("/api/generate", { method: "POST", body: fd });
      const data = await res.json().catch(() => null);
      if (res.ok && data?.job) {
        setJob(data.job as JobState);
        setRemaining(data.remaining);
        window.dispatchEvent(new Event("quota:changed"));
      } else {
        if (data?.remaining !== undefined) setRemaining(data.remaining);
        setError(data?.error ?? "Не удалось запустить генерацию. Попробуйте ещё раз.");
      }
    } catch {
      setError("Сеть недоступна. Проверьте соединение и попробуйте снова.");
    } finally {
      setSubmitting(false);
    }
  }, [prompt, modelId, file]);

  const reset = useCallback(() => {
    setJob(null);
    setError(null);
  }, []);

  const quotaEmpty = remaining !== null && remaining <= 0;

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-8 sm:px-6 sm:py-10">
        <div className="mb-6 flex flex-wrap items-center gap-3">
          <h1 className="font-display text-2xl font-semibold sm:text-3xl">
            Генерация видео
          </h1>
          <Badge variant="outline" className="border-white/15 bg-white/5 text-muted-foreground">
            sora-2.5.com/generation
          </Badge>
        </div>

        {quotaEmpty && !active && (
          <div className="mb-6 flex items-start gap-3 rounded-2xl border border-destructive/40 bg-destructive/10 p-4 text-sm">
            <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-destructive" aria-hidden />
            <div>
              <p className="font-medium text-destructive">Квоты на сегодня закончились</p>
              <p className="mt-1 text-muted-foreground">
                Всего у сайта {DAILY_QUOTA} квот в день. Если они кончаются, видео сделать
                больше нельзя — новые {DAILY_QUOTA} квот придут в 00:00 МСК.
              </p>
            </div>
          </div>
        )}

        {error && (
          <div className="mb-6 flex items-start justify-between gap-3 rounded-2xl border border-destructive/40 bg-destructive/10 p-4 text-sm">
            <div className="flex items-start gap-3">
              <TriangleAlert className="mt-0.5 h-5 w-5 shrink-0 text-destructive" aria-hidden />
              <p>{error}</p>
            </div>
            <button
              onClick={() => setError(null)}
              aria-label="Закрыть сообщение об ошибке"
              className="rounded-lg p-1 text-muted-foreground hover:bg-white/5 hover:text-foreground"
            >
              <X className="h-4 w-4" aria-hidden />
            </button>
          </div>
        )}

        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_400px]">
          {/* ------------------------------------------------ форма */}
          <section
            className="rounded-3xl border border-white/10 bg-card p-5 backdrop-blur sm:p-6"
            aria-label="Параметры генерации"
          >
            <div className="space-y-2">
              <Label htmlFor="prompt" className="text-sm font-semibold">
                Промпт
              </Label>
              <Textarea
                id="prompt"
                value={prompt}
                onChange={(e) => setPrompt(e.target.value)}
                placeholder="Опишите видео: «Ночной неоновый город, отражения в лужах, кинематографичный пролёт камеры»"
                maxLength={900}
                rows={4}
                className="resize-none border-white/10 bg-white/5 text-base placeholder:text-muted-foreground/70 focus-visible:ring-primary/50"
                disabled={active}
              />
              <div className="flex justify-between text-xs text-muted-foreground">
                <span>Стиль движок определит сам: океан, огонь, космос, неон-город и другие</span>
                <span className="tabular-nums">{prompt.length}/900</span>
              </div>
            </div>

            {/* фото */}
            <div className="mt-6 space-y-2">
              <Label htmlFor="photo" className="text-sm font-semibold">
                Фото{" "}
                <span className="font-normal text-muted-foreground">
                  — необязательно, генерация по фото и промпту (Image-to-Video)
                </span>
              </Label>
              {preview ? (
                <div className="relative overflow-hidden rounded-2xl border border-white/10">
                  <img
                    src={preview}
                    alt="Выбранное фото для Image-to-Video"
                    className="max-h-56 w-full object-cover"
                  />
                  <div className="absolute inset-x-0 bottom-0 flex items-center justify-between bg-gradient-to-t from-black/70 to-transparent p-3">
                    <span className="truncate text-xs text-white/90">
                      {file?.name} · {file ? Math.round(file.size / 1024) : 0} КБ
                    </span>
                    <Button
                      variant="destructive"
                      size="icon"
                      className="h-8 w-8"
                      onClick={removeFile}
                      aria-label="Убрать фото"
                      disabled={active}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </Button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => inputRef.current?.click()}
                  className="flex w-full flex-col items-center justify-center gap-2 rounded-2xl border border-dashed border-white/15 bg-white/5 px-4 py-8 text-sm text-muted-foreground transition-colors hover:border-primary/40 hover:bg-primary/5"
                >
                  <ImagePlus className="h-6 w-6 text-primary" aria-hidden />
                  <span>Нажмите, чтобы выбрать фото — JPEG, PNG или WebP до 8 МБ</span>
                </button>
              )}
              <input
                ref={inputRef}
                id="photo"
                type="file"
                accept="image/jpeg,image/png,image/webp"
                className="sr-only"
                onChange={(e) => pickFile(e.target.files?.[0])}
              />
            </div>

            {/* модели */}
            <fieldset className="mt-6" disabled={active}>
              <legend className="mb-2 text-sm font-semibold">Модель</legend>
              <div className="grid gap-3 sm:grid-cols-2" role="radiogroup" aria-label="Выбор модели">
                {MODEL_IDS.map((id) => {
                  const m = MODELS[id];
                  const selected = id === modelId;
                  return (
                    <button
                      key={id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      onClick={() => setModelId(id)}
                      className={`rounded-2xl border p-4 text-left transition-all ${
                        selected
                          ? "border-primary/60 bg-primary/10 shadow-[0_0_18px_oklch(0.72_0.19_330/0.15)]"
                          : "border-white/10 bg-white/5 hover:border-white/25"
                      }`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-medium">
                          {m.name} <span className="text-muted-foreground">({m.version})</span>
                        </span>
                        {id === DEFAULT_MODEL_ID && (
                          <Badge className="bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white">
                            по умолчанию
                          </Badge>
                        )}
                      </div>
                      <p className="mt-2 text-xs leading-relaxed text-muted-foreground">
                        {m.seconds} с · {m.quality} · {m.fps} fps · {m.quotaCost} {pluralQuota(m.quotaCost)}
                        <br />
                        Генерация {formatRenderEstimate(m)}
                      </p>
                    </button>
                  );
                })}
              </div>
            </fieldset>

            {/* квоты + стрелка */}
            <div className="mt-7 flex flex-wrap items-center justify-between gap-4 border-t border-white/10 pt-5">
              <p className="text-sm text-muted-foreground">
                Стоимость:{" "}
                <span className="font-semibold text-foreground tabular-nums">
                  {model.quotaCost} {pluralQuota(model.quotaCost)}
                </span>
                {remaining !== null && (
                  <>
                    {" "}· останется{" "}
                    <span
                      className={`font-semibold tabular-nums ${
                        notEnough ? "text-destructive" : "text-foreground"
                      }`}
                    >
                      {Math.max(0, remaining - model.quotaCost)}/{DAILY_QUOTA}
                    </span>
                  </>
                )}
                {notEnough && (
                  <span className="text-destructive"> — недостаточно квот</span>
                )}
              </p>
              <button
                type="button"
                onClick={submit}
                disabled={!canSubmit}
                aria-label="Сгенерировать видео"
                title="Сгенерировать видео"
                className="glow-violet group flex h-14 w-14 items-center justify-center rounded-full bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white transition-all hover:scale-105 hover:from-violet-500 hover:to-fuchsia-500 disabled:cursor-not-allowed disabled:opacity-40 disabled:hover:scale-100"
              >
                {submitting ? (
                  <Loader2 className="h-6 w-6 animate-spin" aria-hidden />
                ) : (
                  <ArrowRight className="h-6 w-6 transition-transform group-hover:translate-x-0.5" aria-hidden />
                )}
              </button>
            </div>
          </section>

          {/* ------------------------------------------------ статус */}
          <aside className="space-y-4 lg:sticky lg:top-24 lg:self-start" aria-label="Статус генерации">
            {!job && (
              <div className="rounded-3xl border border-white/10 bg-card p-6 backdrop-blur">
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/15 text-primary">
                  <Video className="h-5 w-5" aria-hidden />
                </div>
                <h2 className="mt-4 font-semibold">Здесь появится ваше видео</h2>
                <p className="mt-2 text-sm text-muted-foreground">
                  Напишите промпт, при желании добавьте фото и модель — и нажмите на
                  стрелку. Примеры промптов:
                </p>
                <ul className="mt-4 flex flex-wrap gap-2">
                  {EXAMPLES.map((ex) => (
                    <li key={ex}>
                      <button
                        type="button"
                        onClick={() => setPrompt(ex)}
                        disabled={active}
                        className="rounded-full border border-white/10 bg-white/5 px-3 py-1.5 text-xs text-muted-foreground transition-colors hover:border-primary/40 hover:text-foreground disabled:opacity-50"
                      >
                        {ex}
                      </button>
                    </li>
                  ))}
                </ul>
                <p className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
                  <AudioLines className="h-3.5 w-3.5 text-primary" aria-hidden />
                  Каждое видео — со звуком и авто-вотермаркой Sora 2.5
                </p>
              </div>
            )}

            {job && active && (
              <div className="rounded-3xl border border-white/10 bg-card p-6 backdrop-blur">
                <div className="flex items-center gap-3">
                  <Loader2 className="h-5 w-5 animate-spin text-primary" aria-hidden />
                  <div>
                    <h2 className="font-semibold">{job.phase}</h2>
                    <p className="text-xs text-muted-foreground">
                      {MODELS[job.modelId]?.fullName ?? job.modelId}
                      {job.hasImage ? " · по фото" : ""}
                      {job.style ? ` · стиль: ${job.style}` : ""}
                    </p>
                  </div>
                </div>
                <Progress value={job.progress} className="mt-5 h-2.5" />
                <div className="mt-3 flex items-center justify-between text-sm tabular-nums">
                  <span className="font-semibold">{job.progress}%</span>
                  <span className="flex items-center gap-1.5 text-muted-foreground">
                    <Clock className="h-3.5 w-3.5" aria-hidden />
                    {Math.floor(elapsedSec / 60)}:
                    {String(elapsedSec % 60).padStart(2, "0")}
                  </span>
                </div>
                <p className="mt-4 flex items-center gap-2 text-xs text-muted-foreground">
                  <Sparkles className="h-3.5 w-3.5 text-primary" aria-hidden />
                  Списано {job.quotaCost} квот · {job.durationS} с · {job.width}×{job.height}
                </p>
              </div>
            )}

            {job && job.status === "failed" && (
              <div className="rounded-3xl border border-destructive/40 bg-destructive/10 p-6">
                <div className="flex items-center gap-3">
                  <TriangleAlert className="h-5 w-5 text-destructive" aria-hidden />
                  <h2 className="font-semibold text-destructive">Генерация не удалась</h2>
                </div>
                <p className="mt-3 break-words text-sm text-muted-foreground">
                  {job.error ?? "Неизвестная ошибка"}
                </p>
                <p className="mt-2 text-xs text-muted-foreground">
                  Квоты ({job.quotaCost}) возвращены на счёт сайта.
                </p>
                <Button
                  onClick={reset}
                  variant="outline"
                  className="mt-4 border-white/15 bg-white/5 hover:bg-white/10"
                >
                  <RefreshCw className="mr-2 h-4 w-4" aria-hidden />
                  Попробовать снова
                </Button>
              </div>
            )}

            {job && job.status === "succeeded" && job.videoUrl && (
              <div className="space-y-4">
                <div className="overflow-hidden rounded-3xl border border-white/10 bg-card backdrop-blur">
                  <video
                    key={job.id}
                    src={job.videoUrl}
                    controls
                    autoPlay
                    muted
                    loop
                    playsInline
                    className="w-full"
                  />
                </div>
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <Badge variant="outline" className="border-white/15 bg-white/5">
                    {job.durationS} с
                  </Badge>
                  <Badge variant="outline" className="border-white/15 bg-white/5">
                    {job.width}×{job.height}
                  </Badge>
                  <Badge variant="outline" className="border-white/15 bg-white/5">
                    <AudioLines className="mr-1 h-3 w-3" aria-hidden /> со звуком
                  </Badge>
                  {job.style && (
                    <Badge variant="outline" className="border-white/15 bg-white/5">
                      стиль: {job.style}
                    </Badge>
                  )}
                  <Badge variant="outline" className="border-white/15 bg-white/5">
                    вотермарка Sora 2.5
                  </Badge>
                </div>
                <div className="flex gap-3">
                  <Button
                    asChild
                    className="flex-1 bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white hover:from-violet-500 hover:to-fuchsia-500"
                  >
                    <a href={job.videoUrl} download={`sora-2.5-${job.id}.mp4`}>
                      <Download className="mr-2 h-4 w-4" aria-hidden />
                      Скачать
                    </a>
                  </Button>
                  <Button
                    onClick={reset}
                    variant="outline"
                    className="border-white/15 bg-white/5 hover:bg-white/10"
                  >
                    <RefreshCw className="mr-2 h-4 w-4" aria-hidden />
                    Ещё видео
                  </Button>
                </div>
                {job.renderMs !== null && (
                  <p className="text-xs text-muted-foreground">
                    Сгенерировано за {Math.round(job.renderMs / 1000)} с ·{" "}
                    <Link href="/" className="underline underline-offset-4 hover:text-foreground">
                      о тарифах квот
                    </Link>
                  </p>
                )}
              </div>
            )}
          </aside>
        </div>
      </main>

      <SiteFooter />
    </div>
  );
}
