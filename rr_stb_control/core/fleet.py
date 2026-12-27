from __future__ import annotations

import ipaddress
import json
import re
import socket
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from typing import Callable, Optional

from .adb_engine import (
    StbStatus,
    _run,
    _tcp_reachable,
    clear_ram_cache,
    get_adb_bin,
    get_tailscale_bin,
    install_apk_silent_streaming,
    probe_device,
    push_file,
    reboot_stb,
    trim_all_caches,
)
from .config import StbDevice
from .locker import lock_stb, shutdown_stb, unlock_stb


@dataclass
class TailscalePeer:
    hostname: str
    ip: str
    os_name: str
    online: bool
    route: str
    tags: list[str]


@dataclass
class LanDiscoveredHost:
    ip: str
    port: int
    latency_ms: float
    model: str = "Android STB"
    android_ver: str = ""


def discover_tailscale_peers() -> tuple[list[TailscalePeer], str]:
    """Reads all peers from local `tailscale status --json` so technicians can import 10+ STBs in 1 click."""
    ts = get_tailscale_bin()
    if not ts:
        return [], "Tailscale belum terpasang di komputer ini."
    rc, out, err = _run([ts, "status", "--json"], timeout=5.0)
    if rc != 0 or not out:
        return [], err or "Gagal membaca status Tailscale. Pastikan tailscaled berjalan & sudah login."

    try:
        data = json.loads(out)
    except Exception as exc:
        return [], f"JSON Tailscale tidak valid: {exc}"

    peers: list[TailscalePeer] = []
    for peer in (data.get("Peer") or {}).values():
        ips = [ip for ip in (peer.get("TailscaleIPs") or []) if ":" not in ip]
        if not ips:
            continue
        cur_addr = peer.get("CurAddr") or ""
        relay = peer.get("Relay") or ""
        route = f"Direct ({cur_addr.split(':')[0]})" if cur_addr else (f"Relay ({relay})" if relay else "Idle")
        peers.append(
            TailscalePeer(
                hostname=peer.get("HostName") or peer.get("DNSName", "").split(".")[0] or ips[0],
                ip=ips[0],
                os_name=peer.get("OS") or "unknown",
                online=bool(peer.get("Online", False)),
                route=route,
                tags=list(peer.get("Tags") or []),
            )
        )
    peers.sort(key=lambda p: (not p.online, p.hostname.lower()))
    return peers, ""


def _detect_local_ipv4_subnets() -> list[ipaddress.IPv4Network]:
    """Detects private IPv4 /24 subnets on Linux and Windows (excludes loopback & Tailscale 100.64/10)."""
    import sys

    nets: list[ipaddress.IPv4Network] = []
    ts_net = ipaddress.IPv4Network("100.64.0.0/10")

    def _add_ip(ip_s: str) -> None:
        try:
            ip_obj = ipaddress.IPv4Address(ip_s)
        except ValueError:
            return
        if ip_obj.is_loopback or ip_obj in ts_net or not ip_obj.is_private:
            return
        net = ipaddress.IPv4Network(f"{ip_s}/24", strict=False)
        if net not in nets:
            nets.append(net)

    if sys.platform == "win32":
        rc, out, _ = _run(["ipconfig"], timeout=4.0)
        if rc == 0:
            for m in re.finditer(r"IPv4[^:\n]*:\s*(\d+\.\d+\.\d+\.\d+)", out):
                _add_ip(m.group(1))
    else:
        rc, out, _ = _run(["ip", "-4", "addr", "show"], timeout=3.0)
        if rc == 0:
            for m in re.finditer(r"inet\s+(\d+\.\d+\.\d+\.\d+)/(\d+)", out):
                _add_ip(m.group(1))

    if not nets:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            _add_ip(s.getsockname()[0])
            s.close()
        except Exception:
            pass
    return nets


