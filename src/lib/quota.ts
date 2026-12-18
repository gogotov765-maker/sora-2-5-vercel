// Глобальные квоты сайта: 40 в день, пополнение каждый день в 00:00 МСК.
// Сброс ленивый: при первом обращении после полуночи счётчик обновляется.

import { db } from "@/lib/db";
import { DAILY_QUOTA } from "@/lib/models";

const TZ = "Europe/Moscow";

/** Текущий день в Europe/Moscow, формат "2026-11-29". */
export function currentDayKey(): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
}

/** Момент следующего пополнения (00:00 МСК) в ISO. */
export function nextResetISO(): string {
  // Москва — фиксированный UTC+3, летнего времени нет
  const today = currentDayKey();
  const nextMidnight = new Date(`${today}T00:00:00+03:00`);
  const tomorrow = new Date(nextMidnight.getTime() + 24 * 3600 * 1000);
  return tomorrow.toISOString();
}

/** Прочитать счётчик, лениво пополнив квоты при смене суток. */
export async function getQuota(): Promise<{
  remaining: number;
  total: number;
  resetAt: string;
}> {
  const today = currentDayKey();
  const row = await db.quotaState.upsert({
    where: { id: 1 },
    create: { id: 1, remaining: DAILY_QUOTA, dayKey: today },
    update: {},
  });
  if (row.dayKey !== today) {
    // наступили новые сутки — пополняем до полного лимита
    const fresh = await db.quotaState.update({
      where: { id: 1 },
      data: { remaining: DAILY_QUOTA, dayKey: today },
    });
    return { remaining: fresh.remaining, total: DAILY_QUOTA, resetAt: nextResetISO() };
  }
  return { remaining: row.remaining, total: DAILY_QUOTA, resetAt: nextResetISO() };
}

/**
 * Атомарно списать cost квот. false — квот не хватает (нельзя сгенерировать видео).
 */
export async function trySpend(cost: number): Promise<boolean> {
  const today = currentDayKey();
  await db.quotaState.upsert({
    where: { id: 1 },
    create: { id: 1, remaining: DAILY_QUOTA, dayKey: today },
    update: {},
  });
  const res = await db.quotaState.updateMany({
    where: { id: 1, dayKey: today, remaining: { gte: cost } },
    data: { remaining: { decrement: cost } },
  });
  return res.count === 1;
}

/** Вернуть квоты (например, при ошибке генерации), не превышая дневной лимит. */
export async function refund(cost: number): Promise<void> {
  const safe = Math.max(0, Math.floor(Number(cost) || 0));
  if (safe === 0) return;
  // Postgres: LEAST вместо MIN, имя таблицы в кавычках (регистрозависимое)
  await db.$executeRawUnsafe(
    `UPDATE "QuotaState" SET remaining = LEAST(${DAILY_QUOTA}, remaining + ${safe}) WHERE id = 1`
  );
}
