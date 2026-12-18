// POST /api/generate — создание задачи генерации видео (Vercel-версия).
// multipart/form-data: prompt (string), model (string), image (File, необязательно).
//  * списывает квоты (40/день, пополнение в 00:00 МСК);
//  * фото (если есть) загружает в Vercel Blob и передаёт ссылку рендереру;
//  * после ответа клиенту (after()) вызывает Python-функцию /api/render.
//
// Лимит тела запроса на Vercel — 4.5 МБ, поэтому фото ограничено 4 МБ.

import { after } from "next/server";
import { NextResponse } from "next/server";
import { put } from "@vercel/blob";
import { db } from "@/lib/db";
import { DAILY_QUOTA, MODELS, isModelId } from "@/lib/models";
import { trySpend, refund } from "@/lib/quota";
import { newSeed, recoverStaleJobs, triggerRender } from "@/lib/job-runner";

const MAX_IMAGE_BYTES = 4 * 1024 * 1024; // см. лимит тела запроса Vercel 4.5 МБ
const IMAGE_TTL_DAYS = 2; // фото нужно только на время рендера

export const runtime = "nodejs";
export const dynamic = "force-dynamic";
// after() ждёт завершения fetch к /api/render — лимит функции должен это покрывать
export const maxDuration = 300;

/** Определить формат изображения по сигнатуре файла (а не по заголовку). */
function sniffImageExt(b: Buffer): "jpg" | "png" | "webp" | null {
  if (b.length >= 3 && b[0] === 0xff && b[1] === 0xd8 && b[2] === 0xff) return "jpg";
  if (
    b.length >= 8 &&
    b[0] === 0x89 && b[1] === 0x50 && b[2] === 0x4e && b[3] === 0x47 &&
    b[4] === 0x0d && b[5] === 0x0a && b[6] === 0x1a && b[7] === 0x0a
  ) {
    return "png";
  }
  if (
    b.length >= 12 &&
    b.toString("latin1", 0, 4) === "RIFF" &&
    b.toString("latin1", 8, 12) === "WEBP"
  ) {
    return "webp";
  }
  return null;
}

export async function POST(req: Request) {
  await recoverStaleJobs();

  let form: FormData;
  try {
    form = await req.formData();
  } catch {
    return NextResponse.json(
      { error: "Ожидается multipart/form-data" },
      { status: 400 }
    );
  }

  const prompt = String(form.get("prompt") ?? "").trim();
  const modelId = String(form.get("model") ?? "");
  const image = form.get("image");

  if (!isModelId(modelId)) {
    return NextResponse.json(
      { error: "Неизвестная модель. Доступны: Sora 2.5 (2.6.0), Sora 2.5 Demo (2.5.0)" },
      { status: 400 }
    );
  }
  const model = MODELS[modelId];

  if (prompt.length < 3) {
    return NextResponse.json(
      { error: "Опишите видео в промпте — минимум 3 символа" },
      { status: 400 }
    );
  }
  if (prompt.length > 900) {
    return NextResponse.json(
      { error: "Промпт слишком длинный — максимум 900 символов" },
      { status: 400 }
    );
  }

  let imageData: { ext: string; bytes: Buffer } | null = null;
  if (image && image instanceof File && image.size > 0) {
    if (image.size > MAX_IMAGE_BYTES) {
      return NextResponse.json(
        { error: "Фото слишком большое — максимум 4 МБ" },
        { status: 400 }
      );
    }
    const bytes = Buffer.from(await image.arrayBuffer());
    const ext = sniffImageExt(bytes);
    if (!ext) {
      return NextResponse.json(
        { error: "Фото должно быть JPEG, PNG или WebP" },
        { status: 400 }
      );
    }
    imageData = { ext, bytes };
  }

  // квоты: если не хватает — видео сделать нельзя
  const spent = await trySpend(model.quotaCost);
  if (!spent) {
    const quota = await db.quotaState.findUnique({ where: { id: 1 } });
    return NextResponse.json(
      {
        error:
          "Квоты на сегодня закончились. Новые 40 квот придут в 00:00 МСК.",
        code: "quota_exhausted",
        remaining: quota?.remaining ?? 0,
        total: DAILY_QUOTA,
      },
      { status: 402 }
    );
  }

  // фото — в Vercel Blob (по ссылке его заберёт Python-рендерер)
  let imageUrl: string | null = null;
  if (imageData) {
    try {
      const blob = await put(`inputs/${Date.now()}_${Math.random().toString(36).slice(2, 8)}.${imageData.ext}`, imageData.bytes, {
        access: "public",
        addRandomSuffix: false,
        contentType: `image/${imageData.ext === "jpg" ? "jpeg" : imageData.ext}`,
        ttlDays: IMAGE_TTL_DAYS,
      });
      imageUrl = blob.url;
    } catch (err) {
      await refund(model.quotaCost);
      console.error("[generate] blob upload failed:", err);
      return NextResponse.json(
        { error: "Не удалось загрузить фото в хранилище. Проверьте подключение Blob." },
        { status: 500 }
      );
    }
  }

  let job;
  try {
    job = await db.job.create({
      data: {
        prompt,
        modelId,
        status: "queued",
        phase: "В очереди",
        seed: newSeed(),
        durationS: model.seconds,
        width: model.width,
        height: model.height,
        fps: model.fps,
        quotaCost: model.quotaCost,
        ...(imageUrl
          ? { imagePath: imageUrl, hasImage: true }
          : {}),
      },
    });
  } catch (err) {
    // задачу создать не удалось — возвращаем квоты (фото само удалится через TTL)
    await refund(model.quotaCost).catch(() => {});
    console.error("[generate] job create failed:", err);
    return NextResponse.json(
      { error: "Не удалось создать задачу. Попробуйте ещё раз." },
      { status: 500 }
    );
  }

  // Рендер запускается после отправки ответа клиенту; Python-функция
  // /api/render сама обновит статус задачи (succeeded/failed) и вернёт
  // квоты при ошибке. Здесь только страхуемся на случай недостижимости.
  after(async () => {
    await triggerRender({
      id: job.id,
      prompt: job.prompt,
      seed: job.seed,
      width: job.width,
      height: job.height,
      fps: job.fps,
      durationS: job.durationS,
      bitrate: model.bitrateKbps,
      quotaCost: job.quotaCost,
      imagePath: imageUrl,
    });
  });

  const quota = await db.quotaState.findUnique({ where: { id: 1 } });
  return NextResponse.json(
    {
      job: {
        id: job.id,
        status: job.status,
        progress: job.progress,
        phase: job.phase,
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
        videoUrl: null,
      },
      remaining: quota?.remaining ?? 0,
      total: DAILY_QUOTA,
    },
    { status: 201 }
  );
}
