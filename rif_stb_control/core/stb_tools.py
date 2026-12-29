"""Advanced on-demand STB utilities: Wi-Fi/DNS/Ping, Boot App, HDMI Display/DPI, Logcat, App Backup, and App Update Check."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.request
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Optional

from .adb_engine import _run, get_adb_bin, subprocess_hidden_kwargs

BOOT_APP_DIR = "/data/adb/rif-boot-app"
BOOT_APP_SCRIPT = "/data/adb/service.d/98-rif-boot-app.sh"
GITHUB_LATEST_RELEASE_API = "https://api.github.com/repos/mohnipaki27/rif-stb-control/releases/latest"


@dataclass
class StbNetworkInfo:
    wifi_ssid: str = "—"
    wifi_rssi: int = 0
    wifi_quality: str = "—"
    wifi_speed_mbps: int = 0
    eth_connected: bool = False
    private_dns_mode: str = "off"
    private_dns_host: str = ""


@dataclass
class StbDisplayInfo:
    physical_size: str = "—"
    override_size: str = ""
    physical_density: str = "—"
    override_density: str = ""


@dataclass
class UpdateCheckResult:
    checked: bool = False
    has_update: bool = False
    current_version: str = ""
    latest_version: str = ""
    tag_name: str = ""
    published_at: str = ""
    release_url: str = ""
    summary: str = ""
    changelog: str = ""
    win_installer_url: str = ""
    win_installer_name: str = ""
    win_installer_size: int = 0
    sha256_url: str = ""
    tarball_url: str = ""
    error: str = ""


def _signal_quality_label(rssi: int) -> str:
    if rssi == 0:
        return "Tidak terhubung"
    if rssi >= -55:
        return f"Sangat Kuat ({rssi} dBm)"
    if rssi >= -68:
        return f"Baik ({rssi} dBm)"
    if rssi >= -78:
        return f"Sedang ({rssi} dBm)"
    return f"Lemah ({rssi} dBm)"


def get_stb_network_info(serial: str) -> StbNetworkInfo:
    """Reads Wi-Fi SSID/RSSI, Ethernet state, and Android Private DNS settings in one ADB call."""
    info = StbNetworkInfo()
    adb = get_adb_bin()
    if not adb:
        return info

    cmd = (
        "echo DNS_MODE=$(settings get global private_dns_mode 2>/dev/null); "
        "echo DNS_SPEC=$(settings get global private_dns_specifier 2>/dev/null); "
        "echo ETH=$(ip -o -4 addr show eth0 2>/dev/null | head -n 1); "
        "dumpsys wifi 2>/dev/null | grep -E 'mWifiInfo SSID:|SSID:|RSSI:|Link speed:' | head -n 8"
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
    if rc != 0:
        return info

    for ln in out.splitlines():
        s = ln.strip()
        if s.startswith("DNS_MODE="):
            v = s.split("=", 1)[1].strip()
            info.private_dns_mode = "" if v in ("null", "") else v
        elif s.startswith("DNS_SPEC="):
            v = s.split("=", 1)[1].strip()
            info.private_dns_host = "" if v in ("null", "") else v
        elif s.startswith("ETH="):
            info.eth_connected = "inet " in s
        else:
            m_ssid = re.search(r"SSID:\s*\"?([^\",]+)\"?", s)
            if m_ssid and m_ssid.group(1) not in ("<unknown ssid>", "0x", ""):
                info.wifi_ssid = m_ssid.group(1).strip()
            m_rssi = re.search(r"RSSI:\s*(-?\d+)", s)
            if m_rssi:
                val = int(m_rssi.group(1))
                if -120 <= val < 0:
                    info.wifi_rssi = val
                    info.wifi_quality = _signal_quality_label(val)
            m_spd = re.search(r"Link speed:\s*(\d+)", s)
            if m_spd:
                info.wifi_speed_mbps = int(m_spd.group(1))

    if info.wifi_ssid == "—" and info.eth_connected:
        info.wifi_ssid = "Kabel LAN (Ethernet)"
        info.wifi_quality = "Stabil (LAN)"
    return info


def set_stb_private_dns(serial: str, mode: str, hostname: str = "") -> tuple[bool, str]:
    """Configures Android 9+ Private DNS (e.g., AdGuard DNS to block ads, Cloudflare, Google, or Off)."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    mode = mode.strip().lower()
    if mode not in ("off", "opportunistic", "hostname"):
        return False, f"Mode DNS tidak dikenal: {mode}"

    if mode == "hostname":
        host = hostname.strip()
        if not host or not re.match(r"^[A-Za-z0-9.-]+$", host):
            return False, "Hostname DNS tidak valid (contoh: dns.adguard-dns.com)."
        cmd = (
            f"settings put global private_dns_mode hostname && "
            f"settings put global private_dns_specifier {shlex.quote(host)}"
        )
        rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
        if rc != 0:
            rc, _, err = _run([adb, "-s", serial, "shell", f"su -c {shlex.quote(cmd)}"], timeout=8.0)
        return (rc == 0, f"Private DNS diatur ke {host}." if rc == 0 else (err or "Gagal mengatur Private DNS."))

    cmd = f"settings put global private_dns_mode {shlex.quote(mode)}"
    rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
    if rc != 0:
        rc, _, err = _run([adb, "-s", serial, "shell", f"su -c {shlex.quote(cmd)}"], timeout=8.0)
    lbl = "Otomatis" if mode == "opportunistic" else "Nonaktif (Bawaan Router)"
    return (rc == 0, f"Private DNS diatur ke {lbl}." if rc == 0 else (err or "Gagal mengatur Private DNS."))


