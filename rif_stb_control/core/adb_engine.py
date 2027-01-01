from __future__ import annotations

import json
import os
import platform
import re
import select
import shlex
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Callable, Optional

from .config import AppConfig, StbDevice

IS_WINDOWS = sys.platform == "win32"


def app_base_dir() -> Path:
    """Returns project root or PyInstaller bundle directory."""
    if getattr(sys, "frozen", False):
        if hasattr(sys, "_MEIPASS"):
            return Path(sys._MEIPASS)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def _bundled_tool_candidates(rel_paths: tuple[str, ...]) -> list[str]:
    roots = [app_base_dir()]
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        if exe_dir not in roots:
            roots.insert(0, exe_dir)
    out: list[str] = []
    for r in roots:
        for rel in rel_paths:
            out.append(str(r / rel))
    return out


def subprocess_hidden_kwargs() -> dict:
    """Prevents black CMD console window flashing on Windows background subprocesses."""
    if IS_WINDOWS and hasattr(subprocess, "CREATE_NO_WINDOW"):
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def open_local_path(path: str) -> None:
    """Opens a local file or folder with the OS default viewer (Linux & Windows)."""
    if IS_WINDOWS:
        os.startfile(path)  # type: ignore[attr-defined]
    else:
        subprocess.Popen(
            ["xdg-open", path],
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )


def get_bundled_tailscale_installer() -> Optional[Path]:
    """Returns path to bundled official Tailscale Windows installer if present (handles PyInstaller onedir)."""
    if not IS_WINDOWS:
        return None
    for cand in _bundled_tool_candidates(("tools/tailscale-setup-latest.exe", "tailscale-setup-latest.exe")):
        p = Path(cand)
        if p.is_file():
            return p
    return None


def launch_tailscale_installer() -> tuple[bool, str]:
    """Launches official Tailscale installer (bundled on Windows, or official download page)."""
    import webbrowser

    if IS_WINDOWS:
        bundled = get_bundled_tailscale_installer()
        if bundled:
            try:
                os.startfile(str(bundled))  # type: ignore[attr-defined]
                return True, "Menjalankan installer resmi Tailscale Windows..."
            except Exception as exc:
                return False, f"Gagal menjalankan installer Tailscale: {exc}"
        webbrowser.open("https://tailscale.com/download/windows")
        return True, "Membuka halaman unduh resmi Tailscale for Windows di browser..."

    webbrowser.open("https://tailscale.com/download/linux")
    return True, "Membuka halaman install resmi Tailscale Linux (atau jalankan ./install.sh)."

# Friendly names & hardware-video flag for common Android TV apps
KNOWN_TV_APPS: dict[str, tuple[str, bool]] = {
    "io.yash.meetube.tv": ("MeeTube TV", True),
    "com.teamsmart.videomanager.tv": ("SmartTube", True),
    "com.liskovsoft.smarttubetv.beta": ("SmartTube Beta", True),
    "com.google.android.youtube.tv": ("YouTube TV", True),
    "com.netflix.ninja": ("Netflix TV", True),
    "com.disney.disneyplus": ("Disney+ Hotstar", True),
    "com.vidio.android.tv": ("Vidio TV", True),
    "com.amazon.amazonvideo.livingroom": ("Prime Video", True),
    "org.xbmc.kodi": ("Kodi", True),
    "org.videolan.vlc": ("VLC Player", True),
    "com.mxtech.videoplayer.ad": ("MX Player", True),
    "com.nst.iptvsmarterstvbox": ("IPTV Smarters", True),
    "ar.tvplayer.tv": ("TiviMate IPTV", True),
    "com.ottnavigator.app": ("OTT Navigator", True),
    "com.idtv.go": ("IDTV Go", True),
    "com.idtvgo.app": ("IDTV Go", True),
    "com.boxproject.launcher": ("Box Project", False),
    "com.rrdroid.launcher": ("RRDroid Launcher", False),
    "com.google.android.tvlauncher": ("Android TV Home", False),
    "com.spocky.projengmenu": ("Projectivy Launcher", False),
    "com.wolf.firelauncher": ("Wolf Launcher", False),
    "com.android.tv.settings": ("Setelan Android TV", False),
    "com.android.settings": ("Setelan Android", False),
    "com.topjohnwu.magisk": ("Magisk Manager", False),
    "com.android.vending": ("Google Play Store", False),
    "com.android.chrome": ("Google Chrome", False),
    "com.estrongs.android.pop": ("ES File Explorer", False),
    "com.alphainventor.filemanager": ("File Manager+", False),
    "com.lonelycatgames.Xplore": ("X-plore File Manager", False),
}

VIDEO_KEYWORDS = ("youtube", "meetube", "smarttube", "iptv", "player", "netflix", "vidio", "kodi", "vlc", "tivimate", "ott", "stream")


def find_binary(name: str, extra_paths: tuple[str, ...] = ()) -> str:
    """OS-agnostic executable lookup (prefers bundled tools on Windows, then PATH)."""
    for p in extra_paths:
        path_obj = Path(p)
        if path_obj.is_file() and (IS_WINDOWS or os.access(p, os.X_OK)):
            return str(path_obj)
    found = shutil.which(name)
    if found:
        return found
    return ""


def get_adb_bin() -> str:
    if IS_WINDOWS:
        local_app = os.environ.get("LOCALAPPDATA", "")
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        candidates = tuple(
            _bundled_tool_candidates(("tools/adb/adb.exe", "tools/adb.exe", "tools/scrcpy/adb.exe"))
            + [
                str(Path(local_app) / "Android" / "Sdk" / "platform-tools" / "adb.exe"),
                str(Path(prog_files) / "Android" / "platform-tools" / "adb.exe"),
                r"C:\platform-tools\adb.exe",
            ]
        )
        return find_binary("adb.exe", candidates) or find_binary("adb")
    return find_binary(
        "adb",
        (
            "/opt/android-sdk/platform-tools/adb",
            "/usr/bin/adb",
            str(Path.home() / "Android/Sdk/platform-tools/adb"),
        ),
    )


def get_scrcpy_bin() -> str:
    if IS_WINDOWS:
        candidates = tuple(_bundled_tool_candidates(("tools/scrcpy/scrcpy.exe", "tools/scrcpy.exe")))
        return find_binary("scrcpy.exe", candidates) or find_binary("scrcpy")
    return find_binary("scrcpy", ("/usr/bin/scrcpy", "/usr/local/bin/scrcpy"))


def get_tailscale_bin() -> str:
    if IS_WINDOWS:
        prog_files = os.environ.get("ProgramFiles", r"C:\Program Files")
        candidates = (
            str(Path(prog_files) / "Tailscale" / "tailscale.exe"),
            r"C:\Program Files\Tailscale\tailscale.exe",
        )
        return find_binary("tailscale.exe", candidates) or find_binary("tailscale")
    return find_binary("tailscale", ("/usr/bin/tailscale", "/usr/local/bin/tailscale"))


def detect_terminal_emulator(preferred: str = "auto") -> tuple[str, str]:
    """Returns (name, full_path) for an installed terminal emulator (Linux & Windows)."""
    if IS_WINDOWS:
        win_candidates = ["wt.exe", "pwsh.exe", "powershell.exe", "cmd.exe"]
        if preferred and preferred != "auto":
            p = find_binary(preferred)
            if p:
                return preferred, p
        for name in win_candidates:
            p = find_binary(name)
            if p:
                return name, p
        return "", ""

    candidates = [
        "kitty",
        "alacritty",
        "ghostty",
        "wezterm",
        "konsole",
        "gnome-terminal",
        "xfce4-terminal",
        "foot",
        "xterm",
    ]
    if preferred and preferred != "auto":
        p = find_binary(preferred)
        if p:
            return preferred, p
    for name in candidates:
        p = find_binary(name)
        if p:
            return name, p
    return "", ""


@dataclass
class DependencyCheck:
    name: str
    installed: bool
    path: str
    required: bool
    hint: str


def check_system_dependencies() -> list[DependencyCheck]:
    adb = get_adb_bin()
    scrcpy = get_scrcpy_bin()
    ts = get_tailscale_bin()
    t_name, t_path = detect_terminal_emulator("auto")
    return [
        DependencyCheck("ADB (Android Platform Tools)", bool(adb), adb or "Tidak ditemukan", True, "Wajib untuk koneksi dan kontrol STB"),
        DependencyCheck("Scrcpy", bool(scrcpy), scrcpy or "Tidak ditemukan", False, "Untuk remote layar dan rekam STB"),
        DependencyCheck("Tailscale", bool(ts), ts or "Tidak ditemukan", False, "Untuk remote STB lintas jaringan / antar kota"),
        DependencyCheck(f"Terminal ({t_name or 'Emulator'})", bool(t_path), t_path or "Tidak ditemukan", False, "Untuk fitur Terminal STB interaktif"),
    ]


def friendly_app_info(pkg: str) -> tuple[str, bool]:
    if not pkg:
        return "Home / Launcher", False
    if pkg in KNOWN_TV_APPS:
        return KNOWN_TV_APPS[pkg]
    low = pkg.lower()
    is_vid = any(k in low for k in VIDEO_KEYWORDS)
    parts = [p for p in pkg.split(".") if p not in ("com", "org", "net", "io", "android", "app", "tv")]
    label = " ".join(p.capitalize() for p in parts[-2:]) if parts else pkg
    return label, is_vid


def _run(cmd: list[str], timeout: float = 10.0) -> tuple[int, str, str]:
    try:
        proc = subprocess.run(
            cmd,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
            **subprocess_hidden_kwargs(),
        )
        return proc.returncode, proc.stdout.strip(), proc.stderr.strip()
    except subprocess.TimeoutExpired:
        return -1, "", "Timeout"
    except FileNotFoundError:
        return -2, "", f"Perintah tidak ditemukan: {cmd[0]}"
    except Exception as exc:
        return -3, "", str(exc)


def _tcp_reachable(ip: str, port: int, timeout: float = 1.6) -> tuple[bool, Optional[float]]:
    if not ip:
        return False, None
    t0 = time.monotonic()
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True, (time.monotonic() - t0) * 1000.0
    except OSError:
        return False, None


def get_tailscale_peer_route(ip: str) -> str:
    ts = get_tailscale_bin()
    if not ts or not ip:
        return "Tailscale"
    rc, out, _ = _run([ts, "status", "--json"], timeout=3.0)
    if rc != 0 or not out:
        return "Tailscale"
    try:
        data = json.loads(out)
        for peer in (data.get("Peer") or {}).values():
            if ip in (peer.get("TailscaleIPs") or []):
                cur_addr = peer.get("CurAddr") or ""
                relay = peer.get("Relay") or ""
                if cur_addr:
                    return f"Tailscale Direct ({cur_addr.split(':')[0]})"
                if relay:
                    return f"Tailscale Relay ({relay})"
                return "Tailscale"
    except Exception:
        pass
    return "Tailscale"


