"""Процедурный саундтрек: у каждого визуального стиля — свой звук.

Всё считается в numpy и детерминировано сидом: тот же ``seed`` — тот же
саундтрек, что и та же картинка. Результат — 16-битный стерео WAV,
который ffmpeg мультиплексирует с видеодорожкой в готовый mp4 (AAC).

Инструменты (без внешних зависимостей):
    * шум с FFT-окраской — прибой, ветер, гул, шорох листвы;
    * синус-дроны с медленными биениями — космос, сияние;
    * арпеджио, бас, кик/снейр/хэт — синтвейв-город;
    * щелчки и низкий гул — костёр; чириканье — лес; «блёстки» —
      космос и снежная ночь.

Граница для реальной модели: при подключении диффузионного бэкенда со
своей звуковой дорожкой достаточно не вызывать ``write_soundtrack()`` и
подать ffmpeg свой аудиофайл — контракт кодера не меняется.
"""

from __future__ import annotations

import wave
from pathlib import Path

import numpy as np

SAMPLE_RATE = 44100

# Отстройка сида звука от сида картинки: звук и видео из одного seed'а
# используют разные потоки случайности.
_AUDIO_SEED_SALT = 0xA00D10


# ------------------------------------------------------------- примитивы


def _smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _band_fade(freqs: np.ndarray, lo_hz: float, hi_hz: float) -> np.ndarray:
    """Плавные косинусные срезы полосы: 0 вне [lo, hi], 1 внутри."""
    rise = _smoothstep((freqs - 0.5 * lo_hz) / (0.5 * lo_hz))
    fall = 1.0 - _smoothstep((freqs - hi_hz) / (0.5 * hi_hz))
    return rise * fall


def _shaped_noise(
    rng: np.random.Generator,
    n: int,
    *,
    tilt: float = 1.0,
    lo_hz: float = 20.0,
    hi_hz: float = 8000.0,
) -> np.ndarray:
    """Шум с наклоном спектра ``1/f^tilt`` в полосе [lo, hi], пик = 1."""
    spec = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, d=1.0 / SAMPLE_RATE)
    gain = 1.0 / np.maximum(freqs / max(lo_hz, 1.0), 1.0) ** tilt
    gain *= _band_fade(freqs, lo_hz, hi_hz)
    out = np.fft.irfft(spec * gain, n)
    peak = float(np.max(np.abs(out))) if n else 0.0
    return out / peak if peak > 1e-9 else out


def _smooth_envelope(
    rng: np.random.Generator,
    n: int,
    period_s: float,
    lo: float,
    hi: float,
) -> np.ndarray:
    """Плавная огибающая: случайные опорные точки + линейная интерполяция."""
    step = max(2, int(period_s * SAMPLE_RATE))
    k = n // step + 2
    pts = rng.uniform(lo, hi, k)
    return np.interp(np.arange(n), np.arange(k) * step, pts)


def _pluck(m: int, attack_s: float, decay_s: float) -> np.ndarray:
    """Огибающая ноты: быстрый атака + экспоненциальное затухание."""
    t = np.arange(m) / SAMPLE_RATE
    return np.minimum(t / max(attack_s, 1e-4), 1.0) * np.exp(
        -t / max(decay_s, 1e-4)
    )


def _add_note(
    buf: np.ndarray,
    start_s: float,
    dur_s: float,
    freq: float,
    amp: float,
    pan: float = 0.0,
    harmonics=((1.0, 1.0), (2.0, 0.35), (3.0, 0.15)),
    attack_s: float = 0.004,
    decay_s: float = 0.15,
) -> None:
    """Синтезированная нота в стерео-буфер с панорамой pan ∈ [-1, 1]."""
    i0 = int(start_s * SAMPLE_RATE)
    m = min(int(dur_s * SAMPLE_RATE), len(buf) - i0)
    if m <= 16:
        return
    t = np.arange(m) / SAMPLE_RATE
    wavef = np.zeros(m, dtype=np.float64)
    for mult, hamp in harmonics:
        wavef += hamp * np.sin(2 * np.pi * freq * mult * t)
    seg = wavef * _pluck(m, attack_s, decay_s) * amp
    buf[i0 : i0 + m, 0] += seg * (0.5 * (1.0 - pan))
    buf[i0 : i0 + m, 1] += seg * (0.5 * (1.0 + pan))