def run_stb_ping_test(serial: str, host: str = "1.1.1.1", count: int = 4) -> tuple[bool, str]:
    """Runs a quick ping test directly from inside the STB to diagnose client internet lag."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    safe_host = host.strip() or "1.1.1.1"
    if not re.match(r"^[A-Za-z0-9.-]+$", safe_host):
        return False, "Alamat host ping tidak valid."
    cnt = max(2, min(8, int(count)))
    rc, out, err = _run([adb, "-s", serial, "shell", f"ping -c {cnt} -W 3 {shlex.quote(safe_host)}"], timeout=18.0)
    txt = (out or err or "").strip()
    if rc == 0 and txt:
        # Extract concise summary line
        m_rtt = re.search(r"min/avg/max[^=]*=\s*([0-9.]+)/([0-9.]+)/([0-9.]+)", txt)
        m_loss = re.search(r"(\d+)%\s*packet loss", txt)
        if m_rtt:
            loss_s = f", loss {m_loss.group(1)}%" if m_loss else ""
            return True, f"Ping {safe_host}: rata-rata {m_rtt.group(2)} ms (min {m_rtt.group(1)} / max {m_rtt.group(3)} ms{loss_s})"
        return True, txt.splitlines()[-1]
    return False, f"Ping ke {safe_host} gagal / internet STB bermasalah.\n{txt[:200]}"


def get_boot_app(serial: str) -> str:
    """Returns package name configured to auto-launch at STB boot (or empty string)."""
    adb = get_adb_bin()
    if not adb:
        return ""
    rc, out, _ = _run(
        [adb, "-s", serial, "shell", f"su -c 'cat {BOOT_APP_DIR}/package.txt 2>/dev/null' 2>/dev/null"],
        timeout=6.0,
    )
    if rc == 0:
        return out.strip().splitlines()[0].strip() if out.strip() else ""
    return ""


def set_boot_app(serial: str, package_name: str) -> tuple[bool, str]:
    """
    Configures (or clears) a Magisk boot script that auto-opens one chosen app (e.g., IPTV / MeeTube)
    after Android finishes booting. Zero /system edits, completely reversible.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    pkg = (package_name or "").strip()
    if not pkg:
        cmd = f"su -c 'rm -f {BOOT_APP_SCRIPT} {BOOT_APP_DIR}/package.txt && echo BOOT_OFF'"
        rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
        return (rc == 0 and "BOOT_OFF" in out, "Auto-Start Aplikasi saat Boot dinonaktifkan." if rc == 0 else (err or "Gagal menonaktifkan Boot App."))

    if not re.match(r"^[A-Za-z0-9._-]+$", pkg):
        return False, f"Nama paket tidak valid: {pkg}"

    script = f"""#!/system/bin/sh
# RIF STB Control — Auto-Start App on Boot (0% /system edits)
PKG="{pkg}"
LOCK_FILE="/data/adb/rif-stb-lock/locked"

i=0
while [ "$(getprop sys.boot_completed)" != "1" ] && [ "$i" -lt 45 ]; do
  sleep 2
  i=$((i + 1))
done
sleep 6

# Jangan buka app hiburan jika STB sedang dalam status TERKUNCI
[ -f "$LOCK_FILE" ] && exit 0

monkey -p "$PKG" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1 || \\
  monkey -p "$PKG" -c android.intent.category.LEANBACK_LAUNCHER 1 >/dev/null 2>&1
"""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(script)
        local_sh = tf.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_boot_app.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_boot_app.sh"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_boot_app.sh"], timeout=10.0)
        if rc_p != 0:
            return False, f"Gagal mengirim script boot app: {err_p}"
    finally:
        Path(local_sh).unlink(missing_ok=True)

    install_cmd = (
        f"su -c '"
        f"mkdir -p {BOOT_APP_DIR} /data/adb/service.d && "
        f"echo {shlex.quote(pkg)} > {BOOT_APP_DIR}/package.txt && "
        f"mv /data/local/tmp/_rif_boot_app.sh {BOOT_APP_SCRIPT} && "
        f"chmod 755 {BOOT_APP_SCRIPT} && echo BOOT_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", install_cmd], timeout=10.0)
    if rc == 0 and "BOOT_OK" in out:
        return True, f"Auto-Start saat Boot aktif untuk {pkg} (otomatis terbuka setiap STB dinyalakan)."
    return False, err or out or "Gagal memasang Auto-Start Boot App (butuh Root Magisk)."


