from __future__ import annotations

import base64
import html
import mimetypes
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .adb_engine import _run, get_adb_bin

LOCK_DIR = "/data/adb/rif-stb-lock"
SCHEDULE_SCRIPT = "/data/adb/service.d/rif-schedule.sh"
BANNER_BOOT_SCRIPT = "/data/adb/service.d/99-rif-billing-banner.sh"
BANNER_HTML_PATH = "/sdcard/rif_billing_banner.html"
NOTICE_HTML_PATH = "/sdcard/rif_tv_notice.html"
WEB_SERVE_DIR = "/data/local/tmp/rif_web"
HTTPD_PID_FILE = "/data/local/tmp/_rif_httpd.pid"
NOTICE_VIEWER_FILE = "/data/local/tmp/_rif_notice_pkg"
BANNER_VIEWER_FILE = "/data/local/tmp/_rif_banner_pkg"
WEB_PORT = 18923

TV_BROWSER_PACKAGES = (
    "com.phlox.tvwebbrowser",
    "com.tcl.browser",
    "com.android.chrome",
    "org.mozilla.tv.firefox",
    "org.mozilla.firefox",
    "com.cloudmosa.puffinTV",
    "com.brave.browser",
    "com.opera.browser",
)

# Packages that MUST NEVER be disabled when locking an STB (guarantees remote unlock, banner viewer & zero bootloop!)
PROTECTED_KEYWORDS = (
    "magisk",
    "tailscale",
    "launcher",
    "systemui",
    "settings",
    "inputmethod",
    "keyboard",
    "gboard",
    "leanback",
    "providers",
    "android.tv",
    "bluetooth",
    "wifi",
    "network",
    "shell",
    "webview",
    "htmlviewer",
    "tvwebbrowser",
    "tcl.browser",
)


@dataclass
class LockState:
    is_locked: bool = False
    lock_mode: str = ""  # "" | "sleep" | "banner"
    banner_active: bool = False
    disabled_count: int = 0
    disabled_packages: list[str] = field(default_factory=list)
    reason: str = ""
    timer_active: bool = False
    timer_desc: str = ""
    schedule_enabled: bool = False
    schedule_lock_time: str = "22:00"
    schedule_unlock_time: str = "06:00"


def _is_protected_package(pkg: str) -> bool:
    low = pkg.lower()
    if low.startswith("com.android.") or low.startswith("android."):
        return True
    return any(k in low for k in PROTECTED_KEYWORDS)


def _detect_image_mime(name: str, raw: bytes) -> str:
    mime, _ = mimetypes.guess_type(name)
    if mime and mime.startswith("image/"):
        return mime
    if raw.startswith(b"\x89PNG"):
        return "image/png"
    if raw.startswith(b"\xff\xd8"):
        return "image/jpeg"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    return "image/png"