def _add_kick(buf: np.ndarray, start_s: float, amp: float = 0.9) -> None:
    """Кик: синус-свип 130 → 45 Гц с быстрым затуханием."""
    i0 = int(start_s * SAMPLE_RATE)
    m = min(int(0.16 * SAMPLE_RATE), len(buf) - i0)
    if m <= 8:
        return
    t = np.arange(m) / SAMPLE_RATE
    f = 45.0 + (130.0 - 45.0) * np.exp(-t / 0.028)
    seg = np.sin(2 * np.pi * np.cumsum(f) / SAMPLE_RATE) * np.exp(-t / 0.09)
    k = min(48, m)
    seg[:k] *= np.linspace(0.0, 1.0, k)  # без щелчка на старте
    buf[i0 : i0 + m, 0] += seg * amp
    buf[i0 : i0 + m, 1] += seg * amp


def _add_noise_burst(
    buf: np.ndarray,
    start_s: float,
    dur_s: float,
    amp: float,
    pan: float,
    decay_s: float,
    brighten: int = 1,
    rng: np.random.Generator | None = None,
) -> None:
    """Шумовой удар (снейр/хэт/щелчок): белый шум + диффы для яркости."""
    i0 = int(start_s * SAMPLE_RATE)
    m = min(int(dur_s * SAMPLE_RATE), len(buf) - i0)
    if m <= 8:
        return
    src = rng if rng is not None else np.random.default_rng()
    seg = src.standard_normal(m)
    for _ in range(max(0, brighten)):
        seg = np.diff(seg, prepend=seg[0])
    seg *= _pluck(m, 0.001, decay_s) * amp
    buf[i0 : i0 + m, 0] += seg * (0.5 * (1.0 - pan))
    buf[i0 : i0 + m, 1] += seg * (0.5 * (1.0 + pan))


def _add_chirp(
    buf: np.ndarray,
    start_s: float,
    dur_s: float,
    f0: float,
    wobble_hz: float,
    depth_hz: float,
    amp: float,
    pan: float,
) -> None:
    """Птичий «чирп»: синус с частотным вибрато и колоколообразным окном."""
    i0 = int(start_s * SAMPLE_RATE)
    m = min(int(dur_s * SAMPLE_RATE), len(buf) - i0)
    if m <= 16:
        return
    t = np.arange(m) / SAMPLE_RATE
    freq = f0 + depth_hz * np.sin(2 * np.pi * wobble_hz * t)
    phase = 2 * np.pi * np.cumsum(freq) / SAMPLE_RATE
    seg = np.sin(phase) * np.sin(np.pi * np.arange(m) / m) ** 2 * amp
    buf[i0 : i0 + m, 0] += seg * (0.5 * (1.0 - pan))
    buf[i0 : i0 + m, 1] += seg * (0.5 * (1.0 + pan))


def _add_wide_drone(
    buf: np.ndarray,
    freq: float,
    amp: float,
    lfo_period_s: float,
    lfo_phase: float,
) -> None:
    """Дрон с унисон-расстройкой каналов (широкая стерео-база) и LFO."""
    n = len(buf)
    t = np.arange(n) / SAMPLE_RATE
    lfo = 0.7 + 0.3 * np.sin(2 * np.pi * t / lfo_period_s + lfo_phase)
    for ch, detune in ((0, 0.9985), (1, 1.0015)):
        buf[:, ch] += (
            np.sin(2 * np.pi * freq * detune * t) * amp * lfo
        )


# ------------------------------------------------------------- стили звука


def _ocean(rng: np.random.Generator, n: int) -> np.ndarray:
    """Океан: слои прибоя — низкий гул, «дыхание» волн, шум разбивающейся волны."""
    buf = np.zeros((n, 2))
    swell = _smooth_envelope(rng, n, rng.uniform(3.4, 5.0), 0.30, 1.0)
    shift = int(0.35 * SAMPLE_RATE)
    crash_env = np.roll(swell, shift) ** 2.6
    for ch in (0, 1):
        base = _shaped_noise(rng, n, tilt=1.1, lo_hz=80, hi_hz=2400)
        surf = _shaped_noise(rng, n, tilt=0.4, lo_hz=900, hi_hz=5200)
        deep = _shaped_noise(rng, n, tilt=2.0, lo_hz=30, hi_hz=120)
        buf[:, ch] += (
            base * (0.22 + 0.40 * swell)
            + surf * 0.50 * crash_env
            + deep * 0.30
        )
    return buf