def get_display_info(serial: str) -> StbDisplayInfo:
    info = StbDisplayInfo()
    adb = get_adb_bin()
    if not adb:
        return info
    rc, out, _ = _run([adb, "-s", serial, "shell", "wm size; wm density"], timeout=6.0)
    if rc != 0:
        return info
    for ln in out.splitlines():
        s = ln.strip()
        if s.startswith("Physical size:"):
            info.physical_size = s.split(":", 1)[1].strip()
        elif s.startswith("Override size:"):
            info.override_size = s.split(":", 1)[1].strip()
        elif s.startswith("Physical density:"):
            info.physical_density = s.split(":", 1)[1].strip()
        elif s.startswith("Override density:"):
            info.override_density = s.split(":", 1)[1].strip()
    return info


def set_display_size(serial: str, size: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    s = size.strip().lower()
    if s != "reset" and not re.match(r"^\d{3,4}x\d{3,4}$", s):
        return False, "Format resolusi tidak valid (contoh: 1920x1080, 1280x720, atau reset)."
    rc, _, err = _run([adb, "-s", serial, "shell", f"wm size {s}"], timeout=8.0)
    return (rc == 0, f"Resolusi layar diatur ke {s}." if rc == 0 else (err or "Gagal mengubah resolusi."))


def set_display_density(serial: str, dpi: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    d = dpi.strip().lower()
    if d != "reset":
        if not d.isdigit() or not (120 <= int(d) <= 640):
            return False, "Nilai DPI harus antara 120 sampai 640 (atau reset)."
    rc, _, err = _run([adb, "-s", serial, "shell", f"wm density {d}"], timeout=8.0)
    return (rc == 0, f"Skala DPI diatur ke {d}." if rc == 0 else (err or "Gagal mengubah DPI."))


def get_recent_logcat(serial: str, lines: int = 120, level: str = "E") -> str:
    """Fetches concise on-demand crash/error logcat from the STB (zero background loop)."""
    adb = get_adb_bin()
    if not adb:
        return "ADB tidak ditemukan."
    lvl = level.upper() if level.upper() in ("E", "W", "I") else "E"
    n = max(30, min(300, int(lines)))
    rc, out, err = _run([adb, "-s", serial, "shell", f"logcat -d -v time -t {n} *:{lvl}"], timeout=12.0)
    if rc == 0 and out.strip():
        return out.strip()
    return err or "Tidak ada log error terbaru pada STB ini."


def backup_app_data(serial: str, package_name: str, dest_local_path: str) -> tuple[bool, str]:
    """Creates a tar.gz backup of `/data/data/<pkg>` (requires Root Magisk) and pulls it locally."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    pkg = package_name.strip()
    if not re.match(r"^[A-Za-z0-9._-]+$", pkg):
        return False, "Nama paket tidak valid."

    remote_tar = "/data/local/tmp/_rif_app_backup.tar.gz"
    cmd = (
        f"su -c '"
        f"if [ ! -d /data/data/{pkg} ]; then echo NO_DIR; exit 1; fi; "
        f"am force-stop {pkg} >/dev/null 2>&1; "
        f"rm -f {remote_tar}; "
        f"tar -czf {remote_tar} --exclude=\"cache\" --exclude=\"code_cache\" -C /data/data {pkg} 2>/dev/null && "
        f"chmod 644 {remote_tar} && echo TAR_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=45.0)
    if rc != 0 or "TAR_OK" not in out:
        return False, err or out or "Gagal mengarsipkan data aplikasi (pastikan STB Root Magisk & app terpasang)."

    rc2, _, err2 = _run([adb, "-s", serial, "pull", remote_tar, dest_local_path], timeout=60.0)
    _run([adb, "-s", serial, "shell", f"su -c 'rm -f {remote_tar}' 2>/dev/null"], timeout=6.0)
    if rc2 == 0 and Path(dest_local_path).is_file():
        sz_kb = max(1, Path(dest_local_path).stat().st_size // 1024)
        return True, f"Backup data {pkg} berhasil disimpan ({sz_kb} KB)."
    return False, err2 or "Gagal menarik file backup dari STB."


def restore_app_data(serial: str, package_name: str, src_local_path: str) -> tuple[bool, str]:
    """Restores a `.tar.gz` app data backup into `/data/data/<pkg>` while preserving Linux UID/GID."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    pkg = package_name.strip()
    if not re.match(r"^[A-Za-z0-9._-]+$", pkg):
        return False, "Nama paket tidak valid."
    if not Path(src_local_path).is_file():
        return False, "File backup tidak ditemukan."

    remote_tar = "/data/local/tmp/_rif_app_restore.tar.gz"
    _run([adb, "-s", serial, "shell", f"su -c 'rm -f {remote_tar}' 2>/dev/null || rm -f {remote_tar}"], timeout=6.0)
    rc_p, _, err_p = _run([adb, "-s", serial, "push", src_local_path, remote_tar], timeout=60.0)
    if rc_p != 0:
        return False, f"Gagal mengirim file backup ke STB: {err_p}"

    cmd = (
        f"su -c '"
        f"if [ ! -d /data/data/{pkg} ]; then rm -f {remote_tar}; echo NO_APP; exit 1; fi; "
        f"OWN=$(stat -c \"%u:%g\" /data/data/{pkg} 2>/dev/null); "
        f"am force-stop {pkg} >/dev/null 2>&1; "
        f"tar -xzf {remote_tar} -C /data/data 2>/dev/null && "
        f"[ -n \"$OWN\" ] && chown -R \"$OWN\" /data/data/{pkg} 2>/dev/null; "
        f"restorecon -R /data/data/{pkg} >/dev/null 2>&1 || true; "
        f"rm -f {remote_tar}; echo RESTORE_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=45.0)
    if rc == 0 and "RESTORE_OK" in out:
        return True, f"Data & pengaturan {pkg} berhasil dipulihkan!"
    if "NO_APP" in out:
        return False, f"Aplikasi {pkg} belum terpasang di STB ini. Install APK-nya dulu sebelum restore data."
    return False, err or out or "Gagal memulihkan data aplikasi (pastikan STB Root Magisk)."


def _parse_ver_tuple(ver: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", ver or "")
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


_LAST_UPDATE_ETAG: str = ""
_LAST_UPDATE_CACHE: Optional[UpdateCheckResult] = None


def _strip_md(text: str) -> str:
    s = re.sub(r"`([^`]*)`", r"\1", text)
    s = re.sub(r"\*\*([^*]+)\*\*", r"\1", s)
    s = re.sub(r"\*([^*]+)\*", r"\1", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_release_highlights(changelog: str) -> list[tuple[str, str]]:
    """
    Parses GitHub Release markdown into clean, human-readable (title, description) items
    for rendering as modern visual cards (strips raw markdown, code fences, & install boilerplate).
    """
    if not (changelog or "").strip():
        return []

    lines = changelog.splitlines()
    # Prefer the "Yang Baru" / "Perubahan" section if present
    start_idx = 0
    for idx, ln in enumerate(lines):
        low = ln.strip().lower()
        if low.startswith("#") and any(k in low for k in ("yang baru", "perubahan", "changelog", "what's new", "fitur")):
            start_idx = idx + 1
            break

    items: list[tuple[str, str]] = []
    in_code = False
    for ln in lines[start_idx:]:
        s = ln.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s:
            continue
        if s.startswith("#") and items:
            break
        if s.startswith(("- ", "* ", "• ")):
            raw = s[2:].strip()
            # Split "**Title:** Description", "**Title**: Description", or "**Title** — Description"
            m_colon = re.match(r"^\*\*([^*]+?):\*\*\s+(.+)$", raw) or re.match(
                r"^\*\*([^*]+?)\*\*\s*[:—–-]\s*(.+)$", raw
            )
            if m_colon:
                title = _strip_md(m_colon.group(1)).rstrip(":")
                desc = _strip_md(m_colon.group(2))
            else:
                cleaned = _strip_md(raw)
                if ":" in cleaned and len(cleaned.split(":", 1)[0]) <= 72:
                    t, d = cleaned.split(":", 1)
                    title, desc = t.strip(), d.strip()
                elif " — " in cleaned and len(cleaned.split(" — ", 1)[0]) <= 72:
                    t, d = cleaned.split(" — ", 1)
                    title, desc = t.strip(), d.strip()
                else:
                    title, desc = "Pembaruan", cleaned
            # Strip leading stray emoji symbols on title for crisp typographic cards
            title = re.sub(r"^[^\w\(\[]+\s*", "", title).strip() or "Pembaruan"
            if desc:
                items.append((title, desc))

    if not items:
        # Fallback: first 3 non-heading prose lines
        for ln in lines:
            s = _strip_md(ln)
            if s and not ln.strip().startswith("#") and not ln.strip().startswith("```"):
                items.append(("Info Rilis", s))
                if len(items) >= 3:
                    break
    return items


def check_app_update(current_version: str, timeout: float = 6.0, force: bool = False) -> UpdateCheckResult:
    """Checks GitHub Releases API with ETag caching (0 rate-limit waste on 304 Not Modified)."""
    global _LAST_UPDATE_ETAG, _LAST_UPDATE_CACHE
    res = UpdateCheckResult(current_version=current_version)
    try:
        headers = {
            "User-Agent": f"RIF-STB-Control/{current_version}",
            "Accept": "application/vnd.github+json",
        }
        if not force and _LAST_UPDATE_ETAG and _LAST_UPDATE_CACHE is not None:
            headers["If-None-Match"] = _LAST_UPDATE_ETAG
        req = urllib.request.Request(GITHUB_LATEST_RELEASE_API, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                etag = resp.headers.get("ETag") or ""
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as he:
            if he.code == 304 and _LAST_UPDATE_CACHE is not None:
                return replace(
                    _LAST_UPDATE_CACHE,
                    current_version=current_version,
                    has_update=bool(
                        _LAST_UPDATE_CACHE.latest_version
                        and _parse_ver_tuple(_LAST_UPDATE_CACHE.latest_version) > _parse_ver_tuple(current_version)
                    ),
                )
            raise

        tag = str(data.get("tag_name") or "").strip()
        latest = tag.lstrip("vV")
        res.checked = True
        res.tag_name = tag
        res.latest_version = latest
        res.published_at = str(data.get("published_at") or "")[:10]
        res.release_url = str(data.get("html_url") or "https://github.com/mohnipaki27/rif-stb-control/releases/latest")
        res.tarball_url = str(data.get("tarball_url") or "")
        body = str(data.get("body") or "").strip()
        res.changelog = body
        first_lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")][:2]
        res.summary = " ".join(first_lines)[:180]
        for asset in data.get("assets") or []:
            aname = str(asset.get("name") or "")
            aurl = str(asset.get("browser_download_url") or "")
            asz = int(asset.get("size") or 0)
            if aname.lower().endswith("-windows-setup.exe") or aname.lower().endswith("setup.exe"):
                res.win_installer_url = aurl
                res.win_installer_name = aname
                res.win_installer_size = asz
            elif aname.upper() == "SHA256SUMS.TXT":
                res.sha256_url = aurl
        if latest and _parse_ver_tuple(latest) > _parse_ver_tuple(current_version):
            res.has_update = True
        if etag:
            _LAST_UPDATE_ETAG = etag
        _LAST_UPDATE_CACHE = res
        return res
    except Exception as exc:
        res.error = str(exc)
        return res


def _download_file_stream(
    url: str,
    dest: Path,
    on_progress: Optional[Callable[[float, str], None]] = None,
    label: str = "Mengunduh pembaruan",
    expected_size: int = 0,
    timeout: float = 30.0,
) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "RIF-STB-Control-Updater"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, dest.open("wb") as fh:
        total = int(resp.headers.get("Content-Length") or expected_size or 0)
        done = 0
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            fh.write(chunk)
            done += len(chunk)
            if on_progress:
                if total > 0:
                    frac = min(0.85, (done / total) * 0.85)
                    on_progress(frac, f"{label}... {done / 1_048_576:.1f} / {total / 1_048_576:.1f} MB ({int(done * 100 / total)}%)")
                else:
                    on_progress(0.45, f"{label}... {done / 1_048_576:.1f} MB")


def _verify_sha256_from_sums(file_path: Path, filename: str, sha256_url: str) -> tuple[bool, str]:
    if not sha256_url:
        return True, "Checksum dilewati"
    try:
        req = urllib.request.Request(sha256_url, headers={"User-Agent": "RIF-STB-Control-Updater"})
        with urllib.request.urlopen(req, timeout=10.0) as resp:
            txt = resp.read().decode("utf-8", errors="replace")
        expected = ""
        for ln in txt.splitlines():
            parts = ln.strip().split()
            if len(parts) >= 2 and parts[-1].lstrip("*").lower() == filename.lower():
                expected = parts[0].lower()
                break
        if not expected:
            return True, "Entri SHA-256 tidak ditemukan"
        h = hashlib.sha256()
        with file_path.open("rb") as fh:
            for blk in iter(lambda: fh.read(131072), b""):
                h.update(blk)
        actual = h.hexdigest().lower()
        if actual != expected:
            return False, f"Verifikasi SHA-256 GAGAL! File rusak atau tidak cocok (diharapkan {expected[:12]}..., didapat {actual[:12]}...)."
        return True, f"Verifikasi SHA-256 cocok ({actual[:12]}...)"
    except Exception as exc:
        return True, f"Peringatan verifikasi SHA-256 dilewati: {exc}"


def download_and_install_update(
    res: UpdateCheckResult,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[bool, str, bool]:
    """
    1-Click Auto-Updater for Windows & Linux.
    Returns (ok, message, should_exit_or_restart).
    """
    upd_root = Path(tempfile.gettempdir()) / "rif-stb-control-updater"
    upd_root.mkdir(parents=True, exist_ok=True)

    if sys.platform == "win32":
        if not res.win_installer_url:
            return False, "File installer Windows (.exe) belum tersedia pada rilis ini. Coba unduh manual lewat browser.", False
        fname = res.win_installer_name or f"RIF-STB-Control-v{res.latest_version}-Windows-Setup.exe"
        dest_exe = upd_root / fname
        try:
            if on_progress:
                on_progress(0.05, f"Mengunduh {fname}...")
            _download_file_stream(
                res.win_installer_url,
                dest_exe,
                on_progress=on_progress,
                label=f"Mengunduh {fname}",
                expected_size=res.win_installer_size,
            )
            if on_progress:
                on_progress(0.88, "Memverifikasi integritas SHA-256...")
            ok_sha, msg_sha = _verify_sha256_from_sums(dest_exe, fname, res.sha256_url)
            if not ok_sha:
                dest_exe.unlink(missing_ok=True)
                return False, msg_sha, False
            if on_progress:
                on_progress(0.96, f"{msg_sha} — Menjalankan installer otomatis...")
            subprocess.Popen(
                [str(dest_exe), "/SILENT", "/CLOSEAPPLICATIONS", "/RESTARTAPPLICATIONS"],
                stdin=subprocess.DEVNULL,
                close_fds=True,
            )
            if on_progress:
                on_progress(1.0, "Installer update berjalan otomatis! Aplikasi lama akan ditutup...")
            return True, f"Installer v{res.latest_version} dijalankan otomatis ({msg_sha}).", True
        except Exception as exc:
            return False, f"Gagal mengunduh/menjalankan update Windows: {exc}", False

    # Linux 1-Click Auto-Updater (download release tarball -> extract -> ./install.sh --no-deps)
    tar_url = res.tarball_url or (
        f"https://api.github.com/repos/mohnipaki27/rif-stb-control/tarball/{res.tag_name or ('v' + res.latest_version)}"
    )
    tar_path = upd_root / f"rif-stb-{res.latest_version or 'latest'}.tar.gz"
    extract_dir = upd_root / f"extract-{res.latest_version or 'latest'}"
    try:
        if extract_dir.exists():
            shutil.rmtree(extract_dir, ignore_errors=True)
        extract_dir.mkdir(parents=True, exist_ok=True)

        if on_progress:
            on_progress(0.08, f"Mengunduh paket rilis v{res.latest_version} dari GitHub...")
        _download_file_stream(tar_url, tar_path, on_progress=on_progress, label=f"Mengunduh v{res.latest_version}")

        if on_progress:
            on_progress(0.86, "Mengekstrak paket pembaruan...")
        with tarfile.open(tar_path, "r:gz") as tf:
            try:
                tf.extractall(extract_dir, filter="data")
            except TypeError:
                tf.extractall(extract_dir)

        src_root: Optional[Path] = None
        for cand in [extract_dir, *extract_dir.iterdir()]:
            if cand.is_dir() and (cand / "install.sh").is_file():
                src_root = cand
                break
        if not src_root:
            return False, "File install.sh tidak ditemukan di dalam paket rilis.", False

        if on_progress:
            on_progress(0.92, "Memasang versi terbaru ke sistem (./install.sh --no-deps)...")
        cp = subprocess.run(
            ["bash", str(src_root / "install.sh"), "--no-deps"],
            cwd=str(src_root),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=90.0,
            **subprocess_hidden_kwargs(),
        )
        if cp.returncode != 0:
            err_tail = (cp.stderr or cp.stdout or "").strip()[-240:]
            return False, f"Gagal memasang update Linux: {err_tail}", False

        if on_progress:
            on_progress(1.0, f"RIF STB Control v{res.latest_version} berhasil dipasang!")
        return True, f"RIF STB Control v{res.latest_version} berhasil dipasang! Klik 'Buka Ulang Aplikasi' untuk langsung memakainya.", True
    except Exception as exc:
        return False, f"Gagal mengunduh/memasang update Linux: {exc}", False
    finally:
        tar_path.unlink(missing_ok=True)
        shutil.rmtree(extract_dir, ignore_errors=True)


def relaunch_linux_app() -> None:
    """Spawns a fresh instance of rif-stb-control so user immediately sees the newly updated version."""
    launcher = Path.home() / ".local" / "bin" / "rif-stb-control"
    if launcher.is_file() and os.access(launcher, os.X_OK):
        cmd = [str(launcher)]
    else:
        cmd = [sys.executable, str(Path(sys.argv[0]).resolve())]
    subprocess.Popen(cmd, start_new_session=True, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
