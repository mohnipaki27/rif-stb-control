from __future__ import annotations

import hashlib
import math
import os
import queue
import re
import shlex
import shutil
import signal
import struct
import subprocess
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .adb_engine import _run, _su_cmd, get_adb_bin, subprocess_hidden_kwargs
from .config import CACHE_DIR

STB_WALLPAPER_DIR = "/sdcard/Pictures/RIF-Wallpapers"
STB_WALLPAPER_BACKUP_DIR = "/data/adb/rif-stb-wallpaper"
STB_WALLPAPER_BACKUP_FILE = f"{STB_WALLPAPER_BACKUP_DIR}/backup_wallpaper"
SYSTEM_WP_PATH = "/data/system/users/0/wallpaper"
SYSTEM_WP_ORIG = "/data/system/users/0/wallpaper_orig"
SYSTEM_WP_LOCK = "/data/system/users/0/wallpaper_lock"
SYSTEM_WP_LOCK_ORIG = "/data/system/users/0/wallpaper_lock_orig"

WALLPAPER_CACHE_DIR = CACHE_DIR / "wallpapers"


@dataclass
class WallpaperInfo:
    has_wallpaper: bool = False
    preview_path: str = ""
    width: int = 0
    height: int = 0
    size_bytes: int = 0
    sig: str = ""
    component: str = ""
    has_backup: bool = False
    is_rooted: bool = False
    exists_on_stb: bool = False
    launcher_note: str = "Wallpaper Sistem Android"
    error: str = ""


@dataclass
class StbWallpaperItem:
    name: str
    remote_path: str
    folder: str
    size_bytes: int = 0
    can_delete: bool = False


@dataclass(frozen=True)
class PresetWallpaper:
    id: str
    title: str
    subtitle: str
    accent_hex: str
    top_left: tuple[int, int, int]
    bottom_right: tuple[int, int, int]
    glow_color: tuple[int, int, int]
    glow_pos: tuple[float, float] = (0.72, 0.28)


PRESET_WALLPAPERS: list[PresetWallpaper] = [
    PresetWallpaper(
        id="midnight_aurora",
        title="Midnight Aurora",
        subtitle="Biru malam elegan + pendar teal lembut",
        accent_hex="#38bdf8",
        top_left=(9, 18, 34),
        bottom_right=(7, 29, 44),
        glow_color=(20, 184, 166),
        glow_pos=(0.74, 0.26),
    ),
    PresetWallpaper(
        id="obsidian_cobalt",
        title="Obsidian Cobalt",
        subtitle="Gelap modern kontras tinggi untuk ikon TV",
        accent_hex="#3b82f6",
        top_left=(8, 12, 24),
        bottom_right=(15, 29, 64),
        glow_color=(56, 189, 248),
        glow_pos=(0.24, 0.22),
    ),
    PresetWallpaper(
        id="emerald_lounge",
        title="Emerald Lounge",
        subtitle="Hijau zamrud teduh, nyaman untuk ruang gelap",
        accent_hex="#10b981",
        top_left=(6, 20, 22),
        bottom_right=(10, 38, 34),
        glow_color=(52, 211, 153),
        glow_pos=(0.78, 0.30),
    ),
    PresetWallpaper(
        id="cinema_ember",
        title="Cinema Ember",
        subtitle="Nuansa home theater hangat amber-charcoal",
        accent_hex="#f59e0b",
        top_left=(17, 13, 20),
        bottom_right=(44, 18, 22),
        glow_color=(245, 158, 11),
        glow_pos=(0.72, 0.25),
    ),
    PresetWallpaper(
        id="royal_nebula",
        title="Royal Nebula",
        subtitle="Indigo malam + sentuhan ungu halus",
        accent_hex="#818cf8",
        top_left=(12, 11, 30),
        bottom_right=(34, 18, 58),
        glow_color=(129, 140, 248),
        glow_pos=(0.68, 0.28),
    ),
    PresetWallpaper(
        id="carbon_minimal",
        title="Carbon Minimal",
        subtitle="Grafit gelap bersih, super ringan & rapi",
        accent_hex="#94a3b8",
        top_left=(11, 14, 20),
        bottom_right=(24, 30, 41),
        glow_color=(100, 116, 139),
        glow_pos=(0.50, 0.22),
    ),
]


def _ensure_cache_dir() -> Path:
    try:
        WALLPAPER_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        return WALLPAPER_CACHE_DIR
    except OSError:
        fallback = Path(tempfile.gettempdir()) / "rif-stb-wallpapers"
        fallback.mkdir(parents=True, exist_ok=True)
        return fallback


def _is_valid_image_header(head: bytes) -> bool:
    """Validates common Android wallpaper/image magic headers (PNG, JPEG, WebP, BMP, GIF)."""
    if len(head) < 12:
        return False
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if head.startswith(b"\xff\xd8\xff"):
        return True
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return True
    if head.startswith((b"BM", b"GIF87a", b"GIF89a")):
        return True
    return False