@dataclass
class StbStatus:
    device_id: str = ""
    connected: bool = False
    serial: str = ""
    active_ip: str = ""
    via_label: str = "Terputus"
    latency_ms: Optional[float] = None
    checked_at: str = "—"

    # Auto-detected universal STB capabilities
    model: str = "Android TV"
    board: str = ""
    android_ver: str = "Android"
    sdk_int: int = 0
    abi: str = ""
    is_rooted: bool = False
    is_amlogic: bool = False

    # Hardware metrics
    cpu_temp_c: Optional[float] = None
    cpu_freq_mhz: Optional[int] = None
    cpu_gov: str = ""
    ram_used_mb: int = 0
    ram_total_mb: int = 0
    ram_percent: float = 0.0
    storage_used: str = "—"
    storage_total: str = "—"
    storage_percent: float = 0.0
    uptime_str: str = "—"
    uptime_seconds: int = 0
    boot_since_str: str = ""

    # Active TV screen state
    screen_awake: bool = True
    screen_state: str = "ON"  # "ON" | "SLEEP" | "DOZING" | "LOCKSCREEN"
    is_keyguard_locked: bool = False
    wakefulness: str = "Awake"
    foreground_pkg: str = ""
    foreground_name: str = ""
    foreground_activity: str = ""
    foreground_is_video: bool = False
    amlogic_video_inuse: bool = False
    amlogic_osd_video_mode: Optional[bool] = None
    recent_apps: list[str] = field(default_factory=list)
    error: str = ""


@dataclass
class InstalledApp:
    package: str
    name: str
    version: str
    is_system: bool
    apk_path: str = ""


@dataclass
class RemoteFileEntry:
    name: str
    full_path: str
    is_dir: bool
    size: str = ""
    size_bytes: int = 0
    modified: str = ""
    kind: str = "file"  # dir | apk | image | video | audio | text | file


@dataclass
class StbDeviceDetails:
    model: str = "—"
    board: str = "—"
    android_ver: str = "—"
    sdk: str = "—"
    abi: str = "—"
    kernel: str = "—"
    cpu_info: str = "—"
    resolution: str = "—"
    lan_ip: str = "—"
    tailscale_ip: str = "—"
    root_info: str = "—"
    tailscaled_info: str = "—"