def _fire(rng: np.random.Generator, n: int) -> np.ndarray:
    """Костёр: низкий гул углей, лёгкое шипение пламени, треск щепок."""
    buf = np.zeros((n, 2))
    rumble_env = _smooth_envelope(rng, n, 2.5, 0.45, 1.0)
    hiss_env = _smooth_envelope(rng, n, 1.3, 0.5, 1.0)
    for ch in (0, 1):
        rumble = _shaped_noise(rng, n, tilt=2.2, lo_hz=25, hi_hz=140)
        hiss = _shaped_noise(rng, n, tilt=1.0, lo_hz=300, hi_hz=1800)
        buf[:, ch] += rumble * 0.55 * rumble_env + hiss * 0.13 * hiss_env
    for _ in range(max(4, int(n / SAMPLE_RATE * 10))):
        _add_noise_burst(
            buf,
            rng.uniform(0, n / SAMPLE_RATE),
            rng.uniform(0.004, 0.022),
            rng.uniform(0.10, 0.42),
            rng.uniform(-0.7, 0.7),
            decay_s=0.006,
            brighten=2,
            rng=rng,
        )
    return buf


def _space(rng: np.random.Generator, n: int) -> np.ndarray:
    """Космос: глубокий дрон с биениями, мягкий шум-подложка, редкие блики."""
    buf = np.zeros((n, 2))
    _add_wide_drone(buf, 55.0, 0.34, 9.0, 0.0)
    _add_wide_drone(buf, 55.35, 0.26, 11.0, 1.7)
    _add_wide_drone(buf, 82.5, 0.20, 7.5, 3.1)
    _add_wide_drone(buf, 110.2, 0.12, 13.0, 4.4)
    for ch in (0, 1):
        pad = _shaped_noise(rng, n, tilt=1.6, lo_hz=150, hi_hz=700)
        buf[:, ch] += pad * 0.10
    scale = (1046.5, 1318.5, 1568.0, 1975.5)  # C6 E6 G6 B6
    for _ in range(max(1, int(n / SAMPLE_RATE / 2.2))):
        _add_note(
            buf,
            rng.uniform(0, max(0.1, n / SAMPLE_RATE - 2.5)),
            2.4,
            float(scale[rng.integers(len(scale))]),
            rng.uniform(0.05, 0.12),
            pan=rng.uniform(-0.8, 0.8),
            harmonics=((1.0, 1.0), (2.0, 0.30)),
            attack_s=0.02,
            decay_s=0.8,
        )
    return buf


# Лад синтвейва: Am → F → C → G, темп 104 BPM.
_CITY_BPM = 104.0
_CITY_ROOTS = (110.00, 87.31, 130.81, 98.00)     # A2 F2 C3 G2
_CITY_ARPS = (
    (220.00, 261.63, 329.63, 440.00),            # Am
    (174.61, 220.00, 261.63, 349.23),            # F
    (261.63, 329.63, 392.00, 523.25),            # C
    (196.00, 246.94, 293.66, 392.00),            # G
)