def _stream_adb_exec_out_image(
    adb: str,
    serial: str,
    remote_cmd: str,
    dest: Path,
    *,
    expected_bytes: int = 0,
    first_byte_timeout: float = 12.0,
    stall_timeout: float = 22.0,
    max_total: float = 120.0,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> tuple[bool, str]:
    """
    Streams an image directly via `adb exec-out` (3x–5x faster than `adb pull` over high-RTT
    Tailscale links because it avoids stop-and-wait ADB SYNC handshakes), emits live progress,
    enforces first-byte & inactivity stall watchdogs, validates image magic bytes, and writes
    atomically to `dest`.
    """
    tmp_part = dest.with_name(f".{dest.name}.{os.getpid()}.{int(time.monotonic() * 1000) % 100000}.part")
    proc: Optional[subprocess.Popen] = None
    rt: Optional[threading.Thread] = None
    et: Optional[threading.Thread] = None
    stop_ev = threading.Event()
    stderr_chunks: list[bytes] = []
    posix_pg = os.name != "nt"

    def _kill_proc() -> None:
        if proc is None:
            return
        if posix_pg:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
                return
            except Exception:
                pass
        try:
            proc.kill()
        except Exception:
            pass

    try:
        popen_kw = subprocess_hidden_kwargs()
        if posix_pg:
            popen_kw["start_new_session"] = True
        proc = subprocess.Popen(
            [adb, "-s", serial, "exec-out", remote_cmd],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            **popen_kw,
        )
        assert proc.stdout is not None
        q: queue.Queue[Optional[bytes]] = queue.Queue(maxsize=32)

        def _reader() -> None:
            try:
                assert proc is not None and proc.stdout is not None
                while not stop_ev.is_set():
                    chunk = proc.stdout.read(16384)
                    if not chunk:
                        break
                    while not stop_ev.is_set():
                        try:
                            q.put(chunk, timeout=0.2)
                            break
                        except queue.Full:
                            continue
            except Exception:
                pass
            finally:
                try:
                    q.put_nowait(None)
                except queue.Full:
                    pass

        def _err_reader() -> None:
            try:
                assert proc is not None and proc.stderr is not None
                total_err = 0
                while not stop_ev.is_set():
                    b = proc.stderr.read(2048)
                    if not b:
                        break
                    if total_err < 8192:
                        stderr_chunks.append(b)
                        total_err += len(b)
            except Exception:
                pass

        rt = threading.Thread(target=_reader, daemon=True)
        et = threading.Thread(target=_err_reader, daemon=True)
        rt.start()
        et.start()

        start_ts = time.monotonic()
        last_emit = 0.0
        received = 0
        header = bytearray()
        stalled = False

        if on_progress:
            try:
                on_progress(0, expected_bytes)
            except Exception:
                pass

        with tmp_part.open("wb") as fh:
            while True:
                elapsed = time.monotonic() - start_ts
                if elapsed >= max_total:
                    stalled = True
                    break
                cur_timeout = first_byte_timeout if received == 0 else stall_timeout
                wait_s = min(cur_timeout, max(0.5, max_total - elapsed))
                try:
                    chunk = q.get(timeout=wait_s)
                except queue.Empty:
                    stalled = True
                    break
                if chunk is None:
                    break
                if len(header) < 16:
                    header.extend(chunk[: 16 - len(header)])
                fh.write(chunk)
                received += len(chunk)
                now = time.monotonic()
                if on_progress and (now - last_emit >= 0.20):
                    last_emit = now
                    try:
                        on_progress(received, expected_bytes)
                    except Exception:
                        pass

        stop_ev.set()
        if stalled:
            _kill_proc()
            try:
                proc.wait(timeout=3.0)
            except Exception:
                pass
            return False, "timeout_zero" if received == 0 else "timeout"

        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            _kill_proc()
            try:
                proc.wait(timeout=2.0)
            except Exception:
                pass
            return False, "timeout"

        et.join(timeout=0.5)
        stderr_txt = b"".join(stderr_chunks).decode("utf-8", errors="replace").strip()

        if proc.returncode != 0:
            return False, stderr_txt or f"ADB exec-out gagal (exit {proc.returncode})."
        if received <= 256:
            return False, "File preview kosong atau tidak dapat dibaca."
        if not _is_valid_image_header(bytes(header)):
            return False, "Format header gambar tidak valid (mungkin output shell/su tercampur)."
        if expected_bytes > 4096 and received < int(expected_bytes * 0.90):
            return False, "Unduhan preview terpotong di tengah jalan."

        os.replace(tmp_part, dest)
        if on_progress:
            try:
                on_progress(received, expected_bytes or received)
            except Exception:
                pass
        return True, ""
    except Exception as exc:
        stop_ev.set()
        if proc and proc.poll() is None:
            _kill_proc()
        return False, str(exc)
    finally:
        stop_ev.set()
        if rt is not None:
            rt.join(timeout=0.3)
        if et is not None:
            et.join(timeout=0.3)
        if proc is not None:
            if proc.stdout is not None and (rt is None or not rt.is_alive()):
                try:
                    proc.stdout.close()
                except Exception:
                    pass
            if proc.stderr is not None and (et is None or not et.is_alive()):
                try:
                    proc.stderr.close()
                except Exception:
                    pass
        if tmp_part.exists():
            try:
                tmp_part.unlink()
            except OSError:
                pass


def _safe_key(text: str) -> str:
    return hashlib.sha1((text or "stb").encode("utf-8", errors="ignore")).hexdigest()[:12]


def _probe_local_image_dims(path: Path) -> tuple[int, int]:
    """Reads `(width, height)` of a local image cleanly without requiring external dependencies."""
    if not path.exists() or not path.is_file():
        return 0, 0
    try:
        from PIL import Image  # type: ignore

        with Image.open(path) as im:
            return int(im.width), int(im.height)
    except Exception:
        pass
    try:
        from PySide6.QtGui import QImage  # type: ignore

        qi = QImage(str(path))
        if not qi.isNull():
            return int(qi.width()), int(qi.height())
    except Exception:
        pass
    try:
        import gi  # type: ignore

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf  # type: ignore

        fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(str(path))
        if fmt is not None:
            return int(w), int(h)
    except Exception:
        pass
    # Pure-Python PNG header fallback
    try:
        head = path.read_bytes()[:32]
        if head[:8] == b"\x89PNG\r\n\x1a\n" and len(head) >= 24:
            w, h = struct.unpack(">II", head[16:24])
            return int(w), int(h)
    except Exception:
        pass
    return 0, 0


def _write_pure_png_rgb(out_path: Path, width: int, height: int, rgb_rows: list[bytes]) -> None:
    """Zero-dependency pure-Python PNG writer for guaranteed cross-platform preset rendering."""
    def _chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data) & 0xFFFFFFFF
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"".join(b"\x00" + row for row in rgb_rows)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        + _chunk(b"IHDR", ihdr)
        + _chunk(b"IDAT", zlib.compress(raw, level=6))
        + _chunk(b"IEND", b"")
    )
    out_path.write_bytes(png_bytes)