def format_uptime_id(seconds: int) -> tuple[str, str]:
    """Formats uptime seconds into crisp Indonesian text + boot timestamp (e.g. '8 jam 21 mnt', 'Aktif sejak 11:30')."""
    s = max(0, int(seconds))
    days, rem = divmod(s, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        up_txt = f"{days} hari {hours} jam {mins} mnt"
    elif hours > 0:
        up_txt = f"{hours} jam {mins} mnt"
    elif mins > 0:
        up_txt = f"{mins} mnt {secs} dtk"
    else:
        up_txt = f"{secs} dtk"

    boot_dt = datetime.now() - timedelta(seconds=s)
    if boot_dt.date() == datetime.now().date():
        since_txt = f"Aktif sejak {boot_dt.strftime('%H:%M')}"
    else:
        months = ("Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des")
        since_txt = f"Aktif sejak {boot_dt.day:02d} {months[boot_dt.month - 1]} {boot_dt.strftime('%H:%M')}"
    return up_txt, since_txt


def probe_device(
    device: StbDevice,
    prev_status: Optional[StbStatus] = None,
    lightweight: bool = False,
) -> StbStatus:
    """
    Probes any Android TV / STB in a single lightweight batched ADB shell call.
    When `lightweight=True` (used for live auto-refresh ticks) and `prev_status` is connected:
      - Reuses cached Model/SDK/ABI/Root (0 `getprop`, 0 `su -c` Magisk forks!)
      - Skips redundant `adb connect` + `get-state` round-trips when link is alive
      - Skips 3 screen `dumpsys` calls whenever STB is Asleep
    """
    st = StbStatus(device_id=device.id, checked_at=datetime.now().strftime("%H:%M:%S"))
    adb = get_adb_bin()
    if not adb:
        st.error = "ADB belum terpasang. Jalankan ./install.sh untuk memasang dependensi."
        return st

    use_light = bool(
        lightweight
        and prev_status is not None
        and prev_status.connected
        and prev_status.device_id == device.id
        and prev_status.serial
        and prev_status.sdk_int > 0
    )

    chosen_ip = ""
    chosen_kind = ""
    latency = None
    serial = ""

    if use_light and prev_status is not None:
        serial = prev_status.serial
        chosen_ip = prev_status.active_ip
        chosen_kind = "lan" if "lan" in (prev_status.via_label or "").lower() else "tailscale"
        ok, ms = _tcp_reachable(chosen_ip, device.adb_port, timeout=1.8)
        if not ok:
            use_light = False
        else:
            latency = ms

    if not use_light:
        candidates: list[tuple[str, str, float]] = []
        if device.connection_mode == "tailscale":
            if device.tailscale_ip:
                candidates = [(device.tailscale_ip, "tailscale", 2.4)]
        elif device.connection_mode == "lan":
            if device.lan_ip:
                candidates = [(device.lan_ip, "lan", 0.9)]
        elif device.connection_mode == "auto_lan":
            if device.lan_ip:
                candidates.append((device.lan_ip, "lan", 0.7))
            if device.tailscale_ip:
                candidates.append((device.tailscale_ip, "tailscale", 2.4))
        else:  # auto_ts
            if device.tailscale_ip:
                candidates.append((device.tailscale_ip, "tailscale", 2.2))
            if device.lan_ip:
                candidates.append((device.lan_ip, "lan", 0.8))

        if not candidates:
            st.error = "IP Tailscale atau IP LAN STB belum diisi."
            return st

        for ip, kind, tout in candidates:
            ok, ms = _tcp_reachable(ip, device.adb_port, timeout=tout)
            if ok:
                chosen_ip = ip
                chosen_kind = kind
                latency = ms
                break

        if not chosen_ip:
            st.error = "Port ADB tidak merespons (STB mati, atau LAN/Tailscale belum aktif)."
            return st

        serial = f"{chosen_ip}:{device.adb_port}"
        _run([adb, "connect", serial], timeout=5.0)
        rc, state_out, err = _run([adb, "-s", serial, "get-state"], timeout=4.0)
        if rc != 0 or "device" not in state_out:
            st.error = err or "ADB belum terotorisasi atau gagal konek."
            return st

    st.connected = True
    st.serial = serial
    st.active_ip = chosen_ip
    st.latency_ms = latency
    st.via_label = "LAN Lokal" if chosen_kind == "lan" else get_tailscale_peer_route(chosen_ip)

    static_part = ""
    if use_light and prev_status is not None:
        st.model = prev_status.model
        st.board = prev_status.board
        st.is_amlogic = prev_status.is_amlogic
        st.android_ver = prev_status.android_ver
        st.sdk_int = prev_status.sdk_int
        st.abi = prev_status.abi
        st.is_rooted = prev_status.is_rooted
    else:
        static_part = (
            "echo MODEL=$(getprop ro.product.model);"
            "echo BOARD=$(getprop ro.board.platform)/$(getprop ro.hardware);"
            "echo AVER=$(getprop ro.build.version.release);"
            "echo SDK=$(getprop ro.build.version.sdk);"
            "echo ABI=$(getprop ro.product.cpu.abi);"
            "ROOT=$(su -c id 2>/dev/null | grep -q uid=0 && echo 1 || echo 0);"
            "echo ROOT=$ROOT;"
        )

    temp_su_part = (
        ""
        if use_light
        else (
            "[ -z \"$TEMP\" ] && TEMP=$(su -c 'for z in /sys/class/thermal/thermal_zone*/temp /sys/devices/virtual/thermal/thermal_zone*/temp /sys/class/hwmon/hwmon*/temp*_input; do "
            "[ -r \"$z\" ] || continue; v=$(cat \"$z\" 2>/dev/null | tr -d \"\\r\\n \"); "
            "case \"$v\" in \"\"|*[!0-9]*) ;; *) "
            "if [ \"$v\" -ge 15 ] && [ \"$v\" -le 125 ]; then echo \"$v\"; break; "
            "elif [ \"$v\" -ge 150 ] && [ \"$v\" -le 1250 ]; then echo \"$v\"; break; "
            "elif [ \"$v\" -ge 15000 ] && [ \"$v\" -le 125000 ]; then echo \"$v\"; break; fi ;; esac; done' 2>/dev/null);"
        )
    )
    need_disk = (not use_light) or (prev_status is None) or (not prev_status.storage_total)
    disk_part = "echo DISK=$(df -h /data 2>/dev/null | tail -n 1);" if need_disk else ""
    need_recents = (not use_light) or (prev_status is None) or (not prev_status.recent_apps)
    recents_part = (
        "RECENTS=$(dumpsys activity recents 2>/dev/null | grep -E 'realActivity=|mActivityComponent=|origActivity=|cmp=|A=[0-9]+:[a-zA-Z]' | head -n 12 | tr '\\n' '|');"
        "echo \"RECENTS=$RECENTS\";"
        if need_recents
        else ""
    )
    need_amlogic = (not use_light) or st.is_amlogic
    if need_amlogic:
        # CRITICAL AMLOGIC KERNEL RULE: NEVER `cat /sys/class/video/video_inuse`!
        # In Amlogic's video_sink driver (`video_inuse_show`), merely READING `video_inuse`
        # executes an atomic test-and-set (`video_inuse return 0,set 1`) that permanently
        # locks `/dev/amvideo` and breaks ALL hardware video players (YouTube/IPTV Error 0x80001000)!
        # Always use the 100% read-only `/sys/class/vdec/vdec_status` instead.
        heal_inuse = (
            ""
            if use_light
            else (
                "if grep -q 'No vdec' /sys/class/vdec/vdec_status 2>/dev/null && [ -w /sys/class/video/video_inuse ]; then "
                "echo 0 > /sys/class/video/video_inuse 2>/dev/null || true; fi;"
            )
        )
        amlogic_part = (
            heal_inuse
            + "echo VDM=$(getprop media.omx.display_mode 2>/dev/null);"
            "echo VIN=$(grep -q 'vdec channel' /sys/class/vdec/vdec_status 2>/dev/null && echo 1 || echo 0);"
        )
    else:
        amlogic_part = ""

    shell_script = (
        static_part
        + "_pick_temp() { "
        "  for z in \"$@\"; do "
        "    if [ -r \"$z\" ]; then "
        "      v=$(cat \"$z\" 2>/dev/null | tr -d '\\r\\n '); "
        "      case \"$v\" in ''|*[!0-9]*) ;; *) "
        "        if { [ \"$v\" -ge 15 ] && [ \"$v\" -le 125 ]; } || "
        "           { [ \"$v\" -ge 150 ] && [ \"$v\" -le 1250 ]; } || "
        "           { [ \"$v\" -ge 15000 ] && [ \"$v\" -le 125000 ]; }; then "
        "          TEMP=$v; return 0; "
        "        fi ;; "
        "      esac; "
        "    fi; "
        "  done; return 1; "
        "}; "
        "TEMP=''; "
        "_pick_temp /sys/class/thermal/thermal_zone*/temp /sys/devices/virtual/thermal/thermal_zone*/temp /sys/class/hwmon/hwmon*/temp*_input; "
        "[ -z \"$TEMP\" ] && TEMP=$(dumpsys thermalservice 2>/dev/null | grep -E 'Temperature\\{mValue=' | head -n 6 | tr '\\n' '|'); "
        + temp_su_part
        + "echo \"TEMP=$TEMP\";"
        "echo FREQ=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null);"
        "echo GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null);"
        "echo MEM=$(awk '/MemTotal|MemAvailable|MemFree|Buffers|^Cached:/{printf \"%s=%s \",$1,$2}' /proc/meminfo 2>/dev/null);"
        + disk_part
        + "UPSEC=$(cut -d' ' -f1 /proc/uptime 2>/dev/null); echo \"UPSEC=$UPSEC\";"
        "[ -z \"$UPSEC\" ] && echo UP=$(uptime 2>/dev/null);"
        "PWR=$(dumpsys power 2>/dev/null | grep -E 'mWakefulness=|Display Power:' | head -n 3 | tr '\\n' '|');"
        "echo \"PWR=$PWR\";"
        "case \"$PWR\" in "
        "  *Asleep*|*asleep*|*state=OFF*) "
        "    echo KG=; echo FOCUS=; echo RECENTS= ;; "
        "  *) "
        "    echo KG=$(dumpsys window policy 2>/dev/null | grep -E 'mShowingLockscreen=|mDreamingLockscreen=|isStatusBarKeyguard=' | head -n 3 | tr '\\n' '|');"
        "    FOCUS=$(dumpsys window displays 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | grep '/' | head -n 4 | tr '\\n' '|');"
        "    [ -z \"$FOCUS\" ] && FOCUS=$(dumpsys activity activities 2>/dev/null | grep -E 'topResumedActivity=' | grep '/' | head -n 1);"
        "    [ -z \"$FOCUS\" ] && FOCUS=$(dumpsys activity activities 2>/dev/null | grep -E 'mResumedActivity:|ResumedActivity:' | grep '/' | head -n 3 | tr '\\n' '|');"
        "    [ -z \"$FOCUS\" ] && FOCUS=$(dumpsys window windows 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | grep '/' | head -n 4 | tr '\\n' '|');"
        "    echo \"FOCUS=$FOCUS\";"
        + recents_part
        + " ;; "
        "esac; "
        + amlogic_part
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", shell_script], timeout=8.0)
    if rc != 0:
        if use_light:
            # Connection may have dropped mid-session; retry once with full connect
            return probe_device(device, prev_status=None, lightweight=False)
        return st

    kv: dict[str, str] = {}
    for line in out.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            kv[k.strip()] = v.strip()

    if not use_light:
        if kv.get("MODEL"):
            st.model = kv["MODEL"]
        st.board = kv.get("BOARD", "")
        board_low = (st.board + " " + st.model).lower()
        st.is_amlogic = any(x in board_low for x in ("amlogic", "gxl", "g12", "meson", "s905", "b860", "hg680", "akari"))

        if kv.get("AVER"):
            st.android_ver = f"Android {kv['AVER']}"
        try:
            st.sdk_int = int(kv.get("SDK", "0") or 0)
        except ValueError:
            st.sdk_int = 0
        st.abi = kv.get("ABI", "")
        st.is_rooted = kv.get("ROOT") == "1"

    # Temperature (supports milli-°C, deci-°C, plain °C, & Android 10–14 thermalservice HAL)
    st.cpu_temp_c = _parse_temp_c(kv.get("TEMP", ""))

    raw_f = kv.get("FREQ", "")
    if raw_f.isdigit():
        st.cpu_freq_mhz = int(raw_f) // 1000
    st.cpu_gov = kv.get("GOV", "")

    # Memory
    mem_map: dict[str, int] = {}
    for m in re.finditer(r"(\w+):=(\d+)", kv.get("MEM", "")):
        mem_map[m.group(1)] = int(m.group(2))
    total_kb = mem_map.get("MemTotal", 0)
    avail_kb = mem_map.get("MemAvailable", 0)
    if not avail_kb and total_kb:
        avail_kb = mem_map.get("MemFree", 0) + mem_map.get("Buffers", 0) + mem_map.get("Cached", 0)
    if total_kb > 0:
        used_kb = max(0, total_kb - avail_kb)
        st.ram_total_mb = total_kb // 1024
        st.ram_used_mb = used_kb // 1024
        st.ram_percent = min(1.0, max(0.0, used_kb / total_kb))

    # Disk /data (reused on lightweight ticks to avoid redundant df/SELinux audit spam)
    disk_parts = kv.get("DISK", "").split()
    if len(disk_parts) >= 5:
        st.storage_total = disk_parts[1]
        st.storage_used = disk_parts[2]
        pct = disk_parts[4].rstrip("%")
        if pct.isdigit():
            st.storage_percent = min(1.0, int(pct) / 100.0)
    elif use_light and prev_status is not None:
        st.storage_total = prev_status.storage_total
        st.storage_used = prev_status.storage_used
        st.storage_percent = prev_status.storage_percent

    # Exact Uptime from /proc/uptime (clean & unambiguous Indonesian format)
    upsec_raw = kv.get("UPSEC", "")
    try:
        up_sec = int(float(upsec_raw))
        st.uptime_seconds = up_sec
        st.uptime_str, st.boot_since_str = format_uptime_id(up_sec)
    except (ValueError, TypeError):
        up_raw = kv.get("UP", "")
        m_up = re.search(r"up\s+(.+?),\s+\d+\s+user", up_raw)
        if m_up:
            st.uptime_str = m_up.group(1).strip()
        elif up_raw:
            st.uptime_str = up_raw.split(",")[0].replace("up", "").strip()

    # Screen / Sleep / Lockscreen detection
    pwr_raw = kv.get("PWR", "")
    kg_raw = kv.get("KG", "")
    m_wake = re.search(r"mWakefulness=(\w+)", pwr_raw)
    if m_wake:
        st.wakefulness = m_wake.group(1)
    disp_off = bool(re.search(r"Display Power:\s*state=OFF", pwr_raw, re.I))
    kg_locked = bool(
        re.search(r"(?:mShowingLockscreen|mDreamingLockscreen|isStatusBarKeyguard)=true", kg_raw, re.I)
    )
    st.is_keyguard_locked = kg_locked
    if st.wakefulness.lower() == "asleep" or disp_off:
        st.screen_awake = False
        st.screen_state = "SLEEP"
    elif st.wakefulness.lower() == "dozing":
        st.screen_awake = False
        st.screen_state = "DOZING"
    elif kg_locked:
        st.screen_awake = True
        st.screen_state = "LOCKSCREEN"
    else:
        st.screen_awake = True
        st.screen_state = "ON"

    # Foreground App (Android 7–14 compatible)
    fg_pkg, fg_act = _parse_foreground_focus(kv.get("FOCUS", ""))
    if fg_pkg:
        st.foreground_pkg = fg_pkg
        st.foreground_activity = fg_act
        st.foreground_name, st.foreground_is_video = friendly_app_info(st.foreground_pkg)
    else:
        st.foreground_name = "Home / Launcher"

    # Recent Apps (Android 7–14 compatible; reused & updated incrementally on lightweight ticks)
    if need_recents or kv.get("RECENTS"):
        st.recent_apps = _parse_recent_apps(kv.get("RECENTS", ""), limit=4)
    elif use_light and prev_status is not None:
        rec = list(prev_status.recent_apps)
        if st.foreground_pkg and st.foreground_pkg != "com.android.systemui":
            if st.foreground_pkg in rec:
                rec.remove(st.foreground_pkg)
            rec.insert(0, st.foreground_pkg)
        st.recent_apps = rec[:4]

    # Amlogic OMX display_mode (0=OSD/ionvideo live in Scrcpy, 1/2=amvideo hardware plane)
    vdm = kv.get("VDM", "").strip()
    if vdm == "0":
        st.amlogic_osd_video_mode = True
    elif vdm in ("1", "2"):
        st.amlogic_osd_video_mode = False
    st.amlogic_video_inuse = kv.get("VIN", "").strip() == "1"

    return st


def _parse_temp_c(raw: str) -> Optional[float]:
    """
    Parses CPU temperature across Android 7–14 kernels & HALs:
    - milli-°C (e.g. 54000 -> 54.0°C)
    - deci-°C  (e.g. 545   -> 54.5°C)
    - plain °C (e.g. 54 / 56.5 -> 54.0°C / 56.5°C)
    - Android 10–14 `dumpsys thermalservice` lines (`Temperature{mValue=56.5, mType=0, mName=soc_thermal, ...}`)
    """
    s = (raw or "").strip()
    if not s:
        return None

    def _norm(val: float) -> Optional[float]:
        if val <= 0:
            return None
        if val > 1000.0:
            val /= 1000.0
        elif val > 150.0:
            val /= 10.0
        if 10.0 <= val <= 130.0:
            return round(val, 1)
        return None

    # Direct numeric value from /sys/class/thermal or hwmon
    try:
        v = _norm(float(s))
        if v is not None:
            return v
    except ValueError:
        pass

    # Fallback: Android 10–14 `dumpsys thermalservice` output (prefer CPU/SoC type 0)
    best_fallback: Optional[float] = None
    for m in re.finditer(r"Temperature\{mValue=([0-9.]+),\s*mType=(\d+),\s*mName=([^,}]+)", s):
        try:
            v = _norm(float(m.group(1)))
        except ValueError:
            continue
        if v is None:
            continue
        m_type = m.group(2)
        m_name = m.group(3).lower()
        if m_type == "0" or any(k in m_name for k in ("cpu", "soc", "tsens", "ap", "cluster")):
            return v
        if best_fallback is None:
            best_fallback = v
    return best_fallback


def _parse_foreground_focus(focus_raw: str) -> tuple[str, str]:
    """
    Extracts `(package_name, short_activity)` from Android 7–14 focus/resumed activity strings
    (`dumpsys window displays`, `dumpsys activity activities`, or `dumpsys window windows`).
    Prefers real app packages over transient SystemUI / IME overlays when both appear.
    """
    matches = list(re.finditer(r"([a-zA-Z0-9_]+\.[a-zA-Z0-9_.]+)/([a-zA-Z0-9_.$]+)", focus_raw or ""))
    if not matches:
        return "", ""
    overlay_skip = ("com.android.systemui", "inputmethod", "latinime", "leanback.ime")
    chosen = matches[0]
    for m in matches:
        pkg_low = m.group(1).lower()
        if not any(sk in pkg_low for sk in overlay_skip):
            chosen = m
            break
    pkg = chosen.group(1)
    act = chosen.group(2).split(".")[-1]
    return pkg, act


def _parse_recent_apps(recents_raw: str, limit: int = 4) -> list[str]:
    """Extracts up to `limit` unique recent app package names across Android 7–14 `dumpsys activity recents` formats."""
    recents: list[str] = []
    for m in re.finditer(
        r"(?:realActivity=|mActivityComponent=|origActivity=|cmp=|A=\d+:)([a-zA-Z0-9_]+\.[a-zA-Z0-9_.]+)",
        recents_raw or "",
    ):
        pkg = m.group(1)
        if pkg not in recents and pkg != "com.android.systemui":
            recents.append(pkg)
            if len(recents) >= limit:
                break
    return recents


def normalize_scrcpy_bitrate(raw: str) -> str:
    """Converts decimal bitrates like '1.5M' to scrcpy-valid integer syntax like '1500K'."""
    s = (raw or "1500K").strip().upper()
    m = re.match(r"^(\d+)\.(\d+)([KM])$", s)
    if m:
        val = float(f"{m.group(1)}.{m.group(2)}")
        unit = m.group(3)
        if unit == "M":
            return f"{max(200, int(round(val * 1000)))}K"
        return f"{max(100000, int(round(val * 1000)))}"
    if re.match(r"^\d+[KM]?$", s):
        return s
    return "1500K"


@dataclass
class ScrcpyPlan:
    """Resolved network-aware & chipset-aware Scrcpy launch parameters."""
    codec: str = "vp8"
    max_size: str = "512"
    bitrate: str = "550K"
    max_fps: str = "12"
    video_buffer_ms: int = 80
    iframe_interval: int = 5
    no_clipboard_autosync: bool = True
    mode_label: str = "Pintar • Relay"
    is_relay: bool = False

    def summary_short(self) -> str:
        res = "Asli" if self.max_size == "0" else f"{self.max_size}p"
        codec_lbl = "HW-H264" if self.codec == "h264_amlogic" else self.codec.upper()
        buf_s = f" • Buf {self.video_buffer_ms}ms" if self.video_buffer_ms > 0 else ""
        return f"{codec_lbl} {res} {self.bitrate} {self.max_fps}fps{buf_s} [{self.mode_label}]"


def _sanitize_scrcpy_size(max_size: str, codec: str) -> str:
    """Enforces hardware 16x16 alignment for Amlogic H.264 and <=768 cap for SW VP8 (max 896x896)."""
    raw = (max_size or "512").strip()
    if codec == "vp8":
        if raw == "0":
            return "768"
        try:
            n = int(raw)
        except ValueError:
            return "512"
        if n > 768:
            return "768"
        if n < 320:
            return "480"
        return str(n)

    if codec == "h264_amlogic":
        # Snap to 16:9 widths whose height is also an exact multiple of 16 (512x288, 768x432, 1024x576, 1280x720)
        if raw == "0":
            return "1280"
        try:
            n = int(raw)
        except ValueError:
            return "768"
        for step in (512, 768, 1024, 1280):
            if n <= step + 80:
                return str(step)
        return "1280"

    return raw


def resolve_scrcpy_plan(
    cfg: AppConfig,
    status: Optional[StbStatus] = None,
    force_safe_vp8: bool = False,
) -> ScrcpyPlan:
    """Intelligently resolves Scrcpy codec, resolution, FPS, bitrate, and jitter buffer based on live network & chipset."""
    is_old_amlogic = bool(status and status.is_amlogic and (status.sdk_int == 0 or status.sdk_int <= 28))
    via_low = (status.via_label or "").lower() if status else ""
    latency = status.latency_ms if (status and status.latency_ms is not None) else None
    is_relay = bool("relay" in via_low or (latency is not None and latency >= 100.0))
    is_very_slow = bool(latency is not None and latency >= 380.0)

    if force_safe_vp8:
        return ScrcpyPlan(
            codec="vp8",
            max_size="512" if is_very_slow else "576",
            bitrate="650K" if is_very_slow else "850K",
            max_fps="10" if is_very_slow else "12",
            video_buffer_ms=90 if is_very_slow else 70,
            iframe_interval=3,
            no_clipboard_autosync=True,
            mode_label="Fallback Aman VP8",
            is_relay=is_relay,
        )

    codec = (cfg.scrcpy_codec or "auto").strip()
    if codec == "auto":
        codec = "vp8" if is_old_amlogic else "h264"

    preset = (getattr(cfg, "scrcpy_preset", "fast") or "fast").strip()
    buf_ms = 80 if is_relay else 20
    if is_very_slow:
        buf_ms = 100
    iframe = 5 if (is_relay or codec == "vp8") else 2
    mode_label = "Pintar"

    if preset == "relay":
        max_size, bitrate, max_fps = "512", "500K", "12"
        buf_ms, iframe = 90, 5
        mode_label = "Mode Relay / Tethering"
    elif preset == "ultra":
        max_size, bitrate, max_fps = "480", "400K", "10"
        buf_ms, iframe = 100, 5
        mode_label = "Ultra Hemat"
    elif preset == "balanced":
        max_size, bitrate, max_fps = ("768", "1200K", "20") if codec in ("vp8", "h264_amlogic") else ("720", "1500K", "24")
        buf_ms = 70 if is_relay else 20
        iframe = 4 if is_relay else 3
        mode_label = "Seimbang"
    elif preset == "hd":
        if codec == "vp8":
            # Prevent SW VP8 MediaCodec crash (>896x896) and CPU melt
            max_size, bitrate, max_fps = "768", "1500K", "24"
        else:
            max_size, bitrate, max_fps = "1080", "4M", "30"
        buf_ms = 60 if is_relay else 0
        iframe = 3 if is_relay else 2
        mode_label = "Tajam HD"
    elif preset == "custom":
        max_size = cfg.scrcpy_max_size or "512"
        bitrate = normalize_scrcpy_bitrate(cfg.scrcpy_bitrate or "550K")
        max_fps = cfg.scrcpy_max_fps or "12"
        buf_ms = 80 if is_relay else 0
        iframe = 4 if is_relay else 2
        mode_label = "Kustom"
    else:
        # "fast" (Pintar Adaptif — default): sharp readable TV UI while keeping fanless STBs cool
        if codec == "vp8":
            # SW VP8 runs on STB CPU cores; keep resolution/FPS balanced so fanless S905X stays cool
            if is_very_slow:
                max_size, bitrate, max_fps, buf_ms, iframe = "512", "650K", "10", 90, 4
                mode_label = "Pintar • Relay Pelan"
            elif is_relay:
                max_size, bitrate, max_fps, buf_ms, iframe = "576", "850K", "12", 70, 3
                mode_label = "Pintar • Relay"
            else:
                max_size, bitrate, max_fps, buf_ms, iframe = "640", "1100K", "15", 20, 3
                mode_label = "Pintar • Direct/LAN"
        elif codec == "h264_amlogic":
            if is_very_slow:
                max_size, bitrate, max_fps, buf_ms, iframe = "512", "850K", "15", 80, 3
                mode_label = "HW Amlogic • Relay Pelan"
            elif is_relay:
                max_size, bitrate, max_fps, buf_ms, iframe = "768", "1400K", "18", 60, 2
                mode_label = "HW Amlogic • Relay"
            else:
                max_size, bitrate, max_fps, buf_ms, iframe = "768", "2M", "24", 20, 2
                mode_label = "HW Amlogic • Direct/LAN"
        else:
            if is_very_slow:
                max_size, bitrate, max_fps, buf_ms, iframe = "640", "1000K", "15", 80, 3
                mode_label = "Pintar • Relay Pelan"
            elif is_relay:
                max_size, bitrate, max_fps, buf_ms, iframe = "720", "1500K", "20", 60, 2
                mode_label = "Pintar • Relay"
            else:
                max_size, bitrate, max_fps, buf_ms, iframe = "720", "2500K", "30", 0, 2
                mode_label = "Pintar • Direct/LAN"

    # Thermal Guard: if STB is already hot (>= 78°C) and using CPU-bound SW VP8, step down to Cool Mode
    temp_c = status.cpu_temp_c if status else None
    if codec == "vp8" and preset != "custom" and temp_c is not None and temp_c >= 78.0:
        max_size, bitrate, max_fps = "512", "650K", "10"
        buf_ms = max(buf_ms, 80 if is_relay else 30)
        iframe = max(iframe, 4)
        mode_label = "Pintar • Mode Adem"

    max_size = _sanitize_scrcpy_size(max_size, codec)
    return ScrcpyPlan(
        codec=codec,
        max_size=max_size,
        bitrate=normalize_scrcpy_bitrate(bitrate),
        max_fps=max_fps,
        video_buffer_ms=buf_ms,
        iframe_interval=iframe,
        no_clipboard_autosync=bool(is_relay or is_old_amlogic),
        mode_label=mode_label,
        is_relay=is_relay,
    )


def resolve_scrcpy_profile(
    cfg: AppConfig,
    status: Optional[StbStatus] = None,
) -> tuple[str, str, str, str]:
    """Backwards-compatible 4-tuple wrapper around resolve_scrcpy_plan."""
    p = resolve_scrcpy_plan(cfg, status)
    return p.codec, p.max_size, p.bitrate, p.max_fps


def diagnose_scrcpy_exit(rc: int, stderr_text: str) -> tuple[str, str]:
    """
    Classifies a Scrcpy exit into:
      - ('user_closed', msg)
      - ('encoder_error', msg) -> eligible for automatic fallback to safe SW VP8
      - ('network_drop', msg)  -> eligible for automatic reconnect
      - ('other_error', msg)
    """
    low = (stderr_text or "").lower()
    lines = [ln.strip() for ln in (stderr_text or "").splitlines() if ln.strip()]
    last_line = lines[-1] if lines else f"Exit {rc}"

    if rc in (0, -15, 143):
        return "user_closed", "Sesi Scrcpy ditutup."

    enc_markers = (
        "codecexception",
        "0x80001001",
        "mediacodec",
        "capture/encoding error",
        "video encoder",
        "configure failed",
        "could not open video",
    )
    if any(m in low for m in enc_markers):
        return "encoder_error", f"Encoder video STB gagal ({last_line})"

    net_markers = (
        "server connection failed",
        "could not retrieve device information",
        "device disconnected",
        "connection reset",
        "broken pipe",
        "adb reverse",
        "adb forward",
        "socket",
        "timed out",
        "end of stream",
        "unexpectedly",
        "killed",
    )
    if any(m in low for m in net_markers):
        return "network_drop", f"Koneksi jaringan/ADB terputus ({last_line})"

    if not lines:
        return "network_drop", f"Sesi Scrcpy terputus mendadak (Exit {rc})"

    return "other_error", last_line


def reconnect_adb_serial(serial: str) -> bool:
    """Re-establishes ADB TCP connection before Scrcpy auto-reconnect."""
    adb = get_adb_bin()
    if not adb or not serial:
        return False
    _run([adb, "connect", serial], timeout=5.0)
    rc, out, _ = _run([adb, "-s", serial, "get-state"], timeout=4.0)
    return rc == 0 and "device" in out


def set_amlogic_osd_video_mode(serial: str, enable: bool) -> tuple[bool, str]:
    """
    Switches Amlogic OMX hardware video decoder between:
    - enable=True (`media.omx.display_mode=0`): OSD / SurfaceFlinger `ionvideo` mode so
      hardware-decoded YouTube & IPTV videos render live inside Scrcpy & Screenshots
      instead of blank black `/dev/amvideo` punch-hole.
    - enable=False (`media.omx.display_mode=1`): Factory `/dev/amvideo` hardware plane.
    Requires Magisk root on Amlogic STBs (non-destructive, zero /system edits, reversible).
    """
    adb = get_adb_bin()
    if not adb or not serial:
        return False, "ADB tidak tersedia atau STB belum tersambung."
    if enable:
        inner = (
            "setprop media.omx.display_mode 0; "
            "setprop media.omx.osd_maxwidth 1920; "
            "setprop media.omx.osd_maxheight 1088; "
            "setprop vendor.omx.osd_maxwidth 1920; "
            "setprop vendor.omx.osd_maxheight 1088; "
            "echo VDM=$(getprop media.omx.display_mode)"
        )
        want = "VDM=0"
        ok_msg = "Mode Live Video Amlogic (OSD/ionvideo) aktif — YouTube & IPTV tampil live di Scrcpy."
    else:
        inner = "setprop media.omx.display_mode 1; echo VDM=$(getprop media.omx.display_mode)"
        want = "VDM=1"
        ok_msg = "Mode Video Amlogic dikembalikan ke bawaan (/dev/amvideo)."

    rc, out, err = _run([adb, "-s", serial, "shell", _su_cmd(inner)], timeout=8.0)
    if rc == 0 and want in (out or ""):
        return True, ok_msg
    return False, err or "Gagal mengubah media.omx.display_mode (pastikan STB sudah Root Magisk)."


def reload_app_for_live_video(serial: str, package: str) -> tuple[bool, str]:
    """
    Activates Amlogic OSD video mode and restarts the active video app cleanly so its
    OMX decoder re-initializes in `ionvideo` mode and immediately shows live video in Scrcpy.
    """
    ok, msg = set_amlogic_osd_video_mode(serial, True)
    if not ok:
        return False, msg
    pkg = (package or "").strip()
    if not pkg or "launcher" in pkg.lower() or "systemui" in pkg.lower():
        return True, msg
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    _run([adb, "-s", serial, "shell", "am", "force-stop", pkg], timeout=6.0)
    time.sleep(0.45)
    ok_l, msg_l = launch_app(serial, pkg)
    if not ok_l:
        return False, f"Mode Live Video aktif, namun gagal membuka ulang {pkg}: {msg_l}"
    fname, _ = friendly_app_info(pkg)
    return True, f"Anti-Blank aktif & {fname} dimuat ulang — video kini tampil live di Scrcpy!"


def extract_scrcpy_window_title(cmd: list[str]) -> str:
    """Extracts the `--window-title` argument value from a built Scrcpy command."""
    for i, arg in enumerate(cmd):
        if arg == "--window-title" and i + 1 < len(cmd):
            return cmd[i + 1]
        if arg.startswith("--window-title="):
            return arg.split("=", 1)[1]
    return ""


def _win32_window_exists(title: str, pid: int = 0) -> bool:
    """Checks on Windows whether a top-level Scrcpy window (by title or PID) is already visible."""
    if not IS_WINDOWS or (not title and not pid):
        return False
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        if title:
            hwnd = user32.FindWindowW(None, title)
            if hwnd and user32.IsWindowVisible(hwnd):
                return True
        if pid > 0:
            found = [False]

            @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
            def _enum_cb(hwnd, _lparam):
                if user32.IsWindowVisible(hwnd):
                    wpid = wintypes.DWORD(0)
                    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(wpid))
                    if wpid.value == pid:
                        found[0] = True
                        return False
                return True

            user32.EnumWindows(_enum_cb, 0)
            if found[0]:
                return True
    except Exception:
        pass
    return False


def start_scrcpy_monitored(
    cmd: list[str],
    *,
    on_proc: Optional[Callable[[subprocess.Popen], None]] = None,
    on_stage: Optional[Callable[[str, str], None]] = None,
    on_window_ready: Optional[Callable[[], None]] = None,
    cancel_event: Optional[threading.Event] = None,
) -> tuple[int, str]:
    """
    Spawns `scrcpy` and monitors its real-time startup stages until the SDL video window
    actually appears (Linux: line-buffered via `pty.openpty()` watching `INFO: Texture...`;
    Windows: stdout stream + Win32 `FindWindowW`/PID `EnumWindows` polling).
    Returns `(returncode, combined_output_text)` once `scrcpy` exits.
    """
    win_title = extract_scrcpy_window_title(cmd)
    ready_fired = False
    stage_idx = 0
    server_seen_ts: Optional[float] = None
    renderer_seen_ts: Optional[float] = None
    start_ts = time.monotonic()
    collected: list[str] = []

    def _emit_stage(idx: int, title: str, detail: str) -> None:
        nonlocal stage_idx
        if idx > stage_idx and on_stage and not ready_fired:
            stage_idx = idx
            try:
                on_stage(title, detail)
            except Exception:
                pass

    def _fire_ready() -> None:
        nonlocal ready_fired
        if not ready_fired:
            ready_fired = True
            if on_window_ready:
                try:
                    on_window_ready()
                except Exception:
                    pass

    def _inspect_line(line: str) -> None:
        nonlocal server_seen_ts, renderer_seen_ts
        clean = line.strip()
        if not clean:
            return
        collected.append(clean)
        if len(collected) > 200:
            del collected[:50]
        low = clean.lower()
        if re.search(r"info:\s*(?:initial\s+)?texture\b", low) or "info: recording started" in low:
            _fire_ready()
        elif "info: renderer:" in low or "info: video decoding:" in low:
            if renderer_seen_ts is None:
                renderer_seen_ts = time.monotonic()
            _emit_stage(4, "Menyiapkan jendela tampilan...", "Menunggu frame video pertama dari STB")
        elif "[server] info: device:" in low:
            if server_seen_ts is None:
                server_seen_ts = time.monotonic()
            _emit_stage(3, "Menyalakan encoder video STB...", "Menunggu frame pertama dari layar TV STB")
        elif "file pushed" in low or "scrcpy-server" in low:
            _emit_stage(2, "Server Scrcpy terpasang di STB...", "Menjalankan server & membuka saluran video")
        elif "adb device found" in low:
            _emit_stage(1, "Perangkat STB ditemukan...", "Mengirim server Scrcpy ke STB")

    def _check_ready_timeouts() -> None:
        if ready_fired:
            return
        now = time.monotonic()
        if (
            (renderer_seen_ts is not None and now - renderer_seen_ts >= 2.5)
            or (server_seen_ts is not None and now - server_seen_ts >= 16.0)
            or (now - start_ts >= 25.0)
        ):
            _fire_ready()

    master_fd: Optional[int] = None
    slave_fd: Optional[int] = None
    use_pty = False
    if not IS_WINDOWS:
        try:
            import pty

            master_fd, slave_fd = pty.openpty()
            use_pty = True
        except Exception:
            master_fd = None
            slave_fd = None
            use_pty = False

    try:
        if use_pty and slave_fd is not None:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=slave_fd,
                stderr=slave_fd,
                close_fds=True,
            )
            os.close(slave_fd)
            slave_fd = None
        else:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                **subprocess_hidden_kwargs(),
            )
    except Exception:
        if slave_fd is not None:
            try:
                os.close(slave_fd)
            except OSError:
                pass
        if master_fd is not None:
            try:
                os.close(master_fd)
            except OSError:
                pass
        raise

    if on_proc:
        try:
            on_proc(proc)
        except Exception:
            pass

    cancel_sent_ts: Optional[float] = None

    def _handle_cancel() -> bool:
        nonlocal cancel_sent_ts
        if cancel_event is None or not cancel_event.is_set():
            return False
        if proc.poll() is not None:
            return True
        now = time.monotonic()
        if cancel_sent_ts is None:
            cancel_sent_ts = now
            try:
                proc.terminate()
            except Exception:
                pass
        elif now - cancel_sent_ts >= 2.5:
            try:
                proc.kill()
            except Exception:
                pass
            return True
        return False

    if use_pty and master_fd is not None:
        buf = b""
        try:
            while True:
                if _handle_cancel():
                    break
                r, _, _ = select.select([master_fd], [], [], 0.15)
                if r:
                    try:
                        chunk = os.read(master_fd, 4096)
                    except OSError:
                        # Linux PTY returns EIO once slave side closes (EOF)
                        break
                    if chunk:
                        buf += chunk
                        while b"\n" in buf:
                            raw_ln, buf = buf.split(b"\n", 1)
                            _inspect_line(raw_ln.decode("utf-8", errors="replace"))
                    else:
                        break
                else:
                    if proc.poll() is None:
                        _check_ready_timeouts()
                    else:
                        break
            if buf:
                _inspect_line(buf.decode("utf-8", errors="replace"))
        finally:
            try:
                os.close(master_fd)
            except OSError:
                pass
        try:
            rc = proc.wait(timeout=3.0 if (cancel_event and cancel_event.is_set()) else None)
        except subprocess.TimeoutExpired:
            try:
                proc.kill()
            except Exception:
                pass
            rc = proc.wait(timeout=2.0)
        return rc, "\n".join(collected)

    # Pipe-based path (Windows + Linux non-PTY fallback)
    def _pipe_reader() -> None:
        assert proc.stdout is not None
        try:
            for ln in iter(proc.stdout.readline, ""):
                _inspect_line(ln)
        except Exception:
            pass

    rt = threading.Thread(target=_pipe_reader, daemon=True)
    rt.start()

    while proc.poll() is None:
        if _handle_cancel():
            break
        if not ready_fired:
            if IS_WINDOWS and _win32_window_exists(win_title, proc.pid):
                _fire_ready()
            else:
                _check_ready_timeouts()
        time.sleep(0.15)

    try:
        rc = proc.wait(timeout=3.0 if (cancel_event and cancel_event.is_set()) else None)
    except subprocess.TimeoutExpired:
        try:
            proc.kill()
        except Exception:
            pass
        rc = proc.wait(timeout=2.0)
    rt.join(timeout=1.5)
    return rc, "\n".join(collected)


