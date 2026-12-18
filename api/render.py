"""Vercel Python Function: POST /api/render — рендер видео задачи sora-2.5.com.

Вызывается из /api/generate (Node.js, next/server after()) после создания задачи.
Защищён общим секретом RENDER_SECRET (заголовок x-render-secret).

Пайплайн функции:
  1. проверить секрет и разобрать JSON задачи;
  2. скачать фото (если это Image-To-Video) во /tmp;
  3. отрендерить кадры (render_video.py: numpy + Pillow) и закодировать
     mp4 (libx264 + AAC) статическим ffmpeg из пакета imageio-ffmpeg;
  4. загрузить mp4 в Vercel Blob (REST API, TTL 7 дней);
  5. обновить задачу в Postgres (Neon): succeeded/failed + возврат квот при ошибке.

Локальный тест (без Blob и базы):
    python3 api/render.py --local --payload payload.json --out /tmp/out.mp4
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
import urllib.request
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)  # импорт render_video / track_audio из той же папки

import imageio_ffmpeg  # noqa: E402
import psycopg2  # noqa: E402

from _render_video import Renderer, RenderPlan, detect_style  # noqa: E402

WATERMARK_PATH = os.path.join(HERE, "assets", "watermark.png")

BLOB_API_URL = "https://vercel.com/api/blob"
BLOB_API_VERSION = "13"  # сверено с @vercel/blob 1.x (BLOB_API_VERSION)
VIDEO_TTL_DAYS = 7       # видео автоматически удаляется из Blob через 7 дней

# Должно совпадать с DAILY_QUOTA в src/lib/models.ts
DAILY_QUOTA = 40
# Внутренний страховочный таймаут меньше лимита функции (300 c на Hobby)
RENDER_DEADLINE_SEC = 270


class RenderTimeout(RuntimeError):
    pass


# ------------------------------------------------------------------ входы


def _download_to_tmp(url: str, job_id: str) -> str:
    """Скачать файл (фото) во /tmp и вернуть путь."""
    data = urllib.request.urlopen(url, timeout=60).read()
    ext = _sniff_image_ext(data)
    if ext is None:
        raise RuntimeError("Фото по ссылке не является JPEG/PNG/WebP")
    path = os.path.join("/tmp", f"{job_id}_input.{ext}")
    with open(path, "wb") as f:
        f.write(data)
    return path


def _sniff_image_ext(b: bytes) -> str | None:
    if len(b) >= 3 and b[0] == 0xFF and b[1] == 0xD8 and b[2] == 0xFF:
        return "jpg"
    if (
        len(b) >= 8
        and b[0] == 0x89 and b[1] == 0x50 and b[2] == 0x4E and b[3] == 0x47
        and b[4] == 0x0D and b[5] == 0x0A and b[6] == 0x1A and b[7] == 0x0A
    ):
        return "png"
    if len(b) >= 12 and b[0:4] == b"RIFF" and b[8:12] == b"WEBP":
        return "webp"
    return None


# ------------------------------------------------------------------ база


def _db_url() -> str | None:
    return os.environ.get("POSTGRES_URL") or os.environ.get("POSTGRES_PRISMA_URL")


def _db_connect():
    url = _db_url()
    if not url:
        raise RuntimeError(
            "POSTGRES_URL не задан: база Vercel Postgres не подключена к проекту"
        )
    return psycopg2.connect(url)


def _db_update(conn, sql: str, params: tuple) -> None:
    with conn.cursor() as cur:
        cur.execute(sql, params)
    conn.commit()


def _mark_rendering(conn, job_id: str) -> None:
    _db_update(
        conn,
        'UPDATE "Job" SET status=%s, phase=%s, progress=1, "updatedAt"=NOW() WHERE id=%s',
        ("rendering", "Рендеринг кадров", job_id),
    )


def _mark_progress(conn, job_id: str, pct: int) -> None:
    _db_update(
        conn,
        'UPDATE "Job" SET progress=%s, "updatedAt"=NOW() WHERE id=%s',
        (pct, job_id),
    )


def _mark_style(conn, job_id: str, style: str) -> None:
    _db_update(
        conn,
        'UPDATE "Job" SET style=%s, "updatedAt"=NOW() WHERE id=%s',
        (style, job_id),
    )


def _mark_success(conn, job_id: str, video_url: str, render_ms: int) -> None:
    _db_update(
        conn,
        'UPDATE "Job" SET status=%s, phase=%s, progress=100, "videoPath"=%s, '
        '"renderMs"=%s, "updatedAt"=NOW() WHERE id=%s',
        ("succeeded", "Готово", video_url, render_ms, job_id),
    )


def _mark_failed(conn, job_id: str, error: str, quota_cost: int) -> None:
    _db_update(
        conn,
        'UPDATE "Job" SET status=%s, phase=%s, progress=0, error=%s, "updatedAt"=NOW() WHERE id=%s',
        ("failed", "Ошибка", error[:900], job_id),
    )
    # возврат квот за неудавшуюся генерацию
    _db_update(
        conn,
        'UPDATE "QuotaState" SET remaining=LEAST(%s, remaining+%s) WHERE id=1',
        (DAILY_QUOTA, quota_cost),
    )


# ------------------------------------------------------------------ Blob


def _blob_token() -> str:
    token = os.environ.get("BLOB_READ_WRITE_TOKEN")
    if not token:
        raise RuntimeError(
            "BLOB_READ_WRITE_TOKEN не задан: хранилище Vercel Blob не подключено к проекту"
        )
    return token


def _blob_store_id(token: str) -> str:
    # формат токена: vercel_blob_rw_<storeId>_<suffix>  (сверено с @vercel/blob)
    return token.split("_")[3]


def _blob_upload_bytes(pathname: str, data: bytes, content_type: str, ttl_days: int) -> str:
    """Загрузить файл в Vercel Blob напрямую через REST API и вернуть публичный URL."""
    token = _blob_token()
    from urllib.parse import quote

    req = urllib.request.Request(
        f"{BLOB_API_URL}/?pathname={quote(pathname, safe='')}",
        data=data,
        method="PUT",
        headers={
            "authorization": f"Bearer {token}",
            "x-vercel-blob-access": "public",
            "x-vercel-blob-store-id": _blob_store_id(token),
            "x-api-blob-request-id": f"{_blob_store_id(token)}:{int(time.time() * 1000)}:pyrender",
            "x-api-blob-request-attempt": "0",
            "x-api-version": BLOB_API_VERSION,
            "x-content-type": content_type,
            "x-add-random-suffix": "0",
            "x-ttl-days": str(ttl_days),
        },
    )
    with urllib.request.urlopen(req, timeout=180) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    url = body.get("url")
    if not url:
        raise RuntimeError(f"Blob не вернул url в ответе: {str(body)[:300]}")
    return url


# ------------------------------------------------------------------ рендер


def process_job(payload: dict, skip_upload: bool = False, skip_db: bool = False,
                out_path: str | None = None) -> dict:
    """Полный цикл одной задачи. Возвращает JSON-ответ функции."""
    job_id = str(payload["jobId"])
    prompt = str(payload["prompt"])
    seed = int(payload["seed"]) & 0x7FFFFFFF
    width, height, fps = int(payload["width"]), int(payload["height"]), int(payload["fps"])
    duration = float(payload["duration"])
    bitrate = int(payload["bitrate"])
    quota_cost = int(payload.get("quotaCost", 0))
    image_url = payload.get("imageUrl") or None

    conn = None
    started = time.time()
    is_local = out_path is not None
    tmp_out = out_path or os.path.join("/tmp", f"{job_id}.mp4")
    tmp_image: str | None = None
    style = None

    try:
        if not skip_db:
            conn = _db_connect()
            _mark_rendering(conn, job_id)

        if image_url:
            tmp_image = _download_to_tmp(image_url, job_id)

        style = detect_style(prompt)

        def on_progress(p: float) -> None:
            if time.time() - started > RENDER_DEADLINE_SEC:
                raise RenderTimeout("рендер превысил внутренний лимит времени (270 c)")
            if conn is not None:
                pct = int(p * 100)
                if pct >= 3 and pct % 10 == 0:
                    try:
                        _mark_progress(conn, job_id, min(pct, 99))
                    except Exception:
                        pass

        plan = RenderPlan(
            prompt=prompt,
            style=style,
            seed=seed,
            duration_s=duration,
            fps=fps,
            width=width,
            height=height,
            bitrate_kbps=bitrate,
            image_path=tmp_image,
            audio=True,
            watermark_path=WATERMARK_PATH,
            ffmpeg_bin=imageio_ffmpeg.get_ffmpeg_exe(),
        )

        if not skip_db and style:
            try:
                _mark_style(conn, job_id, style)
            except Exception:
                pass

        renderer = Renderer(plan, progress_cb=on_progress)
        renderer.run(Path(tmp_out))

        video_url = tmp_out
        if not skip_upload:
            with open(tmp_out, "rb") as f:
                data = f.read()
            if len(data) < 1024:
                raise RuntimeError("Файл видео пуст или повреждён")
            video_url = _blob_upload_bytes(
                f"videos/{job_id}.mp4", data, "video/mp4", VIDEO_TTL_DAYS
            )

        render_ms = int((time.time() - started) * 1000)
        if not skip_db and conn is not None:
            _mark_success(conn, job_id, video_url, render_ms)
        return {"ok": True, "url": video_url, "style": style, "renderMs": render_ms}
    except Exception as exc:
        if not skip_db and conn is not None:
            try:
                _mark_failed(conn, job_id, f"{exc}", quota_cost)
            except Exception:
                pass
        return {"ok": False, "error": f"{exc}"}
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass
        for p in (tmp_out, tmp_image):
            if p and os.path.exists(p) and not (p == tmp_out and is_local):
                try:
                    os.unlink(p)
                except Exception:
                    pass


# ------------------------------------------------------------------ ASGI app


async def app(scope, receive, send):
    """Чистое ASGI-приложение (без фреймворков) для Vercel Python runtime."""
    if scope["type"] != "http":
        return
    path = scope.get("path", "")
    method = scope.get("method", "").upper()

    if not path.endswith("/api/render"):
        await _send_json(send, 404, {"error": "Неизвестный путь"})
        return
    if method != "POST":
        await _send_json(send, 405, {"error": "Только POST"})
        return

    secret = os.environ.get("RENDER_SECRET", "")
    headers = {
        k.decode("latin-1").lower(): v.decode("latin-1")
        for k, v in scope.get("headers", [])
    }
    if not secret or headers.get("x-render-secret") != secret:
        await _send_json(send, 401, {"error": "Неверный секрет рендерера"})
        return

    body = b""
    while True:
        message = await receive()
        body += message.get("body", b"")
        if not message.get("more_body", False):
            break
    try:
        payload = json.loads(body.decode("utf-8"))
    except Exception:
        await _send_json(send, 400, {"error": "Некорректный JSON"})
        return

    result = await asyncio.to_thread(process_job, payload)
    await _send_json(send, 200 if result.get("ok") else 500, result)


async def _send_json(send, status: int, payload: dict) -> None:
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    await send({
        "type": "http.response.start",
        "status": status,
        "headers": [(b"content-type", b"application/json; charset=utf-8")],
    })
    await send({"type": "http.response.body", "body": body})


# ------------------------------------------------------------------ CLI (тест)


if __name__ == "__main__":
    import argparse
    from pathlib import Path

    ap = argparse.ArgumentParser(description="Локальный тест api/render.py")
    ap.add_argument("--local", action="store_true")
    ap.add_argument("--payload", required=True, help="JSON-файл с полями задачи")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    with open(args.payload, "r", encoding="utf-8") as f:
        p = json.load(f)
    res = process_job(p, skip_upload=True, skip_db=True, out_path=args.out)
    print(json.dumps(res, ensure_ascii=False))
    Path(args.out).chmod(0o644)
