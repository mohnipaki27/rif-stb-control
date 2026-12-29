from __future__ import annotations

import hashlib
import os
import re
import shlex
import struct
import subprocess
import uuid
from pathlib import Path
from typing import Optional

from .adb_engine import get_adb_bin, subprocess_hidden_kwargs
from .config import CACHE_DIR

ICON_CACHE_DIR = CACHE_DIR / "app_icons"
_TONES = ("sky", "emerald", "amber", "coral", "teal", "blue")


def app_monogram_info(name: str, is_system: bool) -> tuple[str, str]:
    """Returns deterministic (2-letter monogram, color tone) for crisp fallback app badges."""
    words = [w for w in re.split(r"[^A-Za-z0-9]+", (name or "").strip()) if w]
    if len(words) >= 2:
        mono = (words[0][0] + words[1][0]).upper()
    elif words:
        mono = words[0][:2].upper()
    else:
        mono = "TV"
    if is_system:
        return mono, "teal"
    h = int(hashlib.md5((name or "app").encode("utf-8")).hexdigest()[:6], 16)
    return mono, _TONES[h % len(_TONES)]


def _safe_pkg_stem(pkg: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "_", pkg.strip())


def get_cached_app_icon(pkg: str) -> Optional[Path]:
    """Returns local cached PNG/WebP icon path if already fetched (0 ms, 0 STB traffic)."""
    stem = _safe_pkg_stem(pkg)
    for ext in (".png", ".webp"):
        p = ICON_CACHE_DIR / f"{stem}{ext}"
        if p.is_file() and p.stat().st_size > 64:
            return p
    return None


def is_icon_known_unavailable(pkg: str) -> bool:
    stem = _safe_pkg_stem(pkg)
    return (ICON_CACHE_DIR / f"{stem}.none").is_file()