def build_scrcpy_command(
    cfg: AppConfig,
    serial: str,
    device_name: str,
    status: Optional[StbStatus] = None,
    record_path: Optional[str] = None,
    force_safe_vp8: bool = False,
) -> list[str]:
    scrcpy = get_scrcpy_bin()
    if not scrcpy:
        raise RuntimeError("scrcpy belum terpasang. Jalankan ./install.sh untuk memasang dependensi.")

    plan = resolve_scrcpy_plan(cfg, status, force_safe_vp8=force_safe_vp8)

    cmd = [
        scrcpy,
        "-s", serial,
        "--window-title", f"RIF STB Control — {device_name} [{plan.mode_label}]",
        "--video-bit-rate", plan.bitrate,
        "--max-fps", plan.max_fps,
        f"--video-buffer={plan.video_buffer_ms}",
    ]

    if plan.no_clipboard_autosync:
        cmd.append("--no-clipboard-autosync")

    if plan.codec == "vp8":
        cmd += [
            "--video-codec=vp8",
            "--video-encoder=OMX.google.vp8.encoder",
            f"--video-codec-options=i-frame-interval={plan.iframe_interval}",
        ]
    elif plan.codec == "h264_amlogic":
        # Hardware Amlogic H.264: NEVER pass profile=1 (triggers Error 0x80001001 on B860H Android 9)
        cmd += ["--video-codec=h264", "--video-encoder=OMX.amlogic.video.encoder.avc"]
    elif plan.codec == "h264_sw":
        cmd += [
            "--video-codec=h264",
            "--video-encoder=OMX.google.h264.encoder",
            f"--video-codec-options=i-frame-interval={plan.iframe_interval}",
        ]
    elif plan.codec == "h265":
        cmd += ["--video-codec=h265", f"--video-codec-options=i-frame-interval={plan.iframe_interval}"]
    else:
        cmd += ["--video-codec=h264", f"--video-codec-options=i-frame-interval={plan.iframe_interval}"]

    if plan.max_size and plan.max_size != "0":
        cmd += ["--max-size", plan.max_size]

    # Adaptive audio: ONLY enabled if STB runs Android 11+ (SDK >= 30)
    sdk = status.sdk_int if status else 0
    if not (cfg.scrcpy_audio and sdk >= 30):
        cmd.append("--no-audio")

    if cfg.scrcpy_fullscreen:
        cmd.append("--fullscreen")
    if cfg.scrcpy_stay_awake:
        cmd.append("--stay-awake")
    if record_path:
        cmd += ["--record", record_path]
    return cmd


