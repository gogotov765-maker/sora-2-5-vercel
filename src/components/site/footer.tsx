import Link from "next/link";
import Image from "next/image";

// Подвал: прижат к низу страницы за счёт flex-раскладки корневого layout.
export function SiteFooter() {
  return (
    <footer className="mt-auto border-t border-white/5 bg-[oklch(0.1_0.02_285/0.6)] pb-[env(safe-area-inset-bottom)]">
      <div className="mx-auto flex max-w-6xl flex-col items-center justify-between gap-4 px-4 py-6 sm:flex-row sm:px-6">
        <div className="flex items-center gap-3">
          <Image
            src="/icon.png"
            alt="Иконка Sora 2.5"
            width={64}
            height={64}
            className="h-8 w-8 rounded-lg"
          />
          <div className="text-sm text-muted-foreground">
            <span className="font-display text-sm font-semibold text-foreground">Sora 2.5</span>
            {" "}— генерация ИИ-видео
          </div>
        </div>
        <div className="flex items-center gap-4 text-xs text-muted-foreground">
          <Link href="/generation" className="transition-colors hover:text-foreground">
            Генерация
          </Link>
          <span aria-hidden>·</span>
          <span>sora-2.5.com</span>
          <span aria-hidden>·</span>
          <span>40 квот в день · 00:00 МСК</span>
        </div>
      </div>
    </footer>
  );
}
