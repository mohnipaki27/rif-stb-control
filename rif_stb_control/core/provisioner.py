from __future__ import annotations

import json
import re
import shlex
import subprocess
import tarfile
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .adb_engine import _run, _tcp_reachable, get_adb_bin, subprocess_hidden_kwargs
from .config import CACHE_DIR

TAILSCALE_STABLE_JSON = "https://pkgs.tailscale.com/stable/?mode=json"
TAILSCALE_STABLE_BASE = "https://pkgs.tailscale.com/stable/"
CA_BUNDLE_URL = "https://curl.se/ca/cacert.pem"


@dataclass
class ProvisionCheck:
    reachable: bool = False
    serial: str = ""
    model: str = "—"
    android_ver: str = "—"
    sdk_int: int = 0
    abi: str = ""
    ts_arch: str = ""  # arm | arm64
    is_rooted: bool = False
    magisk_ver: str = "Tidak terdeteksi"
    has_tun: bool = False
    tailscale_installed: bool = False
    tailscale_running: bool = False
    tailscale_ip: str = ""
    error: str = ""


@dataclass
class ProvisionResult:
    ok: bool
    message: str
    tailscale_ip: str = ""
    model: str = ""
    android_ver: str = ""
    sdk_int: int = 0
    abi: str = ""
    is_rooted: bool = True
    auth_mode: str = "browser"


def _map_abi_to_ts_arch(abi: str) -> str:
    low = (abi or "").lower()
    if "arm64" in low or "aarch64" in low:
        return "arm64"
    if "armeabi" in low or "arm" in low:
        return "arm"
    if "x86_64" in low:
        return "amd64"
    if "x86" in low:
        return "386"
    return "arm"


def inspect_stb_for_provisioning(target_ip: str, port: int = 5555) -> ProvisionCheck:
    """Pre-flight check on a target STB (typically over LAN) before 1-click Tailscale setup."""
    res = ProvisionCheck(serial=f"{target_ip}:{port}")
    adb = get_adb_bin()
    if not adb:
        res.error = "ADB belum terpasang di komputer ini."
        return res

    ok, _ = _tcp_reachable(target_ip, port, timeout=2.0)
    if not ok:
        res.error = f"Port ADB {target_ip}:{port} tidak merespons. Pastikan STB menyala dan ADB TCP 5555 aktif."
        return res

    _run([adb, "connect", res.serial], timeout=5.0)
    rc, st_out, err = _run([adb, "-s", res.serial, "get-state"], timeout=4.0)
    if rc != 0 or "device" not in st_out:
        res.error = err or "ADB gagal terhubung atau belum diizinkan."
        return res

    res.reachable = True
    cmd = (
        "echo MODEL=$(getprop ro.product.model);"
        "echo AVER=$(getprop ro.build.version.release);"
        "echo SDK=$(getprop ro.build.version.sdk);"
        "echo ABI=$(getprop ro.product.cpu.abi);"
        "ROOT=$(su -c id 2>/dev/null | grep -q uid=0 && echo 1 || echo 0);"
        "echo ROOT=$ROOT;"
        "echo MAGISK=$(su -v 2>/dev/null);"
        "echo TUN=$( ([ -c /dev/net/tun ] || [ -c /dev/tun ]) && echo 1 || echo 0 );"
        "echo TSBIN=$(su -c '[ -x /data/adb/tailscale/tailscaled ] && echo 1 || echo 0' 2>/dev/null);"
        "echo TSPID=$(su -c 'pidof tailscaled 2>/dev/null' 2>/dev/null);"
        "echo TSIP=$(su -c '/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock ip -4 2>/dev/null' 2>/dev/null | head -n 1)"
    )
    rc, out, _ = _run([adb, "-s", res.serial, "shell", cmd], timeout=8.0)
    if rc != 0:
        res.error = "Gagal membaca spesifikasi STB."
        return res

    kv: dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    res.model = kv.get("MODEL") or "Android STB"
    res.android_ver = f"Android {kv.get('AVER', '?')}"
    try:
        res.sdk_int = int(kv.get("SDK", "0") or 0)
    except ValueError:
        res.sdk_int = 0
    res.abi = kv.get("ABI") or "armeabi-v7a"
    res.ts_arch = _map_abi_to_ts_arch(res.abi)
    res.is_rooted = kv.get("ROOT") == "1"
    res.magisk_ver = kv.get("MAGISK") or ("Root (su)" if res.is_rooted else "Non-Root")
    res.has_tun = kv.get("TUN") == "1"
    res.tailscale_installed = kv.get("TSBIN") == "1"
    res.tailscale_running = bool(kv.get("TSPID"))
    res.tailscale_ip = kv.get("TSIP") or ""
    return res