def build_scrcpy_app_command(
    cfg: AppConfig,
    serial: str,
    app_name: str,
    package: str,
    status: Optional[StbStatus] = None,
    virtual_display: bool = True,
) -> list[str]:
    """
    Builds a Scrcpy command to open a specific app.
    - On Android 10+ (SDK >= 29) with virtual_display=True: uses `--new-display=960x540/160 --start-app=<pkg>`
      so ONLY that app opens in an isolated PC window WITHOUT disturbing the TV viewer!
    - With virtual_display=False (Android 9 fallback): mirrors main display cleanly after launching app on TV.
    """
    scrcpy = get_scrcpy_bin()
    if not scrcpy:
        raise RuntimeError("scrcpy belum terpasang. Jalankan ./install.sh untuk memasang dependensi.")

    plan = resolve_scrcpy_plan(cfg, status)
    mode_tag = "Mandiri" if virtual_display else "TV"
    cmd = [
        scrcpy,
        "-s", serial,
        "--window-title", f"{app_name} ({mode_tag}) — RIF STB Control",
        "--video-bit-rate", plan.bitrate,
        "--max-fps", plan.max_fps,
        f"--video-buffer={plan.video_buffer_ms}",
    ]
    if plan.no_clipboard_autosync:
        cmd.append("--no-clipboard-autosync")

    if virtual_display:
        cmd += ["--new-display=960x540/160", f"--start-app={package}"]

    if plan.codec == "vp8":
        cmd += [
            "--video-codec=vp8",
            "--video-encoder=OMX.google.vp8.encoder",
            f"--video-codec-options=i-frame-interval={plan.iframe_interval}",
        ]
    elif plan.codec == "h264_amlogic":
        cmd += ["--video-codec=h264", "--video-encoder=OMX.amlogic.video.encoder.avc"]
    elif plan.codec == "h264_sw":
        cmd += [
            "--video-codec=h264",
            "--video-encoder=OMX.google.h264.encoder",
            f"--video-codec-options=i-frame-interval={plan.iframe_interval}",
        ]
    elif plan.codec == "h265":
        cmd += ["--video-codec=h265", f"--video-codec-options=i-frame-interval={plan.iframe_interval}"]
    else:
        cmd += ["--video-codec=h264", f"--video-codec-options=i-frame-interval={plan.iframe_interval}"]

    if not virtual_display and plan.max_size and plan.max_size != "0":
        cmd += ["--max-size", plan.max_size]

    sdk = status.sdk_int if status else 0
    if not (cfg.scrcpy_audio and sdk >= 30):
        cmd.append("--no-audio")

    if cfg.scrcpy_stay_awake:
        cmd.append("--stay-awake")
    return cmd