def _retro_city(rng: np.random.Generator, n: int) -> np.ndarray:
    """Синтвейв: пад-аккорды, бас восьмыми, арпеджио шестнадцатыми,
    кик на каждую долю, снейр на 2 и 4, хэт на оффбиты."""
    buf = np.zeros((n, 2))
    spb = 60.0 / _CITY_BPM                 # доля
    bar = 4.0 * spb
    duration = n / SAMPLE_RATE
    bars = int(np.ceil(duration / bar))

    # пад: корень + терция + квинта каждой гармонии, с расстройкой каналов
    for b in range(bars):
        root = _CITY_ROOTS[b % 4]
        tones = _CITY_ARPS[b % 4]
        i0 = int(b * bar * SAMPLE_RATE)
        m = min(int(bar * SAMPLE_RATE) + int(0.05 * SAMPLE_RATE), n - i0)
        if m <= 64:
            continue
        t = np.arange(m) / SAMPLE_RATE
        gate = np.minimum(t / 0.25, 1.0) * np.minimum(
            np.maximum((m / SAMPLE_RATE - t) / 0.15, 0.0), 1.0
        )
        for k, freq in enumerate(tones):
            for ch, detune in ((0, 0.9990), (1, 1.0010)):
                vib = 1.0 + 0.0015 * np.sin(2 * np.pi * 0.2 * t + k * 1.3)
                buf[i0 : i0 + m, ch] += (
                    np.sin(2 * np.pi * freq * detune * vib * t)
                    * 0.055 * gate
                )

    # бас восьмыми, арпеджио шестнадцатыми
    eighth = spb / 2.0
    sixteenth = spb / 4.0
    n_eighth = int(duration / eighth)
    for i in range(n_eighth):
        root = _CITY_ROOTS[int(i * eighth // bar) % 4]
        _add_note(
            buf, i * eighth, eighth * 0.95, root / 2.0, 0.30,
            harmonics=((1.0, 1.0), (2.0, 0.40), (3.0, 0.20)),
            attack_s=0.006, decay_s=0.20,
        )
    n_sixteenth = int(duration / sixteenth)
    for i in range(n_sixteenth):
        chord = _CITY_ARPS[int(i * sixteenth // bar) % 4]
        step = i % 8
        idx = step if step < 4 else 6 - step    # вверх-вниз по аккорду
        freq = chord[idx] * 2.0
        pan = ((i % 4) - 1.5) / 1.5 * 0.6
        _add_note(
            buf, i * sixteenth, sixteenth * 1.6, freq, 0.16,
            harmonics=((1.0, 1.0), (2.0, 0.30), (3.0, 0.10)),
            attack_s=0.003, decay_s=0.10, pan=pan,
        )

    # ударные
    n_beat = int(duration / spb)
    for i in range(n_beat):
        _add_kick(buf, i * spb, amp=0.80)
        if i % 4 in (1, 3):                    # 2 и 4 доли такта
            _add_noise_burst(
                buf, i * spb, 0.16, 0.30, 0.0, decay_s=0.13,
                brighten=1, rng=rng,
            )
            _add_note(
                buf, i * spb, 0.09, 190.0, 0.18,
                harmonics=((1.0, 1.0),), attack_s=0.001, decay_s=0.06,
            )
        _add_noise_burst(                       # хэт на оффбит
            buf, i * spb + spb / 2.0, 0.035, 0.11, 0.15,
            decay_s=0.025, brighten=2, rng=rng,
        )
    return buf


def _forest(rng: np.random.Generator, n: int) -> np.ndarray:
    """Лес: мягкий ветер, шорох листвы, птицы с панорамой."""
    buf = np.zeros((n, 2))
    wind_env = _smooth_envelope(rng, n, 6.0, 0.35, 0.95)
    leaves_env = _smooth_envelope(rng, n, 2.8, 0.25, 0.75)
    for ch in (0, 1):
        wind = _shaped_noise(rng, n, tilt=1.3, lo_hz=120, hi_hz=800)
        leaves = _shaped_noise(rng, n, tilt=0.5, lo_hz=1800, hi_hz=6500)
        buf[:, ch] += wind * 0.32 * wind_env + leaves * 0.06 * leaves_env
    t = rng.uniform(0.5, 2.5)
    while t < n / SAMPLE_RATE - 0.5:
        f0 = rng.uniform(1900, 3400)
        pan = rng.uniform(-0.8, 0.8)
        for _ in range(int(rng.integers(2, 5))):
            _add_chirp(
                buf, t, rng.uniform(0.06, 0.14), f0,
                rng.uniform(25, 55), rng.uniform(100, 350),
                rng.uniform(0.10, 0.20), pan,
            )
            t += rng.uniform(0.10, 0.18)
        t += rng.uniform(1.8, 4.5)
    return buf


def _aurora(rng: np.random.Generator, n: int) -> np.ndarray:
    """Сияние: воздушный пад Am7 с вибрато, мерцание, глубокая подложка."""
    buf = np.zeros((n, 2))
    _add_wide_drone(buf, 55.0, 0.16, 8.0, 0.0)
    tones = (220.00, 261.63, 329.63, 392.00)  # A3 C4 E4 G4 (Am7)
    for k, freq in enumerate(tones):
        _add_wide_drone(
            buf, freq * 2.0, 0.085, 5.0 + 2.0 * k, k * 1.9
        )
    for ch in (0, 1):
        shimmer = _shaped_noise(rng, n, tilt=0.6, lo_hz=2500, hi_hz=9000)
        buf[:, ch] += shimmer * 0.045
    return buf


def _snow(rng: np.random.Generator, n: int) -> np.ndarray:
    """Снежная ночь: ветер со свистом, низкий фон, редкие хрустальные блики."""
    buf = np.zeros((n, 2))
    wind_env = _smooth_envelope(rng, n, 5.5, 0.30, 0.95)
    whistle_env = _smooth_envelope(rng, n, 3.2, 0.15, 0.60)
    for ch in (0, 1):
        wind = _shaped_noise(rng, n, tilt=1.5, lo_hz=200, hi_hz=1100)
        whistle = _shaped_noise(rng, n, tilt=0.3, lo_hz=900, hi_hz=2400)
        body = _shaped_noise(rng, n, tilt=2.0, lo_hz=40, hi_hz=160)
        buf[:, ch] += (
            wind * 0.34 * wind_env
            + whistle * 0.10 * whistle_env
            + body * 0.16
        )
    for _ in range(max(1, int(n / SAMPLE_RATE / 3.0))):
        _add_note(
            buf,
            rng.uniform(0, max(0.1, n / SAMPLE_RATE - 1.5)),
            1.4,
            float(rng.uniform(2093, 3136)),
            rng.uniform(0.03, 0.06),
            pan=rng.uniform(-0.7, 0.7),
            harmonics=((1.0, 1.0),),
            attack_s=0.01,
            decay_s=0.5,
        )
    return buf


def _abstract(rng: np.random.Generator, n: int) -> np.ndarray:
    """Абстракция: эволюционирующий пад из расстроенных синусов + текстура."""
    buf = np.zeros((n, 2))
    for k in range(5):
        _add_wide_drone(
            buf,
            float(rng.uniform(90, 520)),
            rng.uniform(0.05, 0.10),
            float(rng.uniform(3.0, 9.0)),
            k * 2.1,
        )
    texture_env = _smooth_envelope(rng, n, 4.0, 0.4, 1.0)
    for ch in (0, 1):
        texture = _shaped_noise(rng, n, tilt=1.2, lo_hz=200, hi_hz=3500)
        buf[:, ch] += texture * 0.10 * texture_env
    pulse_env = _smooth_envelope(rng, n, 1.9, 0.35, 1.0)
    t = np.arange(n) / SAMPLE_RATE
    pulse = np.sin(2 * np.pi * 58.0 * t) * 0.10 * pulse_env
    buf[:, 0] += pulse
    buf[:, 1] += pulse
    return buf


_SOUND_DESIGNERS = {
    "ocean_waves": _ocean,
    "fire": _fire,
    "space": _space,
    "retro_city": _retro_city,
    "forest": _forest,
    "aurora": _aurora,
    "snow": _snow,
    "abstract": _abstract,
}


# ------------------------------------------------------------- фасад


def render_soundtrack(style: str, duration_s: float, seed: int) -> np.ndarray:
    """Саундтрек стиля ``style``: float-стерео (n, 2) в диапазоне [-1, 1]."""
    n = max(1, int(round(duration_s * SAMPLE_RATE)))
    rng = np.random.default_rng([int(seed) & 0xFFFFFFFF, _AUDIO_SEED_SALT])
    designer = _SOUND_DESIGNERS.get(style, _abstract)
    mix = designer(rng, n)

    peak = float(np.max(np.abs(mix)))
    if peak > 1e-9:
        mix *= 0.88 / peak

    # мягкие фейды на входе/выходе, чтобы не щёлкало на стыках
    fade_in = min(n, int(0.06 * SAMPLE_RATE))
    fade_out = min(n - fade_in, int(min(0.9, duration_s * 0.2) * SAMPLE_RATE))
    if fade_in > 0:
        mix[:fade_in] *= np.linspace(0.0, 1.0, fade_in)[:, None]
    if fade_out > 0:
        mix[-fade_out:] *= np.linspace(1.0, 0.0, fade_out)[:, None]
    return mix


def write_soundtrack(path: Path | str, style: str, duration_s: float, seed: int) -> int:
    """Отрендерить саундтрек и записать 16-битный стерео WAV. → байт в кадре."""
    mix = render_soundtrack(style, duration_s, seed)
    pcm = (np.clip(mix, -1.0, 1.0) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SAMPLE_RATE)
        w.writeframes(pcm.tobytes())
    return mix.shape[0]