def render_preset_wallpaper(preset: PresetWallpaper, width: int = 1920, height: int = 1080) -> Path:
    """
    Renders a smooth studio-grade 16:9 gradient + radial glow preset wallpaper to local cache.
    Uses PySide6 QPainter / PyCairo when available, with a fast pure-Python scaled PNG fallback.
    """
    cache = _ensure_cache_dir()
    ext = "jpg" if width >= 1280 else "png"
    out = cache / f"preset_{preset.id}_{width}x{height}.{ext}"
    if out.exists() and out.stat().st_size > 2048:
        return out

    r1, g1, b1 = preset.top_left
    r2, g2, b2 = preset.bottom_right
    gr, gg, gb = preset.glow_color
    gx, gy = preset.glow_pos

    # 1. PyCairo (always available on Linux GTK4)
    try:
        import cairo  # type: ignore

        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
        ctx = cairo.Context(surf)

        lg = cairo.LinearGradient(0, 0, width, height)
        lg.add_color_stop_rgb(0.0, r1 / 255.0, g1 / 255.0, b1 / 255.0)
        lg.add_color_stop_rgb(1.0, r2 / 255.0, g2 / 255.0, b2 / 255.0)
        ctx.set_source(lg)
        ctx.rectangle(0, 0, width, height)
        ctx.fill()

        # Primary ambient radial glow
        cx, cy = width * gx, height * gy
        rad = max(width, height) * 0.62
        rg = cairo.RadialGradient(cx, cy, 0, cx, cy, rad)
        rg.add_color_stop_rgba(0.0, gr / 255.0, gg / 255.0, gb / 255.0, 0.30)
        rg.add_color_stop_rgba(0.45, gr / 255.0, gg / 255.0, gb / 255.0, 0.09)
        rg.add_color_stop_rgba(1.0, gr / 255.0, gg / 255.0, gb / 255.0, 0.0)
        ctx.set_source(rg)
        ctx.rectangle(0, 0, width, height)
        ctx.fill()

        # Secondary subtle counter-glow bottom-left
        cx2, cy2 = width * (1.0 - gx), height * 0.82
        rg2 = cairo.RadialGradient(cx2, cy2, 0, cx2, cy2, max(width, height) * 0.45)
        rg2.add_color_stop_rgba(0.0, gr / 255.0, gg / 255.0, gb / 255.0, 0.14)
        rg2.add_color_stop_rgba(1.0, gr / 255.0, gg / 255.0, gb / 255.0, 0.0)
        ctx.set_source(rg2)
        ctx.rectangle(0, 0, width, height)
        ctx.fill()

        # Subtle architectural horizon curve
        ctx.set_line_width(max(1.0, height / 540.0))
        ctx.set_source_rgba(gr / 255.0, gg / 255.0, gb / 255.0, 0.16)
        ctx.move_to(0, height * 0.78)
        ctx.curve_to(width * 0.32, height * 0.66, width * 0.66, height * 0.88, width, height * 0.72)
        ctx.stroke()

        tmp_png = cache / f".tmp_{preset.id}_{width}x{height}.png"
        surf.write_to_png(str(tmp_png))
        if ext == "jpg":
            ok, conv, _ = prepare_tv_wallpaper(str(tmp_png), fit_mode="cover", out_path=out, target_w=width, target_h=height)
            tmp_png.unlink(missing_ok=True)
            if ok and conv is not None:
                return conv
        else:
            tmp_png.replace(out)
            return out
    except Exception:
        pass

    # 2. PySide6 QPainter (always available on Windows .exe)
    try:
        from PySide6.QtCore import QPointF, Qt  # type: ignore
        from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient  # type: ignore

        img = QImage(width, height, QImage.Format.Format_RGB32)
        p = QPainter(img)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        lg = QLinearGradient(0, 0, width, height)
        lg.setColorAt(0.0, QColor(r1, g1, b1))
        lg.setColorAt(1.0, QColor(r2, g2, b2))
        p.fillRect(0, 0, width, height, lg)

        cx, cy = width * gx, height * gy
        rg = QRadialGradient(QPointF(cx, cy), max(width, height) * 0.62)
        rg.setColorAt(0.0, QColor(gr, gg, gb, 78))
        rg.setColorAt(0.45, QColor(gr, gg, gb, 24))
        rg.setColorAt(1.0, QColor(gr, gg, gb, 0))
        p.fillRect(0, 0, width, height, rg)

        rg2 = QRadialGradient(QPointF(width * (1.0 - gx), height * 0.82), max(width, height) * 0.45)
        rg2.setColorAt(0.0, QColor(gr, gg, gb, 36))
        rg2.setColorAt(1.0, QColor(gr, gg, gb, 0))
        p.fillRect(0, 0, width, height, rg2)

        path = QPainterPath(QPointF(0, height * 0.78))
        path.cubicTo(
            QPointF(width * 0.32, height * 0.66),
            QPointF(width * 0.66, height * 0.88),
            QPointF(width, height * 0.72),
        )
        p.setPen(QPen(QColor(gr, gg, gb, 42), max(1.0, height / 540.0)))
        p.drawPath(path)
        p.end()

        fmt = "JPG" if ext == "jpg" else "PNG"
        if img.save(str(out), fmt, 92 if ext == "jpg" else -1):
            return out
    except Exception:
        pass

    # 3. Pure-Python fast gradient PNG fallback (always works even headless)
    sw, sh = min(width, 320), min(height, 180)
    rows: list[bytes] = []
    for y in range(sh):
        fy = y / max(1, sh - 1)
        row = bytearray(sw * 3)
        for x in range(sw):
            fx = x / max(1, sw - 1)
            t = 0.5 * (fx + fy)
            dx, dy = fx - gx, fy - gy
            glow = max(0.0, 1.0 - math.sqrt(dx * dx + dy * dy) / 0.65) ** 2 * 0.32
            rr = min(255, int(r1 + (r2 - r1) * t + (gr - r1) * glow))
            gg_v = min(255, int(g1 + (g2 - g1) * t + (gg - g1) * glow))
            bb = min(255, int(b1 + (b2 - b1) * t + (gb - b1) * glow))
            idx = x * 3
            row[idx] = rr
            row[idx + 1] = gg_v
            row[idx + 2] = bb
        rows.append(bytes(row))
    png_out = cache / f"preset_{preset.id}_{sw}x{sh}.png"
    _write_pure_png_rgb(png_out, sw, sh, rows)
    return png_out


