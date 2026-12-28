from __future__ import annotations

import json
import re
import shlex
import tarfile
import tempfile
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .adb_engine import _run, _tcp_reachable, get_adb_bin
from .config import CACHE_DIR

TAILSCALE_STABLE_JSON = "https://pkgs.tailscale.com/stable/?mode=json"
TAILSCALE_STABLE_BASE = "https://pkgs.tailscale.com/stable/"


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
        "echo TUN=$([ -c /dev/net/tun ] && echo 1 || echo 0);"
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


def _build_boot_script(has_tun: bool) -> str:
    tun_flag = "" if has_tun else "--tun=userspace-networking "
    return f"""#!/system/bin/sh
# RIF STB Control — Auto-Start Tailscale Daemon (Anti-Bootloop: Zero /system edits)
TS_DIR="/data/adb/tailscale"
SOCK="$TS_DIR/tailscaled.sock"
STATE="$TS_DIR/tailscaled.state"
LOG="$TS_DIR/tailscaled.log"

# Ensure ADB TCP 5555 stays active after reboot
if [ "$(getprop service.adb.tcp.port)" != "5555" ]; then
  setprop service.adb.tcp.port 5555
  stop adbd 2>/dev/null
  start adbd 2>/dev/null
fi

# Wait up to 60s for network connectivity after boot
i=0
while [ "$i" -lt 30 ]; do
  if ip route 2>/dev/null | grep -q default; then
    break
  fi
  sleep 2
  i=$((i + 1))
done

mkdir -p "$TS_DIR"
for pid in $(pidof tailscaled 2>/dev/null); do kill "$pid" 2>/dev/null || true; done
sleep 1
for pid in $(pidof tailscaled 2>/dev/null); do kill -9 "$pid" 2>/dev/null || true; done

nohup "$TS_DIR/tailscaled" \\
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

# Re-assert up using persisted state (auth key is NEVER stored here)
"$TS_DIR/tailscale" --socket="$SOCK" up --accept-dns=false >/dev/null 2>&1 || true
"""


