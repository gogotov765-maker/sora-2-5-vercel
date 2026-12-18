import type { Metadata, Viewport } from "next";
import { Manrope, Unbounded } from "next/font/google";
import "./globals.css";
import { Toaster } from "@/components/ui/toaster";

const manrope = Manrope({
  variable: "--font-manrope",
  subsets: ["latin", "cyrillic"],
});

const unbounded = Unbounded({
  variable: "--font-unbounded",
  subsets: ["latin", "cyrillic"],
  weight: ["400", "500", "600", "700"],
});

export const metadata: Metadata = {
  title: "Sora 2.5 — генерация ИИ-видео",
  description:
    "sora-2.5.com: генерируйте ИИ-видео по промпту и фото. Модели Sora 2.5 (2.6.0) и Sora 2.5 Demo (2.5.0), 40 квот в день, звук и авто-вотермарка.",
  keywords: ["Sora 2.5", "ИИ видео", "генерация видео", "text-to-video", "image-to-video"],
  openGraph: {
    title: "Sora 2.5 — генерация ИИ-видео",
    description:
      "Генерация ИИ-видео по промпту и фото. 40 квот в день, пополнение в 00:00 МСК.",
    siteName: "sora-2.5.com",
    type: "website",
  },
};

export const viewport: Viewport = {
  themeColor: "#0b0817",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="ru" suppressHydrationWarning>
      <body
        className={`${manrope.variable} ${unbounded.variable} antialiased bg-background text-foreground min-h-screen flex flex-col font-sans`}
      >
        {children}
        <Toaster />
      </body>
    </html>
  );
}