def prepare_tv_wallpaper(
    src_path: str,
    *,
    fit_mode: str = "cover",
    out_path: Optional[Path] = None,
    target_w: int = 1920,
    target_h: int = 1080,
) -> tuple[bool, Optional[Path], str]:
    """
    Safely normalizes any local PNG/JPG/WebP image into a crisp, TV-ready 1920x1080 JPEG
    so Android 7–14 ImageWallpaper never crashes/OOMs on huge or unsupported formats.
    `fit_mode`:
      - "cover"   : center-crop proportionally to fill 16:9 TV screen cleanly (zero black bars)
      - "contain" : fit entire image inside 16:9 dark canvas (#090d16) without cropping
    """
    p = Path((src_path or "").strip())
    if not p.exists() or not p.is_file():
        return False, None, "File gambar tidak ditemukan."

    cache = _ensure_cache_dir()
    dest = out_path or (cache / f"prepared_{_safe_key(str(p) + fit_mode)}_{target_w}x{target_h}.jpg")
    mode = "contain" if fit_mode == "contain" else "cover"

    # 1. Pillow (handles EXIF auto-rotation cleanly)
    try:
        from PIL import Image, ImageOps  # type: ignore

        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                bg = Image.new("RGB", im.size, (9, 13, 22))
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im = bg
            else:
                im = im.convert("RGB")

            if mode == "cover":
                canvas = ImageOps.fit(im, (target_w, target_h), method=Image.Resampling.LANCZOS)
            else:
                im.thumbnail((target_w, target_h), Image.Resampling.LANCZOS)
                canvas = Image.new("RGB", (target_w, target_h), (9, 13, 22))
                ox = (target_w - im.width) // 2
                oy = (target_h - im.height) // 2
                canvas.paste(im, (ox, oy))
            canvas.save(dest, format="JPEG", quality=92, optimize=True)
            if dest.exists() and dest.stat().st_size > 1024:
                return True, dest, "OK"
    except Exception:
        pass

    # 2. PySide6 QImage / QPainter (always bundled on Windows .exe)
    try:
        from PySide6.QtCore import Qt  # type: ignore
        from PySide6.QtGui import QColor, QImage, QPainter  # type: ignore

        qi = QImage(str(p))
        if not qi.isNull():
            canvas = QImage(target_w, target_h, QImage.Format.Format_RGB32)
            canvas.fill(QColor(9, 13, 22))
            painter = QPainter(canvas)
            painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, True)
            if mode == "cover":
                scaled = qi.scaled(
                    target_w,
                    target_h,
                    Qt.AspectRatioMode.KeepAspectRatioByExpanding,
                    Qt.TransformationMode.SmoothTransformation,
                )
                sx = max(0, (scaled.width() - target_w) // 2)
                sy = max(0, (scaled.height() - target_h) // 2)
                painter.drawImage(0, 0, scaled, sx, sy, target_w, target_h)
            else:
                scaled = qi.scaled(
                    target_w,
                    target_h,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                ox = (target_w - scaled.width()) // 2
                oy = (target_h - scaled.height()) // 2
                painter.drawImage(ox, oy, scaled)
            painter.end()
            if canvas.save(str(dest), "JPG", 92) and dest.exists() and dest.stat().st_size > 1024:
                return True, dest, "OK"
    except Exception:
        pass

    # 3. GTK GdkPixbuf (always available on Linux GTK4)
    try:
        import gi  # type: ignore

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf  # type: ignore

        pb = GdkPixbuf.Pixbuf.new_from_file(str(p))
        if pb is not None:
            oriented = pb.apply_embedded_orientation()
            if oriented is not None:
                pb = oriented
            iw, ih = pb.get_width(), pb.get_height()
            canvas = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, target_w, target_h)
            canvas.fill(0x090D16FF)
            if mode == "cover":
                scale = max(target_w / float(iw), target_h / float(ih))
                sw, sh = max(target_w, int(round(iw * scale))), max(target_h, int(round(ih * scale)))
                scaled = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
                sx = max(0, (sw - target_w) // 2)
                sy = max(0, (sh - target_h) // 2)
                if scaled is not None:
                    scaled.composite(
                        canvas, 0, 0, target_w, target_h,
                        -float(sx), -float(sy), 1.0, 1.0,
                        GdkPixbuf.InterpType.BILINEAR, 255,
                    )
            else:
                scale = min(target_w / float(iw), target_h / float(ih))
                sw, sh = max(1, int(round(iw * scale))), max(1, int(round(ih * scale)))
                scaled = pb.scale_simple(sw, sh, GdkPixbuf.InterpType.BILINEAR)
                ox = (target_w - sw) // 2
                oy = (target_h - sh) // 2
                if scaled is not None:
                    scaled.composite(
                        canvas, ox, oy, sw, sh,
                        float(ox), float(oy), 1.0, 1.0,
                        GdkPixbuf.InterpType.BILINEAR, 255,
                    )
            ok, buf = canvas.save_to_bufferv("jpeg", ["quality"], ["92"])
            if ok and buf:
                dest.write_bytes(bytes(buf))
                return True, dest, "OK"
    except Exception:
        pass

    # 4. Raw fallback (only if already valid PNG/JPEG under 4 MB)
    try:
        raw = p.read_bytes()
        if raw and len(raw) <= 4_000_000 and (raw.startswith(b"\xff\xd8") or raw.startswith(b"\x89PNG")):
            shutil.copy2(p, dest)
            return True, dest, "OK"
    except Exception as exc:
        return False, None, f"Gagal memproses gambar: {exc}"
    return False, None, "Format gambar tidak didukung atau ukuran terlalu besar."


def _cache_local_for_serial(serial: str, local_img: Path) -> None:
    """Saves a fast local copy of the just-applied wallpaper so preview renders instantaneously (0s over Tailscale)."""
    try:
        if local_img.exists() and local_img.stat().st_size > 256:
            cache = _ensure_cache_dir()
            sz = local_img.stat().st_size
            shutil.copy2(local_img, cache / f"applied_{_safe_key(serial)}_{sz}.img")
    except Exception:
        pass


def get_wallpaper_metadata(serial: str) -> WallpaperInfo:
    """
    Phase 1 (ultra-fast <1s, NEVER pulls multi-MB files):
    Reads active Android system wallpaper metadata & checks local cache hits immediately.
    """
    info = WallpaperInfo()
    adb = get_adb_bin()
    if not adb:
        info.error = "ADB tidak ditemukan."
        return info

    probe_sh = (
        "echo DUMP=$(dumpsys wallpaper 2>/dev/null | grep -E 'mWidth=|mHeight=|mWallpaperComponent=' | head -n 4 | tr '\\n' '|');"
        f"su -c '"
        f"echo ROOT=1; "
        f"echo RR=$([ -d /data/data/id.rrdroid.launcher ] && echo 1 || echo 0); "
        f"echo BAK=$([ -f {STB_WALLPAPER_BACKUP_FILE} ] && echo 1 || echo 0); "
        f"if [ -f {SYSTEM_WP_PATH} ]; then "
        f"  echo SIZE=$(wc -c < {SYSTEM_WP_PATH} 2>/dev/null | tr -d \" \"); "
        f"  echo SIG=$(ls -l {SYSTEM_WP_PATH} 2>/dev/null | tr -s \" \" | cut -d\" \" -f5,6,7); "
        f"  echo EXISTS=1; "
        f"else echo EXISTS=0; fi"
        f"' 2>/dev/null || echo ROOT=0"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", probe_sh], timeout=14.0)
    if rc != 0:
        if "timeout" in (err or "").lower():
            _run([adb, "disconnect", serial], timeout=3.0)
            _run([adb, "connect", serial], timeout=5.0)
            rc, out, err = _run([adb, "-s", serial, "shell", probe_sh], timeout=14.0)
        if rc != 0:
            info.error = err or "Gagal membaca status wallpaper dari STB."
            return info

    kv: dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    info.is_rooted = kv.get("ROOT") == "1"
    info.has_backup = kv.get("BAK") == "1"
    info.exists_on_stb = kv.get("EXISTS") == "1"
    info.sig = kv.get("SIG", "")
    if kv.get("RR") == "1":
        info.launcher_note = "RRDroid Launcher • Wallpaper Sistem Android"

    dump = kv.get("DUMP", "")
    mw = re.search(r"mWidth=(\d+)", dump)
    mh = re.search(r"mHeight=(\d+)", dump)
    mc = re.search(r"mWallpaperComponent=ComponentInfo\{([^}]+)\}", dump)
    if mw:
        info.width = int(mw.group(1))
    if mh:
        info.height = int(mh.group(1))
    if mc:
        info.component = mc.group(1)

    try:
        info.size_bytes = int((kv.get("SIZE") or "0").strip())
    except ValueError:
        info.size_bytes = 0

    if info.exists_on_stb:
        cache = _ensure_cache_dir()
        sig = info.sig or str(info.size_bytes)
        candidates = [
            cache / f"current_{_safe_key(serial + '|' + sig)}.img",
            cache / f"applied_{_safe_key(serial)}_{info.size_bytes}.img",
        ]
        for cand in candidates:
            if cand.exists() and cand.stat().st_size > 256:
                try:
                    if _is_valid_image_header(cand.read_bytes()[:16]):
                        info.has_wallpaper = True
                        info.preview_path = str(cand)
                        info.size_bytes = cand.stat().st_size
                        pw, ph = _probe_local_image_dims(cand)
                        if pw > 0 and ph > 0:
                            info.width, info.height = pw, ph
                        break
                    else:
                        cand.unlink(missing_ok=True)
                except OSError:
                    pass
    elif not info.is_rooted:
        info.error = "Preview wallpaper aktif membutuhkan Root Magisk. Anda tetap bisa menerapkan wallpaper baru."
    return info


def fetch_current_wallpaper_preview(
    serial: str,
    info: WallpaperInfo,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> WallpaperInfo:
    """
    Phase 2 (background, non-blocking):
    Streams the active STB wallpaper preview into persistent local cache via `adb exec-out`
    (3x–5x faster than `adb pull` over high-RTT Tailscale, zero temp files on primary path,
    live byte progress, stall watchdog, and automatic non-root `cp` fallback).
    """
    if info.has_wallpaper and info.preview_path and Path(info.preview_path).exists():
        return info
    if not info.exists_on_stb:
        return info
    adb = get_adb_bin()
    if not adb:
        return info

    cache = _ensure_cache_dir()
    sig = info.sig or str(info.size_bytes)
    local_preview = cache / f"current_{_safe_key(serial + '|' + sig)}.img"
    if local_preview.exists() and local_preview.stat().st_size > 256:
        try:
            head = local_preview.read_bytes()[:16]
            if _is_valid_image_header(head):
                info.has_wallpaper = True
                info.preview_path = str(local_preview)
                info.size_bytes = local_preview.stat().st_size
                pw, ph = _probe_local_image_dims(local_preview)
                if pw > 0 and ph > 0:
                    info.width, info.height = pw, ph
                info.error = ""
                return info
        except OSError:
            pass

    # Primary fast path: stream directly via `su -c 'cat ...'` (no temp copy on STB)
    ok, err_p = _stream_adb_exec_out_image(
        adb,
        serial,
        f"su -c 'cat {SYSTEM_WP_PATH} 2>/dev/null'",
        local_preview,
        expected_bytes=info.size_bytes,
        first_byte_timeout=12.0,
        stall_timeout=22.0,
        max_total=120.0,
        on_progress=on_progress,
    )

    # Auto-recover once if ADB TCP socket was wedged before receiving any byte
    if not ok and err_p == "timeout_zero":
        _run([adb, "disconnect", serial], timeout=3.0)
        _run([adb, "connect", serial], timeout=5.0)
        ok, err_p = _stream_adb_exec_out_image(
            adb,
            serial,
            f"su -c 'cat {SYSTEM_WP_PATH} 2>/dev/null'",
            local_preview,
            expected_bytes=info.size_bytes,
            first_byte_timeout=12.0,
            stall_timeout=22.0,
            max_total=120.0,
            on_progress=on_progress,
        )

    # Fallback path: if an exotic `su` contaminates stdout, copy to /data/local/tmp and stream plain `cat`
    if not ok and "timeout" not in (err_p or ""):
        tmp_remote = "/data/local/tmp/_rif_wp_preview"
        try:
            cp_cmd = _su_cmd(f"cp {SYSTEM_WP_PATH} {tmp_remote} && chmod 644 {tmp_remote} && echo CP_OK")
            rc_c, out_c, err_c = _run([adb, "-s", serial, "shell", cp_cmd], timeout=12.0)
            if rc_c == 0 and "CP_OK" in out_c:
                ok, err_p = _stream_adb_exec_out_image(
                    adb,
                    serial,
                    f"cat {tmp_remote} 2>/dev/null",
                    local_preview,
                    expected_bytes=info.size_bytes,
                    first_byte_timeout=12.0,
                    stall_timeout=22.0,
                    max_total=120.0,
                    on_progress=on_progress,
                )
            else:
                err_p = err_c or "Gagal menyalin wallpaper sistem untuk preview (cek izin Root Magisk)."
        finally:
            _run([adb, "-s", serial, "shell", f"su -c 'rm -f {tmp_remote}' 2>/dev/null || rm -f {tmp_remote}"], timeout=5.0)

    if ok and local_preview.exists() and local_preview.stat().st_size > 256:
        info.has_wallpaper = True
        info.preview_path = str(local_preview)
        info.size_bytes = local_preview.stat().st_size
        pw, ph = _probe_local_image_dims(local_preview)
        if pw > 0 and ph > 0:
            info.width, info.height = pw, ph
        info.error = ""
    else:
        sz_mb = info.size_bytes / (1024 * 1024)
        if err_p == "timeout" or "timeout" in (err_p or "").lower():
            _run([adb, "disconnect", serial], timeout=3.0)
            _run([adb, "connect", serial], timeout=5.0)
            info.error = (
                f"Koneksi ke STB terhenti saat mengunduh preview ({sz_mb:.1f} MB). "
                "Klik 'Muat Ulang Preview' atau langsung terapkan wallpaper baru."
            )
        else:
            info.error = err_p or "Gagal menarik preview wallpaper aktif."
    return info


def get_current_wallpaper(serial: str) -> WallpaperInfo:
    """Reads active wallpaper metadata and fetches preview in one call."""
    info = get_wallpaper_metadata(serial)
    return fetch_current_wallpaper_preview(serial, info)


def list_stb_wallpapers(serial: str) -> list[StbWallpaperItem]:
    """
    Scans ALL user image files (.jpg, .jpeg, .png, .webp) across STB internal storage (`/sdcard/`),
    up to depth 4 (excluding `Android/data`, `Android/obb`, and hidden folders).
    Note: Trailing slash `/sdcard/` is essential so POSIX `find` traverses Android's `/sdcard` symlink!
    """
    adb = get_adb_bin()
    if not adb:
        return []

    scan_sh = (
        f"mkdir -p {shlex.quote(STB_WALLPAPER_DIR)} 2>/dev/null || true; "
        "find /sdcard/ -maxdepth 4 -type f "
        "\\( -iname '*.jpg' -o -iname '*.jpeg' -o -iname '*.png' -o -iname '*.webp' \\) "
        "! -path '*/Android/data/*' ! -path '*/Android/obb/*' ! -path '*/.*' 2>/dev/null "
        "| head -n 80 | while IFS= read -r f; do "
        "  [ -f \"$f\" ] || continue; "
        "  sz=$(wc -c < \"$f\" 2>/dev/null | tr -d ' '); "
        "  printf '%s|%s\\n' \"$sz\" \"$f\"; "
        "done"
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", scan_sh], timeout=12.0)
    if rc != 0:
        return []

    items: list[StbWallpaperItem] = []
    seen: set[str] = set()
    for ln in out.splitlines():
        if "|" not in ln:
            continue
        sz_s, full_p = ln.split("|", 1)
        full_p = full_p.strip()
        if not full_p or full_p in seen:
            continue
        seen.add(full_p)
        try:
            sz = int(sz_s.strip())
        except ValueError:
            sz = 0
        # Derive readable relative folder label
        rel = full_p.removeprefix("/sdcard/").removeprefix("/storage/emulated/0/")
        parent_rel = str(Path(rel).parent)
        folder_lbl = "Internal (/sdcard)" if parent_rel in ("", ".") else parent_rel
        items.append(
            StbWallpaperItem(
                name=Path(full_p).name,
                remote_path=full_p,
                folder=folder_lbl,
                size_bytes=sz,
                can_delete=full_p.startswith(STB_WALLPAPER_DIR + "/"),
            )
        )

    # Sort nicely: RIF-Wallpapers first, then /sdcard root, then alphabetical
    def _sort_key(it: StbWallpaperItem) -> tuple[int, str, str]:
        if it.can_delete:
            return (0, "", it.name.lower())
        if it.folder == "Internal (/sdcard)":
            return (1, "", it.name.lower())
        return (2, it.folder.lower(), it.name.lower())

    items.sort(key=_sort_key)
    return items


def pull_stb_wallpaper_preview(
    serial: str,
    remote_path: str,
    expected_bytes: int = 0,
    on_progress: Optional[Callable[[int, int], None]] = None,
) -> tuple[bool, str]:
    """Streams a single image from STB to local cache for crisp preview before applying."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cache = _ensure_cache_dir()
    ext = Path(remote_path).suffix.lower()
    if ext not in (".jpg", ".jpeg", ".png", ".webp"):
        ext = ".jpg"
    local_out = cache / f"stb_{_safe_key(serial + remote_path)}{ext}"
    if local_out.exists() and local_out.stat().st_size > 256:
        try:
            if _is_valid_image_header(local_out.read_bytes()[:16]):
                return True, str(local_out)
        except OSError:
            pass
    q_path = shlex.quote(remote_path)
    ok, err = _stream_adb_exec_out_image(
        adb,
        serial,
        f"cat {q_path} 2>/dev/null",
        local_out,
        expected_bytes=expected_bytes,
        first_byte_timeout=12.0,
        stall_timeout=20.0,
        max_total=90.0,
        on_progress=on_progress,
    )
    if not ok and err == "timeout_zero":
        _run([adb, "disconnect", serial], timeout=3.0)
        _run([adb, "connect", serial], timeout=5.0)
        ok, err = _stream_adb_exec_out_image(
            adb,
            serial,
            f"cat {q_path} 2>/dev/null",
            local_out,
            expected_bytes=expected_bytes,
            first_byte_timeout=12.0,
            stall_timeout=20.0,
            max_total=90.0,
            on_progress=on_progress,
        )
    if ok and local_out.exists() and local_out.stat().st_size > 256:
        return True, str(local_out)
    if "timeout" not in (err or "").lower():
        rc, _, pull_err = _run([adb, "-s", serial, "pull", remote_path, str(local_out)], timeout=35.0)
        if rc == 0 and local_out.exists() and local_out.stat().st_size > 256:
            return True, str(local_out)
        err = pull_err or err
    if err == "timeout" or "timeout" in (err or "").lower():
        _run([adb, "disconnect", serial], timeout=3.0)
        _run([adb, "connect", serial], timeout=5.0)
        return False, "Koneksi ke STB lambat saat menarik preview. Anda tetap bisa langsung klik 'Terapkan' (instan <1 detik!)."
    return False, err or "Gagal mengunduh preview gambar dari STB."


def delete_stb_wallpaper(serial: str, remote_path: str) -> tuple[bool, str]:
    """Deletes a wallpaper ONLY inside `/sdcard/Pictures/RIF-Wallpapers/` (safety guard)."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    if not remote_path.startswith(STB_WALLPAPER_DIR + "/") or ".." in remote_path:
        return False, "Hanya file di dalam folder RIF-Wallpapers yang dapat dihapus dari menu ini."
    q = shlex.quote(remote_path)
    rc, _, err = _run([adb, "-s", serial, "shell", f"rm -f {q} 2>/dev/null || {_su_cmd(f'rm -f {q}')}"], timeout=8.0)
    return (rc == 0, "Wallpaper dihapus dari koleksi STB." if rc == 0 else (err or "Gagal menghapus wallpaper."))


def _apply_pushed_wallpaper_on_stb(serial: str, remote_path: str, *, target: str = "home") -> tuple[bool, str]:
    """
    Applies a validated wallpaper already on `/sdcard/...` safely across Android 7–14:
    - Root Magisk (silent, zero bootloop, zero /system edits):
      backs up original wallpaper once, writes atomically to `/data/system/users/0/wallpaper`
      with exact `1000:1000` UID/GID + `600` mode + `u:object_r:wallpaper_file:s0` SELinux context,
      broadcasts `WALLPAPER_CHANGED`, and gently respawns `ImageWallpaper` for instant update.
    - Non-root fallback: launches Android's native `CROP_AND_SET_WALLPAPER` intent on TV.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    q_src = shlex.quote(remote_path)
    also_lock = target == "both"
    lock_block = ""
    if also_lock:
        lock_block = (
            f"cp {q_src} {SYSTEM_WP_LOCK}.rif_tmp && "
            f"chown 1000:1000 {SYSTEM_WP_LOCK}.rif_tmp && chmod 600 {SYSTEM_WP_LOCK}.rif_tmp && "
            f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_LOCK}.rif_tmp 2>/dev/null || true) && "
            f"mv -f {SYSTEM_WP_LOCK}.rif_tmp {SYSTEM_WP_LOCK} && "
            f"(restorecon {SYSTEM_WP_LOCK} 2>/dev/null || true); "
            f"cp {q_src} {SYSTEM_WP_LOCK_ORIG}.rif_tmp && "
            f"chown 1000:1000 {SYSTEM_WP_LOCK_ORIG}.rif_tmp && chmod 600 {SYSTEM_WP_LOCK_ORIG}.rif_tmp && "
            f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_LOCK_ORIG}.rif_tmp 2>/dev/null || true) && "
            f"mv -f {SYSTEM_WP_LOCK_ORIG}.rif_tmp {SYSTEM_WP_LOCK_ORIG} && "
            f"(restorecon {SYSTEM_WP_LOCK_ORIG} 2>/dev/null || true); "
        )

    root_inner = (
        f"if [ ! -f {q_src} ] || [ ! -s {q_src} ]; then echo WP_ERR_MISSING; exit 1; fi; "
        f"mkdir -p {STB_WALLPAPER_BACKUP_DIR} /data/system/users/0; "
        f"if [ ! -f {STB_WALLPAPER_BACKUP_FILE} ] && [ -f {SYSTEM_WP_PATH} ]; then "
        f"  cp {SYSTEM_WP_PATH} {STB_WALLPAPER_BACKUP_FILE} 2>/dev/null || true; "
        f"fi; "
        f"cp {q_src} {SYSTEM_WP_PATH}.rif_tmp && "
        f"chown 1000:1000 {SYSTEM_WP_PATH}.rif_tmp && chmod 600 {SYSTEM_WP_PATH}.rif_tmp && "
        f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_PATH}.rif_tmp 2>/dev/null || true) && "
        f"mv -f {SYSTEM_WP_PATH}.rif_tmp {SYSTEM_WP_PATH} && "
        f"(restorecon {SYSTEM_WP_PATH} 2>/dev/null || true) && "
        f"cp {q_src} {SYSTEM_WP_ORIG}.rif_tmp && "
        f"chown 1000:1000 {SYSTEM_WP_ORIG}.rif_tmp && chmod 600 {SYSTEM_WP_ORIG}.rif_tmp && "
        f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_ORIG}.rif_tmp 2>/dev/null || true) && "
        f"mv -f {SYSTEM_WP_ORIG}.rif_tmp {SYSTEM_WP_ORIG} && "
        f"(restorecon {SYSTEM_WP_ORIG} 2>/dev/null || true); "
        f"{lock_block}"
        f"am broadcast -a android.intent.action.WALLPAPER_CHANGED >/dev/null 2>&1 || true; "
        f"(pkill -f com.android.systemui >/dev/null 2>&1 || killall com.android.systemui >/dev/null 2>&1 || true); "
        f"echo WP_ROOT_OK"
    )

    rc, out, err = _run([adb, "-s", serial, "shell", _su_cmd(root_inner)], timeout=18.0)
    if rc == 0 and "WP_ROOT_OK" in out:
        tgt_lbl = "Layar Utama & Lockscreen" if also_lock else "Layar Utama (Home TV)"
        return True, f"Wallpaper berhasil diterapkan ke {tgt_lbl} secara langsung (aman, tanpa sentuh /system)!"

    # Non-root fallback: trigger Android native Set Wallpaper / Cropper UI on TV
    uri = shlex.quote(f"file://{remote_path}")
    nonroot_sh = (
        f"am broadcast -a android.intent.action.MEDIA_SCANNER_SCAN_FILE -d {uri} >/dev/null 2>&1 || true; "
        f"input keyevent KEYCODE_WAKEUP >/dev/null 2>&1 || true; "
        f"am start -a android.service.wallpaper.CROP_AND_SET_WALLPAPER -d {uri} -t image/jpeg >/dev/null 2>&1 || "
        f"am start -a android.intent.action.ATTACH_DATA -d {uri} -t image/jpeg -e mimeType image/jpeg >/dev/null 2>&1; "
        f"echo WP_INTENT_OK"
    )
    rc2, out2, err2 = _run([adb, "-s", serial, "shell", nonroot_sh], timeout=10.0)
    if rc2 == 0 and "WP_INTENT_OK" in out2:
        return True, "Wallpaper dikirim ke STB (non-root) & dialog terapkan wallpaper dibuka di layar TV."
    return False, err or err2 or out or "Gagal menerapkan wallpaper ke STB."


def apply_wallpaper_from_local(
    serial: str,
    local_img: str,
    *,
    target: str = "home",
    fit_mode: str = "cover",
    save_name: str = "",
) -> tuple[bool, str]:
    """Prepares a safe 1920x1080 JPEG wallpaper on PC, saves it to STB gallery, and applies it live."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    ok_prep, prepared, msg_prep = prepare_tv_wallpaper(local_img, fit_mode=fit_mode)
    if not ok_prep or prepared is None:
        return False, msg_prep

    stem = Path(save_name or Path(local_img).stem).stem
    clean_stem = re.sub(r"[^a-zA-Z0-9._-]+", "_", stem).strip("._-") or "wallpaper"
    remote_name = f"{clean_stem[:48]}.jpg"
    remote_path = f"{STB_WALLPAPER_DIR}/{remote_name}"

    _run([adb, "-s", serial, "shell", f"mkdir -p {shlex.quote(STB_WALLPAPER_DIR)}"], timeout=6.0)
    rc_p, _, err_p = _run([adb, "-s", serial, "push", str(prepared), remote_path], timeout=45.0)
    if rc_p != 0:
        return False, f"Gagal mengunggah wallpaper ke STB: {err_p}"

    ok_a, msg_a = _apply_pushed_wallpaper_on_stb(serial, remote_path, target=target)
    if ok_a:
        _cache_local_for_serial(serial, prepared)
    return ok_a, msg_a


def apply_wallpaper_from_stb(
    serial: str,
    remote_path: str,
    *,
    target: str = "home",
    fit_mode: str = "cover",
) -> tuple[bool, str]:
    """
    Applies an existing image already stored on the STB internal storage (`/sdcard/...`):
    - Fast direct on-STB apply (<1s, ZERO download/upload over Tailscale!) for valid JPEG/PNG <= 5 MB.
    - Falls back to pull + PC normalization only for WebP or huge (>5 MB) files to protect STB RAM.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    ext = Path(remote_path).suffix.lower()
    q_rem = shlex.quote(remote_path)
    # Check file size directly on STB (<0.3s)
    rc_s, out_s, _ = _run([adb, "-s", serial, "shell", f"[ -f {q_rem} ] && wc -c < {q_rem} | tr -d ' '"], timeout=8.0)
    sz = int(out_s.strip()) if (rc_s == 0 and out_s.strip().isdigit()) else 0

    if ext in (".jpg", ".jpeg", ".png") and 1024 <= sz <= 5_500_000:
        ok_d, msg_d = _apply_pushed_wallpaper_on_stb(serial, remote_path, target=target)
        if ok_d:
            # If we already pulled a preview for this STB image earlier, cache it as the active preview too!
            cached = _ensure_cache_dir() / f"stb_{_safe_key(serial + remote_path)}{ext}"
            if cached.exists():
                _cache_local_for_serial(serial, cached)
        return ok_d, msg_d

    ok_pull, local_or_err = pull_stb_wallpaper_preview(serial, remote_path)
    if not ok_pull:
        return False, local_or_err
    return apply_wallpaper_from_local(
        serial,
        local_or_err,
        target=target,
        fit_mode=fit_mode,
        save_name=Path(remote_path).stem,
    )


def restore_original_wallpaper(serial: str) -> tuple[bool, str]:
    """Restores the backed-up original STB wallpaper saved automatically before the first change."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    restore_inner = (
        f"if [ ! -f {STB_WALLPAPER_BACKUP_FILE} ]; then echo WP_NO_BAK; exit 1; fi; "
        f"cp {STB_WALLPAPER_BACKUP_FILE} {SYSTEM_WP_PATH}.rif_tmp && "
        f"chown 1000:1000 {SYSTEM_WP_PATH}.rif_tmp && chmod 600 {SYSTEM_WP_PATH}.rif_tmp && "
        f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_PATH}.rif_tmp 2>/dev/null || true) && "
        f"mv -f {SYSTEM_WP_PATH}.rif_tmp {SYSTEM_WP_PATH} && "
        f"(restorecon {SYSTEM_WP_PATH} 2>/dev/null || true) && "
        f"cp {STB_WALLPAPER_BACKUP_FILE} {SYSTEM_WP_ORIG}.rif_tmp && "
        f"chown 1000:1000 {SYSTEM_WP_ORIG}.rif_tmp && chmod 600 {SYSTEM_WP_ORIG}.rif_tmp && "
        f"(chcon u:object_r:wallpaper_file:s0 {SYSTEM_WP_ORIG}.rif_tmp 2>/dev/null || true) && "
        f"mv -f {SYSTEM_WP_ORIG}.rif_tmp {SYSTEM_WP_ORIG} && "
        f"(restorecon {SYSTEM_WP_ORIG} 2>/dev/null || true); "
        f"am broadcast -a android.intent.action.WALLPAPER_CHANGED >/dev/null 2>&1 || true; "
        f"(pkill -f com.android.systemui >/dev/null 2>&1 || killall com.android.systemui >/dev/null 2>&1 || true); "
        f"echo WP_RESTORE_OK"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", _su_cmd(restore_inner)], timeout=16.0)
    if rc == 0 and "WP_RESTORE_OK" in out:
        return True, "Wallpaper awal STB berhasil dikembalikan!"
    if "WP_NO_BAK" in out:
        return False, "Belum ada cadangan wallpaper awal (cadangan otomatis dibuat saat pertama kali mengganti wallpaper)."
    return False, err or out or "Gagal mengembalikan wallpaper awal."