def _compress_image_bytes(path: Path, raw: bytes, max_dim: int = 1080, quality: int = 86) -> tuple[bytes, str] | None:
    """
    Resizes & compresses large local images (e.g. 5–20 MB phone photos) into a crisp TV-ready JPEG
    using whichever native imaging library is already present (Pillow -> PySide6 QtGui -> GTK GdkPixbuf).
    Composites transparent PNGs onto a white background so QRIS codes always remain sharp and scannable.
    """
    # 1. Pillow (if installed) — also handles EXIF auto-rotation
    try:
        import io
        from PIL import Image, ImageOps  # type: ignore

        with Image.open(io.BytesIO(raw)) as im:
            im = ImageOps.exif_transpose(im)
            if im.width > max_dim or im.height > max_dim:
                im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                bg = Image.new("RGB", im.size, (255, 255, 255))
                rgba = im.convert("RGBA")
                bg.paste(rgba, mask=rgba.split()[-1])
                im_rgb = bg
            else:
                im_rgb = im.convert("RGB")
            buf = io.BytesIO()
            im_rgb.save(buf, format="JPEG", quality=quality, optimize=True)
            out = buf.getvalue()
            if out:
                return out, "image/jpeg"
    except Exception:
        pass

    # 2. PySide6 QImage (always bundled on Windows .exe)
    try:
        from PySide6.QtCore import QBuffer, QByteArray, QIODevice, Qt  # type: ignore
        from PySide6.QtGui import QColor, QImage, QPainter  # type: ignore

        qimg = QImage()
        if qimg.loadFromData(raw) and not qimg.isNull():
            if qimg.width() > max_dim or qimg.height() > max_dim:
                qimg = qimg.scaled(max_dim, max_dim, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            if qimg.hasAlphaChannel():
                flat = QImage(qimg.size(), QImage.Format.Format_RGB32)
                flat.fill(QColor(255, 255, 255))
                painter = QPainter(flat)
                painter.drawImage(0, 0, qimg)
                painter.end()
                qimg = flat
            ba = QByteArray()
            qbuf = QBuffer(ba)
            qbuf.open(QIODevice.OpenModeFlag.WriteOnly)
            ok = qimg.save(qbuf, "JPG", quality)
            qbuf.close()
            out = bytes(ba.data())
            if ok and out:
                return out, "image/jpeg"
    except Exception:
        pass

    # 3. GTK GdkPixbuf (always available on Linux GTK4)
    try:
        import gi  # type: ignore

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf  # type: ignore

        pb = GdkPixbuf.Pixbuf.new_from_file(str(path))
        if pb is not None:
            oriented = pb.apply_embedded_orientation()
            if oriented is not None:
                pb = oriented
            w, h = pb.get_width(), pb.get_height()
            if w > max_dim or h > max_dim:
                scale = min(max_dim / float(w), max_dim / float(h))
                nw, nh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
                pb = pb.scale_simple(nw, nh, GdkPixbuf.InterpType.BILINEAR)
            if pb is not None and pb.get_has_alpha():
                bg = GdkPixbuf.Pixbuf.new(GdkPixbuf.Colorspace.RGB, False, 8, pb.get_width(), pb.get_height())
                if bg is not None:
                    bg.fill(0xFFFFFFFF)
                    pb.composite(
                        bg, 0, 0, pb.get_width(), pb.get_height(),
                        0.0, 0.0, 1.0, 1.0, GdkPixbuf.InterpType.BILINEAR, 255,
                    )
                    pb = bg
            if pb is not None:
                ok, out = pb.save_to_bufferv("jpeg", ["quality"], [str(quality)])
                if ok and out:
                    return bytes(out), "image/jpeg"
    except Exception:
        pass

    return None


def encode_banner_image_with_status(
    image_path: str,
    max_bytes: int = 4_500_000,
    target_bytes: int = 650_000,
) -> tuple[str, str]:
    """
    Encodes a local PNG/JPG/WebP/GIF image into a self-contained data URI for TV HTMLViewer.
    Automatically resizes & compresses photos larger than `target_bytes` (~650 KB) so even
    10+ MB phone camera photos transfer rapidly over Tailscale Relay without being dropped.
    Returns `(data_uri, warning_message)`.
    """
    p_str = (image_path or "").strip()
    if not p_str:
        return "", ""
    p = Path(p_str)
    if not p.exists() or not p.is_file():
        return "", f"file foto tidak ditemukan ({p.name})"
    try:
        raw = p.read_bytes()
        if not raw:
            return "", f"file foto kosong ({p.name})"
        mime = _detect_image_mime(p.name, raw)

        # Keep small crisp files (such as QRIS screenshots <= 650 KB) completely lossless
        if len(raw) <= target_bytes:
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:{mime};base64,{b64}", ""

        # Auto-optimize large images for fast ADB push over Tailscale & low STB RAM usage
        for max_dim, qual in ((1080, 86), (800, 78), (640, 70)):
            comp = _compress_image_bytes(p, raw, max_dim=max_dim, quality=qual)
            if comp is not None:
                c_bytes, c_mime = comp
                if len(c_bytes) <= max_bytes and (len(c_bytes) <= target_bytes * 2 or max_dim == 640):
                    b64 = base64.b64encode(c_bytes).decode("ascii")
                    return f"data:{c_mime};base64,{b64}", ""

        # Fallback: if no imaging lib was available, allow raw if still under hard cap
        if len(raw) <= max_bytes:
            b64 = base64.b64encode(raw).decode("ascii")
            return f"data:{mime};base64,{b64}", ""

        size_mb = len(raw) / (1024 * 1024)
        return "", f"ukuran foto terlalu besar ({size_mb:.1f} MB, maks 4.5 MB)"
    except Exception as exc:
        return "", f"gagal membaca foto ({exc})"


def encode_banner_image_data_uri(image_path: str, max_bytes: int = 4_500_000) -> str:
    """Safely encodes a local PNG/JPG/WebP/GIF image into a self-contained data URI for TV HTMLViewer."""
    uri, _ = encode_banner_image_with_status(image_path, max_bytes=max_bytes)
    return uri


def render_tv_notice_html(
    title: str,
    message: str,
    *,
    theme: str = "billing",  # "billing" | "announcement"
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    footer_note: str = "",
    image_data_uri: str = "",
    duration_seconds: int = 0,
) -> str:
    """Renders a self-contained, zero-CDN, TV-readable HTML5 fullscreen notice/QRIS/photo banner."""
    e = html.escape
    is_billing = theme == "billing"
    accent = "#ef4444" if is_billing else "#38bdf8"
    accent_soft = "rgba(239, 68, 68, 0.16)" if is_billing else "rgba(56, 189, 248, 0.16)"
    accent_border = "rgba(248, 113, 113, 0.55)" if is_billing else "rgba(56, 189, 248, 0.50)"
    badge_txt = "TAGIHAN JATUH TEMPO • LAYANAN DIKUNCI" if is_billing else "PESAN ADMIN STB"
    icon_svg = (
        '<svg width="42" height="42" viewBox="0 0 24 24" fill="none" stroke="#f87171" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/>'
        '<path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>'
        if is_billing
        else '<svg width="42" height="42" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>'
        '<path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>'
    )

    meta_cards = []
    if customer_name:
        meta_cards.append(f'<div class="mcard"><div class="mk">PERANGKAT / PELANGGAN</div><div class="mv">{e(customer_name)}</div></div>')
    if due_date_text and due_date_text != "—":
        meta_cards.append(f'<div class="mcard"><div class="mk">JATUH TEMPO</div><div class="mv warn">{e(due_date_text)}</div></div>')
    if amount_text and amount_text != "—":
        meta_cards.append(f'<div class="mcard"><div class="mk">TAGIHAN SEWA</div><div class="mv">{e(amount_text)}</div></div>')
    meta_html = f'<div class="mgrid">{"".join(meta_cards)}</div>' if meta_cards else ""

    contact_html = ""
    if admin_contact:
        contact_html = (
            f'<div class="contact">'
            f'<div class="ck">KONTAK & PEMBAYARAN ({e(admin_name or "Admin")})</div>'
            f'<div class="cv">{e(admin_contact)}</div>'
            f'</div>'
        )

    has_img = bool(image_data_uri)
    img_col_html = ""
    if has_img:
        img_cap = "Scan QRIS / Info Pembayaran" if is_billing else "Lampiran Gambar"
        img_col_html = (
            f'<div class="img-col">'
            f'  <div class="img-frame"><img src="{image_data_uri}" alt="Lampiran" /></div>'
            f'  <div class="img-cap">{e(img_cap)}</div>'
            f'</div>'
        )

    dur = max(0, int(duration_seconds or 0))
    timer_html = ""
    timer_css = ""
    timer_script = ""
    if dur > 0:
        mins, secs = divmod(dur, 60)
        init_txt = f"{mins} mnt {secs:02d} dtk" if mins else f"{secs} detik"
        timer_html = (
            f'<div class="tbar-wrap">'
            f'  <div class="tbar-row"><span>Otomatis hilang dalam <b id="tleft">{init_txt}</b></span><span>{dur} dtk</span></div>'
            f'  <div class="ttrack"><div class="tfill" id="tfill"></div></div>'
            f'</div>'
        )
        # Pure-CSS countdown animation works smoothly even in Android HTMLViewer (where JS is disabled by default)
        timer_css = (
            f"  @keyframes rifShrink {{ from {{ width: 100%; }} to {{ width: 0%; }} }}\n"
            f"  .tfill {{ animation: rifShrink {dur}s linear forwards; }}\n"
        )
        timer_script = f"""<script>
(function(){{
  var rem = {dur};
  var lbl = document.getElementById('tleft');
  function fmt(s){{ var m=Math.floor(s/60), r=s%60; return m>0 ? (m+' mnt '+(r<10?'0':'')+r+' dtk') : (r+' detik'); }}
  setInterval(function(){{
    if(rem>0){{ rem--; if(lbl) lbl.textContent=fmt(rem); }}
  }}, 1000);
}})();
</script>"""

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    if footer_note:
        foot = footer_note
    elif is_billing:
        foot = "Perangkat tetap menyala. Layanan otomatis aktif kembali setelah pembayaran dikonfirmasi admin."
    elif dur > 0:
        foot = "Pesan ini akan hilang otomatis setelah waktu habis (atau tekan Back/Home)."
    else:
        foot = "Tekan tombol Back atau Home pada remote TV untuk menutup pesan ini."

    card_cls = "card has-img" if has_img else "card"
    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    background: radial-gradient(circle at 20% 20%, #152238 0%, #090e18 70%, #060a12 100%);
    color: #f8fafc;
    font-family: "Roboto", "Noto Sans", system-ui, -apple-system, sans-serif;
    display: flex; align-items: center; justify-content: center;
  }}
  .card {{
    width: 90vw; max-width: 1120px; max-height: 92vh;
    background: rgba(15, 23, 38, 0.95);
    border: 2px solid {accent_border};
    border-radius: 26px;
    padding: 34px 42px;
    box-shadow: 0 24px 70px rgba(0,0,0,0.65);
    display: flex; flex-direction: column;
  }}
  .body-grid {{ display: flex; gap: 32px; align-items: center; flex: 1; min-height: 0; }}
  .info-col {{ flex: 1 1 56%; min-width: 0; }}
  .img-col {{
    flex: 0 0 38%; max-width: 390px;
    display: flex; flex-direction: column; align-items: center; justify-content: center;
  }}
  .img-frame {{
    background: #ffffff; padding: 12px; border-radius: 20px;
    box-shadow: 0 12px 36px rgba(0,0,0,0.45);
    display: flex; align-items: center; justify-content: center;
    max-width: 100%; max-height: 54vh;
  }}
  .img-frame img {{
    display: block; max-width: 100%; max-height: 50vh; object-fit: contain; border-radius: 10px;
  }}
  .img-cap {{ margin-top: 10px; font-size: 15px; font-weight: 700; color: #94a3b8; text-align: center; }}
  .top {{ display: flex; align-items: center; gap: 18px; margin-bottom: 18px; }}
  .ico {{
    width: 70px; height: 70px; border-radius: 18px;
    background: {accent_soft}; border: 1.5px solid {accent_border};
    display: flex; align-items: center; justify-content: center; flex-shrink: 0;
  }}
  .badge {{
    display: inline-block; padding: 6px 14px; border-radius: 999px;
    background: {accent_soft}; border: 1px solid {accent_border};
    color: {accent}; font-size: 14px; font-weight: 800; letter-spacing: 1.1px;
    margin-bottom: 8px;
  }}
  h1 {{ font-size: 34px; font-weight: 900; letter-spacing: -0.5px; color: #ffffff; line-height: 1.15; }}
  .msg {{
    font-size: 22px; line-height: 1.48; color: #cbd5e1;
    margin: 14px 0 20px 0; white-space: pre-wrap;
  }}
  .mgrid {{
    display: flex; flex-wrap: wrap; gap: 14px; margin-bottom: 18px;
  }}
  .mcard {{
    flex: 1 1 180px;
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(148,163,184,0.22);
    border-radius: 14px; padding: 13px 16px;
  }}
  .mk {{ font-size: 12px; font-weight: 700; color: #94a3b8; letter-spacing: 0.9px; margin-bottom: 5px; }}
  .mv {{ font-size: 21px; font-weight: 800; color: #f8fafc; }}
  .mv.warn {{ color: #fbbf24; }}
  .contact {{
    background: rgba(16, 185, 129, 0.12);
    border: 1.5px solid rgba(52, 211, 153, 0.45);
    border-radius: 16px; padding: 14px 20px; margin-bottom: 16px;
  }}
  .ck {{ font-size: 13px; font-weight: 800; color: #34d399; letter-spacing: 0.8px; margin-bottom: 4px; }}
  .cv {{ font-size: 23px; font-weight: 800; color: #ecfdf5; }}
  .tbar-wrap {{ margin: 6px 0 14px 0; }}
  .tbar-row {{ display: flex; justify-content: space-between; font-size: 15px; color: #93c5fd; margin-bottom: 6px; }}
  .ttrack {{ height: 7px; border-radius: 999px; background: rgba(148,163,184,0.22); overflow: hidden; }}
  .tfill {{ height: 100%; width: 100%; background: linear-gradient(90deg, #38bdf8, #34d399); }}
{timer_css}  .foot {{
    display: flex; justify-content: space-between; align-items: center;
    padding-top: 14px; margin-top: 6px; border-top: 1px solid rgba(148,163,184,0.18);
    font-size: 15px; color: #94a3b8;
  }}
  .brand {{ color: #64748b; font-weight: 700; }}
</style>
</head>
<body>
  <div class="{card_cls}">
    <div class="body-grid">
      <div class="info-col">
        <div class="top">
          <div class="ico">{icon_svg}</div>
          <div>
            <div class="badge">{badge_txt}</div>
            <h1>{e(title)}</h1>
          </div>
        </div>
        <div class="msg">{e(message)}</div>
        {meta_html}
        {contact_html}
        {timer_html}
      </div>
      {img_col_html}
    </div>
    <div class="foot">
      <div>{e(foot)}</div>
      <div class="brand">RIF STB Control • {now_str}</div>
    </div>
  </div>
  {timer_script}
</body>
</html>
"""


def _launch_html_on_tv_cmd(remote_html_path: str, viewer_record_file: str = NOTICE_VIEWER_FILE) -> str:
    """
    Builds a self-verifying shell command to display an HTML notice/QRIS banner fullscreen on Android TV (Android 7–14):
    - Detects stripped/stub `com.android.htmlviewer` APKs (e.g. 16 KB RRDroid stub without `classes.dex` or `oat/`)
      so we NEVER false-positive on a viewer that crashes with ClassNotFoundException!
    - Serves HTML via a 0%-CPU loopback `busybox httpd` (`127.0.0.1:18923`) for TV Bro / Chrome / BrowseHere / Firefox
      so `http://` works cleanly on Android 7–14 without `file://` FileUriExposedException or Scoped Storage blocks.
    - Verifies post-launch (~1.1s) via `dumpsys` / `pidof` that the viewer ACTUALLY stayed alive on screen before reporting `VIEW_OK:<pkg>`.
    """
    q_path = shlex.quote(remote_html_path)
    fname = Path(remote_html_path).name or "rif_tv_notice.html"
    q_fname = shlex.quote(fname)
    q_web_dir = shlex.quote(WEB_SERVE_DIR)
    q_web_file = shlex.quote(f"{WEB_SERVE_DIR}/{fname}")
    q_pid_file = shlex.quote(HTTPD_PID_FILE)
    q_rec_file = shlex.quote(viewer_record_file)
    uri = shlex.quote(f"file://{remote_html_path}")
    ts = int(datetime.now().timestamp())
    http_url = shlex.quote(f"http://127.0.0.1:{WEB_PORT}/{fname}?t={ts}")
    browsers_str = " ".join(TV_BROWSER_PACKAGES)
    return (
        f"chmod 644 {q_path} 2>/dev/null; "
        f"mkdir -p {q_web_dir} 2>/dev/null && chmod 755 {q_web_dir} 2>/dev/null; "
        f"cp -f {q_path} {q_web_file} 2>/dev/null && chmod 644 {q_web_file} 2>/dev/null; "
        f"for _p in com.android.htmlviewer {browsers_str}; do "
        f"  pm grant \"$_p\" android.permission.READ_EXTERNAL_STORAGE >/dev/null 2>&1 || true; "
        f"  appops set \"$_p\" MANAGE_EXTERNAL_STORAGE allow >/dev/null 2>&1 || true; "
        f"  appops set \"$_p\" LEGACY_STORAGE allow >/dev/null 2>&1 || true; "
        f"done; "
        f"input keyevent KEYCODE_WAKEUP >/dev/null 2>&1; "
        f"_LAST_ERR=''; _OK_PKG=''; _HTTPD_UP=''; "
        f"_htmlviewer_usable() {{ "
        f"  _apk=$(pm path com.android.htmlviewer 2>/dev/null | head -n 1 | sed 's/^package://'); "
        f"  [ -n \"$_apk\" ] && [ -f \"$_apk\" ] || return 1; "
        f"  _dir=$(dirname \"$_apk\"); "
        f"  if [ -d \"$_dir/oat\" ] && [ -n \"$(find \"$_dir/oat\" -name '*.odex' -o -name '*.vdex' 2>/dev/null | head -n 1)\" ]; then return 0; fi; "
        f"  [ -f \"${{_apk%.apk}}.odex\" ] && return 0; "
        f"  if command -v unzip >/dev/null 2>&1 && unzip -l \"$_apk\" 2>/dev/null | grep -q 'classes.*\\.dex'; then return 0; fi; "
        f"  _sz=$(wc -c < \"$_apk\" 2>/dev/null || echo 0); "
        f"  [ \"${{_sz:-0}}\" -ge 26000 ] && return 0; "
        f"  return 1; "
        f"}}; "
        f"_start_httpd() {{ "
        f"  [ -n \"$_HTTPD_UP\" ] && return 0; "
        f"  _op=$(cat {q_pid_file} 2>/dev/null); "
        f"  if [ -n \"$_op\" ] && kill -0 \"$_op\" 2>/dev/null; then _HTTPD_UP=1; return 0; fi; "
        f"  _bb=''; "
        f"  for _b in /system/bin/busybox /system/xbin/busybox /sbin/.magisk/busybox/busybox /data/adb/magisk/busybox /vendor/bin/busybox busybox; do "
        f"    if \"$_b\" httpd --help >/dev/null 2>&1; then _bb=\"$_b\"; break; fi; "
        f"  done; "
        f"  [ -n \"$_bb\" ] || return 1; "
        f"  rm -f {q_pid_file}; "
        f"  nohup \"$_bb\" httpd -f -p 127.0.0.1:{WEB_PORT} -h {q_web_dir} </dev/null >/dev/null 2>&1 & "
        f"  _hp=$!; echo \"$_hp\" > {q_pid_file}; sleep 0.25; "
        f"  if kill -0 \"$_hp\" 2>/dev/null; then _HTTPD_UP=1; return 0; fi; "
        f"  return 1; "
        f"}}; "
        f"_try_view() {{ "
        f"  _o=\"$(\"$@\" 2>&1)\"; _r=$?; "
        f"  if [ \"$_r\" -eq 0 ] && ! printf '%s' \"$_o\" | grep -qiE '(^Error|Error type|Exception|unable to resolve|does not exist|Permission Denial)'; then return 0; fi; "
        f"  _LAST_ERR=\"$_o\"; return 1; "
        f"}}; "
        f"_verify_alive() {{ "
        f"  _vp=\"$1\"; sleep 1.1; "
        f"  _top=\"$(dumpsys window displays 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 4)\"; "
        f"  [ -z \"$_top\" ] && _top=\"$(dumpsys activity activities 2>/dev/null | grep -E 'topResumedActivity=|mResumedActivity:|ResumedActivity:' | head -n 3)\"; "
        f"  [ -z \"$_top\" ] && _top=\"$(dumpsys window windows 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 4)\"; "
        f"  case \"$_top\" in *\"$_vp\"*) return 0 ;; esac; "
        f"  pidof \"$_vp\" >/dev/null 2>&1 && return 0; "
        f"  return 1; "
        f"}}; "
        f"if _htmlviewer_usable; then "
        f"  am force-stop com.android.htmlviewer >/dev/null 2>&1 || true; "
        f"  if _try_view am start -n com.android.htmlviewer/.HTMLViewerActivity -a android.intent.action.VIEW -d {uri} -t text/html --activity-clear-top && _verify_alive com.android.htmlviewer; then "
        f"    _OK_PKG=com.android.htmlviewer; "
        f"  else "
        f"    _LAST_ERR='com.android.htmlviewer gagal tampil/crash saat dibuka'; "
        f"  fi; "
        f"else "
        f"  _LAST_ERR='HTMLViewer bawaan ROM rusak (stub tanpa classes.dex)'; "
        f"fi; "
        f"if [ -z \"$_OK_PKG\" ] && _start_httpd; then "
        f"  for _bp in {browsers_str}; do "
        f"    pm path \"$_bp\" >/dev/null 2>&1 || continue; "
        f"    am force-stop \"$_bp\" >/dev/null 2>&1 || true; "
        f"    if _try_view am start -p \"$_bp\" -a android.intent.action.VIEW -d {http_url} --activity-clear-top && _verify_alive \"$_bp\"; then "
        f"      _OK_PKG=\"$_bp\"; break; "
        f"    fi; "
        f"  done; "
        f"  if [ -z \"$_OK_PKG\" ]; then "
        f"    if _try_view am start -a android.intent.action.VIEW -d {http_url}; then "
        f"      sleep 1.1; _OK_PKG=generic_http; "
        f"    fi; "
        f"  fi; "
        f"fi; "
        f"if [ -z \"$_OK_PKG\" ]; then "
        f"  if _try_view am start -a android.intent.action.VIEW -d {uri} -t text/html; then "
        f"    sleep 1.1; "
        f"    _top=\"$(dumpsys window displays 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 4)\"; "
        f"    case \"$_top\" in *htmlviewer*|*browser*|*chrome*|*firefox*|*puffin*) _OK_PKG=generic_file ;; esac; "
        f"  fi; "
        f"fi; "
        f"if [ -n \"$_OK_PKG\" ]; then "
        f"  echo \"$_OK_PKG\" > {q_rec_file} 2>/dev/null || true; "
        f"  echo \"VIEW_OK:$_OK_PKG\"; "
        f"else "
        f"  echo \"VIEW_FAIL:${{_LAST_ERR:-tidak ada viewer HTML atau browser TV yang berfungsi}}\"; "
        f"fi"
    )


def show_tv_banner(
    serial: str,
    title: str,
    message: str,
    *,
    theme: str = "announcement",
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    remote_path: str = NOTICE_HTML_PATH,
    image_path: str = "",
    duration_seconds: int = 0,
) -> tuple[bool, str]:
    """Displays a crisp fullscreen HTML banner (optional photo/QRIS + optional auto-dismiss timer) on TV without touching /system."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    img_uri, img_warn = encode_banner_image_with_status(image_path) if image_path else ("", "")
    dur = max(0, int(duration_seconds or 0))
    doc = render_tv_notice_html(
        title=title.strip() or "Pesan Admin STB",
        message=message.strip() or "Pemberitahuan dari admin perangkat STB.",
        theme=theme,
        customer_name=customer_name,
        due_date_text=due_date_text,
        amount_text=amount_text,
        admin_name=admin_name,
        admin_contact=admin_contact,
        image_data_uri=img_uri,
        duration_seconds=dur,
    )
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(doc)
        local_html = tf.name

    try:
        _run([adb, "-s", serial, "shell", f"su -c 'rm -f {remote_path}' 2>/dev/null || rm -f {remote_path}"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_html, remote_path], timeout=35.0)
        if rc_p != 0:
            return False, f"Gagal mengirim banner ke STB: {err_p}"
    finally:
        Path(local_html).unlink(missing_ok=True)

    rec_file = BANNER_VIEWER_FILE if theme == "billing" else NOTICE_VIEWER_FILE
    launch_sh = _launch_html_on_tv_cmd(remote_path, viewer_record_file=rec_file)
    rc, out, err = _run([adb, "-s", serial, "shell", f"su -c {shlex.quote(launch_sh)} 2>/dev/null || ({launch_sh})"], timeout=20.0)
    m_ok = re.search(r"VIEW_OK:([A-Za-z0-9_.-]+)", out or "")
    if rc == 0 and m_ok:
        viewer_pkg = m_ok.group(1)
        stop_pkg = viewer_pkg if "." in viewer_pkg else "com.android.htmlviewer"
        fname = Path(remote_path).name or "rif_tv_notice.html"
        web_file = f"{WEB_SERVE_DIR}/{fname}"
        warn_suffix = f" (Catatan: {img_warn})" if img_warn else ""
        # Optional self-cleaning auto-dismiss timer running independently on STB (0% PC dependency)
        if dur > 0 and theme != "billing":
            q_rp = shlex.quote(remote_path)
            q_wf = shlex.quote(web_file)
            q_sp = shlex.quote(stop_pkg)
            timer_sh = (
                "OLD=$(cat /data/local/tmp/_rif_notice.pid 2>/dev/null); "
                "[ -n \"$OLD\" ] && kill \"$OLD\" 2>/dev/null || true; "
                f"nohup sh -c 'sleep {dur}; "
                f"am force-stop {q_sp} >/dev/null 2>&1 || true; "
                f"if [ ! -f {LOCK_DIR}/billing_banner ]; then "
                f"  HP=$(cat {HTTPD_PID_FILE} 2>/dev/null); [ -n \"$HP\" ] && kill \"$HP\" 2>/dev/null || true; "
                f"  rm -f {HTTPD_PID_FILE}; "
                f"fi; "
                f"rm -f {q_rp} {q_wf} /data/local/tmp/_rif_notice.pid {NOTICE_VIEWER_FILE}' "
                "</dev/null >/dev/null 2>&1 & "
                "echo $! > /data/local/tmp/_rif_notice.pid"
            )
            _run([adb, "-s", serial, "shell", f"su -c {shlex.quote(timer_sh)} 2>/dev/null || ({timer_sh})"], timeout=6.0)
            mins, secs = divmod(dur, 60)
            dur_lbl = f"{mins} menit {secs} detik" if (mins and secs) else (f"{mins} menit" if mins else f"{secs} detik")
            img_note = " + foto" if img_uri else ""
            via_note = " via TV Bro" if viewer_pkg == "com.phlox.tvwebbrowser" else ""
            return True, f"Pesan{img_note} tampil di TV{via_note} (otomatis hilang dalam {dur_lbl})!{warn_suffix}"
        img_note = " + gambar" if img_uri else ""
        via_note = " via TV Bro" if viewer_pkg == "com.phlox.tvwebbrowser" else ""
        return True, f"Banner{img_note} berhasil ditampilkan di layar TV{via_note}!{warn_suffix}"
    fail_detail = ""
    if "VIEW_FAIL:" in (out or ""):
        fail_detail = out.split("VIEW_FAIL:", 1)[1].strip()
    return False, (
        fail_detail
        or err
        or out
        or "Gagal menampilkan pesan di TV (HTMLViewer bawaan ROM rusak dan belum ada browser TV seperti TV Bro/Chrome)."
    )


def dismiss_tv_banner(serial: str) -> tuple[bool, str]:
    """Closes any displayed TV notice/billing banner, cancels any notice timer, stops local httpd, and returns TV cleanly."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    inner = (
        f"NPID=$(cat /data/local/tmp/_rif_notice.pid 2>/dev/null); [ -n \"$NPID\" ] && kill \"$NPID\" 2>/dev/null || true; "
        f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
        f"HPID=$(cat {HTTPD_PID_FILE} 2>/dev/null); [ -n \"$HPID\" ] && kill \"$HPID\" 2>/dev/null || true; "
        f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
        f"for _vf in {NOTICE_VIEWER_FILE} {BANNER_VIEWER_FILE}; do "
        f"  _vp=$(cat \"$_vf\" 2>/dev/null); "
        f"  [ -n \"$_vp\" ] && am force-stop \"$_vp\" >/dev/null 2>&1 || true; "
        f"done; "
        f"am force-stop com.android.htmlviewer >/dev/null 2>&1 || true; "
        f"rm -f {BANNER_BOOT_SCRIPT} {LOCK_DIR}/banner.pid {LOCK_DIR}/billing_banner "
        f"{BANNER_HTML_PATH} {NOTICE_HTML_PATH} {HTTPD_PID_FILE} {NOTICE_VIEWER_FILE} {BANNER_VIEWER_FILE} "
        f"/data/local/tmp/_rif_notice.pid; "
        f"rm -rf {WEB_SERVE_DIR} 2>/dev/null || true; "
        f"svc power stayon false >/dev/null 2>&1 || true; "
        f"input keyevent KEYCODE_HOME >/dev/null 2>&1; "
        f"echo DISMISS_OK"
    )
    cmd = f"su -c {shlex.quote(inner)} 2>/dev/null || ({inner})"
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0 and "DISMISS_OK" in out, "Banner TV ditutup & kembali ke Home." if rc == 0 else (err or "Gagal menutup banner TV."))


def get_lock_state(serial: str) -> LockState:
    """Reads current lock status, lock mode (sleep/banner), disabled packages, countdown timer, and night schedule from STB."""
    st = LockState()
    adb = get_adb_bin()
    if not adb:
        return st

    cmd = (
        f"su -c '"
        f"echo LOCKED=$([ -f {LOCK_DIR}/locked ] && echo 1 || echo 0);"
        f"echo MODE=$(cat {LOCK_DIR}/lock_mode 2>/dev/null | head -n 1);"
        f"echo BANNER=$([ -f {LOCK_DIR}/billing_banner ] && echo 1 || echo 0);"
        f"echo CNT=$(wc -l < {LOCK_DIR}/disabled_pkgs.txt 2>/dev/null || echo 0);"
        f"echo REASON=$(cat {LOCK_DIR}/reason.txt 2>/dev/null | head -n 1);"
        f"echo PKGS=$(tr \"\\n\" \",\" < {LOCK_DIR}/disabled_pkgs.txt 2>/dev/null);"
        f"TPID=$(cat {LOCK_DIR}/timer.pid 2>/dev/null);"
        f"if [ -n \"$TPID\" ] && kill -0 \"$TPID\" 2>/dev/null; then "
        f"  echo TACT=1; echo TDESC=$(cat {LOCK_DIR}/timer.desc 2>/dev/null); "
        f"else echo TACT=0; fi;"
        f"if [ -f {LOCK_DIR}/schedule.conf ]; then cat {LOCK_DIR}/schedule.conf; fi"
        f"' 2>/dev/null"
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
    if rc != 0:
        return st

    kv: dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    st.is_locked = kv.get("LOCKED") == "1"
    st.banner_active = kv.get("BANNER") == "1"
    st.lock_mode = kv.get("MODE") or ("banner" if st.banner_active else ("sleep" if st.is_locked else ""))
    try:
        st.disabled_count = int((kv.get("CNT") or "0").strip())
    except ValueError:
        st.disabled_count = 0
    raw_pkgs = kv.get("PKGS", "")
    st.disabled_packages = [p.strip() for p in raw_pkgs.split(",") if p.strip()]
    st.reason = kv.get("REASON", "")
    st.timer_active = kv.get("TACT") == "1"
    st.timer_desc = kv.get("TDESC", "")
    st.schedule_enabled = kv.get("SCHED_ENABLED") == "1"
    if re.match(r"^\d{2}:\d{2}$", kv.get("LOCK_TIME", "")):
        st.schedule_lock_time = kv["LOCK_TIME"]
    if re.match(r"^\d{2}:\d{2}$", kv.get("UNLOCK_TIME", "")):
        st.schedule_unlock_time = kv["UNLOCK_TIME"]
    return st


def lock_stb(
    serial: str,
    reason: str = "Dikunci oleh admin",
    sleep_screen: bool = True,
    shutdown_after: bool = False,
    *,
    billing_banner: bool = False,
    banner_title: str = "LAYANAN STB DITANGGUHKAN",
    banner_message: str = "Masa sewa STB Anda telah berakhir. Silakan lakukan pembayaran agar layanan aktif kembali.",
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    image_path: str = "",
    selected_packages: Optional[list[str]] = None,
    excluded_packages: Optional[list[str]] = None,
) -> tuple[bool, str]:
    """
    Safely locks a SPECIFIC STB (strictly scoped by `serial`) for rental billing or parental control:
    - Freezes enabled third-party entertainment apps (`pm disable-user --user 0`)
      while STRICTLY preserving Magisk, Tailscale, ADB, Launcher, HTMLViewer, & System UI.
    - Supports Selective Lock (`selected_packages`) and Whitelist (`excluded_packages`).
    - When `billing_banner=True`: keeps STB alive & screen ON showing a fullscreen Billing Banner
      that survives reboots and resists accidental Home/Back presses until admin unlocks.
    - Fully reversible in 1 click via `unlock_stb()` with zero data loss.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    excl = {p.strip() for p in (excluded_packages or []) if p and p.strip()}
    if selected_packages is not None:
        to_disable = sorted({p.strip() for p in selected_packages if p and p.strip() and not _is_protected_package(p) and p.strip() not in excl})
    else:
        rc, out, err = _run([adb, "-s", serial, "shell", "pm list packages -3 -e"], timeout=10.0)
        if rc != 0:
            return False, err or "Gagal membaca daftar aplikasi STB."
        to_disable = sorted(
            {
                ln.replace("package:", "").strip()
                for ln in out.splitlines()
                if ln.startswith("package:")
            }
        )
        to_disable = [p for p in to_disable if p and not _is_protected_package(p) and p not in excl]

    safe_reason = reason.replace("'", "").replace('"', "").replace("\n", " ").strip()[:140] or "Dikunci oleh admin"
    pkgs_blob = "\n".join(to_disable)

    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(pkgs_blob + ("\n" if pkgs_blob else ""))
        local_list = tf.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_lock_pkgs.txt' 2>/dev/null || rm -f /data/local/tmp/_rif_lock_pkgs.txt"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_list, "/data/local/tmp/_rif_lock_pkgs.txt"], timeout=12.0)
        if rc_p != 0:
            return False, f"Gagal mengirim daftar paket ke STB: {err_p}"
    finally:
        Path(local_list).unlink(missing_ok=True)

    mode_str = "banner" if billing_banner else "sleep"
    lock_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR}; "
        f"if [ ! -f {LOCK_DIR}/disabled_pkgs.txt ] || [ ! -s {LOCK_DIR}/disabled_pkgs.txt ]; then "
        f"  cp /data/local/tmp/_rif_lock_pkgs.txt {LOCK_DIR}/disabled_pkgs.txt; "
        f"else "
        f"  cat /data/local/tmp/_rif_lock_pkgs.txt >> {LOCK_DIR}/disabled_pkgs.txt; "
        f"  sort -u {LOCK_DIR}/disabled_pkgs.txt -o {LOCK_DIR}/disabled_pkgs.txt; "
        f"fi; "
        f"rm -f /data/local/tmp/_rif_lock_pkgs.txt; "
        f"for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
        f"  am force-stop \"$p\" >/dev/null 2>&1; "
        f"  pm disable-user --user 0 \"$p\" >/dev/null 2>&1; "
        f"done; "
        f"echo \"{safe_reason}\" > {LOCK_DIR}/reason.txt; "
        f"echo \"{mode_str}\" > {LOCK_DIR}/lock_mode; "
        f"date +%s > {LOCK_DIR}/locked; "
        f"echo LOCK_OK'"
    )
    rc2, out2, err2 = _run([adb, "-s", serial, "shell", lock_cmd], timeout=35.0)
    if rc2 != 0 or "LOCK_OK" not in out2:
        return False, err2 or out2 or "Gagal mengunci STB (pastikan STB memiliki akses Root Magisk)."

    if billing_banner:
        ok_b, msg_b = show_tv_banner(
            serial,
            title=banner_title,
            message=banner_message,
            theme="billing",
            customer_name=customer_name,
            due_date_text=due_date_text,
            amount_text=amount_text,
            admin_name=admin_name,
            admin_contact=admin_contact,
            remote_path=BANNER_HTML_PATH,
            image_path=image_path,
        )
        # Install lightweight boot + foreground guard script so banner stays visible until admin unlocks
        browsers_str = " ".join(TV_BROWSER_PACKAGES)
        banner_fname = Path(BANNER_HTML_PATH).name
        guard_script = f"""#!/system/bin/sh
# RIF STB Control — Billing Banner Lock Guard (auto-exits immediately on unlock)
LOCK_DIR="{LOCK_DIR}"
HTML="{BANNER_HTML_PATH}"
WEB_DIR="{WEB_SERVE_DIR}"
WEB_FILE="{WEB_SERVE_DIR}/{banner_fname}"
HTTPD_PID="{HTTPD_PID_FILE}"

i=0
while [ "$(getprop sys.boot_completed)" != "1" ] && [ "$i" -lt 45 ]; do
  sleep 2
  i=$((i + 1))
done
sleep 4

svc power stayon true >/dev/null 2>&1 || true
for _p in com.android.htmlviewer {browsers_str}; do
  pm grant "$_p" android.permission.READ_EXTERNAL_STORAGE >/dev/null 2>&1 || true
  appops set "$_p" MANAGE_EXTERNAL_STORAGE allow >/dev/null 2>&1 || true
  appops set "$_p" LEGACY_STORAGE allow >/dev/null 2>&1 || true
done

_htmlviewer_usable() {{
  _apk=$(pm path com.android.htmlviewer 2>/dev/null | head -n 1 | sed 's/^package://')
  [ -n "$_apk" ] && [ -f "$_apk" ] || return 1
  _dir=$(dirname "$_apk")
  if [ -d "$_dir/oat" ] && [ -n "$(find "$_dir/oat" -name '*.odex' -o -name '*.vdex' 2>/dev/null | head -n 1)" ]; then return 0; fi
  [ -f "${{_apk%.apk}}.odex" ] && return 0
  if command -v unzip >/dev/null 2>&1 && unzip -l "$_apk" 2>/dev/null | grep -q 'classes.*\\.dex'; then return 0; fi
  _sz=$(wc -c < "$_apk" 2>/dev/null || echo 0)
  [ "${{_sz:-0}}" -ge 26000 ] && return 0
  return 1
}}

_ensure_httpd() {{
  mkdir -p "$WEB_DIR" 2>/dev/null && chmod 755 "$WEB_DIR" 2>/dev/null
  cp -f "$HTML" "$WEB_FILE" 2>/dev/null && chmod 644 "$WEB_FILE" 2>/dev/null
  _op=$(cat "$HTTPD_PID" 2>/dev/null)
  [ -n "$_op" ] && kill -0 "$_op" 2>/dev/null && return 0
  _bb=""
  for _b in /system/bin/busybox /system/xbin/busybox /sbin/.magisk/busybox/busybox /data/adb/magisk/busybox /vendor/bin/busybox busybox; do
    if "$_b" httpd --help >/dev/null 2>&1; then _bb="$_b"; break; fi
  done
  [ -n "$_bb" ] || return 1
  nohup "$_bb" httpd -f -p 127.0.0.1:{WEB_PORT} -h "$WEB_DIR" </dev/null >/dev/null 2>&1 &
  echo $! > "$HTTPD_PID"
  sleep 0.25
  return 0
}}

while [ -f "$LOCK_DIR/billing_banner" ] && [ -f "$HTML" ]; do
  TOP="$(dumpsys window displays 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 2)"
  [ -z "$TOP" ] && TOP="$(dumpsys activity activities 2>/dev/null | grep -E 'topResumedActivity=|mResumedActivity:|ResumedActivity:' | head -n 2)"
  [ -z "$TOP" ] && TOP="$(dumpsys window windows 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 2)"
  case "$TOP" in
    *htmlviewer*|*tvwebbrowser*|*tcl.browser*|*chrome*|*firefox*|*puffin*) ;;
    *)
      input keyevent KEYCODE_WAKEUP >/dev/null 2>&1
      _B_OK=""
      if _htmlviewer_usable; then
        _BO="$(am start -n com.android.htmlviewer/.HTMLViewerActivity -a android.intent.action.VIEW -d "file://$HTML" -t "text/html" --activity-clear-top 2>&1)"
        printf '%s' "$_BO" | grep -qiE '(^Error|Error type|Exception|unable to resolve|does not exist|Permission Denial)' || _B_OK=1
      fi
      if [ -z "$_B_OK" ] && _ensure_httpd; then
        _URL="http://127.0.0.1:{WEB_PORT}/{banner_fname}"
        for _bp in {browsers_str}; do
          pm path "$_bp" >/dev/null 2>&1 || continue
          _BO="$(am start -p "$_bp" -a android.intent.action.VIEW -d "$_URL" --activity-clear-top 2>&1)"
          if ! printf '%s' "$_BO" | grep -qiE '(^Error|Error type|Exception|unable to resolve|does not exist|Permission Denial)'; then
            echo "$_bp" > "{BANNER_VIEWER_FILE}" 2>/dev/null || true
            _B_OK=1; break
          fi
        done
      fi
      if [ -z "$_B_OK" ]; then
        am start -a android.intent.action.VIEW -d "file://$HTML" -t "text/html" >/dev/null 2>&1 || true
      fi
      ;;
  esac
  sleep 20
done
"""
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tfb:
            tfb.write(guard_script)
            local_guard = tfb.name
        try:
            _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_banner_guard.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_banner_guard.sh"], timeout=6.0)
            rc_g, _, _ = _run([adb, "-s", serial, "push", local_guard, "/data/local/tmp/_rif_banner_guard.sh"], timeout=10.0)
            if rc_g == 0:
                guard_cmd = (
                    f"su -c '"
                    f"mkdir -p {LOCK_DIR} /data/adb/service.d; "
                    f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
                    f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
                    f"touch {LOCK_DIR}/billing_banner; "
                    f"svc power stayon true >/dev/null 2>&1 || true; "
                    f"mv /data/local/tmp/_rif_banner_guard.sh {BANNER_BOOT_SCRIPT} && chmod 755 {BANNER_BOOT_SCRIPT}; "
                    f"nohup sh {BANNER_BOOT_SCRIPT} </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/banner.pid'"
                )
                _run([adb, "-s", serial, "shell", guard_cmd], timeout=12.0)
        finally:
            Path(local_guard).unlink(missing_ok=True)

        if ok_b:
            return True, f"STB dikunci ({len(to_disable)} app dibekukan) & Banner Jatuh Tempo aktif di layar TV (layar tetap menyala)."
        return True, f"STB dikunci ({len(to_disable)} app dibekukan), namun banner TV gagal terbuka: {msg_b}"

    if shutdown_after:
        _run([adb, "-s", serial, "shell", "su -c 'svc power shutdown || reboot -p'"], timeout=8.0)
        return True, f"STB dikunci ({len(to_disable)} app dibekukan) & dimatikan (Shutdown)."
    if sleep_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_SLEEP"], timeout=6.0)
        return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan) & layar ditidurkan."
    return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan). Tetap aktif walau STB di-reboot."


def unlock_stb(serial: str, wake_screen: bool = True) -> tuple[bool, str]:
    """Reverses `lock_stb()` cleanly — closes billing banner, stops guard, and restores every disabled app with zero data loss."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    unlock_cmd = (
        f"su -c '"
        f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
        f"HPID=$(cat {HTTPD_PID_FILE} 2>/dev/null); [ -n \"$HPID\" ] && kill \"$HPID\" 2>/dev/null || true; "
        f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
        f"for _vf in {BANNER_VIEWER_FILE} {NOTICE_VIEWER_FILE}; do "
        f"  _vp=$(cat \"$_vf\" 2>/dev/null); "
        f"  [ -n \"$_vp\" ] && am force-stop \"$_vp\" >/dev/null 2>&1 || true; "
        f"done; "
        f"rm -f {BANNER_BOOT_SCRIPT} {LOCK_DIR}/banner.pid {LOCK_DIR}/billing_banner {BANNER_HTML_PATH} "
        f"{HTTPD_PID_FILE} {BANNER_VIEWER_FILE}; "
        f"rm -rf {WEB_SERVE_DIR} 2>/dev/null || true; "
        f"svc power stayon false >/dev/null 2>&1 || true; "
        f"am force-stop com.android.htmlviewer >/dev/null 2>&1 || true; "
        f"CNT=0; "
        f"if [ -f {LOCK_DIR}/disabled_pkgs.txt ]; then "
        f"  for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
        f"    pm enable \"$p\" >/dev/null 2>&1 && CNT=$((CNT + 1)); "
        f"  done; "
        f"fi; "
        f"rm -f {LOCK_DIR}/locked {LOCK_DIR}/disabled_pkgs.txt {LOCK_DIR}/reason.txt {LOCK_DIR}/lock_mode; "
        f"echo UNLOCK_OK=$CNT'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", unlock_cmd], timeout=35.0)
    if rc != 0 or "UNLOCK_OK=" not in out:
        return False, err or out or "Gagal membuka kunci STB."

    if wake_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_WAKEUP; input keyevent KEYCODE_HOME"], timeout=6.0)
    m = re.search(r"UNLOCK_OK=(\d+)", out)
    cnt = m.group(1) if m else "semua"
    return True, f"Kunci STB dibuka ({cnt} aplikasi dipulihkan & banner ditutup)."


def shutdown_stb(serial: str) -> tuple[bool, str]:
    """Powers off the STB cleanly."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", "su -c 'svc power shutdown || reboot -p'"], timeout=10.0)
    return (rc == 0, "Perintah matikan STB (Shutdown) dikirim." if rc == 0 else (err or "Gagal mematikan STB."))


def start_countdown_timer(serial: str, minutes: int, action: str = "lock_sleep") -> tuple[bool, str]:
    """
    Starts an autonomous countdown timer directly on the STB (runs even if laptop closes!).
    action: 'sleep' | 'lock_sleep' | 'shutdown'
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    minutes = max(1, min(720, int(minutes)))
    secs = minutes * 60

    label_map = {
        "sleep": f"Tidurkan layar dalam {minutes} menit",
        "lock_sleep": f"Kunci app & tidurkan layar dalam {minutes} menit",
        "shutdown": f"Matikan STB (Shutdown) dalam {minutes} menit",
    }
    desc = label_map.get(action, label_map["lock_sleep"])

    if action == "sleep":
        action_sh = "input keyevent KEYCODE_SLEEP"
    elif action == "shutdown":
        action_sh = "svc power shutdown || reboot -p"
    else:
        action_sh = (
            f"mkdir -p {LOCK_DIR}; "
            f"pm list packages -3 -e | sed 's/package://' | "
            f"grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview|htmlviewer|tvwebbrowser' "
            f"> {LOCK_DIR}/disabled_pkgs.txt; "
            f"for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
            f"  am force-stop \"$p\" >/dev/null 2>&1; pm disable-user --user 0 \"$p\" >/dev/null 2>&1; "
            f"done; "
            f"echo 'Timer otomatis aktif' > {LOCK_DIR}/reason.txt; "
            f"echo 'sleep' > {LOCK_DIR}/lock_mode; "
            f"date +%s > {LOCK_DIR}/locked; "
            f"input keyevent KEYCODE_SLEEP"
        )

    timer_script = f"""#!/system/bin/sh
sleep {secs}
{action_sh}
rm -f {LOCK_DIR}/timer.pid {LOCK_DIR}/timer.desc
"""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(timer_script)
        local_sh = tf.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_timer.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_timer.sh"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_timer.sh"], timeout=12.0)
        if rc_p != 0:
            return False, f"Gagal mengirim script timer: {err_p}"
    finally:
        Path(local_sh).unlink(missing_ok=True)

    run_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR}; "
        f"OLD=$(cat {LOCK_DIR}/timer.pid 2>/dev/null); [ -n \"$OLD\" ] && kill \"$OLD\" 2>/dev/null || true; "
        f"mv /data/local/tmp/_rif_timer.sh {LOCK_DIR}/timer.sh && chmod 755 {LOCK_DIR}/timer.sh; "
        f"echo {shlex.quote(desc)} > {LOCK_DIR}/timer.desc; "
        f"nohup sh {LOCK_DIR}/timer.sh </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/timer.pid; "
        f"echo TIMER_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", run_cmd], timeout=12.0)
    if rc == 0 and "TIMER_OK" in out:
        return True, f"Timer aktif di STB: {desc} (tetap jalan walau laptop ditutup)."
    return False, err or out or "Gagal menjalankan timer (pastikan STB Root Magisk)."


def cancel_countdown_timer(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cmd = (
        f"su -c '"
        f"OLD=$(cat {LOCK_DIR}/timer.pid 2>/dev/null); "
        f"[ -n \"$OLD\" ] && kill \"$OLD\" 2>/dev/null || true; "
        f"pkill -f \"[t]imer\\.sh\" 2>/dev/null || true; "
        f"rm -f {LOCK_DIR}/timer.pid {LOCK_DIR}/timer.desc {LOCK_DIR}/timer.sh; "
        f"echo CANCEL_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0 and "CANCEL_OK" in out, "Timer dibatalkan." if rc == 0 else (err or "Gagal membatalkan timer."))


def set_night_schedule(serial: str, enabled: bool, lock_time: str = "22:00", unlock_time: str = "06:00") -> tuple[bool, str]:
    """
    Configures an ultra-lightweight daily parental/curfew schedule directly on the STB
    via `/data/adb/service.d/rif-schedule.sh` (0% /system edits, survives reboot, ~0% CPU).
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    if not enabled:
        cmd = (
            f"su -c '"
            f"SPID=$(cat {LOCK_DIR}/schedule.pid 2>/dev/null); [ -n \"$SPID\" ] && kill \"$SPID\" 2>/dev/null || true; "
            f"pkill -f \"[r]if-schedule\\.sh\" 2>/dev/null || true; "
            f"rm -f {SCHEDULE_SCRIPT} {LOCK_DIR}/schedule.conf {LOCK_DIR}/schedule.pid; "
            f"echo SCHED_OFF'"
        )
        rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
        return (rc == 0 and "SCHED_OFF" in out, "Jadwal jam malam dinonaktifkan." if rc == 0 else (err or "Gagal menonaktifkan jadwal."))

    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", lock_time) or not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", unlock_time):
        return False, "Format jam harus HH:MM (contoh: 22:00 dan 06:00)."

    conf_content = f"SCHED_ENABLED=1\nLOCK_TIME={lock_time}\nUNLOCK_TIME={unlock_time}\n"
    sched_script = f"""#!/system/bin/sh
# RIF STB Control — Daily Curfew / Parental Lock Scheduler (0% /system edits)
LOCK_DIR="{LOCK_DIR}"
CONF="$LOCK_DIR/schedule.conf"
LAST_MIN=""

while [ -f "$CONF" ]; do
  . "$CONF"
  [ "$SCHED_ENABLED" != "1" ] && exit 0
  NOW="$(date +%H:%M)"
  if [ "$NOW" != "$LAST_MIN" ]; then
    LAST_MIN="$NOW"
    if [ "$NOW" = "$LOCK_TIME" ] && [ ! -f "$LOCK_DIR/locked" ]; then
      pm list packages -3 -e | sed 's/package://' | grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview|htmlviewer|tvwebbrowser' > "$LOCK_DIR/disabled_pkgs.txt"
      for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
        am force-stop "$p" >/dev/null 2>&1
        pm disable-user --user 0 "$p" >/dev/null 2>&1
      done
      echo "Jadwal jam malam ($LOCK_TIME - $UNLOCK_TIME)" > "$LOCK_DIR/reason.txt"
      echo "sleep" > "$LOCK_DIR/lock_mode"
      date +%s > "$LOCK_DIR/locked"
      input keyevent KEYCODE_SLEEP >/dev/null 2>&1
    elif [ "$NOW" = "$UNLOCK_TIME" ] && [ -f "$LOCK_DIR/locked" ] && [ ! -f "$LOCK_DIR/billing_banner" ]; then
      if [ -f "$LOCK_DIR/disabled_pkgs.txt" ]; then
        for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
          pm enable "$p" >/dev/null 2>&1
        done
      fi
      rm -f "$LOCK_DIR/locked" "$LOCK_DIR/disabled_pkgs.txt" "$LOCK_DIR/reason.txt" "$LOCK_DIR/lock_mode"
      input keyevent KEYCODE_WAKEUP >/dev/null 2>&1
    fi
  fi
  sleep 45
done
"""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf1:
        tf1.write(conf_content)
        local_conf = tf1.name
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf2:
        tf2.write(sched_script)
        local_sh = tf2.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_sched.conf /data/local/tmp/_rif_sched.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_sched.conf /data/local/tmp/_rif_sched.sh"], timeout=6.0)
        rc_c, _, err_c = _run([adb, "-s", serial, "push", local_conf, "/data/local/tmp/_rif_sched.conf"], timeout=10.0)
        rc_s, _, err_s = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_sched.sh"], timeout=10.0)
        if rc_c != 0 or rc_s != 0:
            return False, f"Gagal mengirim jadwal ke STB: {err_c or err_s}"
    finally:
        Path(local_conf).unlink(missing_ok=True)
        Path(local_sh).unlink(missing_ok=True)

    install_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR} /data/adb/service.d; "
        f"SPID=$(cat {LOCK_DIR}/schedule.pid 2>/dev/null); [ -n \"$SPID\" ] && kill \"$SPID\" 2>/dev/null || true; "
        f"pkill -f \"[r]if-schedule\\.sh\" 2>/dev/null || true; "
        f"mv /data/local/tmp/_rif_sched.conf {LOCK_DIR}/schedule.conf && "
        f"mv /data/local/tmp/_rif_sched.sh {SCHEDULE_SCRIPT} && "
        f"chmod 755 {SCHEDULE_SCRIPT} && "
        f"nohup sh {SCHEDULE_SCRIPT} </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/schedule.pid; "
        f"echo SCHED_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", install_cmd], timeout=12.0)
    if rc == 0 and "SCHED_OK" in out:
        return True, f"Jadwal harian aktif di STB: kunci otomatis jam {lock_time}, buka jam {unlock_time}."
    return False, err or out or "Gagal memasang jadwal (pastikan STB Root Magisk)."
