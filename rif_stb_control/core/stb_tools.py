"""Advanced on-demand STB utilities: Wi-Fi/DNS/Ping, Boot App, HDMI Display/DPI, Logcat, App Backup, and App Update Check."""

from __future__ import annotations

import json
import re
import shlex
import tempfile
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .adb_engine import _run, get_adb_bin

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
    release_url: str = ""
    summary: str = ""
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


def check_app_update(current_version: str, timeout: float = 4.5) -> UpdateCheckResult:
    """Checks GitHub Releases API once (on-demand) for a newer RIF STB Control version."""
    res = UpdateCheckResult(current_version=current_version)
    try:
        req = urllib.request.Request(
            GITHUB_LATEST_RELEASE_API,
            headers={"User-Agent": f"RIF-STB-Control/{current_version}", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        tag = str(data.get("tag_name") or "").strip()
        latest = tag.lstrip("vV")
        res.checked = True
        res.latest_version = latest
        res.release_url = str(data.get("html_url") or "https://github.com/mohnipaki27/rif-stb-control/releases/latest")
        body = str(data.get("body") or "").strip()
        first_lines = [ln.strip() for ln in body.splitlines() if ln.strip() and not ln.strip().startswith("#")][:2]
        res.summary = " ".join(first_lines)[:180]
        if latest and _parse_ver_tuple(latest) > _parse_ver_tuple(current_version):
            res.has_update = True
        return res
    except Exception as exc:
        res.error = str(exc)
        return res
