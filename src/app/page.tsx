import Link from "next/link";
import Image from "next/image";
import {
  ArrowRight,
  AudioLines,
  Clapperboard,
  ImagePlus,
  ListChecks,
  PenLine,
  Sparkles,
  Timer,
} from "lucide-react";
import { SiteHeader } from "@/components/site/header";
import { SiteFooter } from "@/components/site/footer";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import {
  DAILY_QUOTA,
  MODELS,
  QUOTA_TABLE,
  formatRenderEstimate,
  pluralQuota,
} from "@/lib/models";
import { getQuota } from "@/lib/quota";

export const dynamic = "force-dynamic";

const STEPS = [
  {
    icon: PenLine,
    title: "1. Опишите видео",
    text: "Промпт — это сцена, стиль и настроение: «ночной неоновый город», «океан на рассвете», «космос с туманностью».",
  },
  {
    icon: ImagePlus,
    title: "2. Добавьте фото и модель",
    text: "Загрузите фото, и модель оживит его (Image-to-Video). Выберите модель — по умолчанию ставится Sora 2.5 (2.6.0).",
  },
  {
    icon: Clapperboard,
    title: "3. Получите видео",
    text: "Видео со звуком и автоматически наложенной вотермаркой Sora 2.5. Длительность и качество зависят от модели.",
  },
];