def _adb_exec_bytes(adb: str, serial: str, shell_cmd: str, timeout: float = 15.0) -> bytes:
    try:
        cp = subprocess.run(
            [adb, "-s", serial, "exec-out", shell_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=timeout,
            **subprocess_hidden_kwargs(),
        )
        return cp.stdout if cp.returncode == 0 else b""
    except Exception:
        return b""


def _adb_shell_text(adb: str, serial: str, shell_cmd: str, timeout: float = 10.0) -> str:
    try:
        cp = subprocess.run(
            [adb, "-s", serial, "shell", shell_cmd],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **subprocess_hidden_kwargs(),
        )
        return cp.stdout if cp.returncode == 0 else ""
    except Exception:
        return ""


def _extract_icon_res_id_from_axml(data: bytes) -> int:
    """Extracts android:icon (0x01010002) or android:banner (0x010103f2) resource ID from binary AndroidManifest.xml."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != 0x0003:
        return 0
    pos = 8
    res_ids: list[int] = []
    icon_id = 0
    banner_id = 0
    while pos + 8 <= len(data):
        ctype, hsz, csz = struct.unpack_from("<HHI", data, pos)
        if csz < 8 or pos + csz > len(data):
            break
        if ctype == 0x0180:  # XML_RESOURCE_MAP
            cnt = (csz - hsz) // 4
            res_ids = list(struct.unpack_from(f"<{cnt}I", data, pos + hsz))
        elif ctype == 0x0102:  # START_ELEMENT
            if pos + 36 > pos + csz:
                break
            attr_cnt = struct.unpack_from("<H", data, pos + 28)[0]
            apos = pos + 36
            for _ in range(attr_cnt):
                if apos + 20 > pos + csz:
                    break
                _ns, name_idx, _raw_val, _sz, _r0, dtype, dval = struct.unpack_from("<iiiHBBi", data, apos)
                apos += 20
                if 0 <= name_idx < len(res_ids):
                    rid = res_ids[name_idx]
                    if rid == 0x01010002 and dtype == 1:
                        icon_id = dval & 0xFFFFFFFF
                    elif rid == 0x010103F2 and dtype == 1:
                        banner_id = dval & 0xFFFFFFFF
            if icon_id or banner_id:
                break
        pos += csz
    return icon_id or banner_id


def _extract_drawable_ref_from_xml(data: bytes) -> int:
    """Follows 1 hop inside adaptive-icon XML (android:drawable=0x01010199) to find foreground PNG resource ID."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != 0x0003:
        return 0
    pos = 8
    res_ids: list[int] = []
    refs: list[int] = []
    while pos + 8 <= len(data):
        ctype, hsz, csz = struct.unpack_from("<HHI", data, pos)
        if csz < 8 or pos + csz > len(data):
            break
        if ctype == 0x0180:
            cnt = (csz - hsz) // 4
            res_ids = list(struct.unpack_from(f"<{cnt}I", data, pos + hsz))
        elif ctype == 0x0102 and pos + 36 <= pos + csz:
            attr_cnt = struct.unpack_from("<H", data, pos + 28)[0]
            apos = pos + 36
            for _ in range(attr_cnt):
                if apos + 20 > pos + csz:
                    break
                _ns, name_idx, _raw, _sz, _r0, dtype, dval = struct.unpack_from("<iiiHBBi", data, apos)
                apos += 20
                if 0 <= name_idx < len(res_ids) and res_ids[name_idx] == 0x01010199 and dtype == 1:
                    refs.append(dval & 0xFFFFFFFF)
        pos += csz
    # Adaptive icon XML usually lists <background> first, <foreground> second -> prefer last ref
    return refs[-1] if refs else 0


def _read_string_pool(data: bytes, offset: int) -> list[str]:
    _ctype, hsz, _csz = struct.unpack_from("<HHI", data, offset)
    scnt, _, flags, sstart, _ = struct.unpack_from("<IIIII", data, offset + 8)
    is_utf8 = bool(flags & (1 << 8))
    offs = struct.unpack_from(f"<{scnt}I", data, offset + hsz)
    base = offset + sstart
    out: list[str] = []
    dlen = len(data)
    for o in offs:
        p = base + o
        if p >= dlen:
            out.append("")
            continue
        if is_utf8:
            b = data[p]
            p += 2 if (b & 0x80) else 1
            if p >= dlen:
                out.append("")
                continue
            b = data[p]
            if b & 0x80:
                if p + 1 >= dlen:
                    out.append("")
                    continue
                slen = ((b & 0x7F) << 8) | data[p + 1]
                p += 2
            else:
                slen = b
                p += 1
            out.append(data[p : p + slen].decode("utf-8", errors="replace"))
        else:
            if p + 2 > dlen:
                out.append("")
                continue
            u = struct.unpack_from("<H", data, p)[0]
            if u & 0x8000:
                if p + 4 > dlen:
                    out.append("")
                    continue
                slen = ((u & 0x7FFF) << 16) | struct.unpack_from("<H", data, p + 2)[0]
                p += 4
            else:
                slen = u
                p += 2
            out.append(data[p : p + slen * 2].decode("utf-16-le", errors="replace"))
    return out


def _resolve_res_paths_from_arsc(arsc: bytes, target_id: int) -> list[str]:
    """Resolves all resource file paths (PNG/WebP/XML) for a given 0x7fXXXXXX resource ID."""
    if not target_id or len(arsc) < 12:
        return []
    t_pkg = (target_id >> 24) & 0xFF
    t_type = (target_id >> 16) & 0xFF
    t_entry = target_id & 0xFFFF
    pos = 12
    global_strings: list[str] = []
    results: list[str] = []
    while pos + 8 <= len(arsc):
        ctype, hsz, csz = struct.unpack_from("<HHI", arsc, pos)
        if csz < 8 or pos + csz > len(arsc):
            break
        if ctype == 0x0001 and not global_strings:
            global_strings = _read_string_pool(arsc, pos)
        elif ctype == 0x0200:
            pkg_id = struct.unpack_from("<I", arsc, pos + 8)[0]
            if pkg_id == t_pkg:
                p2 = pos + hsz
                end2 = pos + csz
                while p2 + 8 <= end2:
                    ct2, h2, cs2 = struct.unpack_from("<HHI", arsc, p2)
                    if cs2 < 8 or p2 + cs2 > end2:
                        break
                    if ct2 == 0x0201:
                        tid = arsc[p2 + 8]
                        if tid == t_type:
                            ecnt = struct.unpack_from("<I", arsc, p2 + 12)[0]
                            estart = struct.unpack_from("<I", arsc, p2 + 16)[0]
                            if t_entry < ecnt and p2 + h2 + (t_entry + 1) * 4 <= end2:
                                eoff = struct.unpack_from("<I", arsc, p2 + h2 + t_entry * 4)[0]
                                if eoff != 0xFFFFFFFF:
                                    ep = p2 + estart + eoff
                                    if ep + 16 <= end2:
                                        esz, eflags, _ = struct.unpack_from("<HHI", arsc, ep)
                                        if not (eflags & 1) and ep + esz + 8 <= end2:
                                            _, _, dtype, dval = struct.unpack_from("<HBBi", arsc, ep + esz)
                                            if dtype == 3 and 0 <= dval < len(global_strings):
                                                results.append(global_strings[dval])
                    p2 += cs2
        pos += csz
    return results


def _valid_image_ext(raw: bytes) -> Optional[str]:
    if len(raw) < 32:
        return None
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if raw.startswith(b"RIFF") and raw[8:12] == b"WEBP":
        return ".webp"
    return None


def _pick_best_filename_icon(listing: str) -> Optional[str]:
    """Fast-path: finds standard non-obfuscated ic_launcher / app_icon PNG/WebP from `unzip -l`."""
    candidates: list[tuple[int, int, str]] = []
    for ln in listing.splitlines():
        m = re.match(r"^\s*(\d+)\s+\S+\s+\S+\s+(.+)$", ln)
        if not m:
            continue
        size = int(m.group(1))
        path = m.group(2).strip()
        low = path.lower()
        if not (low.endswith(".png") or low.endswith(".webp")) or low.endswith(".9.png"):
            continue
        if not low.startswith("res/"):
            continue
        score = 0
        if "ic_launcher_round" in low or "ic_launcher." in low or "ic_launcher_foreground" in low:
            score += 100
        elif "ic_launcher" in low or "app_icon" in low or "ic_app" in low:
            score += 80
        elif "tv_banner" in low or "banner" in low:
            score += 45
        else:
            continue
        if "xxhdpi" in low:
            score += 25
        elif "xhdpi" in low:
            score += 30
        elif "hdpi" in low:
            score += 20
        elif "xxxhdpi" in low:
            score += 15
        candidates.append((score, size, path))
    if not candidates:
        return None
    candidates.sort(key=lambda x: (x[0], x[1]), reverse=True)
    return candidates[0][2]


def _arsc_size_from_listing(listing: str) -> int:
    for ln in listing.splitlines():
        if ln.rstrip().endswith("resources.arsc"):
            m = re.match(r"^\s*(\d+)\s+", ln)
            if m:
                return int(m.group(1))
    return 0


def fetch_app_icon(serial: str, pkg: str, apk_path: str = "", unzip_cmd: str = "") -> Optional[Path]:
    """
    Fetches real APK launcher icon (PNG/WebP) from STB and caches permanently on disk.
    1. Instant cache hit (0 ms)
    2. Fast filename match via `unzip -l` (~50 ms, ~10 KB)
    3. Pure-Python AXML + ARSC resolution for AAPT2-obfuscated APKs (e.g. res/9w.png)
    """
    cached = get_cached_app_icon(pkg)
    if cached:
        return cached
    if is_icon_known_unavailable(pkg):
        return None

    adb = get_adb_bin()
    if not adb:
        return None

    ICON_CACHE_DIR.mkdir(parents=True, exist_ok=True)
    stem = _safe_pkg_stem(pkg)

    if not apk_path:
        out = _adb_shell_text(adb, serial, f"pm path {shlex.quote(pkg)}", timeout=6.0)
        for ln in out.splitlines():
            if ln.startswith("package:"):
                apk_path = ln.split(":", 1)[1].strip()
                break
    if not apk_path:
        return None

    if not unzip_cmd:
        # Prefer busybox unzip (supports APK v2 signing blocks cleanly without invalid magic errors)
        chk = _adb_shell_text(
            adb,
            serial,
            "[ -x /system/bin/busybox ] && echo '/system/bin/busybox unzip' || ([ -x /data/adb/magisk/busybox ] && echo '/data/adb/magisk/busybox unzip' || echo unzip)",
            timeout=4.0,
        ).strip()
        unzip_cmd = chk or "unzip"

    q_apk = shlex.quote(apk_path)
    listing = _adb_shell_text(adb, serial, f"{unzip_cmd} -l {q_apk} 2>/dev/null", timeout=10.0)
    if not listing:
        return None

    chosen_path = _pick_best_filename_icon(listing)
    transient_fail = False

    # Fallback for AAPT2-obfuscated APKs (e.g. res/9w.png): resolve via AndroidManifest.xml + resources.arsc
    if not chosen_path:
        arsc_sz = _arsc_size_from_listing(listing)
        if 0 < arsc_sz <= 6_000_000:
            axml = _adb_exec_bytes(adb, serial, f"{unzip_cmd} -p {q_apk} AndroidManifest.xml 2>/dev/null", timeout=10.0)
            if not axml:
                transient_fail = True
            rid = _extract_icon_res_id_from_axml(axml) if axml else 0
            if rid:
                arsc = _adb_exec_bytes(adb, serial, f"{unzip_cmd} -p {q_apk} resources.arsc 2>/dev/null", timeout=22.0)
                if not arsc:
                    transient_fail = True
                paths = _resolve_res_paths_from_arsc(arsc, rid) if arsc else []
                imgs = [p for p in paths if p.lower().endswith((".png", ".webp")) and not p.lower().endswith(".9.png")]
                if not imgs:
                    # Try 1-hop adaptive icon XML -> foreground PNG
                    xmls = [p for p in paths if p.lower().endswith(".xml")]
                    if xmls:
                        xbytes = _adb_exec_bytes(adb, serial, f"{unzip_cmd} -p {q_apk} {shlex.quote(xmls[0])} 2>/dev/null", timeout=8.0)
                        fg_rid = _extract_drawable_ref_from_xml(xbytes)
                        if fg_rid:
                            fg_paths = _resolve_res_paths_from_arsc(arsc, fg_rid)
                            imgs = [p for p in fg_paths if p.lower().endswith((".png", ".webp")) and not p.lower().endswith(".9.png")]
                if imgs:
                    # Prefer middle/higher density image (usually index -1 or -2)
                    chosen_path = imgs[-1]

    if not chosen_path:
        if not transient_fail:
            (ICON_CACHE_DIR / f"{stem}.none").write_bytes(b"")
        return None

    raw = _adb_exec_bytes(adb, serial, f"{unzip_cmd} -p {q_apk} {shlex.quote(chosen_path)} 2>/dev/null", timeout=12.0)
    if not raw:
        return None
    ext = _valid_image_ext(raw)
    if not ext:
        (ICON_CACHE_DIR / f"{stem}.none").write_bytes(b"")
        return None

    out_file = ICON_CACHE_DIR / f"{stem}{ext}"
    tmp_file = ICON_CACHE_DIR / f".{stem}.{uuid.uuid4().hex[:6]}.tmp"
    try:
        tmp_file.write_bytes(raw)
        os.replace(tmp_file, out_file)
    finally:
        if tmp_file.exists():
            try:
                tmp_file.unlink()
            except OSError:
                pass
    return out_file
