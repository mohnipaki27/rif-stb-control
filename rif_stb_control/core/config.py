from __future__ import annotations

import json
import os
import sys
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

if sys.platform == "win32":
    CONFIG_DIR = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "RIF-STB-Control"
    CACHE_DIR = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "RIF-STB-Control" / "cache"
else:
    CONFIG_DIR = Path.home() / ".config" / "rif-stb-control"
    CACHE_DIR = Path.home() / ".cache" / "rif-stb-control"

CONFIG_FILE = CONFIG_DIR / "config.json"
DEVICES_FILE = CONFIG_DIR / "devices.json"


def _atomic_write_text(path: Path, text: str) -> None:
    """Writes text atomically via temp file + os.replace so power loss never corrupts JSON."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{uuid.uuid4().hex[:6]}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


@dataclass
class StbDevice:
    """Represents one managed Android TV / STB device (LAN and/or Tailscale)."""

    id: str = field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str = "STB Baru"
    group: str = "Umum"
    tailscale_ip: str = ""
    lan_ip: str = ""
    adb_port: int = 5555
    connection_mode: str = "auto_ts"  # auto_ts | auto_lan | tailscale | lan
    notes: str = ""
    last_model: str = ""
    last_android: str = ""
    last_sdk: int = 0
    last_abi: str = ""
    last_rooted: bool = False
    is_locked: bool = False
    lock_mode: str = ""  # "" | "sleep" | "banner"
    rental_due_date: str = ""  # Optional YYYY-MM-DD for rental/subscription tracking
    rental_price: int = 0  # Monthly fee in IDR (e.g. 50000)
    rental_cycle_days: int = 30
    customer_phone: str = ""  # Optional WhatsApp / phone note for technician
    last_paid_date: str = ""  # Optional YYYY-MM-DD of last confirmed payment
    exclude_from_billing: bool = False  # True for personal STBs excluded from rental/billing dashboard
    lock_excluded_pkgs: list[str] = field(default_factory=list)

    def preferred_ip(self) -> str:
        if self.connection_mode == "lan":
            return self.lan_ip or self.tailscale_ip
        if self.connection_mode == "tailscale":
            return self.tailscale_ip or self.lan_ip
        if self.connection_mode == "auto_lan":
            return self.lan_ip or self.tailscale_ip
        return self.tailscale_ip or self.lan_ip

    def endpoint_summary(self) -> str:
        parts = []
        if self.tailscale_ip:
            parts.append(f"TS: {self.tailscale_ip}")
        if self.lan_ip:
            parts.append(f"LAN: {self.lan_ip}")
        return " • ".join(parts) if parts else "Belum ada IP"

    @classmethod
    def from_dict(cls, data: dict) -> "StbDevice":
        valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
        if "adb_port" in valid:
            try:
                port = int(valid["adb_port"])
                valid["adb_port"] = port if 1 <= port <= 65535 else 5555
            except (TypeError, ValueError):
                valid["adb_port"] = 5555
        if "rental_price" in valid:
            try:
                valid["rental_price"] = max(0, int(valid["rental_price"]))
            except (TypeError, ValueError):
                valid["rental_price"] = 0
        if "rental_cycle_days" in valid:
            try:
                days = int(valid["rental_cycle_days"])
                valid["rental_cycle_days"] = days if 1 <= days <= 366 else 30
            except (TypeError, ValueError):
                valid["rental_cycle_days"] = 30
        if "lock_excluded_pkgs" in valid and not isinstance(valid["lock_excluded_pkgs"], list):
            valid["lock_excluded_pkgs"] = []
        dev = cls(**valid)
        if not dev.id:
            dev.id = uuid.uuid4().hex[:10]
        return dev


@dataclass
class AppConfig:
    """Global application preferences (zero personal IPs or secrets)."""

    active_device_id: str = ""
    auto_refresh: bool = True  # Smart 20s refresh (auto-pauses when window unfocused -> 0% idle load)
    pause_when_unfocused: bool = True
    refresh_interval: int = 20
    refresh_policy_v71: bool = True

    # Adaptive Scrcpy settings (audio auto-gated on SDK >= 30)
    scrcpy_preset: str = "fast"  # fast (smart adaptive) | relay | ultra | balanced | hd | custom
    scrcpy_codec: str = "auto"  # auto | h264_amlogic | vp8 | h264_sw | h264 | h265
    scrcpy_max_size: str = "512"  # 480 | 512 | 640 | 768 | 1080 | 0
    scrcpy_bitrate: str = "550K"  # 400K | 550K | 1M | 1500K | 2M | 4M | 8M
    scrcpy_max_fps: str = "12"  # 10 | 12 | 15 | 20 | 24 | 30 | 60
    scrcpy_audio: bool = False
    scrcpy_fullscreen: bool = False
    scrcpy_stay_awake: bool = True
    scrcpy_auto_reconnect: bool = True
    scrcpy_amlogic_osd_video: bool = False  # Temporary OSD/ionvideo ONLY while Scrcpy is open (auto-restores cool /dev/amvideo on exit)
    amlogic_thermal_policy_v87: bool = True

    # UI Performance
    hardware_accel: bool = True  # GPU hardware rendering (GTK4 NGL / Qt6 Direct3D11)

    # Terminal settings
    terminal_app: str = "auto"  # auto | kitty | alacritty | konsole | gnome-terminal | xfce4-terminal | xterm
    terminal_root: bool = True

    # Billing & TV Banner Defaults (stored locally, never pushed)
    billing_admin_name: str = "Admin Layanan STB"
    billing_admin_contact: str = ""
    billing_banner_title: str = "LAYANAN STB DITANGGUHKAN"
    billing_banner_message: str = (
        "Masa sewa STB Anda telah jatuh tempo. Silakan lakukan pembayaran agar layanan segera aktif kembali."
    )
    billing_banner_image: str = ""  # Optional local path to QRIS / payment image shown on TV lock banner
    check_updates_on_start: bool = True

    @classmethod
    def load(cls) -> "AppConfig":
        if CONFIG_FILE.exists():
            try:
                data = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
                valid = {k: v for k, v in data.items() if k in cls.__dataclass_fields__}
                cfg = cls(**valid)
                dirty = False
                if cfg.scrcpy_bitrate == "1.5M":
                    cfg.scrcpy_bitrate = "1500K"
                    dirty = True
                if not data.get("refresh_policy_v71", False):
                    cfg.auto_refresh = True
                    cfg.refresh_interval = 20
                    cfg.pause_when_unfocused = True
                    cfg.refresh_policy_v71 = True
                    dirty = True
                if not data.get("amlogic_thermal_policy_v87", False):
                    # Migrate v8.5/v8.6 permanent OSD mode back to cool /dev/amvideo default
                    cfg.scrcpy_amlogic_osd_video = False
                    cfg.amlogic_thermal_policy_v87 = True
                    dirty = True
                if dirty:
                    cfg.save()
                return cfg
            except Exception:
                pass
        cfg = cls()
        cfg.save()
        return cfg

    def save(self) -> None:
        _atomic_write_text(CONFIG_FILE, json.dumps(asdict(self), indent=2))


class FleetStore:
    """Manages persistent multi-STB device inventory (1 to 100+ devices)."""

    def __init__(self, devices: Optional[list[StbDevice]] = None) -> None:
        self.devices: list[StbDevice] = devices or []

    @classmethod
    def load(cls) -> "FleetStore":
        if DEVICES_FILE.exists():
            try:
                raw = json.loads(DEVICES_FILE.read_text(encoding="utf-8"))
                items = raw.get("devices", []) if isinstance(raw, dict) else raw
                devs = [StbDevice.from_dict(d) for d in items if isinstance(d, dict)]
                return cls(devs)
            except Exception:
                pass
        return cls([])

    def save(self) -> None:
        payload = {"version": 1, "devices": [asdict(d) for d in self.devices]}
        _atomic_write_text(DEVICES_FILE, json.dumps(payload, indent=2))

    def get(self, device_id: str) -> Optional[StbDevice]:
        for d in self.devices:
            if d.id == device_id:
                return d
        return None

    def find_by_ip(self, ip: str) -> Optional[StbDevice]:
        ip = ip.strip()
        if not ip:
            return None
        for d in self.devices:
            if d.tailscale_ip == ip or d.lan_ip == ip:
                return d
        return None

    def upsert(self, dev: StbDevice) -> StbDevice:
        for i, existing in enumerate(self.devices):
            if existing.id == dev.id:
                self.devices[i] = dev
                self.save()
                return dev
        self.devices.append(dev)
        self.save()
        return dev

    def remove(self, device_id: str) -> bool:
        before = len(self.devices)
        self.devices = [d for d in self.devices if d.id != device_id]
        if len(self.devices) != before:
            self.save()
            return True
        return False

    def groups(self) -> list[str]:
        g = sorted({d.group.strip() or "Umum" for d in self.devices})
        return g

    def export_json(self, dest_path: Path) -> None:
        payload = {
            "app": "RIF STB Control",
            "format_version": 1,
            "devices": [asdict(d) for d in self.devices],
        }
        _atomic_write_text(dest_path, json.dumps(payload, indent=2))

    def import_json(self, src_path: Path) -> tuple[int, int]:
        """Imports devices from backup JSON, skipping duplicate IPs. Returns (added, skipped)."""
        raw = json.loads(src_path.read_text(encoding="utf-8"))
        items = raw.get("devices", []) if isinstance(raw, dict) else raw
        if not isinstance(items, list):
            raise ValueError("Format JSON tidak valid: daftar perangkat tidak ditemukan.")
        added = 0
        skipped = 0
        for item in items:
            if not isinstance(item, dict):
                continue
            dev = StbDevice.from_dict(item)
            if (dev.tailscale_ip and self.find_by_ip(dev.tailscale_ip)) or (
                dev.lan_ip and self.find_by_ip(dev.lan_ip)
            ):
                skipped += 1
                continue
            dev.id = uuid.uuid4().hex[:10]
            self.devices.append(dev)
            added += 1
        if added > 0:
            self.save()
        return added, skipped
