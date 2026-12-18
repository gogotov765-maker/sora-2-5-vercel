// Каталог моделей и тарифы квот сайта sora-2.5.com.
// Параметры генерации (длительность, качество, время рендера) зависят от модели.

export type ModelId = "sora-2.5-2.6.0" | "sora-2.5-demo-2.5.0";

export interface ModelSpec {
  id: ModelId;
  name: string;
  version: string;
  fullName: string;
  tagline: string;
  badge: string;
  seconds: number;
  quality: "720p" | "1080p";
  width: number;
  height: number;
  fps: number;
  bitrateKbps: number;
  quotaCost: number;
  estRenderMinSec: number;
  estRenderMaxSec: number;
  features: string[];
}

export const MODELS: Record<ModelId, ModelSpec> = {
  "sora-2.5-2.6.0": {
    id: "sora-2.5-2.6.0",
    name: "Sora 2.5",
    version: "2.6.0",
    fullName: "Sora 2.5 (2.6.0)",
    tagline: "Флагман: Full HD картинка, плавная камера и детализированные сцены",
    badge: "Флагман",
    seconds: 10,
    quality: "1080p",
    width: 1920,
    height: 1080,
    fps: 24,
    bitrateKbps: 12000,
    quotaCost: 6,
    estRenderMinSec: 45,
    estRenderMaxSec: 90,
    features: ["1080p · Full HD", "10 секунд видео", "Со звуком", "Генерация ≈ 1–1.5 мин"],
  },
  "sora-2.5-demo-2.5.0": {
    id: "sora-2.5-demo-2.5.0",
    name: "Sora 2.5 Demo",
    version: "2.5.0",
    fullName: "Sora 2.5 Demo (2.5.0)",
    tagline: "Демо: HD-качество и быстрая генерация для проб и экспериментов",
    badge: "Демо",
    seconds: 5,
    quality: "720p",
    width: 1280,
    height: 720,
    fps: 24,
    bitrateKbps: 6000,
    quotaCost: 2,
    estRenderMinSec: 12,
    estRenderMaxSec: 30,
    features: ["720p · HD", "5 секунд видео", "Со звуком", "Генерация ≈ 15–30 с"],
  },
};

export const MODEL_IDS: ModelId[] = ["sora-2.5-2.6.0", "sora-2.5-demo-2.5.0"];

// По умолчанию выбрана флагманская Sora 2.5 (2.6.0)
export const DEFAULT_MODEL_ID: ModelId = "sora-2.5-2.6.0";

export const DAILY_QUOTA = 40;

// Тарифы квот: сколько списывается в зависимости от секунд и качества видео
export const QUOTA_TABLE: {
  quality: string;
  costs: Record<number, number>;
}[] = [
  { quality: "720p HD", costs: { 5: 2, 10: 4, 15: 6 } },
  { quality: "1080p Full HD", costs: { 5: 3, 10: 6, 15: 9 } },
  { quality: "4K Ultra HD", costs: { 5: 8, 10: 16, 15: 24 } },
];

// Подписи визуальных стилей, которые движок определяет по промпту
export const STYLE_LABELS: Record<string, string> = {
  ocean_waves: "Океан",
  fire: "Огонь",
  space: "Космос",
  retro_city: "Неон-город",
  forest: "Лес",
  aurora: "Сияние",
  snow: "Снег",
  abstract: "Абстракция",
};

export function isModelId(value: string): value is ModelId {
  return value === "sora-2.5-2.6.0" || value === "sora-2.5-demo-2.5.0";
}

/** Русское склонение: 1 квота, 2 квоты, 6 квот. */
export function pluralQuota(n: number): string {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return "квота";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "квоты";
  return "квот";
}

export function formatRenderEstimate(model: ModelSpec): string {
  if (model.estRenderMaxSec < 60) {
    return `≈ ${model.estRenderMinSec}–${model.estRenderMaxSec} с`;
  }
  const minMin = Math.round((model.estRenderMinSec / 60) * 10) / 10;
  const maxMin = Math.round((model.estRenderMaxSec / 60) * 10) / 10;
  return `≈ ${String(minMin).replace(".", ",")}–${String(maxMin).replace(".", ",")} мин`;
}
