"use client";

// Шапка сайта: логотип Sora 2.5, навигация и живой счётчик квот.

import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import Image from "next/image";
import { Sparkles } from "lucide-react";
import { DAILY_QUOTA } from "@/lib/models";

type Quota = { remaining: number; total: number; resetAt: string };

export function SiteHeader() {
  const [quota, setQuota] = useState<Quota | null>(null);

  const refresh = useCallback(async () => {
    try {
      const res = await fetch("/api/quota", { cache: "no-store" });
      if (res.ok) setQuota(await res.json());
    } catch {
      /* сеть моргнула — покажем прошлые данные */
    }
  }, []);

  useEffect(() => {
    const t = setTimeout(() => void refresh(), 0);
    const onChange = () => void refresh();
    window.addEventListener("quota:changed", onChange);
    return () => {
      clearTimeout(t);
      window.removeEventListener("quota:changed", onChange);
    };
  }, [refresh]);

  const empty = quota !== null && quota.remaining <= 0;

  return (
    <header className="sticky top-0 z-40 border-b border-white/5 bg-[oklch(0.12_0.024_285/0.75)] backdrop-blur-md">
      <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
        <Link href="/" className="flex items-center gap-3" aria-label="Sora 2.5 — на главную">
          <Image
            src="/logo.png"
            alt="Логотип Sora 2.5"
            width={148}
            height={111}
            className="h-9 w-auto"
            priority
          />
        </Link>
        <nav className="flex items-center gap-3 sm:gap-5" aria-label="Основная навигация">
          <Link
            href="/"
            className="hidden text-sm text-muted-foreground transition-colors hover:text-foreground sm:block"
          >
            Главная
          </Link>
          <Link
            href="/generation"
            className="text-sm font-medium text-muted-foreground transition-colors hover:text-foreground"
          >
            Генерация
          </Link>
          <span
            aria-live="polite"
            className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1.5 text-xs font-semibold tabular-nums ${
              empty
                ? "border-destructive/40 bg-destructive/10 text-destructive"
                : "border-primary/30 bg-primary/10 text-primary"
            }`}
            title="Квоты пополняются каждый день в 00:00 МСК"
          >
            <Sparkles className="h-3.5 w-3.5" aria-hidden />
            {quota ? `${quota.remaining}/${quota.total}` : `–/${DAILY_QUOTA}`}
            <span className="hidden font-normal text-muted-foreground sm:inline">квот</span>
          </span>
        </nav>
      </div>
    </header>
  );
}