def provision_tailscale_on_stb(
    target_ip: str,
    port: int,
    hostname: str,
    auth_key: str,
    tags: str = "",
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> ProvisionResult:
    """
    1-Click Safe Tailscale + Magisk Boot-Service Provisioner for any rooted Android STB.
    - ZERO /system modifications (100% anti-bootloop).
    - Auth key is NEVER saved to disk or written into scripts or logs.
    - Automatically repairs missing /data/adb/magisk/ helpers on modern Magisk APKs.
    """

    def emit(frac: float, msg: str) -> None:
        if on_progress:
            on_progress(frac, msg)

    adb = get_adb_bin()
    if not adb:
        return ProvisionResult(False, "ADB tidak ditemukan di sistem.")

    auth_key = auth_key.strip()
    if not auth_key or not auth_key.startswith("tskey-"):
        return ProvisionResult(False, "Tailscale Auth Key tidak valid (harus diawali 'tskey-auth-...').")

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

    # 1. Ensure cached static binaries for this STB architecture
    ok_bin, ts_bin, tsd_bin, err_bin = ensure_tailscale_binaries(chk.ts_arch, on_progress=emit)
    if not ok_bin:
        return ProvisionResult(False, err_bin)

    serial = chk.serial
    emit(0.45, f"Menyiapkan direktori aman /data/adb/tailscale di {chk.model} ({chk.abi})...")

    # 2. Prepare /data/adb/tailscale & /data/adb/service.d + Magisk helper self-check
    # NOTE: Keep root-owned temp work inside /data/adb/tailscale/_tmp so /data/local/tmp/rif_ts
    # is ALWAYS created & owned by `shell` (UID 2000), preventing `adb push: Permission denied`!
    prep_cmd = (
        "su -c '"
        "mkdir -p /data/adb/tailscale /data/adb/service.d; "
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

    # 3. Push binaries safely to shell-writable /data/local/tmp/rif_ts then move via root
    emit(0.55, "Mengirim binary tailscaled ke STB (~38 MB, harap tunggu)...")
    rc1, _, err1 = _run([adb, "-s", serial, "push", str(tsd_bin), "/data/local/tmp/rif_ts/tailscaled"], timeout=240.0)
    if rc1 != 0:
        return ProvisionResult(False, f"Gagal mengirim tailscaled: {err1}")

    emit(0.68, "Mengirim binary tailscale CLI ke STB...")
    rc2, _, err2 = _run([adb, "-s", serial, "push", str(ts_bin), "/data/local/tmp/rif_ts/tailscale"], timeout=240.0)
    if rc2 != 0:
        return ProvisionResult(False, f"Gagal mengirim tailscale CLI: {err2}")

    emit(0.76, "Memasang binary dan script auto-start boot (tanpa sentuh /system)...")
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

    install_cmd = (
        "su -c '"
        "for pid in $(pidof tailscaled 2>/dev/null); do kill \"$pid\" 2>/dev/null || true; done; sleep 1; "
        "for pid in $(pidof tailscaled 2>/dev/null); do kill -9 \"$pid\" 2>/dev/null || true; done; "
        "rm -f /data/adb/tailscale/tailscaled /data/adb/tailscale/tailscale /data/adb/service.d/tailscale.sh && "
        "mv /data/local/tmp/rif_ts/tailscaled /data/adb/tailscale/tailscaled && "
        "mv /data/local/tmp/rif_ts/tailscale /data/adb/tailscale/tailscale && "
        "mv /data/local/tmp/rif_ts/tailscale.sh /data/adb/service.d/tailscale.sh && "
        "chmod 755 /data/adb/tailscale/tailscaled /data/adb/tailscale/tailscale /data/adb/service.d/tailscale.sh && "
        "rm -rf /data/local/tmp/rif_ts && echo INSTALL_OK'"
    )
    rc_i, out_i, err_i = _run([adb, "-s", serial, "shell", install_cmd], timeout=25.0)
    if rc_i != 0 or "INSTALL_OK" not in out_i:
        return ProvisionResult(False, f"Gagal memasang file Tailscale di STB: {err_i or out_i}")

    # 4. Start tailscaled & authenticate (auth key ONLY in transient memory, never logged)
    emit(0.84, "Menyalakan daemon Tailscale di STB...")
    tun_arg = "" if chk.has_tun else "--tun=userspace-networking "
    start_cmd = (
        "su -c '"
        "rm -f /data/adb/tailscale/tailscaled.sock; "
        "nohup /data/adb/tailscale/tailscaled "
        "--state=/data/adb/tailscale/tailscaled.state "
        "--socket=/data/adb/tailscale/tailscaled.sock "
        f"{tun_arg}</dev/null >/data/adb/tailscale/tailscaled.log 2>&1 & "
        "i=0; while [ $i -lt 15 ]; do [ -S /data/adb/tailscale/tailscaled.sock ] && break; sleep 1; i=$((i+1)); done; "
        "if [ -S /data/adb/tailscale/tailscaled.sock ]; then echo TSD_STARTED; "
        "else echo TSD_FAILED; tail -n 8 /data/adb/tailscale/tailscaled.log 2>/dev/null; fi'"
    )
    _, out_st, err_st = _run([adb, "-s", serial, "shell", start_cmd], timeout=25.0)
    if "TSD_STARTED" not in out_st:
        detail = (out_st.replace("TSD_FAILED", "").strip() or err_st or "Soket tailscaled tidak aktif.")[:260]
        return ProvisionResult(False, f"Daemon Tailscale gagal menyala di STB: {detail}")

    safe_host = _sanitize_hostname(hostname or chk.model)
    emit(0.90, f"Mendaftarkan STB ke Tailscale sebagai '{safe_host}'...")
    tag_arg = ""
    cleaned_tags = ",".join(
        t.strip() if t.strip().startswith("tag:") else f"tag:{t.strip()}"
        for t in tags.split(",")
        if t.strip()
    )
    if cleaned_tags:
        tag_arg = f"--advertise-tags={shlex.quote(cleaned_tags)} "

    up_cmd = (
        "su -c '/data/adb/tailscale/tailscale "
        "--socket=/data/adb/tailscale/tailscaled.sock up "
        f"--authkey={shlex.quote(auth_key)} "
        f"--hostname={shlex.quote(safe_host)} "
        f"{tag_arg}--accept-dns=false --reset'"
    )
    rc_up, out_up, err_up = _run([adb, "-s", serial, "shell", up_cmd], timeout=45.0)
    if rc_up != 0:
        # Redact auth_key in any error output just in case
        safe_err = (err_up or out_up or "Gagal login Tailscale.").replace(auth_key, "***REDACTED***")
        low_err = safe_err.lower()
        if "tag" in low_err and ("invalid" in low_err or "not permitted" in low_err or "not allowed" in low_err):
            return ProvisionResult(
                False,
                f"Tag '{cleaned_tags}' ditolak oleh Tailscale! Pastikan tag tersebut sudah didaftarkan di Web Admin Console (Access controls → JSON editor → tagOwners), atau kosongkan kolom Tag jika Auth Key tidak memakai tag.\n\nDetail: {safe_err}",
            )
        if "invalid key" in low_err or "expired" in low_err or "unauthorized" in low_err:
            return ProvisionResult(
                False,
                f"Auth Key Tailscale ditolak / sudah kedaluwarsa / tidak Reusable. Buat Auth Key baru (centang Reusable) di Settings → Keys lalu coba lagi.\n\nDetail: {safe_err}",
            )
        return ProvisionResult(False, f"Login Tailscale gagal: {safe_err}")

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
        message=f"Tailscale berhasil dipasang & aktif permanen di {chk.model} ({ts_ip}).",
        tailscale_ip=ts_ip,
        model=chk.model,
        android_ver=chk.android_ver,
        sdk_int=chk.sdk_int,
        abi=chk.abi,
        is_rooted=True,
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
        "rm -rf /data/adb/tailscale /data/adb/service.d/tailscale.sh'"
    )
    rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=12.0)
    return (rc == 0, "Tailscale berhasil dihapus bersih dari STB." if rc == 0 else (err or "Gagal menghapus Tailscale."))
