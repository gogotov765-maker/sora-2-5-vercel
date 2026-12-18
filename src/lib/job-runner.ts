// Vercel-версия воркера: постоянного процесса нет.
//  * jobPublic — публичная форма задачи для клиента;
//  * recoverStaleJobs — задачи, зависшие в queued/rendering дольше 10 минут
//    (например, lambda-рендер был убит), помечаем failed и возвращаем квоты;
//  * triggerRender — HTTP-вызов Python-функции /api/render (после ответа
//    клиенту, через next/server after()).

import { randomInt } from "crypto";

import { db } from "@/lib/db";
import { refund } from "@/lib/quota";

const STALE_AFTER_MS = 10 * 60 * 1000;

/** Публичная форма задачи для клиента. */
export function jobPublic(job: {
  id: string;
  status: string;
  progress: number;
  phase: string;
  error: string | null;
  style: string | null;
  hasImage: boolean;
  modelId: string;
  durationS: number;
  width: number;
  height: number;
  fps: number;
  quotaCost: number;
  renderMs: number | null;
  createdAt: Date;
  videoPath?: string | null;
}) {
  return {
    id: job.id,
    status: job.status,
    progress: job.progress,
    phase: job.phase,
    error: job.error,
    style: job.style,
    hasImage: job.hasImage,
    modelId: job.modelId,
    durationS: job.durationS,
    width: job.width,
    height: job.height,
    fps: job.fps,
    quotaCost: job.quotaCost,
    renderMs: job.renderMs,
    createdAt: job.createdAt,
    // на Vercel videoPath — публичный URL mp4 в Vercel Blob
    videoUrl: job.status === "succeeded" && job.videoPath ? job.videoPath : null,
  };
}

/**
 * Зависшие задачи: queued/rendering старше 10 минут считаем прерванными
 * (lambda перезапустилась / превышен лимит времени) — failed + возврат квот.
 */
export async function recoverStaleJobs(): Promise<void> {
  try {
    const stale = await db.job.findMany({
      where: {
        status: { in: ["queued", "rendering"] },
        updatedAt: { lt: new Date(Date.now() - STALE_AFTER_MS) },
      },
      select: { id: true, quotaCost: true },
    });
    for (const j of stale) {
      await db.job.update({
        where: { id: j.id },
        data: {
          status: "failed",
          phase: "Прервано",
          error: "Генерация была прервана. Квоты возвращены, попробуйте ещё раз.",
        },
      });
      await refund(j.quotaCost);
    }
  } catch (err) {
    console.error("[runner] recoverStaleJobs:", err);
  }
}

/**
 * Запустить рендер на Python-функции /api/render (тот же деплоймент).
 * Вызывается из after(): ответ клиенту уже ушёл, рендер идёт в фоне.
 */
export async function triggerRender(job: {
  id: string;
  prompt: string;
  seed: number;
  width: number;
  height: number;
  fps: number;
  durationS: number;
  bitrate: number;
  quotaCost: number;
  imagePath?: string | null;
}): Promise<void> {
  // Продакшен-домен проекта не закрыт Deployment Protection (в отличие от
  // адреса конкретного деплоя), поэтому внутренний вызов идёт через него.
  const host =
    process.env.VERCEL_ENV === "production" && process.env.VERCEL_PROJECT_PRODUCTION_URL
      ? process.env.VERCEL_PROJECT_PRODUCTION_URL
      : process.env.VERCEL_URL;
  const base = host ? `https://${host}` : "";
  const secret = process.env.RENDER_SECRET ?? "";

  if (!base || !secret) {
    await failJob(
      job.id,
      job.quotaCost,
      "Рендерер не настроен: VERCEL_URL/RENDER_SECRET не заданы"
    );
    return;
  }

  try {
    const res = await fetch(`${base}/api/render`, {
      method: "POST",
      headers: {
        "content-type": "application/json",
        "x-render-secret": secret,
      },
      body: JSON.stringify({
        jobId: job.id,
        prompt: job.prompt,
        seed: job.seed,
        width: job.width,
        height: job.height,
        fps: job.fps,
        duration: job.durationS,
        bitrate: job.bitrate,
        quotaCost: job.quotaCost,
        imageUrl: job.imagePath ?? null,
      }),
    });
    if (!res.ok) {
      const body = (await res.json().catch(() => null)) as
        | { error?: string }
        | null;
      await failJob(
        job.id,
        job.quotaCost,
        body?.error ?? `Рендерер ответил ошибкой ${res.status}`
      );
    }
    // ok: статус задачи уже обновил сам рендерер
  } catch (err) {
    await failJob(
      job.id,
      job.quotaCost,
      err instanceof Error ? `Не удалось запустить рендер: ${err.message}` : "Не удалось запустить рендер"
    );
  }
}

async function failJob(jobId: string, quotaCost: number, error: string): Promise<void> {
  try {
    const job = await db.job.findUnique({
      where: { id: jobId },
      select: { status: true },
    });
    if (job && (job.status === "queued" || job.status === "rendering")) {
      await db.job.update({
        where: { id: jobId },
        data: { status: "failed", phase: "Ошибка", progress: 0, error },
      });
      await refund(quotaCost);
    }
  } catch (err) {
    console.error("[runner] failJob:", err);
  }
}

/** Случайный seed для детерминированного рендера. */
export function newSeed(): number {
  return randomInt(1, 2 ** 31 - 1);
}