def launch_terminal_shell(cfg: AppConfig, serial: str, device_name: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    mode = "root" if cfg.terminal_root else "user"
    title = f"RIF STB Control — {device_name} ({serial})"

    if IS_WINDOWS:
        ps_helper = app_base_dir() / "rif_stb_control" / "scripts" / "stb-shell.ps1"
        if not ps_helper.exists():
            ps_helper = Path(__file__).resolve().parent.parent / "scripts" / "stb-shell.ps1"
        wt = find_binary("wt.exe")
        pwsh = find_binary("pwsh.exe") or find_binary("powershell.exe")
        if not pwsh:
            return False, "PowerShell tidak ditemukan di Windows."
        ps_args = [
            pwsh,
            "-NoProfile",
            "-ExecutionPolicy", "Bypass",
            "-File", str(ps_helper),
            "-Serial", serial,
            "-Mode", mode,
            "-DeviceName", device_name,
            "-AdbBin", adb,
        ]
        try:
            if wt:
                subprocess.Popen([wt, "--title", title, *ps_args])
                return True, f"Windows Terminal dibuka ke {device_name} ({serial})."
            flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
            subprocess.Popen(ps_args, creationflags=flags)
            return True, f"PowerShell dibuka ke {device_name} ({serial})."
        except Exception as exc:
            return False, f"Gagal membuka terminal Windows: {exc}"

    helper = Path(__file__).resolve().parent.parent / "scripts" / "stb-shell.sh"
    if not helper.exists():
        return False, f"Script terminal hilang: {helper}"

    term_name, term_path = detect_terminal_emulator(cfg.terminal_app)
    if not term_path:
        return False, "Tidak ditemukan emulator terminal (kitty / alacritty / konsole / gnome-terminal / xterm)."

    script_args = ["bash", str(helper), serial, mode, device_name, adb]

    if term_name == "kitty":
        cmd = [
            term_path,
            "--title", title,
            "-o", "background=#0b1019",
            "-o", "foreground=#e2e8f0",
            "-o", "window_padding_width=12",
            *script_args,
        ]
    elif term_name == "alacritty":
        cmd = [term_path, "-T", title, "-e", *script_args]
    elif term_name == "gnome-terminal":
        cmd = [term_path, "--title", title, "--", *script_args]
    elif term_name == "konsole":
        cmd = [term_path, "-p", f"tabtitle={title}", "-e", *script_args]
    elif term_name == "xfce4-terminal":
        cmd = [term_path, "--title", title, "-e", " ".join(shlex.quote(a) for a in script_args)]
    elif term_name == "wezterm":
        cmd = [term_path, "start", "--", *script_args]
    else:
        cmd = [term_path, "-e", *script_args]

    try:
        subprocess.Popen(cmd, start_new_session=True)
        return True, f"Terminal ({term_name}) dibuka ke {device_name} ({serial})."
    except Exception as exc:
        return False, f"Gagal membuka terminal: {exc}"


# ------------------------------------------------------------------
# Installed Apps Manager (Third-Party vs System + Versions)
# ------------------------------------------------------------------
def list_installed_apps(serial: str) -> list[InstalledApp]:
    adb = get_adb_bin()
    if not adb:
        return []
    rc3, out3, _ = _run([adb, "-s", serial, "shell", "pm list packages -f -3"], timeout=10.0)
    rc_s, out_s, _ = _run([adb, "-s", serial, "shell", "pm list packages -s"], timeout=10.0)

    user_pkgs: set[str] = set()
    apk_paths: dict[str, str] = {}
    if rc3 == 0:
        for ln in out3.splitlines():
            ln = ln.strip()
            if ln.startswith("package:") and "=" in ln:
                body = ln[len("package:") :]
                apk_p, pkg = body.rsplit("=", 1)
                pkg = pkg.strip()
                user_pkgs.add(pkg)
                apk_paths[pkg] = apk_p.strip()
            elif ln.startswith("package:"):
                user_pkgs.add(ln[len("package:") :].strip())

    sys_pkgs = {ln.replace("package:", "").strip() for ln in out_s.splitlines() if ln.startswith("package:")} if rc_s == 0 else set()

    # Fast single-pass version map via dumpsys package
    rc_v, out_v, _ = _run(
        [adb, "-s", serial, "shell", "dumpsys package packages 2>/dev/null | grep -E 'Package \\[|versionName='"],
        timeout=14.0,
    )
    versions: dict[str, str] = {}
    if rc_v == 0:
        cur_pkg = ""
        for ln in out_v.splitlines():
            m_p = re.search(r"Package \[([^\]]+)\]", ln)
            if m_p:
                cur_pkg = m_p.group(1)
            elif cur_pkg and "versionName=" in ln and cur_pkg not in versions:
                versions[cur_pkg] = ln.split("versionName=", 1)[1].strip()

    apps: list[InstalledApp] = []
    for pkg in sorted(user_pkgs | sys_pkgs):
        is_sys = pkg in sys_pkgs and pkg not in user_pkgs
        fname, _ = friendly_app_info(pkg)
        apps.append(
            InstalledApp(
                package=pkg,
                name=fname,
                version=versions.get(pkg, "-"),
                is_system=is_sys,
                apk_path=apk_paths.get(pkg, ""),
            )
        )
    apps.sort(key=lambda a: (a.is_system, a.name.lower()))
    return apps


def launch_app(serial: str, package: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run(
        [adb, "-s", serial, "shell", f"monkey -p {shlex.quote(package)} -c android.intent.category.LEANBACK_LAUNCHER 1 || monkey -p {shlex.quote(package)} -c android.intent.category.LAUNCHER 1"],
        timeout=10.0,
    )
    return (rc == 0, f"Membuka {package}" if rc == 0 else (err or f"Gagal membuka {package}"))


def force_stop_app(serial: str, package: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", f"am force-stop {shlex.quote(package)}"], timeout=8.0)
    return (rc == 0, f"{package} dihentikan." if rc == 0 else (err or "Gagal menghentikan aplikasi"))


def _su_cmd(inner: str) -> str:
    """Safely wraps an inner shell command for `su -c` (handles spaces, quotes & special chars in filenames)."""
    return f"su -c {shlex.quote(inner)}"


def clear_app_cache(serial: str, package: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    q = shlex.quote(package)
    inner = f"rm -rf /data/data/{q}/cache/* /data/data/{q}/code_cache/* /sdcard/Android/data/{q}/cache/*"
    cmd = f"{_su_cmd(inner)} 2>/dev/null || rm -rf /sdcard/Android/data/{q}/cache/*"
    rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0, f"Cache {package} dibersihkan." if rc == 0 else (err or "Gagal hapus cache"))


def uninstall_app(serial: str, package: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, out, err = _run([adb, "-s", serial, "uninstall", package], timeout=25.0)
    if rc == 0 and "Success" in out:
        return True, f"Aplikasi {package} berhasil dihapus dari STB."
    # Fallback via root pm uninstall
    rc2, out2, err2 = _run([adb, "-s", serial, "shell", _su_cmd(f"pm uninstall {shlex.quote(package)}")], timeout=25.0)
    if rc2 == 0 and "Success" in out2:
        return True, f"Aplikasi {package} berhasil dihapus (root)."
    return False, (err or out or err2 or out2 or "Gagal menghapus aplikasi.")


# ------------------------------------------------------------------
# Adaptive Silent APK Installer (Root pm install + Non-Root fallback)
# ------------------------------------------------------------------
def install_apk_silent_streaming(
    serial: str,
    apk_path: str,
    is_rooted: bool = True,
    on_progress: Optional[Callable[[float, str], None]] = None,
) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    p = Path(apk_path)
    if not p.exists():
        return False, f"File tidak ditemukan: {apk_path}"

    def emit(frac: float, msg: str) -> None:
        if on_progress:
            on_progress(frac, msg)

    if not is_rooted:
        emit(0.15, f"Menginstall {p.name} via ADB (mode non-root)...")
        rc, out, err = _run([adb, "-s", serial, "install", "-r", "-g", str(p)], timeout=180.0)
        if rc == 0 and "Success" in out:
            emit(1.0, f"{p.name} berhasil diinstall!")
            return True, f"{p.name} berhasil diinstall/diperbarui di STB."
        return False, (err or out or "Install APK gagal (non-root).")

    remote_tmp = "/data/local/tmp/_rif_install.apk"
    _run([adb, "-s", serial, "shell", f"su -c 'rm -f {remote_tmp}' 2>/dev/null || rm -f {remote_tmp}"], timeout=6.0)
    emit(0.05, f"Mengunggah {p.name} ke STB...")

    # Stream adb push progress
    try:
        proc = subprocess.Popen(
            [adb, "-s", serial, "push", str(p), remote_tmp],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **subprocess_hidden_kwargs(),
        )
        assert proc.stdout is not None
        buf = ""
        while True:
            ch = proc.stdout.read(1)
            if not ch and proc.poll() is not None:
                break
            if ch in ("\r", "\n"):
                m = re.search(r"\[\s*(\d+)%\]", buf)
                if m:
                    pct = int(m.group(1))
                    emit(0.05 + 0.65 * (pct / 100.0), f"Mengunggah {p.name}... ({pct}%)")
                buf = ""
            else:
                buf += ch
        rc_push = proc.wait(timeout=180)
    except Exception as exc:
        return False, f"Gagal mengunggah APK: {exc}"

    if rc_push != 0:
        return False, "Gagal mengunggah file APK ke STB."

    emit(0.76, "Menanam aplikasi secara otomatis via Root (pm install -r -d -g)...")
    rc, out, err = _run(
        [adb, "-s", serial, "shell", f"su -c 'pm install -r -d -g {remote_tmp} && rm -f {remote_tmp}'"],
        timeout=180.0,
    )
    if rc == 0 and "Success" in out:
        emit(1.0, f"{p.name} berhasil tertanam tanpa klik di TV!")
        return True, f"{p.name} berhasil diinstall/diperbarui otomatis via Root."

    # Clean up temp file on error
    _run([adb, "-s", serial, "shell", f"rm -f {remote_tmp}"], timeout=5.0)
    return False, (out or err or "Gagal menanam APK via pm install.")


# ------------------------------------------------------------------
# Remote Control, Screenshot, Files & System Tools
# ------------------------------------------------------------------
def send_keyevent(serial: str, keycode: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", "input", "keyevent", keycode], timeout=5.0)
    return (rc == 0, f"Tombol {keycode} dikirim." if rc == 0 else err)


def send_text(serial: str, text: str, press_enter: bool = False) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    # Properly escape Android shell metacharacters so symbols like &, (), ;, $ never break `input text`
    escaped = re.sub(r"([\\&;|<>()$`\"'*?~#])", r"\\\1", text).replace(" ", "%s")
    rc, _, err = _run([adb, "-s", serial, "shell", f"input text {shlex.quote(escaped)}"], timeout=6.0)
    if rc == 0 and press_enter:
        _run([adb, "-s", serial, "shell", "input", "keyevent", "KEYCODE_ENTER"], timeout=5.0)
    return (rc == 0, "Teks dikirim ke TV." if rc == 0 else err)


def open_url_on_tv(serial: str, url: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    if not re.match(r"^https?://", url, re.I):
        url = "https://" + url
    rc, _, err = _run(
        [adb, "-s", serial, "shell", f"am start -a android.intent.action.VIEW -d {shlex.quote(url)}"],
        timeout=8.0,
    )
    return (rc == 0, f"Membuka link di TV: {url}" if rc == 0 else err)


def open_android_settings(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", "am", "start", "-a", "android.settings.SETTINGS"], timeout=8.0)
    return (rc == 0, "Membuka Setelan Android TV." if rc == 0 else err)


def take_screenshot(serial: str, device_slug: str = "stb") -> tuple[bool, str, bool]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan.", False
    out_dir = Path.home() / "Pictures" / "RIF-STB-Control"
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_slug = re.sub(r"[^a-zA-Z0-9_-]+", "-", device_slug).strip("-") or "stb"
    out_file = out_dir / f"{safe_slug}-{datetime.now().strftime('%Y%m%d-%H%M%S')}.png"
    try:
        proc = subprocess.run(
            [adb, "-s", serial, "exec-out", "screencap", "-p"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            **subprocess_hidden_kwargs(),
        )
        if proc.returncode != 0 or len(proc.stdout) < 128:
            return False, proc.stderr.decode(errors="ignore") or "Gagal mengambil screenshot.", False
        out_file.write_bytes(proc.stdout)
        # Heuristic: pure black 1080p PNG is very tiny (~7-18 KB)
        is_black = len(proc.stdout) < 20000
        return True, str(out_file), is_black
    except Exception as exc:
        return False, str(exc), False


def _human_bytes(n: int) -> str:
    if n < 0:
        return "—"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


def _classify_file_kind(name: str, is_dir: bool) -> str:
    if is_dir:
        return "dir"
    low = name.lower()
    if low.endswith(".apk"):
        return "apk"
    if low.endswith((".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")):
        return "image"
    if low.endswith((".mp4", ".mkv", ".avi", ".mov", ".ts", ".m3u8", ".webm")):
        return "video"
    if low.endswith((".mp3", ".aac", ".flac", ".wav", ".ogg", ".m4a")):
        return "audio"
    if low.endswith((".txt", ".log", ".json", ".xml", ".conf", ".sh", ".m3u", ".ini", ".html")):
        return "text"
    return "file"


def list_remote_dir(serial: str, directory: str) -> list[RemoteFileEntry]:
    """Fast remote directory listing: avoids `su -c` overhead on /sdcard & /storage, uses `su -c` only when needed."""
    adb = get_adb_bin()
    if not adb:
        return []
    clean_dir = (directory or "/sdcard").strip() or "/sdcard"
    ls_target = clean_dir.rstrip("/") + "/"
    inner_ls = f"ls -la {shlex.quote(ls_target)}"
    needs_root = clean_dir.startswith(("/data/adb", "/data/data", "/data/misc", "/cache", "/root"))
    if needs_root:
        cmd = f"{_su_cmd(inner_ls)} 2>/dev/null || {inner_ls}"
    else:
        cmd = f"{inner_ls} 2>/dev/null || {_su_cmd(inner_ls)} 2>/dev/null"
    rc, out, _ = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    if rc != 0 and not out:
        return []
    entries: list[RemoteFileEntry] = []
    for line in out.splitlines():
        parts = line.split()
        if len(parts) < 7 or line.startswith("total"):
            continue
        perms = parts[0]
        if perms[0] not in ("d", "-", "l"):
            continue
        # Handle both toybox/busybox `ls -la` formats (with or without link count / date format variations)
        # Standard Android toybox: drwxrwx--x 2 root sdcard_rw 4096 2026-12-28 14:00 Download
        date_idx = -1
        for idx in range(3, min(len(parts) - 1, 8)):
            if re.match(r"^\d{4}-\d{2}-\d{2}$", parts[idx]):
                date_idx = idx
                break
        if date_idx >= 4 and date_idx + 2 < len(parts):
            raw_size = parts[date_idx - 1]
            mod_str = f"{parts[date_idx]} {parts[date_idx + 1]}"
            name = " ".join(parts[date_idx + 2 :])
        elif len(parts) >= 8:
            raw_size = parts[4]
            mod_str = f"{parts[5]} {parts[6]}"
            name = " ".join(parts[7:])
        else:
            continue
        if " -> " in name:
            name = name.split(" -> ", 1)[0]
        if name in (".", "..") or not name:
            continue
        is_dir = perms[0] == "d"
        sz_bytes = int(raw_size) if raw_size.isdigit() else 0
        size_lbl = "Folder" if is_dir else (_human_bytes(sz_bytes) if raw_size.isdigit() else raw_size)
        base = clean_dir.rstrip("/")
        full = f"{base}/{name}" if base else f"/{name}"
        entries.append(
            RemoteFileEntry(
                name=name,
                full_path=full,
                is_dir=is_dir,
                size=size_lbl,
                size_bytes=sz_bytes,
                modified=mod_str,
                kind=_classify_file_kind(name, is_dir),
            )
        )
    entries.sort(key=lambda e: (not e.is_dir, e.name.lower()))
    return entries


def push_file(serial: str, local_path: str, remote_dir: str = "/sdcard/Download") -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    p = Path(local_path)
    dest = f"{remote_dir.rstrip('/')}/{p.name}"
    rc, out, err = _run([adb, "-s", serial, "push", str(p), dest], timeout=180.0)
    if rc == 0:
        return True, f"Terkirim ke {dest}"
    # Fallback for root-owned folders (e.g. /data/adb/*)
    if "permission denied" in (err + out).lower():
        tmp_r = f"/data/local/tmp/_rif_push_{int(time.time())}"
        _run([adb, "-s", serial, "shell", f"su -c 'rm -f {tmp_r}' 2>/dev/null || rm -f {tmp_r}"], timeout=6.0)
        rc1, _, err1 = _run([adb, "-s", serial, "push", str(p), tmp_r], timeout=180.0)
        if rc1 == 0:
            q_dst = shlex.quote(dest)
            rc2, _, err2 = _run([adb, "-s", serial, "shell", _su_cmd(f"mv {tmp_r} {q_dst} && chmod 644 {q_dst}")], timeout=12.0)
            if rc2 == 0:
                return True, f"Terkirim ke {dest} (via root)"
            return False, err2 or "Gagal memindahkan file ke folder root."
        return False, err1 or "Gagal mengirim file."
    return False, err or out or "Gagal mengirim file"


def pull_file(serial: str, remote_path: str, local_dest: str = "") -> tuple[bool, str]:
    """Downloads a file from STB to PC (supports custom Save As path and automatic root staging for /data/*)."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    if local_dest:
        dest = Path(local_dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
    else:
        dl_dir = Path.home() / "Downloads" / "RIF-STB-Control"
        dl_dir.mkdir(parents=True, exist_ok=True)
        dest = dl_dir / Path(remote_path).name

    rc, out, err = _run([adb, "-s", serial, "pull", remote_path, str(dest)], timeout=180.0)
    if rc == 0 and dest.exists():
        return True, f"Diunduh ke {dest}"

    # Automatic root staging fallback when pulling from /data/adb/* or restricted paths
    tmp_r = f"/data/local/tmp/_rif_pull_{int(time.time())}"
    q_src = shlex.quote(remote_path)
    rc_cp, _, _ = _run(
        [adb, "-s", serial, "shell", _su_cmd(f"cp -f {q_src} {tmp_r} && chmod 644 {tmp_r}")],
        timeout=15.0,
    )
    if rc_cp == 0:
        try:
            rc2, out2, err2 = _run([adb, "-s", serial, "pull", tmp_r, str(dest)], timeout=180.0)
            if rc2 == 0 and dest.exists():
                return True, f"Diunduh ke {dest}"
            return False, err2 or out2 or "Gagal mengunduh file."
        finally:
            _run([adb, "-s", serial, "shell", f"su -c 'rm -f {tmp_r}' 2>/dev/null || rm -f {tmp_r}"], timeout=6.0)

    return False, err or out or "Gagal mengunduh file"


def mkdir_remote(serial: str, dir_path: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    inner = f"mkdir -p {shlex.quote(dir_path)}"
    rc, _, err = _run([adb, "-s", serial, "shell", f"{inner} 2>/dev/null || {_su_cmd(inner)}"], timeout=10.0)
    return (rc == 0, f"Folder dibuat: {dir_path}" if rc == 0 else (err or "Gagal membuat folder"))


def rename_remote(serial: str, old_path: str, new_path: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    inner = f"mv {shlex.quote(old_path)} {shlex.quote(new_path)}"
    rc, _, err = _run([adb, "-s", serial, "shell", f"{inner} 2>/dev/null || {_su_cmd(inner)}"], timeout=10.0)
    return (rc == 0, f"Nama diubah ke {Path(new_path).name}" if rc == 0 else (err or "Gagal mengubah nama"))


def install_remote_apk(serial: str, remote_apk_path: str) -> tuple[bool, str]:
    """Installs an APK already stored on the STB (silent via root pm install, or standard fallback)."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    q = shlex.quote(remote_apk_path)
    rc, out, err = _run(
        [adb, "-s", serial, "shell", f"{_su_cmd(f'pm install -r -d -g {q}')} 2>/dev/null || pm install -r {q}"],
        timeout=120.0,
    )
    ok = rc == 0 and ("success" in (out + err).lower())
    return (ok, f"Berhasil memasang {Path(remote_apk_path).name}" if ok else (err or out or "Gagal memasang APK"))


def delete_remote_file(serial: str, remote_path: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    inner = f"rm -rf {shlex.quote(remote_path)}"
    rc, _, err = _run([adb, "-s", serial, "shell", f"{_su_cmd(inner)} 2>/dev/null || {inner}"], timeout=12.0)
    return (rc == 0, f"Dihapus: {remote_path}" if rc == 0 else (err or "Gagal menghapus file"))


def clear_ram_cache(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cmd = "am kill-all 2>/dev/null; su -c 'sync && echo 3 > /proc/sys/vm/drop_caches' 2>/dev/null || true"
    rc, _, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0, "RAM & cache kernel dibersihkan." if rc == 0 else err)


def trim_all_caches(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", "pm trim-caches 512M"], timeout=15.0)
    return (rc == 0, "Cache semua aplikasi dipangkas." if rc == 0 else (err or "Gagal memangkas cache"))


def restart_tailscale_on_stb(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    # Upgrade legacy v6/v7 tailscale.sh (which had a `while true; sleep 15` loop) to modern zero-loop boot script
    upgraded_note = ""
    rc_chk, out_chk, _ = _run(
        [adb, "-s", serial, "shell", "su -c 'grep -q \"while true\" /data/adb/service.d/tailscale.sh 2>/dev/null && echo LEGACY || echo OK'"],
        timeout=6.0,
    )
    if rc_chk == 0 and "LEGACY" in (out_chk or ""):
        try:
            from .provisioner import _build_boot_script

            rc_tun, out_tun, _ = _run(
                [adb, "-s", serial, "shell", "su -c '[ -c /dev/net/tun ] || [ -c /dev/tun ] && echo 1 || echo 0'"],
                timeout=5.0,
            )
            use_tun = rc_tun == 0 and "1" in (out_tun or "")
            new_script = _build_boot_script(has_tun=use_tun)
            with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
                tf.write(new_script)
                local_sh = tf.name
            try:
                rc_p, _, _ = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_ts_upgrade.sh"], timeout=10.0)
                if rc_p == 0:
                    rc_mv, out_mv, _ = _run(
                        [
                            adb, "-s", serial, "shell",
                            "su -c 'mv /data/local/tmp/_rif_ts_upgrade.sh /data/adb/service.d/tailscale.sh && "
                            "chmod 755 /data/adb/service.d/tailscale.sh && echo UPGRADED'",
                        ],
                        timeout=8.0,
                    )
                    if rc_mv == 0 and "UPGRADED" in (out_mv or ""):
                        upgraded_note = " (skrip boot lama otomatis di-upgrade ke versi 0-loop!)"
            finally:
                Path(local_sh).unlink(missing_ok=True)
        except Exception:
            pass

    # Detach the restart fully via nohup with a 1s delay so:
    # 1. `echo RESTARTED` returns cleanly BEFORE tailscaled restarts (safe over remote Tailscale ADB!)
    # 2. `[5]240.*fwmark` + PPID check kills any legacy v6/v7 loops without ever matching/killing its own shell!
    restart_worker = (
        "sleep 1; "
        "pkill -f \"[5]240.*fwmark\" 2>/dev/null || true; "
        "for _tp in $(pidof tailscaled 2>/dev/null); do "
        "  _pp=$(awk '/^PPid:/{print $2}' \"/proc/$_tp/status\" 2>/dev/null); "
        "  if [ -n \"$_pp\" ] && [ \"$_pp\" != \"1\" ] && [ \"$_pp\" != \"$$\" ]; then "
        "    tr '\\0' ' ' < \"/proc/$_pp/cmdline\" 2>/dev/null | grep -q 'while true' && kill \"$_pp\" 2>/dev/null || true; "
        "  fi; "
        "done; "
        "sh /data/adb/service.d/tailscale.sh"
    )
    inner = (
        "if [ -x /data/adb/service.d/tailscale.sh ]; then "
        f"nohup sh -c {shlex.quote(restart_worker)} </dev/null >/dev/null 2>&1 & "
        "echo RESTARTED; "
        "else echo NOT_FOUND; fi"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", _su_cmd(inner)], timeout=12.0)
    if "RESTARTED" in (out or ""):
        return True, f"Tailscale daemon di STB sedang di-restart{upgraded_note} (koneksi pulih otomatis dalam ~5 detik)."
    if "NOT_FOUND" in (out or ""):
        return False, "Script Tailscale STB belum terpasang. Gunakan menu 'Setup STB Baru'."
    return False, err or out or "Gagal restart Tailscale."


def get_tailscale_log(serial: str) -> str:
    adb = get_adb_bin()
    if not adb:
        return "ADB tidak ditemukan."
    _, out, err = _run(
        [adb, "-s", serial, "shell", "su -c 'tail -n 80 /data/adb/tailscale/tailscaled.log 2>/dev/null || echo Log Tailscale tidak ditemukan.'"],
        timeout=8.0,
    )
    return out or err or "Log kosong."


def get_magisk_log(serial: str) -> str:
    adb = get_adb_bin()
    if not adb:
        return "ADB tidak ditemukan."
    _, out, err = _run(
        [adb, "-s", serial, "shell", "su -c 'tail -n 80 /cache/magisk.log 2>/dev/null || echo Log Magisk tidak ditemukan.'"],
        timeout=8.0,
    )
    return out or err or "Log kosong."


def get_device_details(serial: str) -> StbDeviceDetails:
    adb = get_adb_bin()
    d = StbDeviceDetails()
    if not adb:
        return d
    script = (
        "echo MODEL=$(getprop ro.product.model);"
        "echo BOARD=$(getprop ro.board.platform)/$(getprop ro.hardware);"
        "echo AVER=$(getprop ro.build.version.release);"
        "echo SDK=$(getprop ro.build.version.sdk);"
        "echo ABI=$(getprop ro.product.cpu.abi);"
        "echo KERNEL=$(uname -r);"
        "echo CPU=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_cur_freq 2>/dev/null)/$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null);"
        "echo RES=$(wm size 2>/dev/null | tail -n 1);"
        "echo LAN=$(ip -4 addr show 2>/dev/null | awk '/inet / && !/127.0.0.1/ && !/100\\./ {sub(/\\/.*/,\"\",$2); print $2; exit}');"
        "echo TSIP=$(su -c '/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock ip -4 2>/dev/null' 2>/dev/null | head -n 1);"
        "echo MAGISK=$(su -v 2>/dev/null || echo Non-Root);"
        "echo TSD=$(su -c 'pidof tailscaled 2>/dev/null' 2>/dev/null)"
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", script], timeout=8.0)
    if rc != 0:
        return d
    kv: dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()
    d.model = kv.get("MODEL") or "—"
    d.board = kv.get("BOARD") or "—"
    d.android_ver = f"Android {kv.get('AVER', '?')}"
    d.sdk = f"SDK {kv.get('SDK', '?')}"
    d.abi = kv.get("ABI") or "—"
    d.kernel = kv.get("KERNEL") or "—"
    c_parts = (kv.get("CPU") or "").split("/")
    if c_parts and c_parts[0].isdigit():
        d.cpu_info = f"{int(c_parts[0]) // 1000} MHz ({c_parts[1] if len(c_parts) > 1 else ''})"
    d.resolution = (kv.get("RES") or "—").replace("Physical size:", "").strip()
    d.lan_ip = kv.get("LAN") or "—"
    d.tailscale_ip = kv.get("TSIP") or "Belum terpasang"
    d.root_info = kv.get("MAGISK") or "Non-Root"
    d.tailscaled_info = f"Aktif (PID {kv['TSD']})" if kv.get("TSD") else "Tidak aktif"
    return d


def reboot_stb(serial: str, recovery: bool = False) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    args = [adb, "-s", serial, "reboot", "recovery"] if recovery else [adb, "-s", serial, "reboot"]
    rc, _, err = _run(args, timeout=10.0)
    label = "Reboot ke Recovery" if recovery else "Reboot STB"
    return (rc == 0, f"Perintah {label} dikirim." if rc == 0 else (err or f"Gagal {label}"))
