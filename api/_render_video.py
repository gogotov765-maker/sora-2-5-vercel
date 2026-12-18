"""CLI-рендерер видео Sora 2.5 для сайта sora-2.5.com.

Портирован из движка API-сервиса: процедурная генерация кадров
(domain-warp флоу-поле + оверлеи стиля + камера + постобработка),
саундтрек из track_audio.py, Image-To-Video по фото.

Отличия от API-версии:
  * текстовая вотермарка "SORA 2.5" заменена на наложение watermark.png
    (прозрачный баннер с маскотом и логотипом) в правом нижнем углу
    с мягким появлением и «дыханием» прозрачности;
  * запуск из командной строки: параметры передаёт Node.js воркер;
  * протокол stdout для воркера:  STYLE:<стиль>  и  PROGRESS:<0-100>.

Пример:
    python3 python/render_video.py --prompt "ночной город в неоне" \
        --width 1280 --height 720 --fps 24 --duration 5 \
        --bitrate 6000 --seed 42 --watermark python/assets/watermark.png \
        --out /tmp/out.mp4
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import numpy as np
from PIL import Image

from _track_audio import write_soundtrack


# ---------------------------------------------------------------- стили


STYLES = (
    "ocean_waves",
    "fire",
    "space",
    "retro_city",
    "forest",
    "aurora",
    "snow",
    "abstract",
)

# Ключевые слова (подстроки, lowercase) для auto-определения стиля.
# Порядок важен: от более специфичных стилей к общим
# (например, "synthwave" должен попадать в retro_city, а не в ocean_waves).
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "aurora": (
        "сиян", "аврора", "полярн", "aurora", "borealis", "northern lights",
    ),
    "retro_city": (
        "город", "улиц", "кибер", "неон", "мегаполис", "метро", "ночной",
        "city", "cyber", "neon", "street", "tokyo", "tokio", "synthwave",
        "vaporwave", "retro", "downtown",
    ),
    "fire": (
        "огон", "плам", "пожар", "лав", "вулкан", "искр", "костер", "костёр",
        "fire", "flame", "lava", "volcan", "ember", "burn", "bonfire",
    ),
    "space": (
        "космос", "космич", "звезд", "звёзд", "галакт", "туманност", "планет",
        "луна", "орбит", "метеор", "space", "star", "galax", "nebula",
        "planet", "moon", "orbit", "cosmos", "comet",
    ),
    "snow": (
        "снег", "снеж", "зим", "мороз", "лед", "льд", "вьюг", "snow",
        "winter", "ice", "frost", "blizzard", "arctic", "арктик",
    ),
    "forest": (
        "лес", "джунгл", "тайг", "дерев", "полян", "рощ", "forest", "jungle",
        "tree", "woods", "туман", "fog", "mist", "grove",
    ),
    "ocean_waves": (
        "океан", "мор", "волн", "вод", "прибой", "шторм", "пляж", "бухт",
        "ocean", "sea", "wave", "water", "surf", "storm", "beach", "bay",
    ),
}

# Палитры: стопы (0..1) → hex-цвет. Индексирует значение поля от -1 до 1.
_PALETTES: dict[str, tuple[tuple[float, str], ...]] = {
    "ocean_waves": (
        (0.00, "#01030d"), (0.35, "#062a55"), (0.60, "#1268b0"),
        (0.85, "#3fa8dd"), (1.00, "#eaf7ff"),
    ),
    "fire": (
        (0.00, "#0a0000"), (0.30, "#4a0d00"), (0.55, "#a81c00"),
        (0.78, "#f36a0c"), (0.92, "#ffc93c"), (1.00, "#fff6c8"),
    ),
    "space": (
        (0.00, "#010109"), (0.30, "#130a3e"), (0.55, "#3c1a78"),
        (0.80, "#8d54c8"), (1.00, "#f2e9ff"),
    ),
    "forest": (
        (0.00, "#020c06"), (0.30, "#0c3a1c"), (0.60, "#1e7a3c"),
        (0.85, "#5fae68"), (1.00, "#dcf7c9"),
    ),
    "aurora": (
        (0.00, "#020616"), (0.45, "#07254a"), (0.75, "#0f4d6e"),
        (0.90, "#2fd39a"), (1.00, "#b9f7ff"),
    ),
    "snow": (
        (0.00, "#0a1622"), (0.35, "#234a63"), (0.65, "#6e9db8"),
        (0.90, "#cfe6f2"), (1.00, "#ffffff"),
    ),
    "retro_city": (
        (0.00, "#0b0111"), (0.40, "#35085e"), (0.70, "#8c1886"),
        (0.90, "#e83e7c"), (1.00, "#ffd166"),
    ),
    "abstract": (
        (0.00, "#0a0220"), (0.30, "#3b0a70"), (0.55, "#8b2fc9"),
        (0.80, "#ff4fd8"), (1.00, "#ffd166"),
    ),
}

# Направление «прокрутки» поля (эффект движения среды) и скорость варпа.
_STYLE_MOTION: dict[str, tuple[float, float]] = {
    "ocean_waves": (0.030, -0.020),
    "fire": (0.010, -0.110),   # пламя уходит вверх
    "space": (0.000, 0.000),
    "retro_city": (0.000, 0.000),
    "forest": (0.025, -0.008),
    "aurora": (0.000, 0.000),
    "snow": (0.000, 0.000),
    "abstract": (0.050, -0.030),
}

# Сеточный варп фото в Image-To-Video: (амплитуда_x_px, амплитуда_y_px, скорость).
# Задаёт характер «оживления»: волны на воде, жар над пламенем, дрейф в космосе.
_IMAGE_WARP: dict[str, tuple[float, float, float]] = {
    "ocean_waves": (7.0, 4.0, 1.00),
    "fire": (4.0, 6.0, 2.10),
    "space": (2.0, 2.0, 0.50),
    "retro_city": (3.0, 2.0, 0.80),
    "forest": (3.0, 3.0, 0.70),
    "aurora": (3.0, 4.0, 0.90),
    "snow": (2.0, 3.0, 0.60),
    "abstract": (6.0, 6.0, 1.20),
}


def match_style(prompt: str) -> str | None:
    """Найти стиль по ключевым словам промпта. None — если совпадений нет."""
    p = prompt.lower()
    for style, words in _KEYWORDS.items():
        if any(w in p for w in words):
            return style
    return None


def detect_style(prompt: str) -> str:
    """Определить стиль по промпту; без совпадений — abstract."""
    return match_style(prompt) or "abstract"


def _build_lut(palette) -> np.ndarray:
    """Таблица соответствия индекс 0..255 → RGB."""
    stops = np.array([s for s, _ in palette], dtype=np.float32)
    colors = np.array(
        [[int(c[i : i + 2], 16) for i in (1, 3, 5)] for _, c in palette],
        dtype=np.float32,
    )
    xs = np.linspace(0.0, 1.0, 256, dtype=np.float32)
    lut = np.stack(
        [np.interp(xs, stops, colors[:, ch]) for ch in range(3)], axis=1
    )
    return np.clip(lut, 0, 255).astype(np.uint8)


def _smoothstep01(x: np.ndarray | float) -> np.ndarray | float:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


# ---------------------------------------------------------------- вотермарка


class WatermarkLayer:
    """Наложение watermark.png в правом нижнем углу кадра.

    Баннер кадрируется по непрозрачной области, масштабируется под
    ~26% ширины кадра, появляется за 0.6 с и дальше «дышит» прозрачностью.
    """

    def __init__(self, png_path: str, frame_w: int, frame_h: int) -> None:
        src = Image.open(png_path).convert("RGBA")
        arr = np.asarray(src)
        alpha = arr[:, :, 3]
        ys, xs = np.where(alpha > 8)
        if len(xs) == 0:
            raise RuntimeError("watermark.png полностью прозрачен")
        pad = 6
        x0 = max(0, int(xs.min()) - pad)
        x1 = min(src.width, int(xs.max()) + 1 + pad)
        y0 = max(0, int(ys.min()) - pad)
        y1 = min(src.height, int(ys.max()) + 1 + pad)
        crop = src.crop((x0, y0, x1, y1))

        target_w = max(64, int(round(frame_w * 0.26)))
        target_h = max(24, int(round(target_w * crop.height / crop.width)))
        crop = crop.resize((target_w, target_h), Image.LANCZOS)

        wm = np.asarray(crop).astype(np.float32)
        self.rgb = wm[:, :, :3]
        self.alpha = (wm[:, :, 3:4] / 255.0).astype(np.float32)
        self.h, self.w = target_h, target_w
        # отступы: ~2.6% ширины справа, ~4.2% высоты снизу
        self.x0 = max(0, frame_w - self.w - int(round(frame_w * 0.026)))
        self.y0 = max(0, frame_h - self.h - int(round(frame_h * 0.042)))
        self.x1 = self.x0 + self.w
        self.y1 = self.y0 + self.h

    def apply(self, frame: np.ndarray, t: float) -> np.ndarray:
        """Внести баннер в кадр (inplace) и вернуть его же."""
        fade_in = float(np.clip(t / 0.6, 0.0, 1.0))
        pulse = 0.86 + 0.07 * np.sin(2 * np.pi * t / 3.4)
        a = self.alpha * (fade_in * pulse)
        reg = frame[self.y0 : self.y1, self.x0 : self.x1]
        frame[self.y0 : self.y1, self.x0 : self.x1] = (
            reg * (1.0 - a) + self.rgb * a
        ).astype(np.uint8)
        return frame


# ---------------------------------------------------------------- план


class RenderPlan:
    def __init__(
        self,
        prompt: str,
        style: str,
        seed: int,
        duration_s: float,
        fps: int,
        width: int,
        height: int,
        bitrate_kbps: int,
        image_path: str | None = None,
        audio: bool = True,
        watermark_path: str | None = None,
        ffmpeg_bin: str = "ffmpeg",
    ) -> None:
        self.prompt = prompt
        self.style = style
        self.seed = seed
        self.duration_s = duration_s
        self.fps = fps
        self.width = width
        self.height = height
        self.bitrate_kbps = bitrate_kbps
        self.image_path = image_path
        self.audio = audio
        self.watermark_path = watermark_path
        self.ffmpeg_bin = ffmpeg_bin


# ---------------------------------------------------------------- рендер


class Renderer:
    """Рендерит один RenderPlan в mp4. Экземпляр живёт в одном потоке."""

    def __init__(self, plan: RenderPlan, progress_cb=None) -> None:
        self.plan = plan
        self._progress_cb = progress_cb or (lambda p: None)
        self._rng = np.random.default_rng(plan.seed)

        # Поле считаем в пониженном разрешении, потом апскейлим — поле низкочастотное.
        fw = int(min(640, max(160, plan.width // 3)))
        fh = max(2, int(round(fw * plan.height / plan.width)))
        self.fw, self.fh = fw, fh
        self.U, self.V = np.meshgrid(
            np.linspace(0, 1, fw, dtype=np.float32),
            np.linspace(0, 1, fh, dtype=np.float32),
        )

        self._lut = _build_lut(_PALETTES.get(plan.style, _PALETTES["abstract"]))
        self._scroll_x, self._scroll_y = _STYLE_MOTION.get(plan.style, (0.0, 0.0))
        self._layers = self._make_layers()
        self._warp = self._make_warp()
        self._particles = self._make_particles()
        self._stars = (
            self._make_stars() if plan.style in ("space", "aurora") else None
        )
        self._cam_phase = (
            float(self._rng.uniform(0, 1)),
            float(self._rng.uniform(0, 1)),
        )
        self._vignette = self._make_vignette()

        self._wm = (
            WatermarkLayer(plan.watermark_path, plan.width, plan.height)
            if plan.watermark_path
            else None
        )

        # Image-To-Video: базовое фото (PIL) для MESH-варпа.
        self._base_img = None
        if plan.image_path:
            self._prepare_image()

    # --- инициализация детерминированных параметров ---

    def _make_layers(self) -> list[tuple[float, float, float, float, float]]:
        layers = []
        n = 6
        for _ in range(n):
            f = float(self._rng.uniform(0.8, 4.0))
            angle = float(self._rng.uniform(0, 2 * np.pi))
            layers.append(
                (
                    f * np.cos(angle),
                    f * np.sin(angle),
                    1.0 / (1.0 + f),
                    float(self._rng.uniform(-1.2, 1.2)),
                    float(self._rng.uniform(0, 2 * np.pi)),
                )
            )
        return layers

    def _make_warp(self) -> tuple[float, ...]:
        return (
            float(self._rng.uniform(1.5, 3.5)),
            float(self._rng.uniform(1.5, 3.5)),
            float(self._rng.uniform(0.3, 0.9)),
            float(self._rng.uniform(1.5, 3.5)),
            float(self._rng.uniform(1.5, 3.5)),
            float(self._rng.uniform(0.3, 0.9)),
            float(self._rng.uniform(0.08, 0.22)),   # сила варпа по u
            float(self._rng.uniform(0.08, 0.22)),   # сила варпа по v
        )

    def _make_particles(self) -> dict[str, np.ndarray]:
        style = self.plan.style
        n = {"fire": 120, "snow": 110, "forest": 40}.get(style, 0)
        rng = self._rng
        if style == "fire":
            vx = rng.uniform(-0.012, 0.012, n)
            vy = rng.uniform(-0.09, -0.04, n)
            r = rng.uniform(1.5, 4.5, n)
        elif style == "snow":
            vx = rng.uniform(-0.008, 0.008, n)
            vy = rng.uniform(0.04, 0.11, n)
            r = rng.uniform(0.8, 2.2, n)
        else:  # светлячки в лесу
            vx = rng.uniform(-0.010, 0.010, n)
            vy = rng.uniform(-0.006, 0.006, n)
            r = rng.uniform(1.2, 2.8, n)
        return {
            "n": n,
            "x": rng.random(n).astype(np.float32),
            "y": rng.random(n).astype(np.float32),
            "vx": vx.astype(np.float32),
            "vy": vy.astype(np.float32),
            "r": r.astype(np.float32),
            "ph": rng.uniform(0, 2 * np.pi, n).astype(np.float32),
            "tw": rng.uniform(0.5, 2.0, n).astype(np.float32),
            "sway": rng.uniform(0.004, 0.02, n).astype(np.float32),
        }

    def _make_stars(self) -> dict[str, np.ndarray]:
        n = 180
        rng = self._rng
        return {
            "n": n,
            "x": rng.random(n).astype(np.float32),
            "y": (rng.random(n) * 0.96).astype(np.float32),
            "b": rng.uniform(0.35, 1.0, n).astype(np.float32),
            "big": (rng.random(n) < 0.15),
            "dx": rng.uniform(-0.004, 0.004, n).astype(np.float32),
            "tw": rng.uniform(0.3, 1.8, n).astype(np.float32),
            "ph": rng.uniform(0, 2 * np.pi, n).astype(np.float32),
        }

    def _make_vignette(self) -> np.ndarray:
        h, w = self.plan.height, self.plan.width
        xs = np.linspace(-1, 1, w, dtype=np.float32)
        ys = np.linspace(-1, 1, h, dtype=np.float32)
        d = np.sqrt(xs[None, :] ** 2 + ys[:, None] ** 2)
        vig = 1.0 - 0.38 * np.clip(d - 0.55, 0, None) ** 1.6
        return np.clip(vig, 0.45, 1.0).astype(np.float32)

    # --- image-to-video ---

    def _prepare_image(self) -> None:
        """Загрузить фото, кадрировать по центру под аспект и подготовить варп."""
        p = self.plan
        try:
            img = Image.open(p.image_path)
            img.load()
        except Exception as exc:
            raise RuntimeError(
                f"Не удалось открыть изображение '{p.image_path}': {exc}"
            ) from exc
        img = img.convert("RGB")

        w, h = img.size
        target = p.width / p.height
        if w / h > target:            # фото шире кадра — режем бока
            cw = max(1, int(round(h * target)))
            x0 = (w - cw) // 2
            box = (x0, 0, x0 + cw, h)
        else:                          # фото выше кадра — режем сверху/снизу
            ch = max(1, int(round(w / target)))
            y0 = (h - ch) // 2
            box = (0, y0, w, y0 + ch)
        self._base_img = img.crop(box).resize((p.width, p.height), Image.LANCZOS)

        ax, ay, speed = _IMAGE_WARP.get(p.style, (5.0, 5.0, 1.0))
        self._img_warp = (ax, ay, speed)
        # частоты варпа — отдельный поток случайности от seed'а задачи
        rng = np.random.default_rng((int(p.seed) & 0xFFFFFFFF, 0x1D6E))
        self._warp_freq = (
            float(rng.uniform(2.0, 4.0)),   # частота по x для dx
            float(rng.uniform(1.5, 3.5)),   # частота по y для dx
            float(rng.uniform(1.5, 3.5)),   # частота по x для dy
            float(rng.uniform(2.0, 4.0)),   # частота по y для dy
        )

    def _warp_base(self, t: float) -> Image.Image:
        """Плавная деформация фото через PIL MESH-трансформ (быстро, в C).

        Поле смещений гладкое (низкочастотные синусы), поэтому piecewise-
        bilinear варп по сетке 48×27 визуально неотличим от попиксельного.
        """
        p = self.plan
        W, H = p.width, p.height
        ax, ay, speed = self._img_warp
        fx, fy, gx, gy = self._warp_freq

        M, N = 48, 27
        xs = np.linspace(0.0, 1.0, M + 1, dtype=np.float32)
        ys = np.linspace(0.0, 1.0, N + 1, dtype=np.float32)
        UX, VY = np.meshgrid(xs, ys)                      # (N+1, M+1)
        DX = ax * np.sin(2 * np.pi * (UX * fx + VY * fy) + t * speed)
        DY = ay * np.sin(2 * np.pi * (UX * gx + VY * gy) + t * speed * 0.83)
        PX = UX * W + DX                                   # координаты источника
        PY = VY * H + DY

        data = []
        for j in range(N):
            for i in range(M):
                x0 = int(round(i * W / M))
                x1 = int(round((i + 1) * W / M))
                y0 = int(round(j * H / N))
                y1 = int(round((j + 1) * H / N))
                q = (
                    float(PX[j, i]), float(PY[j, i]),          # верхний левый
                    float(PX[j + 1, i]), float(PY[j + 1, i]),  # нижний левый
                    float(PX[j + 1, i + 1]), float(PY[j + 1, i + 1]),  # нижний правый
                    float(PX[j, i + 1]), float(PY[j, i + 1]),  # верхний правый
                )
                data.append(((x0, y0, x1, y1), q))
        return self._base_img.transform((W, H), Image.MESH, data, Image.BILINEAR)

    def _compose_image_frame(self, t: float) -> np.ndarray:
        """Кадр Image-To-Video: варп + тонировка + оверлеи, полосная сборка."""
        p = self.plan
        W, H = p.width, p.height
        F = self._field(t)
        warped = np.asarray(self._warp_base(t), dtype=np.uint8)

        # палитра стиля как мягкая цветокоррекция: сдвиг toward палитру сцены
        tint_u8 = np.asarray(
            Image.fromarray(self._lut[self._to_idx(F)]).resize(
                (W, H), Image.BILINEAR
            ),
            dtype=np.uint8,
        )
        add = self._style_add(t, F)
        add_u8 = np.asarray(
            Image.fromarray(np.clip(add, 0, 255).astype(np.uint8)).resize(
                (W, H), Image.BILINEAR
            ),
            dtype=np.uint8,
        )

        out = np.empty((H, W, 3), dtype=np.uint8)
        step = 256
        for y0 in range(0, H, step):
            y1 = min(y0 + step, H)
            wb = warped[y0:y1].astype(np.float32)
            tb = tint_u8[y0:y1].astype(np.float32)
            ab = add_u8[y0:y1].astype(np.float32)
            out[y0:y1] = np.clip(
                wb + (tb - 128.0) * 0.16 + ab * 0.9, 0, 255
            ).astype(np.uint8)
        return out

    def _curtains(self, t: float, F: np.ndarray) -> np.ndarray:
        """Занавесы сияния (аурора): общий оверлей для текстового и фото-режима."""
        U, V = self.U, self.V
        add = np.zeros((self.fh, self.fw, 3), np.float32)
        green = np.array([56, 255, 150], np.float32)
        purple = np.array([176, 108, 255], np.float32)
        for k in range(3):
            cu = 0.28 + 0.22 * k + 0.07 * np.sin(t * 0.25 + k * 2.1) + 0.06 * F
            wdt = 0.05 + 0.02 * k
            I = np.exp(-(((U - cu) / wdt) ** 2))
            fade = np.clip(1 - np.abs(V - 0.30) / 0.45, 0, 1)
            ripple = 0.75 + 0.25 * np.sin(U * 40 + t * 1.5 + k * 2)
            I = (I * fade * ripple).astype(np.float32)
            mixv = np.clip((V - 0.15) / 0.5, 0, 1) * (0.4 + 0.3 * k)
            color = (
                green[None, None, :] * (1 - mixv[..., None])
                + purple[None, None, :] * mixv[..., None]
            )
            add += I[..., None] * color * (0.75 - 0.12 * k)
        return add

    def _style_add(self, t: float, F: np.ndarray) -> np.ndarray:
        """Оверлеи стиля поверх фото (Image-To-Video), (fh, fw, 3) float32."""
        style = self.plan.style
        add = np.zeros((self.fh, self.fw, 3), np.float32)
        if style == "ocean_waves":
            horizon = 0.42
            sea = 0.45 * F + 0.55 * np.sin((self.V - horizon) * 70 - t * 2.2 + 2.0 * F)
            spec = np.clip(sea - 0.30, 0, None) ** 1.4
            add += spec[..., None] * np.array([255, 245, 230], np.float32) * 0.9
            glow = np.exp(
                -(((self.U - 0.62) * 1.8) ** 2 + ((self.V - horizon) * 2.6) ** 2)
            )
            add += glow[..., None] * np.array([255, 175, 95], np.float32) * 0.55
        elif style == "fire":
            add += self._particle_canvas(t)[..., None] * np.array(
                [255, 150, 40], np.float32
            ) * 0.9
        elif style == "space":
            stars = self._star_canvas(t) if self._stars is not None else None
            if stars is not None:
                add += stars[..., None] * np.array([255, 250, 240], np.float32)
        elif style == "forest":
            add += self._rays(t)[..., None] * np.array([255, 250, 200], np.float32) * 0.45
            add += self._particle_canvas(t)[..., None] * np.array(
                [220, 255, 140], np.float32
            ) * 0.9
        elif style == "snow":
            add += self._particle_canvas(t)[..., None] * np.array(
                [240, 248, 255], np.float32
            ) * 0.85
        elif style == "retro_city":
            # неоновое «дыхание» горизонта + бегущий световой блик
            pulse = 0.5 + 0.5 * np.sin(t * 0.9)
            add += (
                np.exp(-((self.V - 0.56) * 16) ** 2)[..., None]
                * np.array([255, 60, 160], np.float32)
                * (0.25 + 0.35 * pulse)
            )
            cu = (t * 0.10) % 1.3 - 0.15
            band = (
                np.exp(-(((self.U - cu) / 0.07) ** 2))
                * np.clip((0.55 - self.V) / 0.5, 0, 1)
            )
            add += band[..., None] * np.array([80, 220, 255], np.float32) * 0.8
        elif style == "aurora":
            add += self._curtains(t, F)
        return add

    def _render_image_frame(self, t: float) -> np.ndarray:
        """Кадр Image-To-Video в полном разрешении (H, W, 3) uint8."""
        p = self.plan
        F = self._field(t)
        warped = self._warp_base(t)

        # палитра стиля как мягкая цветокоррекция: сдвиг toward палитру сцены
        tint = self._lut[self._to_idx(F)]
        tint_full = np.asarray(
            Image.fromarray(tint).resize((p.width, p.height), Image.BILINEAR),
            dtype=np.float32,
        )
        add = self._style_add(t, F)
        add_full = np.asarray(
            Image.fromarray(np.clip(add, 0, 255).astype(np.uint8)).resize(
                (p.width, p.height), Image.BILINEAR
            ),
            dtype=np.float32,
        )
        out = warped + (tint_full - 128.0) * 0.16 + add_full * 0.9
        return np.clip(out, 0, 255).astype(np.uint8)

    # --- поля и оверлеи ---

    def _field(self, t: float) -> np.ndarray:
        u = self.U + self._scroll_x * t
        v = self.V + self._scroll_y * t
        wx = self._warp[6] * np.sin(
            2 * np.pi * (u * self._warp[0] + v * self._warp[1]) + t * self._warp[2]
        )
        wy = self._warp[7] * np.sin(
            2 * np.pi * (u * self._warp[3] + v * self._warp[4]) + t * self._warp[5]
        )
        u = u + wx
        v = v + wy
        F = np.zeros_like(self.U)
        for a, b, amp, om, ph in self._layers:
            F += amp * np.sin(2 * np.pi * (a * u + b * v) + om * t + ph)
        norm = 0.8 * sum(abs(l[2]) for l in self._layers)
        return np.tanh(F / norm).astype(np.float32)

    def _to_idx(self, F: np.ndarray) -> np.ndarray:
        return np.clip((F * 0.5 + 0.5) * 255.0, 0, 255).astype(np.uint8)

    def _particle_canvas(self, t: float) -> np.ndarray:
        p = self._particles
        if p["n"] == 0:
            return np.zeros((self.fh, self.fw), np.float32)
        canvas = np.zeros((self.fh, self.fw), np.float32)
        fw, fh = self.fw, self.fh
        for i in range(p["n"]):
            px = (p["x"][i] + p["vx"][i] * t) % 1.0
            sway = np.sin(t * 1.3 + p["ph"][i]) * p["sway"][i]
            py = (p["y"][i] + p["vy"][i] * t + sway) % 1.0
            cx, cy = px * fw, py * fh
            s = float(p["r"][i])
            x0 = max(int(cx - s * 3), 0)
            x1 = min(int(cx + s * 3) + 1, fw)
            y0 = max(int(cy - s * 3), 0)
            y1 = min(int(cy + s * 3) + 1, fh)
            if x1 <= x0 or y1 <= y0:
                continue
            xx = np.arange(x0, x1, dtype=np.float32)
            yy = np.arange(y0, y1, dtype=np.float32)
            # форма результата: (len(yy), len(xx)) — как срез канваса
            g = np.exp(
                -(((xx - cx) ** 2)[None, :] + ((yy - cy) ** 2)[:, None])
                / (2 * s * s)
            )
            flick = 0.55 + 0.45 * np.sin(t * p["tw"][i] + p["ph"][i] * 3)
            canvas[y0:y1, x0:x1] += g * flick
        return canvas

    def _star_canvas(self, t: float) -> np.ndarray:
        st = self._stars
        canvas = np.zeros((self.fh, self.fw), np.float32)
        for i in range(st["n"]):
            px = int(((st["x"][i] + st["dx"][i] * t) % 1.0) * (self.fw - 2))
            py = int(st["y"][i] * (self.fh - 2))
            tw = 0.55 + 0.45 * np.sin(t * st["tw"][i] + st["ph"][i])
            b = float(st["b"][i] * tw)
            canvas[py, px] = max(canvas[py, px], b)
            if st["big"][i]:
                canvas[py, px + 1] = max(canvas[py, px + 1], b * 0.6)
                canvas[py + 1, px] = max(canvas[py + 1, px], b * 0.6)
                canvas[py + 1, px + 1] = max(canvas[py + 1, px + 1], b * 0.35)
        return canvas

    def _rays(self, t: float) -> np.ndarray:
        band = np.abs(((self.U * 0.8 + self.V * 0.5) * 9 + t * 0.15) % 1.0 - 0.5)
        ray = np.clip(0.10 - band, 0, None) / 0.10
        ray *= np.clip((0.75 - self.V) / 0.6, 0, 1)
        return (ray ** 2).astype(np.float32)

    # --- стили ---

    def _city_frame(self, t: float) -> np.ndarray:
        """Синтвейв-город: небо-градиент, полосатое солнце, горы, бегущая сетка."""
        fh, fw = self.fh, self.fw
        U, V = self.U, self.V
        horizon = 0.56
        frame = np.zeros((fh, fw, 3), np.float32)

        # небо: тёмный верх → розовый горизонт
        sky_idx = np.clip(V / horizon, 0, 1) * 190
        frame[:] = self._lut[sky_idx.astype(np.uint8)]

        # солнце с полосами
        sun_r = 0.16
        dx = (U - 0.5) * (fw / fh)
        dy = V - 0.44
        dist = np.sqrt(dx * dx + dy * dy)
        depth = np.clip(dy / sun_r + 0.55, 0, 1)
        stripe = ((depth * 6) % 1.0) > (depth * 0.8)
        sun_mask = (dist < sun_r) & stripe
        top = np.array([255, 214, 120], np.float32)
        bottom = np.array([255, 84, 130], np.float32)
        sun_rgb = top[None, None, :] * (1 - depth[..., None]) + bottom[None, None, :] * depth[..., None]
        frame[sun_mask] = sun_rgb[sun_mask]

        # горы-силуэт
        ridge = (
            horizon
            - 0.015
            - 0.045
            * np.abs(
                0.5 * np.sin(U * 9 + 1.7)
                + 0.3 * np.sin(U * 21 + 0.4)
                + 0.2 * np.sin(U * 37 + 3.1)
            )
        )
        mount = (V >= ridge) & (V < horizon)
        frame[mount] = np.array([26, 6, 52], np.float32)

        # земля
        ground = V >= horizon
        frame[ground] = np.array([10, 3, 26], np.float32)

        # горизонтальные линии сетки, бегущие к зрителю
        for k in range(12):
            z = ((k / 12) + t * 0.45) % 1.0
            vk = horizon + (z ** 2.6) * (1.0 - horizon)
            wpx = 0.7 + 1.4 * z  # тонкие линии: тёмная земля видна между ними
            mask = np.abs(V - vk) < (wpx / fh)
            bright = 0.45 + 0.55 * z
            frame[mask] = np.array([255, 70, 170], np.float32) * bright

        # веерные вертикальные линии
        g = (U - 0.5) / np.maximum(V - horizon, 0.04)
        dist_g = np.abs(g * 8 - np.round(g * 8))
        vmask = (dist_g < 0.03 + 0.06 * (V - horizon)) & (V > horizon + 0.02)
        frame[vmask] = np.maximum(frame[vmask], np.array([170, 30, 120], np.float32))
        return frame

    def _aurora_frame(self, t: float, F: np.ndarray) -> np.ndarray:
        fh, fw = self.fh, self.fw
        U, V = self.U, self.V
        base_idx = np.clip(V * 90, 0, 255).astype(np.uint8)
        frame = self._lut[base_idx].astype(np.float32)

        stars = self._star_canvas(t) if self._stars is not None else None
        if stars is not None:
            frame += stars[..., None] * np.array([235, 240, 255], np.float32)[None, None, :] * 0.9

        frame = frame + self._curtains(t, F)
        return frame

    def _render_low(self, t: float) -> np.ndarray:
        """Кадр в пониженном разрешении (fh, fw, 3) uint8."""
        style = self.plan.style
        F = self._field(t)
        add = np.zeros((self.fh, self.fw, 3), np.float32)

        if style == "retro_city":
            frame = self._city_frame(t)
        elif style == "aurora":
            frame = self._aurora_frame(t, F)
        else:
            if style == "ocean_waves":
                horizon = 0.42
                sea = 0.45 * F + 0.55 * np.sin((self.V - horizon) * 70 - t * 2.2 + 2.0 * F)
                F2 = np.where(self.V > horizon, sea, 0.25 * F + 0.1)
                base = self._lut[self._to_idx(F2)].astype(np.float32)
                spec = np.clip(sea - 0.30, 0, None) ** 1.4
                add += spec[..., None] * np.array([255, 245, 230], np.float32) * 1.1
                glow = np.exp(
                    -(((self.U - 0.62) * 1.8) ** 2 + ((self.V - horizon) * 2.6) ** 2)
                )
                add += glow[..., None] * np.array([255, 175, 95], np.float32) * 0.85
                frame = base
            elif style == "fire":
                frame = self._lut[self._to_idx(F)].astype(np.float32)
                embers = self._particle_canvas(t)
                add += embers[..., None] * np.array([255, 150, 40], np.float32) * 0.9
            elif style == "space":
                frame = self._lut[self._to_idx(F * 0.75)].astype(np.float32)
                stars = self._star_canvas(t) if self._stars is not None else None
                if stars is not None:
                    add += stars[..., None] * np.array([255, 250, 240], np.float32)
            elif style == "forest":
                F2 = 0.65 * F + 0.35 * self._field(t * 0.6 + 40.0)
                frame = self._lut[self._to_idx(F2)].astype(np.float32)
                add += self._rays(t)[..., None] * np.array([255, 250, 200], np.float32) * 0.45
                flies = self._particle_canvas(t)
                add += flies[..., None] * np.array([220, 255, 140], np.float32) * 0.9
            elif style == "snow":
                frame = self._lut[self._to_idx(F)].astype(np.float32)
                flakes = self._particle_canvas(t)
                add += flakes[..., None] * np.array([240, 248, 255], np.float32) * 0.85
            else:  # abstract
                frame = self._lut[self._to_idx(F)].astype(np.float32)

        return np.clip(frame + add, 0, 255).astype(np.uint8)

    # --- полный кадр: апскейл, камера, постобработка ---

    def _camera(self, img: Image.Image, i: int, total: int) -> Image.Image:
        p = i / max(total - 1, 1)
        zoom = 1.0 + 0.10 * (0.5 - 0.5 * np.cos(np.pi * p))
        w, h = img.size
        cw, ch = int(w / zoom), int(h / zoom)
        x0 = (w - cw) // 2 + int(np.sin(p * 2 * np.pi * self._cam_phase[0]) * w * 0.006)
        y0 = (h - ch) // 2 + int(np.cos(p * 2 * np.pi * self._cam_phase[1]) * h * 0.006)
        x0 = max(0, min(x0, w - cw))
        y0 = max(0, min(y0, h - ch))
        return img.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR)

    def _post(self, frame: np.ndarray, i: int, t: float) -> np.ndarray:
        f = frame.astype(np.float32) * self._vignette[..., None]

        # зерно: шум в низком разрешении, мягко растянутый до полного кадра
        gh, gw = max(2, self.fh // 2), max(2, self.fw // 2)
        noise = np.random.default_rng((self.plan.seed, i)).normal(
            0, 1, (gh, gw)
        ).astype(np.float32)
        n_img = Image.fromarray(noise).resize(
            (self.plan.width, self.plan.height), Image.BILINEAR
        )
        f += np.asarray(n_img, dtype=np.float32)[..., None] * 2.2

        # мягкое появление из черного в первые 0.45 с
        if t < 0.45:
            fade = float(_smoothstep01(t / 0.45))
            f *= fade

        return np.clip(f, 0, 255).astype(np.uint8)

    # --- главный цикл ---

    def _open_encoder(self, out_path: Path, audio_wav: Path | None) -> subprocess.Popen:
        p = self.plan
        preset = "medium" if p.width <= 1920 else "faster"
        cmd = [
            p.ffmpeg_bin, "-y", "-loglevel", "error",
            "-f", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{p.width}x{p.height}", "-r", str(p.fps),
            "-i", "pipe:0",
        ]
        if audio_wav is not None:
            cmd += ["-i", str(audio_wav)]
        cmd += [
            "-c:v", "libx264", "-preset", preset,
            "-b:v", f"{p.bitrate_kbps}k",
            "-maxrate", f"{int(p.bitrate_kbps * 1.4)}k",
            "-bufsize", f"{p.bitrate_kbps * 2}k",
            "-pix_fmt", "yuv420p",
        ]
        if audio_wav is not None:
            cmd += [
                "-map", "0:v:0", "-map", "1:a:0",
                "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
                "-shortest",
            ]
        cmd += ["-movflags", "+faststart", str(out_path)]
        return subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )

    def run(self, out_path: Path) -> dict:
        """Отрендерить план в out_path. Возвращает статистику файла."""
        if shutil.which(self.plan.ffmpeg_bin) is None:
            raise RuntimeError(
                f"ffmpeg не найден (бинарь: '{self.plan.ffmpeg_bin}')"
            )
        total = max(1, int(round(self.plan.duration_s * self.plan.fps)))
        wav_path = out_path.with_suffix(".tmp.wav") if self.plan.audio else None
        try:
            if wav_path is not None:
                # Саундтрек детерминирован тем же seed'ом, что и картинка.
                write_soundtrack(
                    wav_path, self.plan.style, self.plan.duration_s, self.plan.seed
                )
            proc = self._open_encoder(out_path, wav_path)
            try:
                for i in range(total):
                    t = i / self.plan.fps
                    if self._base_img is not None:   # Image-To-Video
                        frame = self._compose_image_frame(t)
                        img = Image.fromarray(frame)
                    else:
                        low = self._render_low(t)
                        img = Image.fromarray(low).resize(
                            (self.plan.width, self.plan.height), Image.BILINEAR
                        )
                    img = self._camera(img, i, total)
                    frame = np.asarray(img)
                    frame = self._post(frame, i, t)
                    if self._wm is not None:
                        frame = self._wm.apply(frame, t)
                    proc.stdin.write(frame.tobytes())
                    self._progress_cb((i + 1) / total)
                proc.stdin.close()
                proc.wait()
            except BaseException:
                try:
                    if proc.stdin and not proc.stdin.closed:
                        proc.stdin.close()
                except Exception:
                    pass
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                raise
            if proc.returncode != 0:
                err = ""
                if proc.stderr is not None:
                    err = proc.stderr.read().decode(errors="replace")[:500]
                raise RuntimeError(
                    f"ffmpeg завершился с кодом {proc.returncode}: {err}"
                )
            if not out_path.exists():
                raise RuntimeError("ffmpeg не создал файл результата")
        finally:
            if wav_path is not None:
                wav_path.unlink(missing_ok=True)
        return {
            "file_size": out_path.stat().st_size,
            "frames": total,
            "audio": self.plan.audio,
            "image": self._base_img is not None,
        }


# ---------------------------------------------------------------- CLI


def main() -> int:
    ap = argparse.ArgumentParser(description="Sora 2.5 video renderer")
    ap.add_argument("--prompt", required=True)
    ap.add_argument("--image", default=None, help="путь к фото для Image-To-Video")
    ap.add_argument("--width", type=int, required=True)
    ap.add_argument("--height", type=int, required=True)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--duration", type=float, required=True, help="секунды")
    ap.add_argument("--bitrate", type=int, default=6000, help="kbps")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--watermark", default=None, help="путь к watermark.png")
    ap.add_argument("--no-audio", action="store_true")
    ap.add_argument("--out", required=True)

    args = ap.parse_args()

    style = detect_style(args.prompt)
    print(f"STYLE:{style}", flush=True)

    plan = RenderPlan(
        prompt=args.prompt,
        style=style,
        seed=int(args.seed) & 0x7FFFFFFF,
        duration_s=float(args.duration),
        fps=int(args.fps),
        width=int(args.width),
        height=int(args.height),
        bitrate_kbps=int(args.bitrate),
        image_path=args.image,
        audio=not args.no_audio,
        watermark_path=args.watermark,
    )

    last_pct = -1

    def on_progress(p: float) -> None:
        nonlocal last_pct
        pct = int(p * 100)
        if pct != last_pct and pct % 2 == 0:
            last_pct = pct
            print(f"PROGRESS:{pct}", flush=True)

    try:
        renderer = Renderer(plan, progress_cb=on_progress)
        stats = renderer.run(Path(args.out))
        size_mb = stats["file_size"] / (1024 * 1024)
        print(
            f"DONE:frames={stats['frames']},audio={stats['audio']},"
            f"image={stats['image']},size_mb={size_mb:.2f}",
            flush=True,
        )
        return 0
    except Exception as exc:
        print(f"ERROR:{exc}", file=sys.stderr, flush=True)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