def ensure_tailscale_binaries(
    arch: str,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[bool, Path, Path, str]:
    """
    Ensures static official Tailscale binaries (`tailscale`, `tailscaled`) for `arch`
    are cached locally under `~/.cache/rif-stb-control/tailscale-<arch>/`.
    Downloaded ONCE per technician machine and reused instantly for all 10-100+ STBs!
    """
    cache_arch_dir = CACHE_DIR / f"tailscale-{arch}"
    ts_bin = cache_arch_dir / "tailscale"
    tsd_bin = cache_arch_dir / "tailscaled"

    if ts_bin.is_file() and tsd_bin.is_file() and ts_bin.stat().st_size > 4_000_000 and tsd_bin.stat().st_size > 4_000_000:
        if on_progress:
            on_progress(0.25, f"Menggunakan cache lokal Tailscale ({arch}) — hemat kuota & cepat!")
        return True, ts_bin, tsd_bin, ""

    cache_arch_dir.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(0.10, f"Mencari versi stabil terbaru Tailscale ({arch})...")

    tarball_name = ""
    try:
        req = urllib.request.Request(TAILSCALE_STABLE_JSON, headers={"User-Agent": "RIF-STB-Control/5.0"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            meta = json.loads(resp.read().decode("utf-8"))
        tarball_name = (meta.get("Tarballs") or {}).get(arch, "")
    except Exception:
        tarball_name = ""

    if not tarball_name:
        try:
            req = urllib.request.Request(TAILSCALE_STABLE_BASE, headers={"User-Agent": "RIF-STB-Control/5.0"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                html = resp.read().decode("utf-8", errors="ignore")
            m = re.search(rf'href="(tailscale_[\d.]+_{re.escape(arch)}\.tgz)"', html)
            if m:
                tarball_name = m.group(1)
        except Exception as exc:
            return False, ts_bin, tsd_bin, f"Gagal mengambil daftar rilis Tailscale: {exc}"

    if not tarball_name:
        return False, ts_bin, tsd_bin, f"Paket statis Tailscale untuk arsitektur '{arch}' tidak ditemukan."

    url = TAILSCALE_STABLE_BASE + tarball_name
    if on_progress:
        on_progress(0.14, f"Mengunduh {tarball_name} (hanya sekali, akan di-cache)...")

    try:
        with tempfile.TemporaryDirectory() as tmpd:
            tgz_path = Path(tmpd) / tarball_name
            req = urllib.request.Request(url, headers={"User-Agent": "RIF-STB-Control/5.0"})
            with urllib.request.urlopen(req, timeout=120) as resp, open(tgz_path, "wb") as out_f:
                total = int(resp.headers.get("Content-Length") or 0)
                read_bytes = 0
                while True:
                    chunk = resp.read(131072)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    read_bytes += len(chunk)
                    if total > 0 and on_progress:
                        pct = read_bytes / total
                        on_progress(
                            0.14 + 0.22 * pct,
                            f"Mengunduh {tarball_name}... ({int(pct * 100)}%)",
                        )

            if on_progress:
                on_progress(0.38, "Mengekstrak binary tailscale & tailscaled ke cache...")
            with tarfile.open(tgz_path, "r:gz") as tf:
                for member in tf.getmembers():
                    base = Path(member.name).name
                    if base in ("tailscale", "tailscaled") and member.isfile():
                        src = tf.extractfile(member)
                        if src:
                            dest = cache_arch_dir / base
                            dest.write_bytes(src.read())
                            dest.chmod(0o755)
    except Exception as exc:
        return False, ts_bin, tsd_bin, f"Gagal mengunduh/ekstrak Tailscale: {exc}"

    if not (ts_bin.is_file() and tsd_bin.is_file()):
        return False, ts_bin, tsd_bin, "Binary tailscale/tailscaled tidak ditemukan di arsip."
    return True, ts_bin, tsd_bin, ""


def _sanitize_hostname(name: str) -> str:
    clean = re.sub(r"[^a-zA-Z0-9-]+", "-", name.strip().lower()).strip("-")
    return (clean[:48] or "stb-android")


def _sq(val: str) -> str:
    """Safely escapes a value for interpolation inside a single-quoted `su -c '...'` shell command."""
    return (val or "").replace("'", "").replace('"', "").replace("`", "").replace("$", "").replace(";", "").replace("\n", "").replace("\r", "").strip()


def ensure_ca_bundle() -> Optional[Path]:
    """Downloads & caches a fresh Mozilla CA bundle (ca-certificates.crt) once for static Go tailscaled on Android."""
    ca_path = CACHE_DIR / "tailscale" / "ca-certificates.crt"
    if ca_path.is_file() and ca_path.stat().st_size > 50_000:
        return ca_path
    ca_path.parent.mkdir(parents=True, exist_ok=True)
    try:
        req = urllib.request.Request(CA_BUNDLE_URL, headers={"User-Agent": "RIF-STB-Control/8.1"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = resp.read()
        if data and b"BEGIN CERTIFICATE" in data and len(data) > 50_000:
            ca_path.write_bytes(data)
            return ca_path
    except Exception:
        pass
    return None


def _build_boot_script(has_tun: bool) -> str:
    tun_flag = "" if has_tun else "--tun=userspace-networking "
    return f"""#!/system/bin/sh
# RIF STB Control — Auto-Start Tailscale Daemon (Anti-Bootloop: Zero /system edits)
TS_DIR="/data/adb/tailscale"
SOCK="$TS_DIR/tailscaled.sock"
STATE="$TS_DIR/tailscaled.state"
LOG="$TS_DIR/tailscaled.log"

export HOME="$TS_DIR"
export TMPDIR="$TS_DIR/tmp"
export PATH="/system/bin:/system/xbin:$TS_DIR"
export SSL_CERT_FILE="$TS_DIR/ca-certificates.crt"

# Ensure ADB TCP 5555 stays active after reboot
if [ "$(getprop service.adb.tcp.port)" != "5555" ]; then
  setprop service.adb.tcp.port 5555
  stop adbd 2>/dev/null
  start adbd 2>/dev/null
fi

# Wait up to 60s for network connectivity after boot (Android policy routing aware)
i=0
while [ "$i" -lt 30 ]; do
  if ip route get 1.1.1.1 2>/dev/null | grep -q " via " || ip route show table all 2>/dev/null | grep -q "^default via "; then
    break
  fi
  sleep 2
  i=$((i + 1))
done

mkdir -p "$TS_DIR" "$TS_DIR/tmp" "$TS_DIR/state"

# Ensure /dev/net/tun symlink exists on Android kernels that expose /dev/tun (RAM devtmpfs only, zero /system edits)
if [ ! -e /dev/net/tun ] && [ -c /dev/tun ]; then
  mkdir -p /dev/net 2>/dev/null || true
  ln -sf /dev/tun /dev/net/tun 2>/dev/null || true
fi

# Ensure CA bundle exists for Go TLS on Android
if [ ! -s "$SSL_CERT_FILE" ] && [ -d /system/etc/security/cacerts ]; then
  awk '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/' /system/etc/security/cacerts/* > "$SSL_CERT_FILE" 2>/dev/null || true
fi

# Android 7-14 Policy Routing Fix:
# tailscaled marks its own outbound sockets with fwmark 0x80000/0xff0000 and adds
# pref 5210 (lookup main) + pref 5250 (unreachable). Because Android puts the default
# route in per-interface tables (wlan0, eth0, or numeric table IDs) instead of main,
# pref 5240..5244 must route fwmark 0x80000 to the active Android tables before 5250!
sync_android_ts_rules() {{
  for p in 5240 5241 5242 5243 5244; do
    ip rule del pref "$p" 2>/dev/null || true
    ip -6 rule del pref "$p" 2>/dev/null || true
  done
  ACT_TBL=$(ip route get 1.1.1.1 2>/dev/null | sed -n "s/.* table \\([^ ]*\\).*/\\1/p" | head -n 1)
  ALL_TBLS=$(ip route show table all 2>/dev/null | grep "^default via " | sed -n "s/.* table \\([^ ]*\\).*/\\1/p")
  SEEN=" main default 52 "
  p=5240
  for t in $ACT_TBL $ALL_TBLS wlan0 eth0; do
    case "$SEEN" in *" $t "*) continue ;; esac
    SEEN="$SEEN$t "
    [ "$p" -gt 5244 ] && break
    ip rule add pref "$p" fwmark 0x80000/0xff0000 lookup "$t" 2>/dev/null || true
    ip -6 rule add pref "$p" fwmark 0x80000/0xff0000 lookup "$t" 2>/dev/null || true
    p=$((p + 1))
  done
}}

for pid in $(pidof tailscaled 2>/dev/null); do kill "$pid" 2>/dev/null || true; done
sleep 1
for pid in $(pidof tailscaled 2>/dev/null); do kill -9 "$pid" 2>/dev/null || true; done

sync_android_ts_rules

nohup "$TS_DIR/tailscaled" \\
  --statedir="$TS_DIR/state" \\
  --state="$STATE" \\
  --socket="$SOCK" \\
  {tun_flag}</dev/null >"$LOG" 2>&1 &

# Wait for socket to come up
j=0
while [ "$j" -lt 20 ]; do
  [ -S "$SOCK" ] && break
  sleep 1
  j=$((j + 1))
done

sync_android_ts_rules

# Re-assert up using persisted state (auth key is NEVER stored here)
"$TS_DIR/tailscale" --socket="$SOCK" up --accept-dns=false >/dev/null 2>&1 || true
sync_android_ts_rules
"""


def _diagnose_tailscale_failure(adb: str, serial: str, raw_err: str, auth_key: str, cleaned_tags: str) -> str:
    """Reads tailscaled.log from STB and translates common Tailscale login failures into clear Indonesian advice."""
    safe_err = (raw_err or "Gagal login Tailscale.").replace(auth_key, "***REDACTED***") if auth_key else (raw_err or "Gagal login Tailscale.")
    # Reconnect ADB briefly in case tailscale0 bring-up caused an ADB TCP blink (Exit 255)
    _run([adb, "connect", serial], timeout=4.0)
    _, log_tail, _ = _run(
        [adb, "-s", serial, "shell", "su -c 'tail -n 12 /data/adb/tailscale/tailscaled.log 2>/dev/null'"],
        timeout=6.0,
    )
    combined_low = (safe_err + "\n" + (log_tail or "")).lower()

    if "tag" in combined_low and ("invalid" in combined_low or "not permitted" in combined_low or "not allowed" in combined_low):
        return (
            f"Tag '{cleaned_tags}' ditolak oleh Tailscale! Pastikan tag tersebut sudah didaftarkan di Web Admin Console "
            f"(Access controls → JSON editor → tagOwners), atau gunakan Mode Pemula (Login Browser 1-Klik) tanpa tag.\n\nDetail: {safe_err}"
        )
    if "invalid key" in combined_low or "expired" in combined_low or "unauthorized" in combined_low:
        return (
            "Auth Key Tailscale ditolak / sudah kedaluwarsa / tidak Reusable. "
            "Coba pakai Mode Pemula (Login Browser 1-Klik) yang tanpa Auth Key, atau buat Reusable Auth Key baru.\n\n"
            f"Detail: {safe_err}"
        )
    if "certificate has expired" in combined_low or "not yet valid" in combined_low:
        return (
            "Tanggal / jam di STB tidak sesuai (mis. masih tahun 1970/2018) sehingga verifikasi HTTPS Tailscale ditolak. "
            "Buka Settings TV → Date & Time → aktifkan Jam Otomatis Jaringan, lalu coba lagi."
        )
    if "x509" in combined_low or "unknown authority" in combined_low:
        return (
            "Verifikasi sertifikat SSL/TLS di STB gagal. Pastikan jam STB benar dan STB tersambung internet normal.\n\n"
            f"Detail log: {(log_tail or safe_err)[-240:]}"
        )
    if (
        "no such host" in combined_low
        or "network is unreachable" in combined_low
        or "i/o timeout" in combined_low
        or "failed to resolve" in combined_low
        or "no dns fallback" in combined_low
    ):
        return (
            "STB tidak dapat menghubungi server Tailscale (controlplane.tailscale.com). "
            "Pastikan STB memiliki akses INTERNET aktif (bukan cuma LAN lokal tanpa internet) dan DNS berjalan normal.\n\n"
            f"Detail: {(log_tail or safe_err)[-260:]}"
        )
    if "timeout" in combined_low:
        hint = f"\n\nLog STB terakhir:\n{log_tail[-260:]}" if log_tail else ""
        return (
            "Login Tailscale kehabisan waktu (Timeout). Pastikan STB terhubung ke INTERNET aktif, jam/tanggal STB benar, "
            "dan jika memakai Mode Browser segera klik tombol 'Connect' di browser." + hint
        )
    if "exit 255" in safe_err.lower():
        hint = f"\n\nLog STB terakhir:\n{log_tail[-260:]}" if log_tail else ""
        return (
            "Koneksi ADB / izin Root (su) terputus sesaat ketika Tailscale menyala (Exit 255). "
            "Coba klik ulang 'Pasang Tailscale' sekali lagi — jika masih gagal, pastikan izin Root untuk ADB Shell diizinkan di Magisk/SuperSU."
            + hint
        )
    extra = f"\n\nLog STB terakhir:\n{log_tail[-240:]}" if (log_tail and len(safe_err) < 40) else ""
    return f"Login Tailscale gagal: {safe_err}{extra}"


def provision_tailscale_on_stb(
    target_ip: str,
    port: int,
    hostname: str,
    auth_key: str = "",
    tags: str = "",
    on_progress: Optional[Callable[[float, str], None]] = None,
    *,
    auth_mode: str = "browser",  # "browser" (1-Click CLI Browser Login, 0 Auth Key!) | "authkey"
    on_auth_url: Optional[Callable[[str], None]] = None,
) -> ProvisionResult:
    """
    1-Click Safe Tailscale + Magisk Boot-Service Provisioner for any rooted Android STB.
    - Supports 'browser' mode (Tailscale CLI interactive 1-click browser login — ZERO Auth Key & ZERO JSON ACL!)
      and 'authkey' mode (bulk Reusable Auth Key for 10-100+ STBs).
    - Automatically installs fresh CA root certificates (/data/adb/tailscale/ca-certificates.crt) + SSL_CERT_FILE
      so Go static tailscaled never hits x509/Timeout on Android 9/10!
    - ZERO /system modifications (100% anti-bootloop).
    """

    def emit(frac: float, msg: str) -> None:
        if on_progress:
            on_progress(frac, msg)

    adb = get_adb_bin()
    if not adb:
        return ProvisionResult(False, "ADB tidak ditemukan di sistem.")

    mode = "authkey" if auth_mode == "authkey" else "browser"
    auth_key = _sq(auth_key)
    if mode == "authkey" and (not auth_key or not auth_key.startswith("tskey-")):
        return ProvisionResult(
            False,
            "Tailscale Auth Key tidak valid (harus diawali 'tskey-auth-...'). Pastikan salin kunci utuh (bukan Key ID), "
            "atau pindah ke Mode Pemula (Login Browser 1-Klik) tanpa Auth Key!",
        )

    emit(0.05, f"Memeriksa kesiapan STB di {target_ip}:{port}...")
    chk = inspect_stb_for_provisioning(target_ip, port)
    if not chk.reachable:
        return ProvisionResult(False, chk.error)
    if not chk.is_rooted:
        return ProvisionResult(
            False,
            f"STB {chk.model} belum memiliki akses Root (Magisk su). "
            "Tailscale daemon auto-start memerlukan Root Magisk agar bisa berjalan di latar belakang tanpa membuka aplikasi.",
        )

    # 1. Ensure cached static binaries + fresh CA root certificates bundle
    ok_bin, ts_bin, tsd_bin, err_bin = ensure_tailscale_binaries(chk.ts_arch, on_progress=emit)
    if not ok_bin:
        return ProvisionResult(False, err_bin)
    ca_bundle = ensure_ca_bundle()

    serial = chk.serial
    emit(0.45, f"Menyiapkan direktori aman /data/adb/tailscale di {chk.model} ({chk.abi})...")

    # 2. Prepare /data/adb/tailscale & /data/adb/service.d + Magisk helper self-check
    prep_cmd = (
        "su -c '"
        "mkdir -p /data/adb/tailscale /data/adb/tailscale/tmp /data/adb/tailscale/state /data/adb/service.d; "
        "rm -rf /data/local/tmp/rif_ts; "
        "if [ ! -x /data/adb/magisk/busybox ]; then "
        "  APK=$(pm path com.topjohnwu.magisk 2>/dev/null | head -n 1 | cut -d: -f2); "
        "  if [ -n \"$APK\" ] && [ -f \"$APK\" ]; then "
        "    mkdir -p /data/adb/magisk /data/adb/tailscale/_bb; "
        "    unzip -o \"$APK\" \"lib/*/libbusybox.so\" -d /data/adb/tailscale/_bb >/dev/null 2>&1 || true; "
        "    BB=$(find /data/adb/tailscale/_bb -name libbusybox.so 2>/dev/null | head -n 1); "
        "    if [ -n \"$BB\" ]; then cp \"$BB\" /data/adb/magisk/busybox && chmod 755 /data/adb/magisk/busybox; fi; "
        "    rm -rf /data/adb/tailscale/_bb; "
        "  fi; "
        "fi' && "
        "mkdir -p /data/local/tmp/rif_ts && chmod 777 /data/local/tmp/rif_ts"
    )
    rc_prep, _, err_prep = _run([adb, "-s", serial, "shell", prep_cmd], timeout=25.0)
    if rc_prep != 0:
        return ProvisionResult(False, f"Gagal menyiapkan folder sementara di STB: {err_prep}")

    # 3. Push binaries + CA bundle safely to shell-writable /data/local/tmp/rif_ts then move via root
    emit(0.55, "Mengirim binary tailscaled ke STB (~38 MB, harap tunggu)...")
    rc1, _, err1 = _run([adb, "-s", serial, "push", str(tsd_bin), "/data/local/tmp/rif_ts/tailscaled"], timeout=240.0)
    if rc1 != 0:
        return ProvisionResult(False, f"Gagal mengirim tailscaled: {err1}")

    emit(0.68, "Mengirim binary tailscale CLI & sertifikat SSL ke STB...")
    rc2, _, err2 = _run([adb, "-s", serial, "push", str(ts_bin), "/data/local/tmp/rif_ts/tailscale"], timeout=240.0)
    if rc2 != 0:
        return ProvisionResult(False, f"Gagal mengirim tailscale CLI: {err2}")

    has_pushed_ca = False
    if ca_bundle and ca_bundle.is_file():
        rc_ca, _, _ = _run([adb, "-s", serial, "push", str(ca_bundle), "/data/local/tmp/rif_ts/ca-certificates.crt"], timeout=30.0)
        has_pushed_ca = rc_ca == 0

    emit(0.76, "Memasang binary, SSL CA bundle & script auto-start boot (tanpa sentuh /system)...")
    boot_script = _build_boot_script(chk.has_tun)
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(boot_script)
        local_boot_path = tf.name
    try:
        rc3, _, err3 = _run([adb, "-s", serial, "push", local_boot_path, "/data/local/tmp/rif_ts/tailscale.sh"], timeout=20.0)
        if rc3 != 0:
            return ProvisionResult(False, f"Gagal mengirim script boot: {err3}")
    finally:
        Path(local_boot_path).unlink(missing_ok=True)

    ca_install_part = (
        "mv /data/local/tmp/rif_ts/ca-certificates.crt /data/adb/tailscale/ca-certificates.crt && "
        "chmod 644 /data/adb/tailscale/ca-certificates.crt && "
        if has_pushed_ca
        else "awk '/-----BEGIN CERTIFICATE-----/,/-----END CERTIFICATE-----/' /system/etc/security/cacerts/* > /data/adb/tailscale/ca-certificates.crt 2>/dev/null; chmod 644 /data/adb/tailscale/ca-certificates.crt 2>/dev/null; "
    )

    install_cmd = (
        "su -c '"
        "for pid in $(pidof tailscaled 2>/dev/null); do kill \"$pid\" 2>/dev/null || true; done; sleep 1; "
        "for pid in $(pidof tailscaled 2>/dev/null); do kill -9 \"$pid\" 2>/dev/null || true; done; "
        "rm -f /data/adb/tailscale/tailscaled /data/adb/tailscale/tailscale /data/adb/service.d/tailscale.sh && "
        "mv /data/local/tmp/rif_ts/tailscaled /data/adb/tailscale/tailscaled && "
        "mv /data/local/tmp/rif_ts/tailscale /data/adb/tailscale/tailscale && "
        "mv /data/local/tmp/rif_ts/tailscale.sh /data/adb/service.d/tailscale.sh && "
        + ca_install_part
        + "chmod 755 /data/adb/tailscale/tailscaled /data/adb/tailscale/tailscale /data/adb/service.d/tailscale.sh && "
        "rm -rf /data/local/tmp/rif_ts && echo INSTALL_OK'"
    )
    rc_i, out_i, err_i = _run([adb, "-s", serial, "shell", install_cmd], timeout=25.0)
    if rc_i != 0 or "INSTALL_OK" not in out_i:
        return ProvisionResult(False, f"Gagal memasang file Tailscale di STB: {err_i or out_i}")

    # Quick pre-check on STB system clock & internet routing (Android 9-14 policy routing aware via su)
    _, chk_net_out, _ = _run(
        [
            adb,
            "-s",
            serial,
            "shell",
            "su -c '"
            "echo YR=$(date +%Y 2>/dev/null); "
            "GW=0; "
            "ip route get 1.1.1.1 2>/dev/null | grep -q \" via \" && GW=1; "
            "[ \"$GW\" = \"0\" ] && ip route show table all 2>/dev/null | grep -q \"^default via \" && GW=1; "
            "[ \"$GW\" = \"0\" ] && ping -c 1 -W 2 1.1.1.1 >/dev/null 2>&1 && GW=1; "
            "echo GW=$GW'",
        ],
        timeout=8.0,
    )
    yr_m = re.search(r"YR=(\d{4})", chk_net_out or "")
    gw_m = re.search(r"GW=(\d+)", chk_net_out or "")
    if gw_m and int(gw_m.group(1)) == 0:
        return ProvisionResult(
            False,
            "STB tidak memiliki jalur internet aktif (default route & ping 1.1.1.1 gagal). "
            "Pastikan Wi-Fi / Hotspot / Router yang tersambung ke STB benar-benar memiliki akses internet lalu klik ulang Pasang Tailscale.",
        )
    if yr_m and int(yr_m.group(1)) < 2023:
        return ProvisionResult(
            False,
            f"Jam sistem di STB masih tahun {yr_m.group(1)}! Koneksi HTTPS Tailscale akan gagal jika tanggal STB salah. "
            "Aktifkan 'Tanggal & Waktu Otomatis' di Settings TV lalu coba lagi.",
        )

    # 4. Start tailscaled with full Android SSL_CERT_FILE + HOME + TMPDIR + /dev/net/tun + fwmark 0x80000 policy routing
    emit(0.84, "Menyalakan daemon Tailscale & menyinkronkan routing Android...")
    tun_arg = "" if chk.has_tun else "--tun=userspace-networking "
    sync_rules_inline = (
        "for p in 5240 5241 5242 5243 5244; do ip rule del pref $p 2>/dev/null || true; ip -6 rule del pref $p 2>/dev/null || true; done; "
        "ACT_TBL=$(ip route get 1.1.1.1 2>/dev/null | sed -n \"s/.* table \\([^ ]*\\).*/\\1/p\" | head -n 1); "
        "ALL_TBLS=$(ip route show table all 2>/dev/null | grep \"^default via \" | sed -n \"s/.* table \\([^ ]*\\).*/\\1/p\"); "
        "SEEN=\" main default 52 \"; p=5240; "
        "for t in $ACT_TBL $ALL_TBLS wlan0 eth0; do "
        "case \"$SEEN\" in *\" $t \"*) continue ;; esac; "
        "SEEN=\"$SEEN$t \"; [ \"$p\" -gt 5244 ] && break; "
        "ip rule add pref $p fwmark 0x80000/0xff0000 lookup $t 2>/dev/null || true; "
        "ip -6 rule add pref $p fwmark 0x80000/0xff0000 lookup $t 2>/dev/null || true; "
        "p=$((p + 1)); done; "
    )
    start_cmd = (
        "su -c '"
        "export HOME=/data/adb/tailscale TMPDIR=/data/adb/tailscale/tmp "
        "PATH=/system/bin:/system/xbin:/data/adb/tailscale "
        "SSL_CERT_FILE=/data/adb/tailscale/ca-certificates.crt; "
        "mkdir -p /data/adb/tailscale/tmp /data/adb/tailscale/state; "
        "if [ ! -e /dev/net/tun ] && [ -c /dev/tun ]; then mkdir -p /dev/net 2>/dev/null; ln -sf /dev/tun /dev/net/tun 2>/dev/null; fi; "
        "rm -f /data/adb/tailscale/tailscaled.sock; "
        + sync_rules_inline
        + "nohup /data/adb/tailscale/tailscaled "
        "--statedir=/data/adb/tailscale/state "
        "--state=/data/adb/tailscale/tailscaled.state "
        "--socket=/data/adb/tailscale/tailscaled.sock "
        f"{tun_arg}</dev/null >/data/adb/tailscale/tailscaled.log 2>&1 & "
        "i=0; while [ $i -lt 15 ]; do [ -S /data/adb/tailscale/tailscaled.sock ] && break; sleep 1; i=$((i+1)); done; "
        + sync_rules_inline
        + "if [ -S /data/adb/tailscale/tailscaled.sock ]; then echo TSD_STARTED; "
        "else echo TSD_FAILED; tail -n 8 /data/adb/tailscale/tailscaled.log 2>/dev/null; fi'"
    )
    _, out_st, err_st = _run([adb, "-s", serial, "shell", start_cmd], timeout=25.0)
    if "TSD_STARTED" not in out_st:
        detail = (out_st.replace("TSD_FAILED", "").strip() or err_st or "Soket tailscaled tidak aktif.")[:260]
        return ProvisionResult(False, f"Daemon Tailscale gagal menyala di STB: {detail}")

    # Give tailscaled 1.2s to settle tailscale0 interface & re-assert ADB TCP connection
    # (prevents Exit 255 on older Android 6/7/9 adbd when tailscale0 comes up)
    time.sleep(1.2)
    _run([adb, "connect", serial], timeout=5.0)

    safe_host = _sanitize_hostname(hostname or chk.model)
    tag_arg = ""
    cleaned_tags = ",".join(
        _sq(t if t.startswith("tag:") else f"tag:{t}")
        for raw_t in tags.split(",")
        for t in [raw_t.strip()]
        if t
    )
    if cleaned_tags and mode == "authkey":
        tag_arg = f"--advertise-tags={cleaned_tags} "

    env_prefix = (
        "export HOME=/data/adb/tailscale TMPDIR=/data/adb/tailscale/tmp "
        "SSL_CERT_FILE=/data/adb/tailscale/ca-certificates.crt; "
    )

    if mode == "browser":
        emit(0.90, f"Membuat link login 1-klik Tailscale untuk '{safe_host}'...")
        up_cmd = (
            f"su -c '{env_prefix}/data/adb/tailscale/tailscale "
            "--socket=/data/adb/tailscale/tailscaled.sock up "
            f"--hostname={safe_host} "
            "--accept-dns=false --reset --timeout=180s 2>&1'"
        )
        out_lines: list[str] = []
        sent_url = False
        rc_browser = -1
        for attempt in range(2):
            if attempt > 0:
                emit(0.90, "Menyambung ulang ADB & mencoba ulang login Tailscale...")
                _run([adb, "connect", serial], timeout=5.0)
                time.sleep(1.0)
                out_lines.clear()
            try:
                proc = subprocess.Popen(
                    [adb, "-s", serial, "shell", up_cmd],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    **subprocess_hidden_kwargs(),
                )
            except Exception as exc:
                return ProvisionResult(False, f"Gagal menjalankan Tailscale CLI: {exc}")

            try:
                assert proc.stdout is not None
                for raw_ln in proc.stdout:
                    ln = raw_ln.strip()
                    if ln:
                        out_lines.append(ln)
                    m_url = re.search(r"(https://login\.tailscale\.com/\S+)", ln)
                    if m_url and not sent_url:
                        sent_url = True
                        auth_url = m_url.group(1).rstrip(".,)")
                        emit(0.93, "Browser login dibuka! Silakan klik tombol 'Connect' di browser Anda (menunggu konfirmasi)...")
                        if on_auth_url:
                            on_auth_url(auth_url)
                proc.wait(timeout=185)
                rc_browser = proc.returncode
            except subprocess.TimeoutExpired:
                proc.kill()
                return ProvisionResult(
                    False,
                    _diagnose_tailscale_failure(adb, serial, "Timeout (menunggu klik Connect di browser > 3 menit)", "", ""),
                )
            if rc_browser == 0:
                break
            # Auto-retry once if ADB/su blinked with Exit 255 before auth URL was emitted
            if rc_browser == 255 and not sent_url and attempt == 0:
                continue
            break
        if rc_browser != 0:
            raw_err = "\n".join(out_lines[-6:]) or f"Exit {rc_browser}"
            return ProvisionResult(False, _diagnose_tailscale_failure(adb, serial, raw_err, "", ""))
    else:
        emit(0.90, f"Mendaftarkan STB ke Tailscale sebagai '{safe_host}' (via Auth Key)...")
        # Best-effort logout first so any old/stale node state never blocks --authkey + --force-reauth
        _run(
            [
                adb,
                "-s",
                serial,
                "shell",
                f"su -c '{env_prefix}/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock logout >/dev/null 2>&1 || true'",
            ],
            timeout=8.0,
        )

        def _build_authkey_cmd(use_tag_arg: str) -> str:
            return (
                f"su -c '{env_prefix}/data/adb/tailscale/tailscale "
                "--socket=/data/adb/tailscale/tailscaled.sock up "
                f"--authkey={auth_key} "
                f"--hostname={safe_host} "
                f"{use_tag_arg}--force-reauth --accept-dns=false --reset --timeout=55s 2>&1'"
            )

        up_cmd = _build_authkey_cmd(tag_arg)
        rc_up, out_up, err_up = _run([adb, "-s", serial, "shell", up_cmd], timeout=70.0)
        if rc_up == 255:
            _run([adb, "connect", serial], timeout=5.0)
            time.sleep(1.0)
            rc_up, out_up, err_up = _run([adb, "-s", serial, "shell", up_cmd], timeout=70.0)

        # Smart fallback: if Auth Key already carries its own tags (or user typed a tag without ACL),
        # retry once cleanly without --advertise-tags so tagged Reusable Auth Keys always succeed.
        comb_up = ((err_up or "") + " " + (out_up or "")).lower()
        if rc_up != 0 and tag_arg and "tag" in comb_up:
            emit(0.93, "Auth Key sudah membawa tag bawaan / tag ditolak — mencoba ulang tanpa --advertise-tags...")
            rc_up2, out_up2, err_up2 = _run([adb, "-s", serial, "shell", _build_authkey_cmd("")], timeout=70.0)
            if rc_up2 == 0:
                rc_up, out_up, err_up = rc_up2, out_up2, err_up2

        if rc_up != 0:
            return ProvisionResult(
                False,
                _diagnose_tailscale_failure(adb, serial, err_up or out_up or f"Exit {rc_up}", auth_key, cleaned_tags),
            )

    # 5. Fetch newly assigned Tailscale IPv4
    emit(0.96, "Membaca IP Tailscale baru & memverifikasi koneksi...")
    ts_ip = ""
    for _ in range(6):
        rc_ip, out_ip, _ = _run(
            [adb, "-s", serial, "shell", "su -c '/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock ip -4 2>/dev/null'"],
            timeout=6.0,
        )
        first = (out_ip.splitlines()[0].strip() if out_ip else "")
        if rc_ip == 0 and first.startswith("100."):
            ts_ip = first
            break
        time.sleep(1.5)

    if not ts_ip:
        return ProvisionResult(False, "Tailscale aktif namun IP 100.x.x.x belum muncul. Periksa Log Tailscale di STB.")

    emit(1.0, f"Berhasil! STB terdaftar di Tailscale dengan IP {ts_ip} (auto-start saat boot aktif).")
    return ProvisionResult(
        ok=True,
        message=f"Tailscale berhasil dipasang & aktif di {chk.model} ({ts_ip})!",
        tailscale_ip=ts_ip,
        model=chk.model,
        android_ver=chk.android_ver,
        sdk_int=chk.sdk_int,
        abi=chk.abi,
        is_rooted=True,
        auth_mode=mode,
    )


def remove_tailscale_from_stb(serial: str) -> tuple[bool, str]:
    """Cleanly removes RIF STB Control Tailscale installation without touching /system."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cmd = (
        "su -c '"
        "for pid in $(pidof tailscaled 2>/dev/null); do kill \"$pid\" 2>/dev/null || true; done; sleep 1; "
        "for pid in $(pidof tailscaled 2>/dev/null); do kill -9 \"$pid\" 2>/dev/null || true; done; "
        "for p in 5240 5241 5242 5243 5244; do ip rule del pref $p 2>/dev/null || true; ip -6 rule del pref $p 2>/dev/null || true; done; "
        "rm -rf /data/adb/tailscale /data/adb/service.d/tailscale.sh'"
    )
    rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=12.0)
    return (rc == 0, "Tailscale berhasil dihapus bersih dari STB." if rc == 0 else (err or "Gagal menghapus Tailscale."))