def scan_lan_adb_devices(
    port: int = 5555,
    on_found: Optional[Callable[[LanDiscoveredHost], None]] = None,
) -> tuple[list[LanDiscoveredHost], str]:
    """Fast parallel TCP port scan across local LAN /24 subnet(s) to discover ADB-enabled STBs."""
    subnets = _detect_local_ipv4_subnets()
    if not subnets:
        return [], "Tidak dapat mendeteksi subnet LAN lokal."

    hosts_to_check: list[str] = []
    for net in subnets[:2]:  # Cap to first 2 private LAN subnets for speed
        hosts_to_check.extend(str(h) for h in net.hosts())

    found: list[LanDiscoveredHost] = []
    adb = get_adb_bin()

    def check_ip(ip: str) -> Optional[LanDiscoveredHost]:
        ok, ms = _tcp_reachable(ip, port, timeout=0.35)
        if not ok:
            return None
        model = "Android STB"
        aver = ""
        if adb:
            serial = f"{ip}:{port}"
            _run([adb, "connect", serial], timeout=2.5)
            rc, out, _ = _run([adb, "-s", serial, "shell", "echo $(getprop ro.product.model)|$(getprop ro.build.version.release)"], timeout=2.5)
            if rc == 0 and "|" in out:
                m_s, a_s = out.split("|", 1)
                if m_s.strip():
                    model = m_s.strip()
                if a_s.strip():
                    aver = f"Android {a_s.strip()}"
        return LanDiscoveredHost(ip=ip, port=port, latency_ms=ms or 0.0, model=model, android_ver=aver)

    with ThreadPoolExecutor(max_workers=64) as ex:
        futs = [ex.submit(check_ip, ip) for ip in hosts_to_check]
        for fut in as_completed(futs):
            res = fut.result()
            if res:
                found.append(res)
                if on_found:
                    on_found(res)

    found.sort(key=lambda h: ipaddress.IPv4Address(h.ip))
    return found, ""


def probe_fleet_parallel(
    devices: list[StbDevice],
    max_workers: int = 8,
    on_each: Optional[Callable[[StbDevice, StbStatus], None]] = None,
) -> dict[str, StbStatus]:
    """Probes 10-50+ STBs in parallel on-demand (zero background loop)."""
    results: dict[str, StbStatus] = {}
    if not devices:
        return results

    with ThreadPoolExecutor(max_workers=min(max_workers, max(1, len(devices)))) as ex:
        fut_map = {ex.submit(probe_device, d): d for d in devices}
        for fut in as_completed(fut_map):
            dev = fut_map[fut]
            try:
                st = fut.result()
            except Exception as exc:
                st = StbStatus(device_id=dev.id, error=str(exc))
            results[dev.id] = st
            if on_each:
                on_each(dev, st)
    return results


def batch_install_apk(
    devices: list[StbDevice],
    apk_path: str,
    on_device_update: Callable[[StbDevice, str, Optional[bool], str], None],
) -> tuple[int, int]:
    """Installs/updates one APK across many STBs concurrently (max 4 at once to keep bandwidth smooth)."""
    ok_cnt = 0
    fail_cnt = 0

    def worker(dev: StbDevice) -> bool:
        on_device_update(dev, "Menghubungkan...", None, "")
        st = probe_device(dev)
        if not st.connected:
            on_device_update(dev, "Offline", False, st.error or "STB offline")
            return False

        def prog(frac: float, stage: str) -> None:
            on_device_update(dev, f"{int(frac * 100)}% • {stage}", None, "")

        ok, msg = install_apk_silent_streaming(st.serial, apk_path, is_rooted=st.is_rooted, on_progress=prog)
        on_device_update(dev, "Berhasil" if ok else "Gagal", ok, msg)
        return ok

    with ThreadPoolExecutor(max_workers=min(4, max(1, len(devices)))) as ex:
        futs = [ex.submit(worker, d) for d in devices]
        for fut in as_completed(futs):
            if fut.result():
                ok_cnt += 1
            else:
                fail_cnt += 1
    return ok_cnt, fail_cnt


def batch_run_action(
    devices: list[StbDevice],
    action: str,
    on_device_update: Callable[[StbDevice, bool, str], None],
    file_path: str = "",
) -> tuple[int, int]:
    """Executes mass maintenance action (clear_ram | trim_caches | reboot | push_file) across multiple STBs."""
    ok_cnt = 0
    fail_cnt = 0

    def worker(dev: StbDevice) -> bool:
        st = probe_device(dev)
        if not st.connected:
            on_device_update(dev, False, st.error or "STB offline")
            return False
        if action == "clear_ram":
            ok, msg = clear_ram_cache(st.serial)
        elif action == "trim_caches":
            ok, msg = trim_all_caches(st.serial)
        elif action == "reboot":
            ok, msg = reboot_stb(st.serial, recovery=False)
        elif action == "push_file":
            ok, msg = push_file(st.serial, file_path)
        elif action == "lock":
            ok, msg = lock_stb(st.serial, reason="Dikunci massal oleh admin", sleep_screen=True)
        elif action == "unlock":
            ok, msg = unlock_stb(st.serial, wake_screen=True)
        elif action == "shutdown":
            ok, msg = shutdown_stb(st.serial)
        else:
            ok, msg = False, f"Aksi tidak dikenal: {action}"
        on_device_update(dev, ok, msg)
        return ok

    with ThreadPoolExecutor(max_workers=min(6, max(1, len(devices)))) as ex:
        futs = [ex.submit(worker, d) for d in devices]
        for fut in as_completed(futs):
            if fut.result():
                ok_cnt += 1
            else:
                fail_cnt += 1
    return ok_cnt, fail_cnt