export default async function Home() {
  const quota = await getQuota();
  const flagship = MODELS["sora-2.5-2.6.0"];
  const demo = MODELS["sora-2.5-demo-2.5.0"];

  return (
    <div className="flex min-h-screen flex-col">
      <SiteHeader />

      <main className="flex-1">
        {/* ------------------------------------------------ hero */}
        <section className="relative flex min-h-[88svh] items-center overflow-hidden">
          <Image
            src="/background.jpeg"
            alt="Ночной звёздный пейзаж: светящаяся планета над городом"
            fill
            priority
            sizes="100vw"
            className="object-cover object-[center_32%]"
          />
          <div className="absolute inset-0 bg-gradient-to-b from-[oklch(0.12_0.024_285/0.55)] via-[oklch(0.12_0.024_285/0.35)] to-background" />
          <div className="absolute inset-0 bg-gradient-to-r from-[oklch(0.12_0.024_285/0.85)] via-[oklch(0.12_0.024_285/0.45)] to-transparent" />
          <div className="relative mx-auto w-full max-w-6xl px-4 py-24 sm:px-6">
            <div className="max-w-2xl">
              <Badge
                variant="outline"
                className="border-primary/40 bg-primary/10 text-primary backdrop-blur"
              >
                <Sparkles className="h-3.5 w-3.5" aria-hidden />
                sora-2.5.com
              </Badge>
              <h1 className="font-display mt-6 text-5xl font-bold leading-[1.05] tracking-tight sm:text-6xl md:text-7xl">
                Sora&nbsp;2.5
              </h1>
              <p className="mt-5 max-w-xl text-lg text-muted-foreground sm:text-xl">
                Генерация ИИ-видео по промпту и фото. Напишите описание, добавьте
                кадр — и получите видео со звуком и фирменной вотермаркой.
              </p>

              <div className="mt-6 inline-flex items-center gap-2 rounded-full border border-white/10 bg-white/5 px-4 py-2 text-sm backdrop-blur">
                <Sparkles className="h-4 w-4 text-primary" aria-hidden />
                <span>
                  Доступно квот сегодня:{" "}
                  <span className="font-semibold tabular-nums text-foreground">
                    {quota.remaining}/{quota.total}
                  </span>
                </span>
                <span className="hidden text-muted-foreground sm:inline">
                  · пополнение каждый день в 00:00 МСК
                </span>
              </div>

              <div className="mt-8 flex flex-wrap items-center gap-4">
                <Button
                  asChild
                  size="lg"
                  className="glow-violet h-14 rounded-2xl bg-gradient-to-r from-violet-600 to-fuchsia-600 px-8 text-base font-semibold text-white hover:from-violet-500 hover:to-fuchsia-500"
                >
                  <Link href="/generation">
                    Начать генерацию
                    <ArrowRight className="ml-2 h-5 w-5" aria-hidden />
                  </Link>
                </Button>
                <a
                  href="#tarify"
                  className="text-sm font-medium text-muted-foreground underline-offset-4 transition-colors hover:text-foreground hover:underline"
                >
                  Сколько тратится квот?
                </a>
              </div>

              <ul className="mt-8 flex flex-wrap gap-x-6 gap-y-2 text-sm text-muted-foreground">
                <li className="flex items-center gap-2">
                  <AudioLines className="h-4 w-4 text-primary" aria-hidden /> Со звуком
                </li>
                <li className="flex items-center gap-2">
                  <Clapperboard className="h-4 w-4 text-primary" aria-hidden /> До 1080p · 10 секунд
                </li>
                <li className="flex items-center gap-2">
                  <Timer className="h-4 w-4 text-primary" aria-hidden /> 40 квот в день
                </li>
              </ul>
            </div>
          </div>
        </section>

        {/* -------------------------------------------- как это работает */}
        <section className="mx-auto max-w-6xl px-4 py-20 sm:px-6">
          <h2 className="font-display text-2xl font-semibold sm:text-3xl">
            Как это работает
          </h2>
          <div className="mt-8 grid gap-4 md:grid-cols-3">
            {STEPS.map((step) => (
              <div
                key={step.title}
                className="rounded-2xl border border-white/10 bg-card p-6 backdrop-blur"
              >
                <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-primary/15 text-primary">
                  <step.icon className="h-5 w-5" aria-hidden />
                </div>
                <h3 className="mt-4 font-semibold">{step.title}</h3>
                <p className="mt-2 text-sm leading-relaxed text-muted-foreground">
                  {step.text}
                </p>
              </div>
            ))}
          </div>
        </section>

        {/* --------------------------------------------------- модели */}
        <section className="mx-auto max-w-6xl px-4 pb-20 sm:px-6">
          <h2 className="font-display text-2xl font-semibold sm:text-3xl">Модели</h2>
          <p className="mt-3 max-w-2xl text-muted-foreground">
            Сколько будет длиться генерация, сколько секунд будет видео и качество
            в пикселях — зависит от выбранной модели.
          </p>
          <div className="mt-8 grid gap-4 md:grid-cols-2">
            {[flagship, demo].map((m) => (
              <div
                key={m.id}
                className="relative overflow-hidden rounded-2xl border border-white/10 bg-card p-6 backdrop-blur"
              >
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <h3 className="font-display text-lg font-semibold">
                      {m.name}{" "}
                      <span className="text-muted-foreground">({m.version})</span>
                    </h3>
                    <p className="mt-1 text-sm text-muted-foreground">{m.tagline}</p>
                  </div>
                  <Badge
                    className={
                      m.id === flagship.id
                        ? "bg-gradient-to-r from-violet-600 to-fuchsia-600 text-white"
                        : "bg-secondary text-secondary-foreground"
                    }
                  >
                    {m.badge}
                  </Badge>
                </div>
                <ul className="mt-5 grid grid-cols-2 gap-2 text-sm">
                  {m.features.map((f) => (
                    <li key={f} className="flex items-center gap-2 text-muted-foreground">
                      <ListChecks className="h-4 w-4 shrink-0 text-primary" aria-hidden />
                      {f}
                    </li>
                  ))}
                </ul>
                <div className="mt-5 flex items-center justify-between border-t border-white/10 pt-4">
                  <span className="text-sm text-muted-foreground">
                    Стоимость генерации
                  </span>
                  <span className="rounded-full border border-primary/30 bg-primary/10 px-3 py-1 text-sm font-semibold text-primary tabular-nums">
                    {m.quotaCost} {pluralQuota(m.quotaCost)}
                  </span>
                </div>
              </div>
            ))}
          </div>
        </section>

        {/* --------------------------------------------------- тарифы */}
        <section id="tarify" className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
          <h2 className="font-display text-2xl font-semibold sm:text-3xl">
            Тарифы квот
          </h2>
          <p className="mt-3 max-w-2xl text-muted-foreground">
            Квоты списываются в зависимости от секунд и качества видео. Параметры
            выбирает модель, таблица показывает логику тарифов целиком.
          </p>
          <div className="mt-8 overflow-hidden rounded-2xl border border-white/10 bg-card backdrop-blur">
            <Table>
              <TableHeader>
                <TableRow className="border-white/10 hover:bg-transparent">
                  <TableHead className="text-muted-foreground">Качество</TableHead>
                  <TableHead className="text-center text-muted-foreground">5 сек</TableHead>
                  <TableHead className="text-center text-muted-foreground">10 сек</TableHead>
                  <TableHead className="text-center text-muted-foreground">15 сек</TableHead>
                </TableRow>
              </TableHeader>
              <TableBody>
                {QUOTA_TABLE.map((row) => (
                  <TableRow key={row.quality} className="border-white/5">
                    <TableCell className="font-medium">{row.quality}</TableCell>
                    {Object.values(row.costs).map((cost, idx) => (
                      <TableCell key={idx} className="text-center tabular-nums">
                        {cost}
                      </TableCell>
                    ))}
                  </TableRow>
                ))}
              </TableBody>
            </Table>
          </div>
          <div className="mt-4 grid gap-3 text-sm text-muted-foreground md:grid-cols-2">
            <p>
              <span className="font-medium text-foreground">Sora 2.5 Demo (2.5.0)</span>{" "}
              — 5 сек в 720p: <span className="text-primary">2 квоты</span>.
            </p>
            <p>
              <span className="font-medium text-foreground">Sora 2.5 (2.6.0)</span> —
              10 сек в 1080p: <span className="text-primary">6 квот</span>.
            </p>
          </div>
          <p className="mt-4 rounded-xl border border-primary/25 bg-primary/5 p-4 text-sm">
            На сайте всего <span className="font-semibold text-foreground">{DAILY_QUOTA} квот</span>.
            Если они кончаются — видео сделать больше нельзя до пополнения: каждый день
            в 00:00 МСК счётчик снова становится {DAILY_QUOTA}.
          </p>
        </section>

        {/* ----------------------------------------------------- CTA */}
        <section className="mx-auto max-w-6xl px-4 pb-24 sm:px-6">
          <div className="glow-violet relative overflow-hidden rounded-3xl border border-primary/25 bg-gradient-to-r from-violet-700/40 to-fuchsia-700/30 p-8 text-center backdrop-blur sm:p-12">
            <h2 className="font-display text-2xl font-semibold sm:text-3xl">
              Создайте первое видео
            </h2>
            <p className="mx-auto mt-3 max-w-xl text-muted-foreground">
              Промпт, фото по желанию, модель — и стрелка. Генерация
              {flagship && ` до ${flagship.seconds} секунд в ${flagship.quality}`} занимает
              {` ${formatRenderEstimate(flagship).replace("≈ ", "")}`}.
            </p>
            <Button
              asChild
              size="lg"
              className="mt-7 h-13 rounded-2xl bg-gradient-to-r from-violet-600 to-fuchsia-600 px-8 text-base font-semibold text-white hover:from-violet-500 hover:to-fuchsia-500"
            >
              <Link href="/generation">
                Начать генерацию
                <ArrowRight className="ml-2 h-5 w-5" aria-hidden />
              </Link>
            </Button>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
