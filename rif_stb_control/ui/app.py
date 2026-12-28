from __future__ import annotations

import subprocess
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .. import __app_id__, __app_name__, __developer__, __version__
from ..core.adb_engine import (
    InstalledApp,
    RemoteFileEntry,
    StbDeviceDetails,
    StbStatus,
    build_scrcpy_app_command,
    build_scrcpy_command,
    check_system_dependencies,
    clear_app_cache,
    clear_ram_cache,
    delete_remote_file,
    force_stop_app,
    friendly_app_info,
    get_device_details,
    get_magisk_log,
    get_tailscale_log,
    install_apk_silent_streaming,
    launch_app,
    launch_tailscale_installer,
    launch_terminal_shell,
    list_installed_apps,
    list_remote_dir,
    open_android_settings,
    open_url_on_tv,
    probe_device,
    pull_file,
    push_file,
    reboot_stb,
    resolve_scrcpy_profile,
    restart_tailscale_on_stb,
    send_keyevent,
    send_text,
    take_screenshot,
    trim_all_caches,
    uninstall_app,
)
from ..core.app_icons import app_monogram_info, fetch_app_icon, get_cached_app_icon
from ..core.config import AppConfig, FleetStore, StbDevice
from ..core.fleet import (
    TailscaleAccountInfo,
    batch_install_apk,
    batch_run_action,
    get_tailscale_account_info,
    probe_fleet_parallel,
)
from ..core.locker import (
    LockState,
    cancel_countdown_timer,
    get_lock_state,
    lock_stb,
    set_night_schedule,
    shutdown_stb,
    start_countdown_timer,
    unlock_stb,
)
from ..core.provisioner import (
    ProvisionCheck,
    ProvisionResult,
    inspect_stb_for_provisioning,
    provision_tailscale_on_stb,
    remove_tailscale_from_stb,
)
from .dialogs import (
    BatchOperationWindow,
    DeviceEditorDialog,
    LanScanDialog,
    TailscaleImportDialog,
)
from .style import APP_CSS
from .widgets import (
    HeroWaveCanvas,
    LiveActivityBars,
    ModernLoadingBanner,
    ModernLoadingBar,
    StudioGauge,
)

ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"
ICON_PNG = ASSETS_DIR / "rif-stb-control-256.png"


class RifStbControlWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=__app_name__)
        self.set_default_size(1220, 790)
        self.set_size_request(760, 560)

        self.cfg = AppConfig.load()
        self.fleet = FleetStore.load()
        self._fleet_statuses: dict[str, StbStatus] = {}
        self._fleet_selected_ids: set[str] = set()
        self._fleet_group_filter: str = "Semua"
        self._updating_switcher = False
        self._updating_group_filter = False

        self.status = StbStatus()
        self._probing = False
        self._installing_apk = False
        self._provisioning = False
        self._refresh_source_id: Optional[int] = None
        self._scrcpy_proc: Optional[subprocess.Popen] = None
        self._record_proc: Optional[subprocess.Popen] = None
        self._installed_apps: list[InstalledApp] = []
        self._app_icon_slots: dict[str, Gtk.Box] = {}
        self._icon_load_gen: int = 0
        self._app_filter: str = "user"
        self._app_filter_btns: dict[str, Gtk.Button] = {}
        self._current_remote_dir: str = "/sdcard/Download"
        self._last_screenshot_path: Optional[str] = None
        self._nav_buttons: dict[str, Gtk.Button] = {}
        self._ctrl_nav_dots: dict[str, Gtk.Label] = {}
        self._dash_ctrl_widgets: list[Gtk.Widget] = []
        self._switcher_meta: dict[str, tuple[str, str, str, str]] = {}

        self.connect("close-request", self._on_close_request)

        # Ensure active device is valid if fleet is non-empty
        if self.fleet.devices and not self.fleet.get(self.cfg.active_device_id):
            self.cfg.active_device_id = self.fleet.devices[0].id
            self.cfg.save()

        self._build_ui()
        self._apply_config_to_widgets()
        self._refresh_device_switcher()
        self._render_fleet_list()

        self._log(
            f"{__app_name__} v{__version__} ({__developer__}) siap — "
            f"Mode On-Demand • 0% Loop ({len(self.fleet.devices)} perangkat terdaftar)."
        )

        if self.fleet.devices:
            self._switch_page("dashboard")
            self.refresh_status(manual=False)
        else:
            self._switch_page("fleet")
            self._set_status_state("offline", "Belum ada STB")

        self._schedule_auto_refresh()
        self._refresh_tailscale_account()

    def _on_close_request(self, *_) -> bool:
        if self._refresh_source_id is not None:
            GLib.source_remove(self._refresh_source_id)
            self._refresh_source_id = None
        return False

    def _active_device(self) -> Optional[StbDevice]:
        if self.cfg.active_device_id:
            d = self.fleet.get(self.cfg.active_device_id)
            if d:
                return d
        return self.fleet.devices[0] if self.fleet.devices else None

    # ------------------------------------------------------------------
    # Shell Layout: Left Sidebar (Fleet Switcher + Nav) + Main Workspace
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.toast_overlay = Adw.ToastOverlay()
        toolbar_view = Adw.ToolbarView()

        header = Adw.HeaderBar()
        self.header_title_lbl = Gtk.Label(label=__app_name__)
        self.header_title_lbl.add_css_class("heading")
        header.set_title_widget(self.header_title_lbl)

        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.header_spinner = Gtk.Spinner()
        right_box.append(self.header_spinner)

        self.header_mode_badge = Gtk.Label(label="On-Demand • 0% Loop")
        self.header_mode_badge.add_css_class("badge-neutral")
        right_box.append(self.header_mode_badge)

        ref_btn = Gtk.Button()
        ref_btn.add_css_class("btn-secondary")
        rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rb.append(Gtk.Image.new_from_icon_name("view-refresh-symbolic"))
        rb.append(Gtk.Label(label="Perbarui"))
        ref_btn.set_child(rb)
        ref_btn.connect("clicked", lambda *_: (self.refresh_status(manual=True), self._refresh_tailscale_account()))
        right_box.append(ref_btn)
        header.pack_end(right_box)
        toolbar_view.add_top_bar(header)

        body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
        body.append(self._build_sidebar())

        self.page_stack = Gtk.Stack()
        self.page_stack.set_hexpand(True)
        self.page_stack.set_vexpand(True)
        self.page_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_UP_DOWN)
        self.page_stack.set_transition_duration(210)

        self.page_stack.add_named(self._build_fleet_page(), "fleet")
        self.page_stack.add_named(self._build_provision_page(), "provision")
        self.page_stack.add_named(self._build_dashboard_page(), "dashboard")
        self.page_stack.add_named(self._build_apps_page(), "apps")
        self.page_stack.add_named(self._build_apk_page(), "apk")
        self.page_stack.add_named(self._build_remote_page(), "remote")
        self.page_stack.add_named(self._build_lock_page(), "lock")
        self.page_stack.add_named(self._build_files_system_page(), "files")
        self.page_stack.add_named(self._build_settings_page(), "settings")

        body.append(self.page_stack)
        toolbar_view.set_content(body)
        self.toast_overlay.set_child(toolbar_view)
        self.set_content(self.toast_overlay)

    def _build_sidebar(self) -> Gtk.Widget:
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        rail.add_css_class("sidebar-rail")
        rail.set_size_request(256, -1)

        # Brand Header
        brand = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        brand.set_margin_bottom(10)
        brand.set_margin_start(4)
        if ICON_PNG.exists():
            ico = Gtk.Image.new_from_file(str(ICON_PNG))
            ico.set_pixel_size(36)
            brand.append(ico)
        b_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        b_txt.set_valign(Gtk.Align.CENTER)
        t1 = Gtk.Label(label=__app_name__, xalign=0)
        t1.add_css_class("brand-name")
        t2 = Gtk.Label(label=__developer__, xalign=0)
        t2.add_css_class("brand-credit")
        b_txt.append(t1)
        b_txt.append(t2)
        brand.append(b_txt)
        rail.append(brand)

        # Active STB Quick Switcher (searchable dropdown + 1-click Rename!)
        sw_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        sw_box.add_css_class("sidebar-switcher")
        sw_box.set_margin_bottom(6)

        sw_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        sw_k = Gtk.Label(label="STB AKTIF SAAT INI", xalign=0)
        sw_k.add_css_class("card-kicker")
        sw_k.set_hexpand(True)
        sw_hdr.append(sw_k)

        b_ren_side = Gtk.Button(icon_name="document-edit-symbolic")
        b_ren_side.add_css_class("flat")
        b_ren_side.set_tooltip_text("Rename / Ganti nama STB aktif")
        b_ren_side.connect("clicked", lambda *_: self._open_quick_rename(self._active_device()))
        sw_hdr.append(b_ren_side)
        sw_box.append(sw_hdr)

        self.device_switcher = Gtk.DropDown.new_from_strings(["Belum ada STB"])
        self.device_switcher.set_enable_search(True)
        self.device_switcher.set_expression(Gtk.PropertyExpression.new(Gtk.StringObject, None, "string"))
        self.device_switcher.set_search_match_mode(Gtk.StringFilterMatchMode.SUBSTRING)
        self.device_switcher.set_factory(self._make_switcher_factory(is_popup=False))
        self.device_switcher.set_list_factory(self._make_switcher_factory(is_popup=True))
        self.device_switcher.connect("notify::selected", self._on_switcher_changed)
        sw_box.append(self.device_switcher)
        rail.append(sw_box)

        # Section 1: Armada STB (Multi-STB & Provisioning)
        s0 = Gtk.Label(label="ARMADA STB", xalign=0)
        s0.add_css_class("sidebar-section-label")
        rail.append(s0)
        for key, label, icon_name in [
            ("fleet", "Daftar STB (Multi-STB)", "network-workgroup-symbolic"),
            ("provision", "Setup STB Baru (1-Klik)", "network-vpn-symbolic"),
        ]:
            rail.append(self._make_nav_button(key, label, icon_name))

        # Section 2: Kontrol STB Aktif + Live Siap/Offline Pill
        s1_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s1_row.set_margin_top(10)
        s1_row.set_margin_bottom(4)
        s1_row.set_margin_end(4)
        s1 = Gtk.Label(label="KONTROL STB AKTIF", xalign=0)
        s1.add_css_class("sidebar-section-label")
        s1.set_margin_top(0)
        s1.set_margin_bottom(0)
        s1.set_hexpand(True)
        s1_row.append(s1)

        self.sidebar_ctrl_pill = Gtk.Label(label="● Cek...")
        self.sidebar_ctrl_pill.add_css_class("nav-pill-checking")
        self.sidebar_ctrl_pill.set_valign(Gtk.Align.CENTER)
        s1_row.append(self.sidebar_ctrl_pill)
        rail.append(s1_row)

        for key, label, icon_name in [
            ("dashboard", "Dashboard", "view-grid-symbolic"),
            ("apps", "Aplikasi Terinstall", "application-x-executable-symbolic"),
            ("apk", "Install / Update APK", "package-x-generic-symbolic"),
            ("remote", "Remote TV", "input-gaming-symbolic"),
            ("lock", "Kunci & Jadwal", "changes-prevent-symbolic"),
            ("files", "File & Sistem", "folder-symbolic"),
        ]:
            rail.append(self._make_nav_button(key, label, icon_name, track_status=True))

        # Section 3: Aplikasi
        s2 = Gtk.Label(label="APLIKASI", xalign=0)
        s2.add_css_class("sidebar-section-label")
        rail.append(s2)
        rail.append(self._make_nav_button("settings", "Pengaturan", "emblem-system-symbolic"))

        spacer = Gtk.Box()
        spacer.set_vexpand(True)
        rail.append(spacer)

        # Tailscale Account Info Card
        self.ts_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.ts_card.add_css_class("sidebar-ts-card")

        ts_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ts_ico = Gtk.Image.new_from_icon_name("network-vpn-symbolic")
        ts_ico.set_pixel_size(14)
        ts_hdr.append(ts_ico)
        ts_k = Gtk.Label(label="TAILSCALE VPN", xalign=0)
        ts_k.add_css_class("card-kicker")
        ts_k.set_hexpand(True)
        ts_hdr.append(ts_k)

        self.ts_status_pill = Gtk.Label(label="● Cek...")
        self.ts_status_pill.add_css_class("nav-pill-checking")
        self.ts_status_pill.set_valign(Gtk.Align.CENTER)
        ts_hdr.append(self.ts_status_pill)

        ts_ref = Gtk.Button(icon_name="view-refresh-symbolic")
        ts_ref.add_css_class("flat")
        ts_ref.set_tooltip_text("Perbarui info akun Tailscale")
        ts_ref.connect("clicked", lambda *_: self._refresh_tailscale_account(manual=True))
        ts_hdr.append(ts_ref)
        self.ts_card.append(ts_hdr)

        self.ts_name_lbl = Gtk.Label(label="Memeriksa akun...", xalign=0)
        self.ts_name_lbl.add_css_class("ts-account-name")
        self.ts_name_lbl.set_ellipsize(3)
        self.ts_card.append(self.ts_name_lbl)

        self.ts_login_lbl = Gtk.Label(label="—", xalign=0)
        self.ts_login_lbl.add_css_class("ts-account-login")
        self.ts_login_lbl.set_ellipsize(3)
        self.ts_card.append(self.ts_login_lbl)

        ts_grid = Gtk.Grid(row_spacing=5, column_spacing=8)
        ts_grid.add_css_class("ts-meta-grid")
        ts_grid.set_column_homogeneous(True)

        def _ts_kv(col_i: int, row_i: int, key_txt: str) -> Gtk.Label:
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            kl = Gtk.Label(label=key_txt, xalign=0)
            kl.add_css_class("ts-kv-k")
            vl = Gtk.Label(label="—", xalign=0)
            vl.add_css_class("ts-kv-v")
            vl.set_ellipsize(3)
            b.append(kl)
            b.append(vl)
            ts_grid.attach(b, col_i, row_i, 1, 1)
            return vl

        self.ts_ip_val = _ts_kv(0, 0, "IP PC INI")
        self.ts_host_val = _ts_kv(1, 0, "PERANGKAT")
        self.ts_peers_val = _ts_kv(0, 1, "PEER AKTIF")
        self.ts_relay_val = _ts_kv(1, 1, "RELAY / VER")
        self.ts_card.append(ts_grid)

        self.ts_hint_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.ts_hint_lbl.add_css_class("brand-device")
        self.ts_hint_lbl.set_visible(False)
        self.ts_card.append(self.ts_hint_lbl)

        self.ts_install_btn = self._make_btn("Pasang Tailscale", "network-vpn-symbolic", emerald=True)
        self.ts_install_btn.set_visible(False)
        self.ts_install_btn.connect("clicked", self._on_install_tailscale_pc)
        self.ts_card.append(self.ts_install_btn)
        rail.append(self.ts_card)

        # Sidebar Connection Footer
        foot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        foot.add_css_class("sidebar-footer")

        st_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.side_dot = Gtk.Label(label="●")
        self.side_dot.add_css_class("dot-checking")
        self.side_status_txt = Gtk.Label(label="Memeriksa...", xalign=0)
        self.side_status_txt.add_css_class("kv-val")
        st_row.append(self.side_dot)
        st_row.append(self.side_status_txt)
        foot.append(st_row)

        self.side_ip_lbl = Gtk.Label(label="—", xalign=0)
        self.side_ip_lbl.add_css_class("card-muted")
        foot.append(self.side_ip_lbl)

        self.side_meta_lbl = Gtk.Label(label="Pilih atau tambah STB", xalign=0)
        self.side_meta_lbl.add_css_class("brand-device")
        self.side_meta_lbl.set_ellipsize(3)
        foot.append(self.side_meta_lbl)
        rail.append(foot)

        credit_lbl = Gtk.Label(label=f"{__developer__} • v{__version__}", xalign=0.5)
        credit_lbl.add_css_class("brand-device")
        credit_lbl.set_margin_top(6)
        rail.append(credit_lbl)

        sb_scroll = Gtk.ScrolledWindow()
        sb_scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        sb_scroll.set_propagate_natural_width(True)
        sb_scroll.set_child(rail)
        return sb_scroll

    def _refresh_tailscale_account(self, manual: bool = False) -> None:
        def worker() -> None:
            info = get_tailscale_account_info()
            GLib.idle_add(self._on_tailscale_account_loaded, info, manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_tailscale_account_loaded(self, info: TailscaleAccountInfo, manual: bool) -> None:
        for cls in ("sidebar-ts-card-warn", "sidebar-ts-card-off"):
            self.ts_card.remove_css_class(cls)
        for cls in ("nav-pill-ready", "nav-pill-offline", "nav-pill-checking"):
            self.ts_status_pill.remove_css_class(cls)

        if info.connected:
            self.ts_status_pill.set_label("● Aktif")
            self.ts_status_pill.add_css_class("nav-pill-ready")
            self.ts_name_lbl.set_label(info.display_name or info.login_name or "Tailscale Terhubung")
            sub = info.login_name or info.tailnet_name or "Tailnet Aktif"
            self.ts_login_lbl.set_label(sub)
            self.ts_login_lbl.set_tooltip_text(
                f"Akun: {info.login_name or '-'}\nTailnet: {info.tailnet_name or '-'}\nMagicDNS: {'Aktif' if info.magic_dns else 'Nonaktif'}"
            )
            self.ts_ip_val.set_label(info.self_ip or "—")
            self.ts_host_val.set_label(info.hostname or "—")
            self.ts_peers_val.set_label(f"{info.peers_online}/{info.peers_total} Online")
            rv = f"{info.relay or '-'} • v{info.version}" if info.version else (info.relay or "—")
            self.ts_relay_val.set_label(rv)
            self.ts_hint_lbl.set_visible(False)
            self.ts_install_btn.set_visible(False)
            if manual:
                self._toast(f"Tailscale aktif ({info.login_name or info.self_ip})")
        elif info.installed:
            self.ts_card.add_css_class("sidebar-ts-card-warn")
            self.ts_status_pill.set_label("● Login" if info.backend_state == "NeedsLogin" else "● Nonaktif")
            self.ts_status_pill.add_css_class("nav-pill-checking")
            self.ts_name_lbl.set_label(info.display_name or "Tailscale Belum Aktif")
            self.ts_login_lbl.set_label(info.login_name or info.backend_state or "Offline")
            self.ts_ip_val.set_label(info.self_ip or "—")
            self.ts_host_val.set_label(info.hostname or "—")
            self.ts_peers_val.set_label(f"{info.peers_online}/{info.peers_total}")
            self.ts_relay_val.set_label(f"v{info.version}" if info.version else "—")
            self.ts_hint_lbl.set_label(info.error or "Aktifkan Tailscale untuk remote lintas kota.")
            self.ts_hint_lbl.set_visible(True)
            self.ts_install_btn.set_visible(False)
            if manual:
                self._toast(info.error or "Tailscale belum aktif.")
        else:
            self.ts_card.add_css_class("sidebar-ts-card-off")
            self.ts_status_pill.set_label("Belum Ada")
            self.ts_status_pill.add_css_class("nav-pill-offline")
            self.ts_name_lbl.set_label("Tailscale Belum Terpasang")
            self.ts_login_lbl.set_label("Mode Lokal (LAN / Wi-Fi)")
            self.ts_ip_val.set_label("—")
            self.ts_host_val.set_label("—")
            self.ts_peers_val.set_label("—")
            self.ts_relay_val.set_label("—")
            self.ts_hint_lbl.set_label("Pasang Tailscale di PC jika ingin remote STB beda kota.")
            self.ts_hint_lbl.set_visible(True)
            self.ts_install_btn.set_visible(True)
            if manual:
                self._toast("Tailscale belum terpasang di komputer ini.")

    def _on_install_tailscale_pc(self, *_) -> None:
        ok, msg = launch_tailscale_installer()
        self._toast(msg)
        self._log(("OK: " if ok else "ERROR: ") + msg)

    def _make_nav_button(self, key: str, label: str, icon_name: str, track_status: bool = False) -> Gtk.Button:
        btn = Gtk.Button()
        btn.add_css_class("nav-btn")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(Gtk.Image.new_from_icon_name(icon_name))
        lbl = Gtk.Label(label=label, xalign=0)
        lbl.set_hexpand(True)
        row.append(lbl)
        if track_status:
            dot = Gtk.Label(label="●")
            dot.add_css_class("nav-dot-checking")
            dot.set_valign(Gtk.Align.CENTER)
            row.append(dot)
            self._ctrl_nav_dots[key] = dot
        btn.set_child(row)
        btn.connect("clicked", lambda _, k=key: self._switch_page(k))
        self._nav_buttons[key] = btn
        return btn

    def _switch_page(self, page_key: str) -> None:
        titles = {
            "fleet": "Daftar Armada STB",
            "provision": "Setup STB Baru (1-Klik Tailscale)",
            "dashboard": "Dashboard",
            "apps": "Aplikasi Terinstall",
            "apk": "Install & Update APK",
            "remote": "Remote TV",
            "lock": "Kunci STB & Jadwal (Sewa / Parental)",
            "files": "File & Sistem",
            "settings": "Pengaturan",
        }
        self.page_stack.set_visible_child_name(page_key)
        self.header_title_lbl.set_label(titles.get(page_key, __app_name__))
        for k, btn in self._nav_buttons.items():
            if k == page_key:
                btn.add_css_class("nav-btn-active")
            else:
                btn.remove_css_class("nav-btn-active")
        if page_key == "apps" and not self._installed_apps and self.status.connected:
            self._load_installed_apps()
        elif page_key == "lock" and self.status.connected:
            self._load_lock_state()

    def _make_switcher_factory(self, is_popup: bool) -> Gtk.SignalListItemFactory:
        factory = Gtk.SignalListItemFactory()

        def on_setup(_f: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.set_valign(Gtk.Align.CENTER)
            if is_popup:
                row.set_margin_top(4)
                row.set_margin_bottom(4)
                row.set_margin_start(4)
                row.set_margin_end(4)

            dot = Gtk.Label(label="●")
            dot.set_valign(Gtk.Align.CENTER)
            row.append(dot)

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            col.set_hexpand(True)
            col.set_valign(Gtk.Align.CENTER)
            name_lbl = Gtk.Label(xalign=0)
            name_lbl.add_css_class("sw-name")
            name_lbl.set_ellipsize(3)
            col.append(name_lbl)

            ip_lbl = Gtk.Label(xalign=0)
            ip_lbl.add_css_class("sw-ip")
            ip_lbl.set_ellipsize(3)
            col.append(ip_lbl)
            row.append(col)

            pill = Gtk.Label()
            pill.set_valign(Gtk.Align.CENTER)
            pill.set_visible(is_popup)
            row.append(pill)

            row._sw_dot = dot  # type: ignore[attr-defined]
            row._sw_name = name_lbl  # type: ignore[attr-defined]
            row._sw_ip = ip_lbl  # type: ignore[attr-defined]
            row._sw_pill = pill  # type: ignore[attr-defined]
            item.set_child(row)

        def on_bind(_f: Gtk.SignalListItemFactory, item: Gtk.ListItem) -> None:
            row = item.get_child()
            obj = item.get_item()
            if row is None or obj is None:
                return
            key = obj.get_string()
            dot: Gtk.Label = row._sw_dot  # type: ignore[attr-defined]
            name_lbl: Gtk.Label = row._sw_name  # type: ignore[attr-defined]
            ip_lbl: Gtk.Label = row._sw_ip  # type: ignore[attr-defined]
            pill: Gtk.Label = row._sw_pill  # type: ignore[attr-defined]

            for cls in ("sw-dot-online", "sw-dot-offline", "sw-dot-unknown"):
                dot.remove_css_class(cls)
            for cls in ("sw-pill-online", "sw-pill-offline", "sw-pill-unknown"):
                pill.remove_css_class(cls)

            meta = self._switcher_meta.get(key)
            if not meta:
                dot.add_css_class("sw-dot-unknown")
                name_lbl.set_label(key)
                ip_lbl.set_visible(False)
                pill.set_visible(False)
                return

            _dev_id, name, ip, state = meta
            name_lbl.set_label(name)
            ip_lbl.set_label(ip)
            ip_lbl.set_visible(True)
            if state == "online":
                dot.add_css_class("sw-dot-online")
                pill.set_label("Online")
                pill.add_css_class("sw-pill-online")
            elif state == "offline":
                dot.add_css_class("sw-dot-offline")
                pill.set_label("Offline")
                pill.add_css_class("sw-pill-offline")
            else:
                dot.add_css_class("sw-dot-unknown")
                pill.set_label("Belum dicek")
                pill.add_css_class("sw-pill-unknown")
            pill.set_visible(is_popup)

        factory.connect("setup", on_setup)
        factory.connect("bind", on_bind)
        return factory

    def _device_dropdown_key(self, dev: StbDevice) -> tuple[str, str]:
        st = self._fleet_statuses.get(dev.id)
        if st is None:
            state, word = "unknown", "Belum dicek"
        elif st.connected:
            state, word = "online", "Online"
        else:
            state, word = "offline", "Offline"
        ip = dev.preferred_ip() or "-"
        return f"{dev.name} ({ip}) {word} [{dev.id}]", state

    def _refresh_device_switcher(self) -> None:
        self._updating_switcher = True
        try:
            self._switcher_meta.clear()
            if not self.fleet.devices:
                self.device_switcher.set_model(Gtk.StringList.new(["Belum ada STB"]))
                self.device_switcher.set_selected(0)
                return
            labels: list[str] = []
            for d in self.fleet.devices:
                key, state = self._device_dropdown_key(d)
                self._switcher_meta[key] = (d.id, d.name, d.preferred_ip() or "-", state)
                labels.append(key)
            self.device_switcher.set_model(Gtk.StringList.new(labels))
            active = self._active_device()
            idx = 0
            if active:
                for i, d in enumerate(self.fleet.devices):
                    if d.id == active.id:
                        idx = i
                        break
            self.device_switcher.set_selected(idx)
        finally:
            self._updating_switcher = False

    def _on_switcher_changed(self, *_) -> None:
        if self._updating_switcher or not self.fleet.devices:
            return
        item = self.device_switcher.get_selected_item()
        if not item:
            return
        meta = self._switcher_meta.get(item.get_string())
        if not meta:
            return
        dev_id = meta[0]
        if dev_id != self.cfg.active_device_id:
            self._select_active_device(dev_id, open_dashboard=False)

    def _select_active_device(self, device_id: str, open_dashboard: bool = True) -> None:
        dev = self.fleet.get(device_id)
        if not dev:
            return
        self.cfg.active_device_id = dev.id
        self.cfg.save()
        self._installed_apps = []
        self._refresh_device_switcher()
        self._render_fleet_list()
        if open_dashboard:
            self._switch_page("dashboard")
        self.refresh_status(manual=False)

    # ------------------------------------------------------------------
    # PAGE 0: FLEET OVERVIEW (MULTI-STB 10+ DEVICES + BATCH ACTIONS)
    # ------------------------------------------------------------------
    def _build_fleet_page(self) -> Gtk.Widget:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(22)
        root.set_margin_end(22)

        # Header Row (responsive: title on top, action buttons neatly below so half-screen tiling never clips)
        hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hdr_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hdr_top.append(self._make_icon_badge("network-workgroup-symbolic", "ico-sky"))
        ht = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        ht.set_hexpand(True)
        t1 = Gtk.Label(label="Daftar Armada STB (Multi-STB)", xalign=0)
        t1.add_css_class("page-title")
        self.fleet_summary_lbl = Gtk.Label(
            label="Kelola 1 hingga 100+ STB lintas jaringan (Tailscale / Wi-Fi / LAN) serta jalankan aksi massal dalam sekali klik.",
            xalign=0,
            wrap=True,
        )
        self.fleet_summary_lbl.add_css_class("page-subtitle")
        ht.append(t1)
        ht.append(self.fleet_summary_lbl)
        hdr_top.append(ht)
        hdr.append(hdr_top)

        hdr_acts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_ts = self._make_btn("Import Tailscale", "network-vpn-symbolic", emerald=True)
        b_ts.connect("clicked", self._on_import_tailscale)
        b_lan = self._make_btn("Scan LAN / Wi-Fi", "network-wireless-symbolic")
        b_lan.connect("clicked", self._on_scan_lan_for_fleet)
        b_add = self._make_btn("Tambah STB", "list-add-symbolic", primary=True)
        b_add.connect("clicked", lambda *_: self._open_device_editor(None))
        b_probe_all = self._make_btn("Cek Semua STB", "view-refresh-symbolic")
        b_probe_all.set_tooltip_text("Periksa status seluruh STB secara paralel (On-Demand, 0% Loop)")
        b_probe_all.connect("clicked", self._on_probe_all_fleet)
        for b in (b_ts, b_lan, b_add, b_probe_all):
            hdr_acts.append(b)
        hdr.append(hdr_acts)
        root.append(hdr)

        # Toolbar: Search + Group Filter + Backup/Restore
        tb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tb.add_css_class("surface-card-tight")

        self.fleet_search_entry = Gtk.SearchEntry()
        self.fleet_search_entry.set_placeholder_text("Cari nama klien, IP, grup, atau model STB...")
        self.fleet_search_entry.set_hexpand(True)
        self.fleet_search_entry.connect("search-changed", lambda *_: self._render_fleet_list())
        tb.append(self.fleet_search_entry)

        self.fleet_group_dropdown = Gtk.DropDown.new_from_strings(["Semua Grup"])
        self.fleet_group_dropdown.connect("notify::selected", self._on_fleet_group_changed)
        tb.append(self.fleet_group_dropdown)

        b_exp = self._make_btn("Export JSON", "document-save-symbolic")
        b_exp.set_tooltip_text("Backup seluruh daftar STB ke file JSON (aman untuk pindah / install ulang PC)")
        b_exp.connect("clicked", self._on_export_fleet)
        tb.append(b_exp)

        b_imp = self._make_btn("Import JSON", "document-open-symbolic")
        b_imp.set_tooltip_text("Restore daftar STB dari file backup JSON")
        b_imp.connect("clicked", self._on_import_fleet_json)
        tb.append(b_imp)
        root.append(tb)

        # Batch Action Bar (appears when 1+ STB is checked)
        self.batch_bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.batch_bar.add_css_class("batch-bar")
        self.batch_bar.set_visible(False)

        self.batch_sel_lbl = Gtk.Label(label="0 STB dipilih", xalign=0)
        self.batch_sel_lbl.add_css_class("card-title")
        self.batch_sel_lbl.set_hexpand(True)
        self.batch_bar.append(self.batch_sel_lbl)

        for lbl, ico, cb, style in [
            ("Batch Install APK", "package-x-generic-symbolic", self._on_batch_apk, "emerald"),
            ("Batch Kunci", "changes-prevent-symbolic", self._on_batch_lock, "danger"),
            ("Batch Buka Kunci", "changes-allow-symbolic", lambda *_: self._run_batch_action("unlock", "Batch Buka Kunci STB"), "secondary"),
            ("Batch RAM", "edit-clear-all-symbolic", lambda *_: self._run_batch_action("clear_ram", "Batch Bersihkan RAM"), "secondary"),
            ("Batch Reboot", "system-reboot-symbolic", self._on_batch_reboot, "danger"),
        ]:
            b = self._make_btn(
                lbl,
                ico,
                emerald=(style == "emerald"),
                danger=(style == "danger"),
            )
            b.connect("clicked", cb)
            self.batch_bar.append(b)

        b_clr_sel = Gtk.Button(label="Batal Pilih")
        b_clr_sel.add_css_class("flat")
        b_clr_sel.connect("clicked", self._clear_fleet_selection)
        self.batch_bar.append(b_clr_sel)
        root.append(self.batch_bar)

        # Device List Container
        list_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        list_card.add_css_class("surface-card")
        list_card.set_vexpand(True)

        # Select-all top strip
        sel_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sel_row.set_margin_bottom(8)
        self.fleet_select_all_chk = Gtk.CheckButton(label="Pilih semua STB yang tampil untuk Aksi Massal")
        self.fleet_select_all_chk.connect("toggled", self._on_fleet_select_all_toggled)
        sel_row.append(self.fleet_select_all_chk)

        self.fleet_count_badge = Gtk.Label(label="0 STB")
        self.fleet_count_badge.add_css_class("badge-neutral")
        self.fleet_count_badge.set_hexpand(True)
        self.fleet_count_badge.set_halign(Gtk.Align.END)
        sel_row.append(self.fleet_count_badge)
        list_card.append(sel_row)

        self.fleet_loading = ModernLoadingBanner(
            "Memeriksa Status Seluruh Armada STB...",
            "Menghubungi STB secara paralel (tanpa membebani perangkat).",
        )
        list_card.append(self.fleet_loading)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        self.fleet_listbox = Gtk.ListBox()
        self.fleet_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.fleet_listbox.add_css_class("boxed-list")

        ph_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ph_box.set_margin_top(36)
        ph_box.set_margin_bottom(36)
        ph_box.set_margin_start(20)
        ph_box.set_margin_end(20)
        ph_box.set_halign(Gtk.Align.CENTER)
        p1 = Gtk.Label(label="Belum ada STB terdaftar")
        p1.add_css_class("card-title")
        p2 = Gtk.Label(
            label="Klik 'Import Tailscale' untuk mengimpor STB jarak jauh sekaligus, 'Scan LAN / Wi-Fi' untuk mencari STB lokal, atau 'Setup STB Baru' untuk memasang Tailscale 1-klik.",
            wrap=True,
            justify=Gtk.Justification.CENTER,
            max_width_chars=54,
        )
        p2.add_css_class("card-muted")
        ph_box.append(p1)
        ph_box.append(p2)
        self.fleet_listbox.set_placeholder(ph_box)

        sc.set_child(self.fleet_listbox)
        list_card.append(sc)
        root.append(list_card)

        return root

    def _on_fleet_group_changed(self, *_) -> None:
        if self._updating_group_filter:
            return
        item = self.fleet_group_dropdown.get_selected_item()
        if item:
            val = item.get_string()
            new_filter = "Semua" if val == "Semua Grup" else val
            if new_filter != self._fleet_group_filter:
                self._fleet_group_filter = new_filter
                self._render_fleet_list()

    def _refresh_group_filter_model(self) -> None:
        groups = ["Semua Grup"] + self.fleet.groups()
        cur = self._fleet_group_filter
        self._updating_group_filter = True
        try:
            self.fleet_group_dropdown.set_model(Gtk.StringList.new(groups))
            if cur in groups:
                self.fleet_group_dropdown.set_selected(groups.index(cur))
            else:
                self._fleet_group_filter = "Semua"
                self.fleet_group_dropdown.set_selected(0)
        finally:
            self._updating_group_filter = False

    def _filtered_fleet_devices(self) -> list[StbDevice]:
        q = self.fleet_search_entry.get_text().strip().lower() if hasattr(self, "fleet_search_entry") else ""
        out: list[StbDevice] = []
        for d in self.fleet.devices:
            if self._fleet_group_filter != "Semua" and (d.group or "Umum") != self._fleet_group_filter:
                continue
            if q and not any(
                q in field.lower()
                for field in (d.name, d.group, d.tailscale_ip, d.lan_ip, d.last_model, d.notes)
            ):
                continue
            out.append(d)
        return out

    def _render_fleet_list(self) -> None:
        if not hasattr(self, "fleet_listbox"):
            return
        self._refresh_group_filter_model()

        child = self.fleet_listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.fleet_listbox.remove(child)
            child = nxt

        devs = self._filtered_fleet_devices()
        active_id = self.cfg.active_device_id
        online_cnt = sum(1 for d in self.fleet.devices if self._fleet_statuses.get(d.id, StbStatus()).connected)
        self.fleet_count_badge.set_label(f"{len(devs)} STB • {online_cnt} Online")

        for dev in devs:
            st = self._fleet_statuses.get(dev.id)
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("list-row-pad")
            if dev.id == active_id:
                row.add_css_class("fleet-row-active")

            chk = Gtk.CheckButton()
            chk.set_active(dev.id in self._fleet_selected_ids)
            chk.connect("toggled", self._on_fleet_row_checked, dev.id)
            row.append(chk)

            ico_cls = "ico-emerald" if (st and st.connected) else ("ico-coral" if st else "ico-sky")
            row.append(self._make_icon_badge("tv-symbolic", ico_cls))

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            info.set_hexpand(True)

            line1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            nl = Gtk.Label(label=dev.name, xalign=0)
            nl.add_css_class("card-title")
            line1.append(nl)

            grp_b = Gtk.Label(label=dev.group or "Umum")
            grp_b.add_css_class("badge-user")
            line1.append(grp_b)

            if dev.last_model:
                mb = Gtk.Label(label=f"{dev.last_model} • {dev.last_android or 'Android'}")
                mb.add_css_class("version-pill")
                line1.append(mb)

            if dev.is_locked:
                lb = Gtk.Label(label="TERKUNCI")
                lb.add_css_class("badge-offline")
                line1.append(lb)

            if dev.rental_due_date:
                db = Gtk.Label(label=f"Tempo: {dev.rental_due_date}")
                db.add_css_class("badge-amber")
                line1.append(db)

            if st:
                if st.connected:
                    ping_s = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else ""
                    sb = Gtk.Label(label=f"Online {ping_s}".strip())
                    sb.add_css_class("badge-online")
                else:
                    sb = Gtk.Label(label="Offline")
                    sb.add_css_class("badge-offline")
                line1.append(sb)
            info.append(line1)

            meta_parts = [dev.endpoint_summary()]
            if st and st.connected and st.foreground_name:
                meta_parts.append(f"Layar: {st.foreground_name}")
            elif dev.notes:
                meta_parts.append(dev.notes)
            line2 = Gtk.Label(label="  •  ".join(meta_parts), xalign=0)
            line2.add_css_class("card-muted")
            line2.set_ellipsize(3)
            info.append(line2)
            row.append(info)

            # Row actions
            acts = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            acts.set_valign(Gtk.Align.CENTER)

            b_ctrl = self._make_btn(
                "Kontrol" if dev.id != active_id else "Aktif",
                "media-playback-start-symbolic",
                primary=(dev.id == active_id),
            )
            b_ctrl.connect("clicked", lambda _, did=dev.id: self._select_active_device(did, open_dashboard=True))
            acts.append(b_ctrl)

            b_ren = Gtk.Button(label="Rename")
            b_ren.add_css_class("btn-secondary")
            b_ren.set_tooltip_text("Ganti nama STB ini")
            b_ren.connect("clicked", lambda _, d=dev: self._open_quick_rename(d))
            acts.append(b_ren)

            b_edit = Gtk.Button(icon_name="document-edit-symbolic")
            b_edit.add_css_class("btn-secondary")
            b_edit.set_tooltip_text("Edit detail & IP STB")
            b_edit.connect("clicked", lambda _, d=dev: self._open_device_editor(d))
            acts.append(b_edit)

            b_del = Gtk.Button(icon_name="user-trash-symbolic")
            b_del.add_css_class("btn-danger")
            b_del.set_tooltip_text("Hapus dari daftar")
            b_del.connect("clicked", lambda _, d=dev: self._confirm_delete_device(d))
            acts.append(b_del)

            row.append(acts)
            self.fleet_listbox.append(row)

        self._update_batch_bar()

    def _on_fleet_row_checked(self, chk: Gtk.CheckButton, dev_id: str) -> None:
        if chk.get_active():
            self._fleet_selected_ids.add(dev_id)
        else:
            self._fleet_selected_ids.discard(dev_id)
        self._update_batch_bar()

    def _on_fleet_select_all_toggled(self, chk: Gtk.CheckButton) -> None:
        devs = self._filtered_fleet_devices()
        if chk.get_active():
            for d in devs:
                self._fleet_selected_ids.add(d.id)
        else:
            for d in devs:
                self._fleet_selected_ids.discard(d.id)
        self._render_fleet_list()

    def _clear_fleet_selection(self, *_) -> None:
        self._fleet_selected_ids.clear()
        self.fleet_select_all_chk.set_active(False)
        self._render_fleet_list()

    def _update_batch_bar(self) -> None:
        cnt = len(self._fleet_selected_ids)
        self.batch_bar.set_visible(cnt > 0)
        self.batch_sel_lbl.set_label(f"{cnt} STB dipilih untuk Aksi Massal")

    def _selected_fleet_devices(self) -> list[StbDevice]:
        return [d for d in self.fleet.devices if d.id in self._fleet_selected_ids]

    def _open_quick_rename(self, dev: Optional[StbDevice]) -> None:
        if not dev:
            self._toast("Belum ada STB yang dipilih.")
            return
        win = Adw.Window(transient_for=self, modal=True, title="Rename STB", default_width=400, default_height=190)
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        b_cancel = Gtk.Button(label="Batal")
        b_cancel.connect("clicked", lambda *_: win.close())
        hb.pack_start(b_cancel)
        b_save = Gtk.Button(label="Simpan")
        b_save.add_css_class("btn-primary")
        hb.pack_end(b_save)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(18)
        box.set_margin_end(18)
        lbl = Gtk.Label(label=f"Ganti nama tampilan untuk {dev.preferred_ip() or dev.name}:", xalign=0)
        lbl.add_css_class("card-muted")
        entry = Gtk.Entry()
        entry.set_text(dev.name)
        entry.set_placeholder_text("Nama baru (mis. STB Ruang Tamu / Pak Budi)")
        box.append(lbl)
        box.append(entry)

        def do_save(*_) -> None:
            new_name = entry.get_text().strip()
            if not new_name:
                return
            dev.name = new_name
            self.fleet.upsert(dev)
            self._refresh_device_switcher()
            self._render_fleet_list()
            if self._active_device() and self._active_device().id == dev.id:
                self.hero_title.set_label(dev.name)
            self._toast(f"Nama STB diubah menjadi '{new_name}'.")
            win.close()

        entry.connect("activate", do_save)
        b_save.connect("clicked", do_save)
        tv.set_content(box)
        win.set_content(tv)
        win.present()

    def _open_device_editor(self, dev: Optional[StbDevice]) -> None:
        def on_saved(saved: StbDevice) -> None:
            self.fleet.upsert(saved)
            if not self.cfg.active_device_id:
                self.cfg.active_device_id = saved.id
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"Perangkat '{saved.name}' disimpan.")

        DeviceEditorDialog(self, dev, on_saved).present()

    def _confirm_delete_device(self, dev: StbDevice) -> None:
        dlg = Adw.AlertDialog(
            heading=f"Hapus {dev.name} dari Daftar?",
            body="Ini hanya menghapus dari daftar aplikasi di laptop (tidak mengubah pengaturan STB).",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("del", "Hapus")
        dlg.set_response_appearance("del", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "del":
                self.fleet.remove(dev.id)
                self._fleet_selected_ids.discard(dev.id)
                if self.cfg.active_device_id == dev.id:
                    self.cfg.active_device_id = self.fleet.devices[0].id if self.fleet.devices else ""
                    self.cfg.save()
                self._refresh_device_switcher()
                self._render_fleet_list()
                self._toast(f"{dev.name} dihapus dari daftar.")

        dlg.choose(self, None, on_resp)

    def _existing_ips(self) -> set[str]:
        ips: set[str] = set()
        for d in self.fleet.devices:
            if d.tailscale_ip:
                ips.add(d.tailscale_ip)
            if d.lan_ip:
                ips.add(d.lan_ip)
        return ips

    def _on_import_tailscale(self, *_) -> None:
        def on_imp(devs: list[StbDevice]) -> None:
            for d in devs:
                self.fleet.upsert(d)
            if devs and not self.cfg.active_device_id:
                self.cfg.active_device_id = devs[0].id
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"{len(devs)} STB diimpor dari Tailscale.")

        TailscaleImportDialog(self, self._existing_ips(), on_imp).present()

    def _on_scan_lan_for_fleet(self, *_) -> None:
        def on_imp(devs: list[StbDevice]) -> None:
            for d in devs:
                self.fleet.upsert(d)
            if devs and not self.cfg.active_device_id:
                self.cfg.active_device_id = devs[0].id
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"{len(devs)} STB lokal ditambahkan.")

        LanScanDialog(self, self._existing_ips(), on_import=on_imp).present()

    def _on_probe_all_fleet(self, *_) -> None:
        if not self.fleet.devices:
            self._toast("Belum ada STB untuk diperiksa.")
            return
        self.header_spinner.start()
        total_devs = len(self.fleet.devices)
        self.fleet_loading.set_loading(
            True,
            f"Memeriksa {total_devs} STB Secara Paralel...",
            f"0 / {total_devs} perangkat selesai diperiksa...",
        )
        self._toast(f"Memeriksa {total_devs} STB secara paralel...")

        def worker() -> None:
            done_cnt = [0]

            def on_each(dev: StbDevice, st: StbStatus) -> None:
                self._fleet_statuses[dev.id] = st
                done_cnt[0] += 1
                if st.connected:
                    dev.last_model = st.model
                    dev.last_android = st.android_ver
                    dev.last_sdk = st.sdk_int
                    dev.last_abi = st.abi
                    dev.last_rooted = st.is_rooted
                GLib.idle_add(
                    self.fleet_loading.set_loading,
                    True,
                    None,
                    f"{done_cnt[0]} / {total_devs} selesai — terakhir: {dev.name}",
                )
                GLib.idle_add(self._render_fleet_list)
                GLib.idle_add(self._refresh_device_switcher)

            results = probe_fleet_parallel(list(self.fleet.devices), max_workers=8, on_each=on_each)
            self.fleet.save()
            online = sum(1 for s in results.values() if s.connected)
            GLib.idle_add(self.fleet_loading.set_loading, False)
            GLib.idle_add(self.header_spinner.stop)
            GLib.idle_add(self._toast, f"Pemeriksaan selesai: {online}/{len(results)} STB online.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_apk(self, *_) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        dialog = Gtk.FileDialog(title=f"Pilih File APK untuk Batch Install ke {len(devs)} STB")
        filt = Gtk.FileFilter()
        filt.set_name("Android Package (*.apk)")
        filt.add_pattern("*.apk")
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(filt)
        dialog.set_filters(fl)

        def on_sel(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.open_finish(res)
            except Exception:
                return
            if not f or not f.get_path():
                return
            apk_path = f.get_path()
            win = BatchOperationWindow(self, f"Batch Install APK ({Path(apk_path).name})", devs)
            win.present()

            def worker() -> None:
                ok_c, fail_c = batch_install_apk(
                    devs,
                    apk_path,
                    lambda d, stage, ok, msg: GLib.idle_add(win.update_device, d.id, msg or stage, ok),
                )
                GLib.idle_add(win.mark_finished, ok_c, fail_c)
                GLib.idle_add(self._log, f"Batch Install {Path(apk_path).name}: {ok_c} berhasil, {fail_c} gagal.")

            threading.Thread(target=worker, daemon=True).start()

        dialog.open(self, None, on_sel)

    def _on_batch_push_file(self, *_) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        dialog = Gtk.FileDialog(title=f"Pilih File untuk Dikirim ke {len(devs)} STB (/sdcard/Download)")

        def on_sel(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.open_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self._run_batch_action("push_file", f"Batch Kirim File ({Path(f.get_path()).name})", file_path=f.get_path())

        dialog.open(self, None, on_sel)

    def _on_batch_reboot(self, *_) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        dlg = Adw.AlertDialog(
            heading=f"Reboot {len(devs)} STB Sekaligus?",
            body="Seluruh STB yang dicentang akan di-restart sekarang.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", "Reboot Semua")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "go":
                self._run_batch_action("reboot", f"Batch Reboot ({len(devs)} STB)")

        dlg.choose(self, None, on_resp)

    def _on_batch_lock(self, *_) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        dlg = Adw.AlertDialog(
            heading=f"Kunci {len(devs)} STB Sekaligus?",
            body="Semua aplikasi hiburan pihak ketiga pada STB terpilih akan dibekukan dan layar ditidurkan (Tailscale dan akses admin tetap aktif agar bisa dibuka kembali kapan saja).",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("lock", "Kunci Semua")
        dlg.set_response_appearance("lock", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "lock":
                self._run_batch_action("lock", f"Batch Kunci ({len(devs)} STB)")

        dlg.choose(self, None, on_resp)

    def _run_batch_action(self, action: str, title: str, file_path: str = "") -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        win = BatchOperationWindow(self, title, devs)
        win.present()

        def worker() -> None:
            ok_c, fail_c = batch_run_action(
                devs,
                action,
                lambda d, ok, msg: GLib.idle_add(win.update_device, d.id, msg, ok),
                file_path=file_path,
            )
            GLib.idle_add(win.mark_finished, ok_c, fail_c)
            GLib.idle_add(self._log, f"{title}: {ok_c} berhasil, {fail_c} gagal.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_export_fleet(self, *_) -> None:
        dialog = Gtk.FileDialog(title="Simpan Backup Daftar STB (JSON)", initial_name="rif-stb-fleet-backup.json")

        def on_save(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.save_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self.fleet.export_json(Path(f.get_path()))
                self._toast("Daftar STB berhasil diekspor (tanpa kunci rahasia).")

        dialog.save(self, None, on_save)

    def _on_import_fleet_json(self, *_) -> None:
        dialog = Gtk.FileDialog(title="Pilih File Backup Daftar STB (JSON)")

        def on_open(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.open_finish(res)
            except Exception:
                return
            if f and f.get_path():
                try:
                    added, skipped = self.fleet.import_json(Path(f.get_path()))
                    self._refresh_device_switcher()
                    self._render_fleet_list()
                    self._toast(f"Import selesai: {added} ditambahkan, {skipped} duplikat dilewati.")
                except Exception as exc:
                    self._toast(f"Gagal membaca JSON: {exc}")

        dialog.open(self, None, on_open)

    # ------------------------------------------------------------------
    # PAGE 1: 1-CLICK TAILSCALE & MAGISK STB PROVISIONING WIZARD
    # ------------------------------------------------------------------
    def _build_provision_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(22)
        root.set_margin_end(22)

        # Header Card
        hdr_card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hdr_card.add_css_class("surface-card")
        hdr_card.append(self._make_icon_badge("network-vpn-symbolic", "ico-emerald"))
        ht = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ht.set_hexpand(True)
        t1 = Gtk.Label(label="Setup STB Baru — Remote Tailscale 1-Klik", xalign=0)
        t1.add_css_class("page-title")
        t2 = Gtk.Label(
            label="Pasang Tailscale daemon + auto-start Magisk secara otomatis di STB klien (0 sentuh /system, anti-bootloop). Binary di-cache lokal agar setup 20+ STB cukup unduh sekali.",
            xalign=0,
            wrap=True,
        )
        t2.add_css_class("page-subtitle")
        ht.append(t1)
        ht.append(t2)
        hdr_card.append(ht)

        b_guide = self._make_btn("Panduan Lengkap", "dialog-information-symbolic", primary=True)
        b_guide.set_valign(Gtk.Align.CENTER)
        b_guide.connect("clicked", self._on_show_tailscale_guide)
        hdr_card.append(b_guide)
        root.append(hdr_card)

        # Step 0: 1-Click Tailscale Web Admin Shortcuts (Desktop App vs Web Console)
        step0 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=9)
        step0.add_css_class("surface-card")
        s0_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        s0_top.append(self._make_icon_badge("web-browser-symbolic", "ico-teal", small=True))
        s0_k = Gtk.Label(label="LANGKAH 0 — BUAT TAG & AUTH KEY DI WEB TAILSCALE (BUKAN DI APLIKASI DESKTOP)", xalign=0, wrap=True)
        s0_k.add_css_class("card-kicker")
        s0_k.set_hexpand(True)
        s0_top.append(s0_k)
        step0.append(s0_top)

        s0_desc = Gtk.Label(
            label=(
                "Aplikasi Tailscale di PC hanya untuk menyambungkan PC. Pembuatan tag:stb (Access controls → JSON editor) "
                "dan Reusable Auth Key (Settings → Keys) dilakukan di Web Admin Console — klik tombol cepat di bawah:"
            ),
            xalign=0,
            wrap=True,
        )
        s0_desc.add_css_class("card-muted")
        step0.append(s0_desc)

        s0_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_ts_inst = self._make_btn("0. Pasang Tailscale PC", "network-vpn-symbolic")
        b_ts_inst.connect("clicked", self._on_install_tailscale_pc)
        b_acl = self._make_btn("1. Buka Web JSON Editor", "web-browser-symbolic")
        b_acl.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/acls/file"))
        b_copy_tag = self._make_btn("2. Salin JSON tag:stb", "edit-copy-symbolic", primary=True)
        b_copy_tag.connect("clicked", self._on_copy_tag_json)
        b_keys = self._make_btn("3. Buka Web Buat Auth Key", "dialog-password-symbolic", emerald=True)
        b_keys.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/settings/keys"))
        s0_btns.append(b_ts_inst)
        s0_btns.append(b_acl)
        s0_btns.append(b_copy_tag)
        s0_btns.append(b_keys)
        step0.append(s0_btns)

        s0_note = Gtk.Label(
            label="Info: Auth Key maksimal berlaku 90 hari hanya untuk mendaftarkan STB baru — STB yang sudah terdaftar dengan tag:stb tetap aktif permanen (Key expiry: Never). STB non-root bisa pakai aplikasi Tailscale Android biasa.",
            xalign=0,
            wrap=True,
        )
        s0_note.add_css_class("brand-device")
        step0.append(s0_note)
        root.append(step0)

        # Step 1: Target LAN STB + Pre-flight Check
        step1 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        step1.add_css_class("surface-card")
        s1_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        s1_top.append(self._make_icon_badge("network-wireless-symbolic", "ico-sky", small=True))
        s1_k = Gtk.Label(label="LANGKAH 1 — PILIH STB DI JARINGAN LOKAL (LAN)", xalign=0)
        s1_k.add_css_class("card-kicker")
        s1_k.set_hexpand(True)
        s1_top.append(s1_k)
        step1.append(s1_top)

        ip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.prov_ip_entry = Gtk.Entry()
        self.prov_ip_entry.set_placeholder_text("IP LAN STB (mis. 192.168.1.10)")
        self.prov_ip_entry.set_hexpand(True)
        ip_row.append(self.prov_ip_entry)

        self.prov_port_entry = Gtk.Entry()
        self.prov_port_entry.set_text("5555")
        self.prov_port_entry.set_width_chars(6)
        ip_row.append(self.prov_port_entry)

        b_scan = self._make_btn("Scan LAN", "system-search-symbolic")
        b_scan.connect("clicked", self._on_prov_scan_lan)
        ip_row.append(b_scan)

        b_chk = self._make_btn("Cek Kesiapan STB", "emblem-ok-symbolic", primary=True)
        b_chk.connect("clicked", self._on_prov_check)
        ip_row.append(b_chk)
        step1.append(ip_row)

        self.prov_check_lbl = Gtk.Label(
            label="Sambungkan STB di Wi-Fi/LAN yang sama dengan laptop, lalu klik 'Scan LAN' atau 'Cek Kesiapan STB'.",
            xalign=0,
            wrap=True,
        )
        self.prov_check_lbl.add_css_class("card-muted")
        step1.append(self.prov_check_lbl)

        self.prov_check_loading = ModernLoadingBanner(
            "Memeriksa Kesiapan STB...",
            "Mengecek ADB, arsitektur CPU, status root Magisk, dan Tailscale...",
        )
        step1.append(self.prov_check_loading)
        root.append(step1)

        # Step 2: Client Identity & Tailscale Auth Key
        step2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        step2.add_css_class("surface-card")
        s2_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        s2_top.append(self._make_icon_badge("dialog-password-symbolic", "ico-amber", small=True))
        s2_k = Gtk.Label(label="LANGKAH 2 — IDENTITAS KLIEN & KUNCI TAILSCALE", xalign=0)
        s2_k.add_css_class("card-kicker")
        step2.append(s2_top)

        grid = Gtk.Grid(row_spacing=10, column_spacing=12)
        grid.set_column_homogeneous(True)

        self.prov_name_entry = Gtk.Entry()
        self.prov_name_entry.set_placeholder_text("Nama Klien / Label (mis. Pak Budi - Pati)")
        self.prov_group_entry = Gtk.Entry()
        self.prov_group_entry.set_placeholder_text("Grup (mis. Klien Pati)")
        self.prov_group_entry.set_text("Klien")
        self.prov_host_entry = Gtk.Entry()
        self.prov_host_entry.set_placeholder_text("Hostname Tailscale (mis. stb-pak-budi)")
        self.prov_tags_entry = Gtk.Entry()
        self.prov_tags_entry.set_placeholder_text("Opsional Tag (mis. tag:stb — otomatis tanpa expiry!)")

        for idx, (lbl, widget) in enumerate([
            ("Nama di Daftar Aplikasi", self.prov_name_entry),
            ("Grup / Lokasi", self.prov_group_entry),
            ("Hostname Tailscale", self.prov_host_entry),
            ("Tailscale Tag (Opsional)", self.prov_tags_entry),
        ]):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            kl = Gtk.Label(label=lbl, xalign=0)
            kl.add_css_class("kv-key")
            box.append(kl)
            box.append(widget)
            grid.attach(box, idx % 2, idx // 2, 1, 1)
        step2.append(grid)

        key_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        key_lbl = Gtk.Label(
            label="Tailscale Reusable Auth Key (rahasia — hanya dipakai sekali di RAM, tidak pernah disimpan ke disk)",
            xalign=0,
        )
        key_lbl.add_css_class("kv-key")
        self.prov_key_entry = Gtk.PasswordEntry()
        self.prov_key_entry.set_show_peek_icon(True)
        self.prov_key_entry.set_property("placeholder-text", "tskey-auth-...")
        key_box.append(key_lbl)
        key_box.append(self.prov_key_entry)
        step2.append(key_box)

        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        act_row.set_margin_top(6)
        self.prov_run_btn = self._make_btn("Pasang Tailscale di STB (1-Klik)", "network-vpn-symbolic", emerald=True)
        self.prov_run_btn.connect("clicked", self._on_prov_run)
        act_row.append(self.prov_run_btn)

        b_rm_ts = self._make_btn("Hapus Tailscale dari STB", "user-trash-symbolic", danger=True)
        b_rm_ts.connect("clicked", self._on_prov_remove_ts)
        act_row.append(b_rm_ts)
        step2.append(act_row)
        root.append(step2)

        # Progress Card
        self.prov_prog_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.prov_prog_card.add_css_class("surface-card")
        self.prov_prog_card.set_visible(False)

        pt = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.prov_spinner = Gtk.Spinner()
        pt.append(self.prov_spinner)
        self.prov_stage_lbl = Gtk.Label(label="Menyiapkan...", xalign=0, wrap=True)
        self.prov_stage_lbl.add_css_class("card-title")
        self.prov_stage_lbl.set_hexpand(True)
        pt.append(self.prov_stage_lbl)
        self.prov_pct_lbl = Gtk.Label(label="0%")
        self.prov_pct_lbl.add_css_class("mono-chip")
        pt.append(self.prov_pct_lbl)
        self.prov_prog_card.append(pt)

        self.prov_bar = Gtk.ProgressBar()
        self.prov_bar.add_css_class("progress-clean")
        self.prov_prog_card.append(self.prov_bar)

        self.prov_result_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.prov_result_lbl.set_visible(False)
        self.prov_prog_card.append(self.prov_result_lbl)
        root.append(self.prov_prog_card)

        scrolled.set_child(root)
        return scrolled

    def _on_prov_scan_lan(self, *_) -> None:
        def on_pick(ip: str, model: str) -> None:
            self.prov_ip_entry.set_text(ip)
            if not self.prov_name_entry.get_text().strip():
                self.prov_name_entry.set_text(f"{model} ({ip.split('.')[-1]})")
            if not self.prov_host_entry.get_text().strip():
                slug = model.lower().replace(" ", "-")[:18]
                self.prov_host_entry.set_text(f"stb-{slug}-{ip.split('.')[-1]}")
            self._on_prov_check()

        LanScanDialog(self, set(), on_pick_ip=on_pick).present()

    def _safe_prov_port(self) -> int:
        try:
            p = int(self.prov_port_entry.get_text().strip() or "5555")
            return max(1, min(65535, p))
        except ValueError:
            return 5555

    def _on_prov_check(self, *_) -> None:
        ip = self.prov_ip_entry.get_text().strip()
        port = self._safe_prov_port()
        if not ip:
            self._toast("Isi IP LAN STB terlebih dahulu.")
            return
        self.header_spinner.start()
        self.prov_check_lbl.set_label(f"Memeriksa {ip}:{port}...")
        self.prov_check_loading.set_loading(True, f"Memeriksa {ip}:{port}...", "Mengecek ADB, chipset, Magisk, & Tailscale...")

        def worker() -> None:
            chk = inspect_stb_for_provisioning(ip, port)
            GLib.idle_add(self._on_prov_check_done, chk)

        threading.Thread(target=worker, daemon=True).start()

    def _on_prov_check_done(self, chk: ProvisionCheck) -> None:
        self.header_spinner.stop()
        self.prov_check_loading.set_loading(False)
        if not chk.reachable:
            self.prov_check_lbl.set_label(f"Gagal: {chk.error}")
            return
        root_s = f"Root OK ({chk.magisk_ver})" if chk.is_rooted else "BELUM ROOT (Perlu Magisk untuk Tailscale daemon)"
        ts_s = f"Tailscale aktif ({chk.tailscale_ip})" if chk.tailscale_running else ("Terpasang (idle)" if chk.tailscale_installed else "Belum terpasang")
        tun_s = "/dev/net/tun OK" if chk.has_tun else "Userspace mode"
        self.prov_check_lbl.set_label(
            f"Siap: {chk.model} • {chk.android_ver} (SDK {chk.sdk_int}) • Arch: {chk.abi} ({chk.ts_arch}) • {root_s} • {tun_s} • {ts_s}"
        )

    def _on_prov_run(self, *_) -> None:
        if self._provisioning:
            return
        ip = self.prov_ip_entry.get_text().strip()
        port = self._safe_prov_port()
        name = self.prov_name_entry.get_text().strip() or f"STB {ip}"
        group = self.prov_group_entry.get_text().strip() or "Klien"
        hostname = self.prov_host_entry.get_text().strip() or name
        tags = self.prov_tags_entry.get_text().strip()
        auth_key = self.prov_key_entry.get_text().strip()

        if not ip:
            self._toast("Isi IP LAN STB terlebih dahulu.")
            return
        if not auth_key.startswith("tskey-"):
            self._toast("Masukkan Tailscale Auth Key yang valid (diawali tskey-auth-...).")
            return

        self._provisioning = True
        self.prov_run_btn.set_sensitive(False)
        self.prov_prog_card.set_visible(True)
        self.prov_result_lbl.set_visible(False)
        self.prov_spinner.start()

        def worker() -> None:
            def on_p(frac: float, stage: str) -> None:
                GLib.idle_add(self._update_prov_progress, frac, stage)

            res = provision_tailscale_on_stb(ip, port, hostname, auth_key, tags=tags, on_progress=on_p)
            GLib.idle_add(self._on_prov_finished, res, ip, port, name, group)

        threading.Thread(target=worker, daemon=True).start()

    def _update_prov_progress(self, frac: float, stage: str) -> None:
        self.prov_bar.set_fraction(max(0.0, min(1.0, frac)))
        self.prov_pct_lbl.set_label(f"{int(frac * 100)}%")
        self.prov_stage_lbl.set_label(stage)

    def _on_prov_finished(self, res: ProvisionResult, lan_ip: str, port: int, name: str, group: str) -> None:
        self._provisioning = False
        self.prov_run_btn.set_sensitive(True)
        self.prov_spinner.stop()
        self.prov_result_lbl.remove_css_class("result-ok")
        self.prov_result_lbl.remove_css_class("result-err")
        if res.ok:
            self.prov_result_lbl.add_css_class("result-ok")
            self.prov_result_lbl.set_label(
                f"{res.message}\nSTB otomatis disimpan ke Daftar STB (Tailscale: {res.tailscale_ip}, LAN: {lan_ip})."
            )
            # Clear secret from input field immediately after success
            self.prov_key_entry.set_text("")
            existing = self.fleet.find_by_ip(res.tailscale_ip) or self.fleet.find_by_ip(lan_ip)
            dev = existing or StbDevice()
            dev.name = name
            dev.group = group
            dev.lan_ip = lan_ip
            dev.tailscale_ip = res.tailscale_ip
            dev.adb_port = port
            dev.connection_mode = "auto_ts"
            dev.last_model = res.model
            dev.last_android = res.android_ver
            dev.last_sdk = res.sdk_int
            dev.last_abi = res.abi
            dev.last_rooted = res.is_rooted
            self.fleet.upsert(dev)
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._log(f"Provisioning 1-Klik selesai: {name} -> {res.tailscale_ip}")
            self._toast(f"Berhasil! {name} terdaftar di Tailscale ({res.tailscale_ip}).")
        else:
            self.prov_result_lbl.add_css_class("result-err")
            self.prov_result_lbl.set_label(res.message)
            self._log(f"ERROR Provisioning: {res.message}")
            self._toast("Setup Tailscale gagal — lihat detail pesan.")
        self.prov_result_lbl.set_visible(True)

    def _open_web_url(self, url: str) -> None:
        try:
            webbrowser.open(url)
            self._toast("Membuka halaman Tailscale Web Admin Console di browser...")
        except Exception as exc:
            self._toast(f"Gagal membuka browser: {exc}")

    def _on_copy_tag_json(self, *_) -> None:
        snippet = '"tagOwners": {\n  "tag:stb": ["autogroup:admin"]\n},'
        disp = Gdk.Display.get_default()
        if disp:
            disp.get_clipboard().set(snippet)
            self._toast("JSON tag:stb disalin! Tempel di Access controls → JSON editor lalu klik Save.")

    def _on_show_tailscale_guide(self, *_) -> None:
        guide = (
            "PANDUAN CEPAT SETUP TAILSCALE (WEB ADMIN CONSOLE TERBARU)\n"
            "══════════════════════════════════════════════════════════════\n\n"
            "PENTING — BEDA APLIKASI DESKTOP VS WEB ADMIN CONSOLE:\n"
            "• Aplikasi Tailscale di PC/Windows cuma punya menu Devices & Settings\n"
            "  (fungsinya hanya untuk menyambungkan PC ke jaringan Tailscale).\n"
            "• Pembuatan tag:stb dan Auth Key dilakukan di BROWSER lewat\n"
            "  Web Admin Console (https://login.tailscale.com/admin).\n\n"
            "1. PASANG & LOGIN TAILSCALE DI PC (CUKUP SEKALI)\n"
            "   • Daftar gratis di https://tailscale.com (bisa login Google/GitHub).\n"
            "   • Linux: jalankan 'sudo tailscale up' lalu login.\n"
            "   • Windows: install Tailscale for Windows lalu login di tray.\n\n"
            "2. BUAT TAG PERMANEN (Access controls -> JSON editor)\n"
            "   • Klik tombol '1. Buka Web JSON Editor' (atau buka\n"
            "     https://login.tailscale.com/admin/acls/file).\n"
            "   • Di menu kiri terbaru Tailscale: Access controls -> JSON editor.\n"
            "   • Klik '2. Salin JSON tag:stb', tempel di dalam blok { ... } lalu Save:\n"
            '       "tagOwners": {\n'
            '         "tag:stb": ["autogroup:admin"]\n'
            "       },\n"
            "   • Catatan: Selama aturan ACL bawaan belum dihapus, PC langsung bisa\n"
            "     mengakses STB ber-tag:stb tanpa perlu aturan izin tambahan.\n\n"
            "3. BUAT REUSABLE AUTH KEY (Settings -> Keys)\n"
            "   • Klik tombol '3. Buka Web Buat Auth Key' (atau buka\n"
            "     https://login.tailscale.com/admin/settings/keys).\n"
            "   • Klik 'Generate auth key...':\n"
            "     - Centang Reusable (1 kunci untuk banyak STB)\n"
            "     - Centang Tags -> pilih tag:stb\n"
            "     - Salin kunci (tskey-auth-...)\n"
            "   • Catatan masa berlaku 90 hari: Yang expired hanya kunci untuk\n"
            "     mendaftarkan STB BARU. STB yang sudah terdaftar dengan tag:stb\n"
            "     tetap aktif PERMANEN (Key expiry: Never) dan tidak perlu daftar ulang!\n\n"
            "4. PASANG DI STB (1 KLIK — WI-FI / HOTSPOT / LAN)\n"
            "   • Sambungkan PC & STB ke Wi-Fi / Hotspot HP / LAN yang sama.\n"
            "   • Klik 'Scan LAN' -> pilih STB -> 'Cek Kesiapan STB'.\n"
            "   • Isi Nama, Grup, Hostname, Tag (tag:stb), dan tempel Auth Key.\n"
            "   • Klik 'Pasang Tailscale di STB (1-Klik)'.\n"
            "   • Catatan STB Non-Root: Fitur 1-Klik daemon auto-start butuh Magisk.\n"
            "     Untuk STB non-root, cukup pasang aplikasi Tailscale Android biasa\n"
            "     di STB lalu masukkan IP 100.x.x.x-nya di menu Daftar STB.\n"
        )
        self._show_text_dialog("Panduan Setup Tailscale — RIF STB Control", guide)

    def _on_prov_remove_ts(self, *_) -> None:
        ip = self.prov_ip_entry.get_text().strip()
        port = self._safe_prov_port()
        if not ip:
            self._toast("Isi IP STB terlebih dahulu.")
            return
        dlg = Adw.AlertDialog(
            heading="Hapus Tailscale dari STB?",
            body=f"Daemon dan script boot Tailscale di {ip}:{port} (/data/adb/tailscale) akan dihapus bersih.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("rm", "Hapus Tailscale")
        dlg.set_response_appearance("rm", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "rm":
                self._run_bg(lambda: remove_tailscale_from_stb(f"{ip}:{port}"), "Menghapus Tailscale dari STB...")

        dlg.choose(self, None, on_resp)

    # ------------------------------------------------------------------
    # PAGE 2: DASHBOARD (ACTIVE STB — ANIMATED HERO + GAUGES + TILES)
    # ------------------------------------------------------------------
    def _build_dashboard_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(22)
        root.set_margin_end(22)

        # Row 1: Animated Hero Banner
        self.hero_shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.hero_shell.add_css_class("hero-shell")
        self.hero_shell.set_overflow(Gtk.Overflow.HIDDEN)
        hero_shell = self.hero_shell

        hero_overlay = Gtk.Overlay()
        self.hero_wave = HeroWaveCanvas()
        hero_overlay.set_child(self.hero_wave)

        top_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=18)
        top_strip.add_css_class("hero-content")

        if ICON_PNG.exists():
            hero_ico = Gtk.Image.new_from_file(str(ICON_PNG))
            hero_ico.set_pixel_size(58)
            hero_ico.set_valign(Gtk.Align.CENTER)
            top_strip.append(hero_ico)

        left_info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left_info.set_hexpand(True)
        left_info.set_valign(Gtk.Align.CENTER)

        title_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.hero_title = Gtk.Label(label=__app_name__, xalign=0)
        self.hero_title.add_css_class("page-title")
        title_line.append(self.hero_title)

        b_ren_hero = Gtk.Button(icon_name="document-edit-symbolic")
        b_ren_hero.add_css_class("flat")
        b_ren_hero.set_tooltip_text("Rename STB ini")
        b_ren_hero.set_valign(Gtk.Align.CENTER)
        b_ren_hero.connect("clicked", lambda *_: self._open_quick_rename(self._active_device()))
        title_line.append(b_ren_hero)

        self.status_badge = Gtk.Label(label="Menunggu")
        self.status_badge.add_css_class("badge-checking")
        self.status_badge.set_valign(Gtk.Align.CENTER)
        title_line.append(self.status_badge)
        left_info.append(title_line)

        self.hero_subtitle = Gtk.Label(label="Pilih perangkat STB dari Daftar STB untuk mulai mengontrol.", xalign=0)
        self.hero_subtitle.add_css_class("page-subtitle")
        left_info.append(self.hero_subtitle)

        chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chips.set_margin_top(6)
        self.chip_ip = Gtk.Label(label="IP: —")
        self.chip_ip.add_css_class("mono-chip")
        self.chip_route = Gtk.Label(label="Jalur: —")
        self.chip_route.add_css_class("mono-chip")
        self.chip_ping = Gtk.Label(label="Ping: —")
        self.chip_ping.add_css_class("mono-chip")
        self.chip_uptime = Gtk.Label(label="Uptime: —")
        self.chip_uptime.add_css_class("mono-chip")
        for c in (self.chip_ip, self.chip_route, self.chip_ping, self.chip_uptime):
            chips.append(c)
        left_info.append(chips)
        top_strip.append(left_info)

        hero_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hero_actions.set_valign(Gtk.Align.CENTER)

        self.scrcpy_btn = Gtk.Button()
        self.scrcpy_btn.add_css_class("btn-primary")
        self.scrcpy_btn_lbl = Gtk.Label(label="Buka Scrcpy")
        sc_b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        sc_b.append(Gtk.Image.new_from_icon_name("video-display-symbolic"))
        sc_b.append(self.scrcpy_btn_lbl)
        self.scrcpy_btn.set_child(sc_b)
        self.scrcpy_btn.connect("clicked", self._on_scrcpy_clicked)
        hero_actions.append(self.scrcpy_btn)

        self.term_btn = Gtk.Button()
        self.term_btn.add_css_class("btn-emerald")
        tm_b = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
        tm_b.append(Gtk.Image.new_from_icon_name("utilities-terminal-symbolic"))
        tm_b.append(Gtk.Label(label="Terminal STB"))
        self.term_btn.set_child(tm_b)
        self.term_btn.connect("clicked", self._on_terminal_clicked)
        hero_actions.append(self.term_btn)

        top_strip.append(hero_actions)
        hero_overlay.add_overlay(top_strip)
        hero_overlay.set_measure_overlay(top_strip, True)
        hero_shell.append(hero_overlay)
        root.append(hero_shell)

        self.dash_loading_bar = ModernLoadingBar()
        self.dash_loading_bar.set_visible(False)
        root.append(self.dash_loading_bar)

        self._dash_ctrl_widgets.extend([self.scrcpy_btn, self.term_btn])

        # Row 1B: Offline Highlight Banner (visible only when STB is offline)
        self.offline_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.offline_banner.add_css_class("offline-banner")
        self.offline_banner.set_visible(False)
        self.offline_banner.append(self._make_icon_badge("dialog-warning-symbolic", "ico-coral"))

        ob_txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        ob_txt.set_hexpand(True)
        ob_txt.set_valign(Gtk.Align.CENTER)
        self.offline_banner_title = Gtk.Label(label="STB Sedang Mati / Offline", xalign=0)
        self.offline_banner_title.add_css_class("offline-banner-title")
        self.offline_banner_sub = Gtk.Label(
            label="Tombol kontrol dinonaktifkan sementara hingga STB kembali tersambung. Pastikan STB menyala dan koneksi Wi-Fi / LAN / Tailscale aktif.",
            xalign=0,
            wrap=True,
        )
        self.offline_banner_sub.add_css_class("offline-banner-sub")
        ob_txt.append(self.offline_banner_title)
        ob_txt.append(self.offline_banner_sub)
        self.offline_banner.append(ob_txt)

        b_retry = self._make_btn("Coba Sambungkan Ulang", "view-refresh-symbolic", primary=True)
        b_retry.set_valign(Gtk.Align.CENTER)
        b_retry.connect("clicked", lambda *_: self.refresh_status(manual=True))
        self.offline_banner.append(b_retry)
        root.append(self.offline_banner)

        # Row 2: Active TV App + Hardware Gauges
        mid_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)

        now_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        now_card.add_css_class("surface-card")
        now_card.set_hexpand(True)

        now_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.now_icon_badge = self._make_icon_badge("tv-symbolic", "ico-sky", small=True)
        now_hdr.append(self.now_icon_badge)
        nk = Gtk.Label(label="AKTIF DI LAYAR TV", xalign=0)
        nk.add_css_class("card-kicker")
        nk.set_hexpand(True)
        now_hdr.append(nk)

        self.now_mode_badge = Gtk.Label(label="Menunggu")
        self.now_mode_badge.add_css_class("badge-neutral")
        self.now_mode_badge.set_valign(Gtk.Align.CENTER)
        now_hdr.append(self.now_mode_badge)
        now_card.append(now_hdr)

        # Modern Inner Showcase Box with Colored Left Accent
        self.now_showcase = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.now_showcase.add_css_class("now-showcase")

        now_title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self.live_bars = LiveActivityBars()
        now_title_row.append(self.live_bars)

        now_name_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        now_name_col.set_hexpand(True)
        self.now_app_lbl = Gtk.Label(label="—", xalign=0)
        self.now_app_lbl.add_css_class("now-app-title")
        self.now_app_lbl.set_ellipsize(3)
        now_name_col.append(self.now_app_lbl)

        pkg_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.now_pkg_lbl = Gtk.Label(label="—", xalign=0)
        self.now_pkg_lbl.add_css_class("now-pkg-chip")
        self.now_pkg_lbl.set_ellipsize(3)
        pkg_row.append(self.now_pkg_lbl)
        now_name_col.append(pkg_row)
        now_title_row.append(now_name_col)
        self.now_showcase.append(now_title_row)

        self.now_hint_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.now_hint_box.add_css_class("now-video-notice")
        self.now_hint_box.set_visible(False)
        hint_ico = Gtk.Image.new_from_icon_name("dialog-information-symbolic")
        hint_ico.set_pixel_size(14)
        hint_ico.set_valign(Gtk.Align.START)
        hint_ico.set_margin_top(2)
        self.now_hint_box.append(hint_ico)
        self.now_hint_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.now_hint_lbl.set_hexpand(True)
        self.now_hint_box.append(self.now_hint_lbl)
        self.now_showcase.append(self.now_hint_box)
        now_card.append(self.now_showcase)

        # Uniform 3-Column Modern Action Dock
        now_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        now_btns.set_homogeneous(True)

        def _make_dock_btn(label: str, icon: str, extra_cls: str) -> Gtk.Button:
            b = Gtk.Button()
            b.add_css_class("now-dock-btn")
            b.add_css_class(extra_cls)
            hb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=7)
            hb.set_halign(Gtk.Align.CENTER)
            hb.append(Gtk.Image.new_from_icon_name(icon))
            hb.append(Gtk.Label(label=label))
            b.set_child(hb)
            return b

        self.btn_home_now = _make_dock_btn("Ke Home TV", "go-home-symbolic", "now-dock-home")
        self.btn_home_now.connect("clicked", lambda *_: self._send_key("KEYCODE_HOME"))
        self.btn_stop_now = _make_dock_btn("Hentikan App", "process-stop-symbolic", "now-dock-stop")
        self.btn_stop_now.connect("clicked", self._on_stop_foreground_app)
        self.record_btn = _make_dock_btn("Rekam Layar", "media-record-symbolic", "now-dock-rec")
        self.record_btn.connect("clicked", self._on_record_clicked)
        now_btns.append(self.btn_home_now)
        now_btns.append(self.btn_stop_now)
        now_btns.append(self.record_btn)
        self._dash_ctrl_widgets.extend([self.btn_home_now, self.btn_stop_now, self.record_btn])
        now_card.append(now_btns)

        # Clean Wrapping Recent Apps Shelf
        self.recent_apps_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.recent_apps_wrap.add_css_class("now-recent-sep")
        self.recent_apps_wrap.set_visible(False)
        rk = Gtk.Label(label="TERAKHIR DIBUKA", xalign=0)
        rk.add_css_class("card-kicker")
        self.recent_apps_wrap.append(rk)
        self.recent_apps_flow = Gtk.FlowBox()
        self.recent_apps_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        self.recent_apps_flow.set_row_spacing(6)
        self.recent_apps_flow.set_column_spacing(6)
        self.recent_apps_flow.set_max_children_per_line(6)
        self.recent_apps_wrap.append(self.recent_apps_flow)
        now_card.append(self.recent_apps_wrap)
        mid_row.append(now_card)

        # Hardware Gauges
        hw_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        hw_card.add_css_class("surface-card")
        hw_card.set_hexpand(True)

        hw_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        hw_hdr.append(self._make_icon_badge("utilities-system-monitor-symbolic", "ico-teal", small=True))
        hk = Gtk.Label(label="KONDISI HARDWARE STB", xalign=0)
        hk.add_css_class("card-kicker")
        hk.set_hexpand(True)
        hw_hdr.append(hk)

        self.hw_sub_lbl = Gtk.Label(label="Snapshot: —")
        self.hw_sub_lbl.add_css_class("card-muted")
        self.hw_sub_lbl.set_valign(Gtk.Align.CENTER)
        hw_hdr.append(self.hw_sub_lbl)
        hw_card.append(hw_hdr)

        g_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        g_row.set_homogeneous(True)
        self.gauge_temp = StudioGauge("SUHU CPU", (0.06, 0.78, 0.56), (0.22, 0.74, 0.97), size=132)
        self.gauge_ram = StudioGauge("MEMORI RAM", (0.15, 0.39, 0.92), (0.22, 0.74, 0.97), size=132)
        self.gauge_disk = StudioGauge("STORAGE", (0.05, 0.58, 0.53), (0.20, 0.83, 0.60), size=132)
        g_row.append(self.gauge_temp)
        g_row.append(self.gauge_ram)
        g_row.append(self.gauge_disk)
        hw_card.append(g_row)

        self.cpu_freq_lbl = Gtk.Label(label="CPU: —  •  Scrcpy: Auto", xalign=0)
        self.cpu_freq_lbl.add_css_class("card-muted")
        hw_card.append(self.cpu_freq_lbl)
        mid_row.append(hw_card)

        root.append(mid_row)

        # Row 3: Tactile Control Center Tiles
        ctrl_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        ctrl_card.add_css_class("surface-card-tight")

        c_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        c_top.append(self._make_icon_badge("preferences-system-symbolic", "ico-blue", small=True))
        ck = Gtk.Label(label="KONTROL CEPAT", xalign=0)
        ck.add_css_class("card-kicker")
        ck.set_hexpand(True)
        c_top.append(ck)

        self.open_ss_btn = Gtk.Button(label="Buka Screenshot Terakhir")
        self.open_ss_btn.add_css_class("btn-secondary")
        self.open_ss_btn.set_visible(False)
        self.open_ss_btn.connect("clicked", self._on_open_last_screenshot)
        c_top.append(self.open_ss_btn)
        ctrl_card.append(c_top)

        c_flow = Gtk.FlowBox()
        c_flow.set_selection_mode(Gtk.SelectionMode.NONE)
        c_flow.set_homogeneous(True)
        c_flow.set_row_spacing(10)
        c_flow.set_column_spacing(10)
        c_flow.set_max_children_per_line(4)
        c_flow.set_min_children_per_line(2)

        for title, sub, icon, badge_cls, cb, danger in [
            ("Vol -", "Turunkan suara", "audio-volume-low-symbolic", "ico-sky", lambda *_: self._send_key("KEYCODE_VOLUME_DOWN"), False),
            ("Mute", "Bisukan audio TV", "audio-volume-muted-symbolic", "ico-amber", lambda *_: self._send_key("KEYCODE_VOLUME_MUTE"), False),
            ("Vol +", "Naikkan suara", "audio-volume-high-symbolic", "ico-sky", lambda *_: self._send_key("KEYCODE_VOLUME_UP"), False),
            ("Screenshot", "Tangkap layar TV", "camera-photo-symbolic", "ico-teal", self._on_screenshot, False),
            ("Install APK", "Silent install / update", "package-x-generic-symbolic", "ico-emerald", lambda *_: (self._switch_page("apk"), self._on_install_apk()), False),
            ("Aplikasi", "Kelola & hapus app", "application-x-executable-symbolic", "ico-blue", lambda *_: self._switch_page("apps"), False),
            ("Bersihkan RAM", "Kosongkan cache", "edit-clear-all-symbolic", "ico-teal", self._on_clear_ram, False),
            ("Kirim File", "Upload ke STB", "document-send-symbolic", "ico-sky", self._on_push_file, False),
            ("Settings TV", "Setelan Android", "emblem-system-symbolic", "ico-blue", self._on_open_tv_settings, False),
            ("Restart Tailscale", "Segarkan VPN STB", "network-transmit-receive-symbolic", "ico-amber", self._on_restart_tailscale, False),
            ("Sleep / Wake", "Standby layar TV", "weather-clear-night-symbolic", "ico-amber", lambda *_: self._send_key("KEYCODE_POWER"), False),
            ("Reboot STB", "Restart perangkat", "system-reboot-symbolic", "ico-coral", self._on_reboot_stb, True),
        ]:
            btn = self._make_tile_btn(title, sub, icon, badge_cls, danger=danger)
            btn.connect("clicked", cb)
            self._dash_ctrl_widgets.append(btn)
            c_flow.append(btn)
        ctrl_card.append(c_flow)
        root.append(ctrl_card)

        # Row 4: Activity Log
        log_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        log_card.add_css_class("surface-card-tight")

        l_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lk = Gtk.Label(label="LOG AKTIVITAS", xalign=0)
        lk.add_css_class("card-kicker")
        lk.set_hexpand(True)
        l_top.append(lk)

        clr_btn = Gtk.Button(label="Bersihkan")
        clr_btn.add_css_class("flat")
        clr_btn.connect("clicked", lambda *_: self.log_buffer.set_text(""))
        l_top.append(clr_btn)
        log_card.append(l_top)

        log_scroll = Gtk.ScrolledWindow()
        log_scroll.set_min_content_height(95)
        log_scroll.set_max_content_height(140)
        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.add_css_class("log-box")
        self.log_buffer = self.log_view.get_buffer()
        log_scroll.set_child(self.log_view)
        log_card.append(log_scroll)
        root.append(log_card)

        scrolled.set_child(root)
        return scrolled

    # ------------------------------------------------------------------
    # PAGE 3: APLIKASI TERINSTALL
    # ------------------------------------------------------------------
    def _build_apps_page(self) -> Gtk.Widget:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(22)
        root.set_margin_end(22)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hdr.append(self._make_icon_badge("application-x-executable-symbolic", "ico-blue"))
        ht = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        ht.set_hexpand(True)
        t1 = Gtk.Label(label="Aplikasi Terinstall di STB", xalign=0)
        t1.add_css_class("page-title")
        t2 = Gtk.Label(
            label="Lihat versi aplikasi, buka, bersihkan cache, atau hapus aplikasi pihak ketiga (aplikasi sistem dilindungi).",
            xalign=0,
            wrap=True,
        )
        t2.add_css_class("page-subtitle")
        ht.append(t1)
        ht.append(t2)
        hdr.append(ht)

        inst_btn = self._make_btn("Install / Update APK", "list-add-symbolic", emerald=True)
        inst_btn.connect("clicked", lambda *_: (self._switch_page("apk"), self._on_install_apk()))
        hdr.append(inst_btn)

        ref_btn = self._make_btn("Muat Ulang", "view-refresh-symbolic")
        ref_btn.connect("clicked", lambda *_: self._load_installed_apps())
        hdr.append(ref_btn)
        root.append(hdr)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        toolbar.add_css_class("surface-card-tight")

        seg = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=2)
        seg.add_css_class("seg-container")
        for fkey, flbl in [
            ("user", "Aplikasi Biasa"),
            ("system", "Aplikasi Sistem"),
            ("all", "Semua"),
        ]:
            b = Gtk.Button(label=flbl)
            b.add_css_class("seg-btn")
            if fkey == self._app_filter:
                b.add_css_class("seg-btn-active")
            b.connect("clicked", lambda _, k=fkey: self._set_app_filter(k))
            self._app_filter_btns[fkey] = b
            seg.append(b)
        toolbar.append(seg)

        self.app_search_entry = Gtk.SearchEntry()
        self.app_search_entry.set_placeholder_text("Cari nama aplikasi, paket, atau versi...")
        self.app_search_entry.set_hexpand(True)
        self.app_search_entry.connect("search-changed", lambda *_: self._render_installed_apps())
        toolbar.append(self.app_search_entry)

        self.apps_count_badge = Gtk.Label(label="0 aplikasi")
        self.apps_count_badge.add_css_class("badge-neutral")
        toolbar.append(self.apps_count_badge)
        root.append(toolbar)

        list_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        list_card.add_css_class("surface-card")
        list_card.set_vexpand(True)

        self.apps_loading = ModernLoadingBanner(
            "Memuat Daftar Aplikasi & Versi dari STB...",
            "Mengambil paket aplikasi biasa dan aplikasi sistem lewat ADB...",
        )
        list_card.append(self.apps_loading)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.apps_listbox = Gtk.ListBox()
        self.apps_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.apps_listbox.add_css_class("boxed-list")

        ph = Gtk.Label(label="Klik 'Muat Ulang' untuk menampilkan seluruh aplikasi beserta versinya.")
        ph.add_css_class("card-muted")
        ph.set_margin_top(36)
        ph.set_margin_bottom(36)
        self.apps_listbox.set_placeholder(ph)
        scroll.set_child(self.apps_listbox)
        list_card.append(scroll)
        root.append(list_card)
        return root

    def _set_app_filter(self, fkey: str) -> None:
        self._app_filter = fkey
        for k, btn in self._app_filter_btns.items():
            if k == fkey:
                btn.add_css_class("seg-btn-active")
            else:
                btn.remove_css_class("seg-btn-active")
        self._render_installed_apps()

    def _load_installed_apps(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.header_spinner.start()
        self.apps_loading.set_loading(
            True,
            "Memuat Daftar Aplikasi & Versi dari STB...",
            f"Menghubungi {serial} — harap tunggu sebentar...",
        )

        def worker() -> None:
            apps = list_installed_apps(serial)
            GLib.idle_add(self._on_installed_apps_loaded, apps)

        threading.Thread(target=worker, daemon=True).start()

    def _on_installed_apps_loaded(self, apps: list[InstalledApp]) -> None:
        self.header_spinner.stop()
        self.apps_loading.set_loading(False)
        self._installed_apps = apps
        user_cnt = sum(1 for a in apps if not a.is_system)
        sys_cnt = sum(1 for a in apps if a.is_system)
        self._app_filter_btns["user"].set_label(f"Aplikasi Biasa ({user_cnt})")
        self._app_filter_btns["system"].set_label(f"Aplikasi Sistem ({sys_cnt})")
        self._app_filter_btns["all"].set_label(f"Semua ({len(apps)})")
        self._render_installed_apps()
        self._start_app_icon_loader(apps)
        self._log(f"Memuat {len(apps)} aplikasi ({user_cnt} biasa, {sys_cnt} sistem).")

    def _start_app_icon_loader(self, apps: list[InstalledApp]) -> None:
        serial = self._active_serial()
        if not serial:
            return
        self._icon_load_gen += 1
        gen = self._icon_load_gen
        targets = [a for a in apps if not a.is_system and not get_cached_app_icon(a.package)]
        if not targets:
            return

        def worker() -> None:
            for app in targets:
                if gen != self._icon_load_gen:
                    return
                p = fetch_app_icon(serial, app.package, apk_path=app.apk_path)
                if p and gen == self._icon_load_gen:
                    GLib.idle_add(self._apply_app_icon_slot, app.package, str(p))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_app_icon_slot(self, pkg: str, img_path: str) -> None:
        slot = self._app_icon_slots.get(pkg)
        if slot is None:
            return
        try:
            pic = Gtk.Picture.new_for_filename(img_path)
            pic.set_content_fit(Gtk.ContentFit.COVER)
            pic.set_size_request(38, 38)
            ch = slot.get_first_child()
            while ch is not None:
                nxt = ch.get_next_sibling()
                slot.remove(ch)
                ch = nxt
            for cls in ("icon-badge", "ico-sky", "ico-emerald", "ico-amber", "ico-coral", "ico-teal", "ico-blue"):
                slot.remove_css_class(cls)
            slot.add_css_class("app-icon-frame")
            slot.append(pic)
        except Exception:
            pass

    def _make_app_icon_slot(self, app: InstalledApp) -> Gtk.Box:
        slot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        slot.set_size_request(38, 38)
        slot.set_hexpand(False)
        slot.set_vexpand(False)
        slot.set_halign(Gtk.Align.CENTER)
        slot.set_valign(Gtk.Align.CENTER)
        slot.set_overflow(Gtk.Overflow.HIDDEN)

        cached = get_cached_app_icon(app.package)
        if cached:
            try:
                pic = Gtk.Picture.new_for_filename(str(cached))
                pic.set_content_fit(Gtk.ContentFit.COVER)
                pic.set_size_request(38, 38)
                slot.add_css_class("app-icon-frame")
                slot.append(pic)
                self._app_icon_slots[app.package] = slot
                return slot
            except Exception:
                pass

        mono, tone = app_monogram_info(app.name, app.is_system)
        slot.add_css_class("icon-badge")
        slot.add_css_class(f"ico-{tone}")
        ml = Gtk.Label(label=mono)
        ml.add_css_class("app-mono-lbl")
        ml.set_halign(Gtk.Align.CENTER)
        ml.set_valign(Gtk.Align.CENTER)
        ml.set_hexpand(True)
        ml.set_vexpand(True)
        slot.append(ml)
        self._app_icon_slots[app.package] = slot
        return slot

    def _launch_scrcpy_for_app(self, serial: str, app: InstalledApp) -> None:
        if self.status.sdk_int >= 29:
            self._spawn_scrcpy_app(serial, app, virtual_display=True)
            return

        dlg = Adw.AlertDialog(
            heading="Virtual Display Mandiri Butuh Android 10+",
            body=(
                f"STB ini menjalankan {self.status.android_ver or 'Android 9'} (SDK {self.status.sdk_int or 28}), "
                "sehingga sistem Android belum mendukung layar virtual terpisah (--new-display) tanpa mengganggu layar TV.\n\n"
                f"Mau tetap buka '{app.name}' di TV lalu langsung tampilkan Scrcpy?"
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("open", "Buka di TV + Scrcpy")
        dlg.set_response_appearance("open", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "open":
                self._run_bg(lambda: launch_app(serial, app.package), f"Membuka {app.name} di TV...")
                GLib.timeout_add(700, lambda: (self._spawn_scrcpy_app(serial, app, virtual_display=False), False)[1])

        dlg.choose(self, None, on_resp)

    def _spawn_scrcpy_app(self, serial: str, app: InstalledApp, virtual_display: bool) -> None:
        try:
            cmd = build_scrcpy_app_command(
                self.cfg, serial, app.name, app.package, status=self.status, virtual_display=virtual_display
            )
        except Exception as exc:
            self._toast(str(exc))
            return
        mode_s = "mandiri (Virtual Display tanpa mengganggu TV)" if virtual_display else "di layar TV"
        self._log(f"Membuka {app.name} via Scrcpy {mode_s}...")
        self._toast(f"Membuka {app.name} di Scrcpy {mode_s}...")

        def runner() -> None:
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                _, err = proc.communicate()
                if proc.returncode not in (0, -15, 143):
                    last = (err or "").strip().splitlines()[-1:] or [f"Exit {proc.returncode}"]
                    GLib.idle_add(self._toast, f"Scrcpy ({app.name}): {last[0]}")
            except Exception as exc:
                GLib.idle_add(self._toast, f"Gagal membuka Scrcpy: {exc}")

        threading.Thread(target=runner, daemon=True).start()

    def _render_installed_apps(self) -> None:
        self._app_icon_slots.clear()
        child = self.apps_listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.apps_listbox.remove(child)
            child = nxt

        query = self.app_search_entry.get_text().strip().lower()
        serial = self._active_serial()
        filtered = [
            app
            for app in self._installed_apps
            if not (self._app_filter == "user" and app.is_system)
            and not (self._app_filter == "system" and not app.is_system)
            and (
                not query
                or query in app.name.lower()
                or query in app.package.lower()
                or query in app.version.lower()
            )
        ]
        self.apps_count_badge.set_label(f"{len(filtered)} aplikasi")

        for app in filtered:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            row.add_css_class("list-row-pad")
            row.append(self._make_app_icon_slot(app))

            info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info_col.set_hexpand(True)

            name_line = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            nl = Gtk.Label(label=app.name, xalign=0)
            nl.add_css_class("card-title")
            nl.set_ellipsize(3)
            name_line.append(nl)

            tb = Gtk.Label(label="Sistem" if app.is_system else "Biasa")
            tb.add_css_class("badge-system" if app.is_system else "badge-user")
            name_line.append(tb)

            vl = Gtk.Label(label=f"v{app.version}" if app.version and app.version != "-" else "v-")
            vl.add_css_class("version-pill")
            name_line.append(vl)
            info_col.append(name_line)

            pl = Gtk.Label(label=app.package, xalign=0)
            pl.add_css_class("card-muted")
            pl.set_ellipsize(3)
            info_col.append(pl)
            row.append(info_col)

            act = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            act.set_valign(Gtk.Align.CENTER)

            ob_tv = self._make_btn("Buka di TV", "tv-symbolic")
            ob_tv.set_tooltip_text(f"Buka {app.name} langsung di layar TV")
            ob_tv.connect("clicked", lambda _, p=app.package: self._run_bg(lambda: launch_app(serial, p)))
            act.append(ob_tv)

            ob_sc = self._make_btn("Scrcpy", "video-display-symbolic", primary=True)
            ob_sc.set_tooltip_text(
                f"Buka {app.name} mandiri di jendela Scrcpy (Virtual Display Android 10+ tanpa mengganggu TV)"
            )
            ob_sc.connect("clicked", lambda _, a=app: self._launch_scrcpy_for_app(serial, a))
            act.append(ob_sc)

            sb = Gtk.Button(icon_name="process-stop-symbolic")
            sb.set_tooltip_text(f"Paksa berhenti {app.name}")
            sb.add_css_class("btn-secondary")
            sb.connect("clicked", lambda _, p=app.package: self._run_bg(lambda: force_stop_app(serial, p)))
            act.append(sb)

            cb = Gtk.Button(icon_name="edit-clear-all-symbolic")
            cb.set_tooltip_text(f"Hapus cache {app.name}")
            cb.add_css_class("btn-secondary")
            cb.connect("clicked", lambda _, p=app.package: self._run_bg(lambda: clear_app_cache(serial, p)))
            act.append(cb)

            if not app.is_system:
                db = self._make_btn("Hapus", "user-trash-symbolic", danger=True)
                db.connect("clicked", lambda _, a=app: self._confirm_uninstall_app(serial, a))
                act.append(db)
            else:
                lock = Gtk.Image.new_from_icon_name("changes-prevent-symbolic")
                lock.set_tooltip_text("Aplikasi sistem dilindungi")
                lock.set_margin_start(6)
                lock.set_margin_end(4)
                act.append(lock)

            row.append(act)
            self.apps_listbox.append(row)

    def _confirm_uninstall_app(self, serial: str, app: InstalledApp) -> None:
        dev_name = self._active_device().name if self._active_device() else "STB"
        dlg = Adw.AlertDialog(
            heading=f"Hapus {app.name}?",
            body=f"Aplikasi pihak ketiga berikut akan dihapus permanen dari {dev_name}:\n\nNama: {app.name}\nPaket: {app.package}\nVersi: v{app.version}",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("uninstall", "Hapus Aplikasi")
        dlg.set_response_appearance("uninstall", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "uninstall":
                self._run_bg(
                    lambda: uninstall_app(serial, app.package),
                    f"Menghapus {app.name}...",
                    on_done=lambda ok, _: self._load_installed_apps() if ok else None,
                )

        dlg.choose(self, None, on_resp)

    # ------------------------------------------------------------------
    # PAGE 4: SILENT APK INSTALLER & UPDATER
    # ------------------------------------------------------------------
    def _build_apk_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(22)
        root.set_margin_end(22)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        card.add_css_class("surface-card")
        card.append(self._make_icon_badge("package-x-generic-symbolic", "ico-emerald"))

        txt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        txt.set_hexpand(True)
        t1 = Gtk.Label(label="Install & Update APK Otomatis", xalign=0)
        t1.add_css_class("page-title")
        t2 = Gtk.Label(
            label="Pilih 1 atau beberapa file .apk untuk STB aktif (otomatis silent via Root pm install, atau fallback ADB untuk STB non-root). Untuk banyak STB sekaligus, gunakan Batch Install APK di Daftar STB.",
            xalign=0,
            wrap=True,
        )
        t2.add_css_class("page-subtitle")
        txt.append(t1)
        txt.append(t2)
        card.append(txt)

        self.apk_pick_btn = self._make_btn("Pilih File APK", "document-open-symbolic", emerald=True)
        self.apk_pick_btn.set_valign(Gtk.Align.CENTER)
        self.apk_pick_btn.connect("clicked", self._on_install_apk)
        card.append(self.apk_pick_btn)
        root.append(card)

        self.apk_prog_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.apk_prog_card.add_css_class("surface-card")
        self.apk_prog_card.set_visible(False)

        pt = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.apk_spinner = Gtk.Spinner()
        pt.append(self.apk_spinner)
        self.apk_file_lbl = Gtk.Label(label="Menyiapkan...", xalign=0)
        self.apk_file_lbl.add_css_class("card-title")
        self.apk_file_lbl.set_hexpand(True)
        pt.append(self.apk_file_lbl)
        self.apk_pct_lbl = Gtk.Label(label="0%")
        self.apk_pct_lbl.add_css_class("mono-chip")
        pt.append(self.apk_pct_lbl)
        self.apk_prog_card.append(pt)

        self.apk_bar = Gtk.ProgressBar()
        self.apk_bar.add_css_class("progress-clean")
        self.apk_prog_card.append(self.apk_bar)

        self.apk_stage_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.apk_stage_lbl.add_css_class("card-muted")
        self.apk_prog_card.append(self.apk_stage_lbl)

        self.apk_result_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.apk_result_lbl.set_visible(False)
        self.apk_prog_card.append(self.apk_result_lbl)
        root.append(self.apk_prog_card)

        hist_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hist_card.add_css_class("surface-card")
        hk = Gtk.Label(label="RIWAYAT INSTALL SESI INI", xalign=0)
        hk.add_css_class("card-kicker")
        hist_card.append(hk)

        self.apk_history_list = Gtk.ListBox()
        self.apk_history_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.apk_history_list.add_css_class("boxed-list")
        h_ph = Gtk.Label(label="Belum ada APK yang diinstall pada sesi ini.")
        h_ph.add_css_class("card-muted")
        h_ph.set_margin_top(24)
        h_ph.set_margin_bottom(24)
        self.apk_history_list.set_placeholder(h_ph)
        hist_card.append(self.apk_history_list)
        root.append(hist_card)

        scrolled.set_child(root)
        return scrolled

    # ------------------------------------------------------------------
    # PAGE 5: REMOTE TV
    # ------------------------------------------------------------------
    def _build_remote_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=16)
        outer.set_margin_top(18)
        outer.set_margin_bottom(24)
        outer.set_margin_start(22)
        outer.set_margin_end(22)

        left_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        left_card.add_css_class("surface-card")
        left_card.set_size_request(330, -1)

        lhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lhdr.append(self._make_icon_badge("input-gaming-symbolic", "ico-sky", small=True))
        lk = Gtk.Label(label="NAVIGASI ANDROID TV", xalign=0)
        lk.add_css_class("card-kicker")
        lhdr.append(lk)
        left_card.append(lhdr)

        dpad_grid = Gtk.Grid(row_spacing=10, column_spacing=10)
        dpad_grid.set_halign(Gtk.Align.CENTER)
        dpad_grid.attach(self._make_dpad_btn("go-up-symbolic", "KEYCODE_DPAD_UP"), 1, 0, 1, 1)
        dpad_grid.attach(self._make_dpad_btn("go-previous-symbolic", "KEYCODE_DPAD_LEFT"), 0, 1, 1, 1)
        dpad_grid.attach(self._make_dpad_btn("OK", "KEYCODE_DPAD_CENTER", is_ok=True), 1, 1, 1, 1)
        dpad_grid.attach(self._make_dpad_btn("go-next-symbolic", "KEYCODE_DPAD_RIGHT"), 2, 1, 1, 1)
        dpad_grid.attach(self._make_dpad_btn("go-down-symbolic", "KEYCODE_DPAD_DOWN"), 1, 2, 1, 1)
        left_card.append(dpad_grid)

        for row_items in [
            [("Kembali", "KEYCODE_BACK", False), ("Home", "KEYCODE_HOME", False), ("Menu", "KEYCODE_MENU", False), ("Power", "KEYCODE_POWER", True)],
            [("Vol -", "KEYCODE_VOLUME_DOWN", False), ("Mute", "KEYCODE_VOLUME_MUTE", False), ("Vol +", "KEYCODE_VOLUME_UP", False)],
        ]:
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            r.set_homogeneous(True)
            for lbl, key, danger in row_items:
                b = Gtk.Button(label=lbl)
                b.add_css_class("btn-danger" if danger else "btn-secondary")
                b.connect("clicked", lambda _, k=key: self._send_key(k))
                r.append(b)
            left_card.append(r)

        media_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        media_row.set_homogeneous(True)
        for icon_n, tip, key in [
            ("media-skip-backward-symbolic", "Sebelumnya", "KEYCODE_MEDIA_PREVIOUS"),
            ("media-playback-start-symbolic", "Play / Pause", "KEYCODE_MEDIA_PLAY_PAUSE"),
            ("media-skip-forward-symbolic", "Berikutnya", "KEYCODE_MEDIA_NEXT"),
        ]:
            b = Gtk.Button(icon_name=icon_n)
            b.set_tooltip_text(tip)
            b.add_css_class("btn-secondary")
            b.connect("clicked", lambda _, k=key: self._send_key(k))
            media_row.append(b)
        left_card.append(media_row)

        extra_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        extra_row.set_homogeneous(True)
        for lbl, cb in [
            ("Settings", self._on_open_tv_settings),
            ("Recents", lambda *_: self._send_key("KEYCODE_APP_SWITCH")),
            ("Wake", lambda *_: self._send_key("KEYCODE_WAKEUP")),
        ]:
            b = Gtk.Button(label=lbl)
            b.add_css_class("btn-secondary")
            b.connect("clicked", cb)
            extra_row.append(b)
        left_card.append(extra_row)
        outer.append(left_card)

        right_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        right_col.set_hexpand(True)

        text_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        text_card.add_css_class("surface-card")
        thdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        thdr.append(self._make_icon_badge("input-keyboard-symbolic", "ico-teal", small=True))
        tk = Gtk.Label(label="KETIK TEKS KE LAYAR TV", xalign=0)
        tk.add_css_class("card-kicker")
        thdr.append(tk)
        text_card.append(thdr)

        self.tv_text_entry = Gtk.Entry()
        self.tv_text_entry.set_placeholder_text("Ketik teks lalu tekan Enter...")
        self.tv_text_entry.connect("activate", lambda *_: self._on_send_text(press_enter=True))
        text_card.append(self.tv_text_entry)

        t_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        for lbl, cls, cb in [
            ("Kirim Teks", "btn-secondary", lambda *_: self._on_send_text(press_enter=False)),
            ("Kirim + Enter", "btn-primary", lambda *_: self._on_send_text(press_enter=True)),
            ("Backspace", "btn-secondary", lambda *_: self._send_key("KEYCODE_DEL")),
        ]:
            b = Gtk.Button(label=lbl)
            b.add_css_class(cls)
            b.connect("clicked", cb)
            t_btns.append(b)
        text_card.append(t_btns)
        right_col.append(text_card)

        url_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        url_card.add_css_class("surface-card")
        uhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        uhdr.append(self._make_icon_badge("web-browser-symbolic", "ico-amber", small=True))
        uk = Gtk.Label(label="BUKA LINK / VIDEO LANGSUNG DI TV", xalign=0)
        uk.add_css_class("card-kicker")
        uhdr.append(uk)
        url_card.append(uhdr)

        url_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.tv_url_entry = Gtk.Entry()
        self.tv_url_entry.set_placeholder_text("https://youtu.be/... atau alamat web")
        self.tv_url_entry.set_hexpand(True)
        self.tv_url_entry.connect("activate", self._on_open_url)
        url_row.append(self.tv_url_entry)
        b_open_url = Gtk.Button(label="Buka di TV")
        b_open_url.add_css_class("btn-primary")
        b_open_url.connect("clicked", self._on_open_url)
        url_row.append(b_open_url)
        url_card.append(url_row)
        right_col.append(url_card)

        outer.append(right_col)
        scrolled.set_child(outer)
        return scrolled

    # ------------------------------------------------------------------
    # PAGE 5B: KUNCI STB, TIMER TIDUR & JADWAL JAM MALAM (SEWA / PARENTAL)
    # ------------------------------------------------------------------
    def _build_lock_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(22)
        root.set_margin_end(22)

        # Header & Instant Lock/Unlock Card
        lock_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        lock_card.add_css_class("surface-card")

        lhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        lhdr.append(self._make_icon_badge("changes-prevent-symbolic", "ico-coral"))
        lt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        lt.set_hexpand(True)
        t1 = Gtk.Label(label="Kunci STB & Kontrol Sewa / Orang Tua", xalign=0)
        t1.add_css_class("page-title")
        t2 = Gtk.Label(
            label="Bekukan aplikasi hiburan (YouTube, MeeTube, IPTV, dll.) dari jarak jauh, tidurkan/matikan STB, atau atur jadwal jam malam otomatis. Tailscale & akses admin tetap aktif 100%.",
            xalign=0,
            wrap=True,
        )
        t2.add_css_class("page-subtitle")
        lt.append(t1)
        lt.append(t2)
        lhdr.append(lt)

        self.lock_status_badge = Gtk.Label(label="Normal")
        self.lock_status_badge.add_css_class("badge-online")
        self.lock_status_badge.set_valign(Gtk.Align.CENTER)
        lhdr.append(self.lock_status_badge)
        lock_card.append(lhdr)

        self.lock_detail_lbl = Gtk.Label(
            label="Klik 'Cek Status Kunci' untuk membaca status kunci, timer, dan jadwal aktif di STB.",
            xalign=0,
            wrap=True,
        )
        self.lock_detail_lbl.add_css_class("card-muted")
        lock_card.append(self.lock_detail_lbl)

        self.lock_loading = ModernLoadingBanner(
            "Membaca Status Kunci & Jadwal STB...",
            "Mengecek daftar aplikasi terkunci, timer aktif, dan jadwal jam malam...",
        )
        lock_card.append(self.lock_loading)

        self.lock_reason_entry = Gtk.Entry()
        self.lock_reason_entry.set_placeholder_text("Alasan kunci (mis. Sewa belum diperpanjang / Waktunya tidur)")
        lock_card.append(self.lock_reason_entry)

        lbtns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_lock_sleep = self._make_btn("Kunci STB + Sleep", "changes-prevent-symbolic", danger=True)
        b_lock_sleep.connect("clicked", lambda *_: self._on_lock_stb(sleep_screen=True, shutdown_after=False))
        b_unlock = self._make_btn("Buka Kunci STB", "changes-allow-symbolic", emerald=True)
        b_unlock.connect("clicked", self._on_unlock_stb)
        b_shutdown = self._make_btn("Matikan STB (Shutdown)", "system-shutdown-symbolic", danger=True)
        b_shutdown.connect("clicked", self._on_shutdown_stb)
        b_chk_lock = self._make_btn("Cek Status", "view-refresh-symbolic")
        b_chk_lock.connect("clicked", lambda *_: self._load_lock_state())
        for b in (b_lock_sleep, b_unlock, b_shutdown, b_chk_lock):
            lbtns.append(b)
        lock_card.append(lbtns)
        root.append(lock_card)

        # Two-column split: Countdown Timer + Daily Curfew Schedule
        cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)

        # Left: Autonomous Countdown Timer (runs on STB even if laptop closes)
        t_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        t_card.add_css_class("surface-card")
        t_card.set_hexpand(True)
        th = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        th.append(self._make_icon_badge("alarm-symbolic", "ico-amber", small=True))
        tk = Gtk.Label(label="TIMER HITUNG MUNDUR (MANDIRI DI STB)", xalign=0)
        tk.add_css_class("card-kicker")
        th.append(tk)
        t_card.append(th)

        self.timer_state_lbl = Gtk.Label(label="Tidak ada timer aktif. Timer tetap berjalan di STB walau laptop ditutup.", xalign=0, wrap=True)
        self.timer_state_lbl.add_css_class("card-muted")
        t_card.append(self.timer_state_lbl)

        tr1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.timer_min_spin = Gtk.SpinButton.new_with_range(1, 720, 5)
        self.timer_min_spin.set_value(30)
        tr1.append(Gtk.Label(label="Durasi (menit):"))
        tr1.append(self.timer_min_spin)
        for m in (15, 30, 60, 120):
            qb = Gtk.Button(label=f"{m}m")
            qb.add_css_class("recent-chip")
            qb.connect("clicked", lambda _, mins=m: self.timer_min_spin.set_value(mins))
            tr1.append(qb)
        t_card.append(tr1)

        self.timer_action_keys = ["lock_sleep", "sleep", "shutdown"]
        self.timer_action_dd = Gtk.DropDown.new_from_strings([
            "Kunci Semua App + Tidurkan Layar",
            "Hanya Tidurkan Layar (Sleep)",
            "Matikan STB Total (Shutdown)",
        ])
        t_card.append(self.timer_action_dd)

        tr2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_start_t = self._make_btn("Mulai Timer", "media-playback-start-symbolic", primary=True)
        b_start_t.connect("clicked", self._on_start_timer)
        b_stop_t = self._make_btn("Batalkan Timer", "process-stop-symbolic")
        b_stop_t.connect("clicked", self._on_cancel_timer)
        tr2.append(b_start_t)
        tr2.append(b_stop_t)
        t_card.append(tr2)
        cols.append(t_card)

        # Right: Daily Curfew / Parental Schedule (e.g. 22:00 - 06:00)
        s_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        s_card.add_css_class("surface-card")
        s_card.set_hexpand(True)
        sh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sh.append(self._make_icon_badge("weather-clear-night-symbolic", "ico-sky", small=True))
        sk = Gtk.Label(label="JADWAL JAM MALAM OTOMATIS (PARENTAL)", xalign=0)
        sk.add_css_class("card-kicker")
        sh.append(sk)
        s_card.append(sh)

        self.sched_state_lbl = Gtk.Label(
            label="Otomatis kunci app & tidurkan TV setiap malam (mis. jam 22:00) dan buka kembali pagi hari (06:00). Tahan reboot!",
            xalign=0,
            wrap=True,
        )
        self.sched_state_lbl.add_css_class("card-muted")
        s_card.append(self.sched_state_lbl)

        sr1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.sched_lock_entry = Gtk.Entry()
        self.sched_lock_entry.set_text("22:00")
        self.sched_lock_entry.set_width_chars(7)
        self.sched_unlock_entry = Gtk.Entry()
        self.sched_unlock_entry.set_text("06:00")
        self.sched_unlock_entry.set_width_chars(7)
        sr1.append(Gtk.Label(label="Jam Kunci:"))
        sr1.append(self.sched_lock_entry)
        sr1.append(Gtk.Label(label="Jam Buka:"))
        sr1.append(self.sched_unlock_entry)
        s_card.append(sr1)

        sr2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_sched_on = self._make_btn("Aktifkan Jadwal", "emblem-ok-symbolic", emerald=True)
        b_sched_on.connect("clicked", lambda *_: self._on_set_schedule(True))
        b_sched_off = self._make_btn("Matikan Jadwal", "process-stop-symbolic")
        b_sched_off.connect("clicked", lambda *_: self._on_set_schedule(False))
        sr2.append(b_sched_on)
        sr2.append(b_sched_off)
        s_card.append(sr2)
        cols.append(s_card)

        root.append(cols)
        scrolled.set_child(root)
        return scrolled

    def _load_lock_state(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.header_spinner.start()
        self.lock_loading.set_loading(True)
        threading.Thread(target=lambda: GLib.idle_add(self._render_lock_state, get_lock_state(serial)), daemon=True).start()

    def _render_lock_state(self, st: LockState) -> None:
        self.header_spinner.stop()
        self.lock_loading.set_loading(False)
        dev = self._active_device()
        if dev and dev.is_locked != st.is_locked:
            dev.is_locked = st.is_locked
            self.fleet.save()
            self._render_fleet_list()

        for cls in ("badge-online", "badge-offline"):
            self.lock_status_badge.remove_css_class(cls)
        if st.is_locked:
            self.lock_status_badge.set_label(f"TERKUNCI ({st.disabled_count} app)")
            self.lock_status_badge.add_css_class("badge-offline")
            self.lock_detail_lbl.set_label(f"STB sedang dikunci ({st.disabled_count} app hiburan dibekukan). Alasan: {st.reason or '-'}")
        else:
            self.lock_status_badge.set_label("Normal / Terbuka")
            self.lock_status_badge.add_css_class("badge-online")
            self.lock_detail_lbl.set_label("STB dalam kondisi normal (semua aplikasi dapat dibuka).")

        self.timer_state_lbl.set_label(f"Timer aktif: {st.timer_desc}" if st.timer_active else "Tidak ada timer aktif.")
        self.sched_lock_entry.set_text(st.schedule_lock_time)
        self.sched_unlock_entry.set_text(st.schedule_unlock_time)
        if st.schedule_enabled:
            self.sched_state_lbl.set_label(f"Jadwal AKTIF di STB: kunci tiap jam {st.schedule_lock_time}, buka tiap jam {st.schedule_unlock_time}.")
        else:
            self.sched_state_lbl.set_label("Jadwal jam malam belum aktif. Atur jam kunci & jam buka lalu klik 'Aktifkan Jadwal'.")

    def _on_lock_stb(self, sleep_screen: bool = True, shutdown_after: bool = False) -> None:
        serial = self._require_connected()
        if not serial:
            return
        reason = self.lock_reason_entry.get_text().strip() or "Dikunci oleh admin"
        self._run_bg(
            lambda: lock_stb(serial, reason=reason, sleep_screen=sleep_screen, shutdown_after=shutdown_after),
            "Mengunci aplikasi hiburan di STB...",
            on_done=lambda ok, _: self._load_lock_state() if ok and not shutdown_after else None,
        )

    def _on_unlock_stb(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._run_bg(
            lambda: unlock_stb(serial, wake_screen=True),
            "Membuka kunci STB & memulihkan aplikasi...",
            on_done=lambda ok, _: self._load_lock_state() if ok else None,
        )

    def _on_shutdown_stb(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dlg = Adw.AlertDialog(
            heading="Matikan STB Total (Shutdown)?",
            body="STB akan mati total dan baru menyala lagi jika tombol power / adaptor dihidupkan kembali.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("off", "Matikan STB")
        dlg.set_response_appearance("off", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "off":
                self._run_bg(lambda: shutdown_stb(serial), "Mematikan STB...")

        dlg.choose(self, None, on_resp)

    def _on_start_timer(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        mins = int(self.timer_min_spin.get_value())
        action = self.timer_action_keys[self.timer_action_dd.get_selected()]
        self._run_bg(
            lambda: start_countdown_timer(serial, mins, action),
            f"Mengaktifkan timer {mins} menit di STB...",
            on_done=lambda ok, _: self._load_lock_state() if ok else None,
        )

    def _on_cancel_timer(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: cancel_countdown_timer(serial), "Membatalkan timer...", on_done=lambda ok, _: self._load_lock_state() if ok else None)

    def _on_set_schedule(self, enabled: bool) -> None:
        serial = self._require_connected()
        if not serial:
            return
        lt = self.sched_lock_entry.get_text().strip()
        ut = self.sched_unlock_entry.get_text().strip()
        self._run_bg(
            lambda: set_night_schedule(serial, enabled, lt, ut),
            "Menyimpan jadwal jam malam ke STB..." if enabled else "Mematikan jadwal jam malam...",
            on_done=lambda ok, _: self._load_lock_state() if ok else None,
        )

    # ------------------------------------------------------------------
    # PAGE 6: FILE EXPLORER & SYSTEM INFO
    # ------------------------------------------------------------------
    def _build_files_system_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(18)
        root.set_margin_bottom(24)
        root.set_margin_start(22)
        root.set_margin_end(22)

        file_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        file_card.add_css_class("surface-card")

        f_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        f_top.append(self._make_icon_badge("folder-symbolic", "ico-sky", small=True))
        fk = Gtk.Label(label="FILE EXPLORER STB", xalign=0)
        fk.add_css_class("card-kicker")
        fk.set_hexpand(True)
        f_top.append(fk)

        for label, d in [("Download", "/sdcard/Download"), ("Internal", "/sdcard"), ("Tailscale", "/data/adb/tailscale")]:
            b = Gtk.Button(label=label)
            b.add_css_class("btn-secondary")
            b.connect("clicked", lambda _, target=d: self._load_remote_dir(target))
            f_top.append(b)

        up_here = self._make_btn("Upload", "document-send-symbolic", primary=True)
        up_here.connect("clicked", lambda *_: self._on_push_file(target_dir=self._current_remote_dir))
        f_top.append(up_here)
        file_card.append(f_top)

        self.files_loading = ModernLoadingBanner(
            "Membaca Isi Folder STB...",
            "Mengambil daftar berkas dari penyimpanan STB...",
        )
        file_card.append(self.files_loading)

        path_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        go_up = Gtk.Button(icon_name="go-up-symbolic")
        go_up.add_css_class("btn-secondary")
        go_up.connect("clicked", self._on_file_go_up)
        path_row.append(go_up)

        self.path_lbl = Gtk.Label(label=self._current_remote_dir, xalign=0)
        self.path_lbl.add_css_class("path-chip")
        self.path_lbl.set_hexpand(True)
        path_row.append(self.path_lbl)

        ref_dir = Gtk.Button(icon_name="view-refresh-symbolic")
        ref_dir.add_css_class("btn-secondary")
        ref_dir.connect("clicked", lambda *_: self._load_remote_dir(self._current_remote_dir))
        path_row.append(ref_dir)
        file_card.append(path_row)

        f_scroll = Gtk.ScrolledWindow()
        f_scroll.set_min_content_height(200)
        f_scroll.set_max_content_height(250)
        self.files_listbox = Gtk.ListBox()
        self.files_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.files_listbox.add_css_class("boxed-list")
        f_ph = Gtk.Label(label="Pilih 'Download', 'Internal', atau klik Refresh untuk melihat file di STB.")
        f_ph.add_css_class("card-muted")
        f_ph.set_margin_top(24)
        f_ph.set_margin_bottom(24)
        self.files_listbox.set_placeholder(f_ph)
        f_scroll.set_child(self.files_listbox)
        file_card.append(f_scroll)
        root.append(file_card)

        sys_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        sys_card.add_css_class("surface-card")

        s_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        s_top.append(self._make_icon_badge("computer-symbolic", "ico-emerald", small=True))
        sk = Gtk.Label(label="INFORMASI & PERAWATAN SISTEM STB", xalign=0)
        sk.add_css_class("card-kicker")
        sk.set_hexpand(True)
        s_top.append(sk)

        b_load_sys = self._make_btn("Muat Detail", "view-refresh-symbolic", primary=True)
        b_load_sys.connect("clicked", lambda *_: self._load_device_details())
        s_top.append(b_load_sys)
        sys_card.append(s_top)

        self.sys_loading = ModernLoadingBanner(
            "Mengambil Informasi Sistem & Hardware STB...",
            "Membaca chipset, kernel, resolusi HDMI, Magisk, dan Tailscale...",
        )
        sys_card.append(self.sys_loading)

        grid = Gtk.Grid(row_spacing=10, column_spacing=20)
        grid.set_column_homogeneous(True)
        self._sys_vals: dict[str, Gtk.Label] = {}
        fields = [
            ("model", "Model"),
            ("board", "Chipset / Board"),
            ("android", "OS / SDK"),
            ("abi", "Arsitektur"),
            ("kernel", "Kernel"),
            ("cpu", "CPU Freq"),
            ("res", "Resolusi HDMI"),
            ("lan_ip", "IP LAN"),
            ("ts_ip", "IP Tailscale"),
            ("root", "Root / Magisk"),
            ("tailscaled", "Daemon Tailscale"),
        ]
        for idx, (key, title) in enumerate(fields):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            kl = Gtk.Label(label=title, xalign=0)
            kl.add_css_class("kv-key")
            vl = Gtk.Label(label="—", xalign=0)
            vl.add_css_class("kv-val")
            vl.set_selectable(True)
            vl.set_ellipsize(3)
            box.append(kl)
            box.append(vl)
            grid.attach(box, idx % 4, idx // 4, 1, 1)
            self._sys_vals[key] = vl
        sys_card.append(grid)

        maint_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        maint_row.set_margin_top(6)
        for label, icon, cb, danger in [
            ("Log Tailscale", "utilities-terminal-symbolic", self._on_view_tailscale_log, False),
            ("Log Magisk", "document-properties-symbolic", self._on_view_magisk_log, False),
            ("Pangkas Cache Semua App", "edit-clear-all-symbolic", self._on_trim_caches, False),
            ("Reboot Recovery", "system-reboot-symbolic", self._on_reboot_recovery, True),
        ]:
            b = self._make_btn(label, icon, danger=danger)
            b.connect("clicked", cb)
            maint_row.append(b)
        sys_card.append(maint_row)
        root.append(sys_card)

        scrolled.set_child(root)
        return scrolled

    # ------------------------------------------------------------------
    # PAGE 7: SETTINGS (ADAPTIVE ANDROID + SYSTEM DEPENDENCY CHECK + ABOUT)
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> Gtk.Widget:
        page = Adw.PreferencesPage()

        # Power & Polling Policy
        pwr_group = Adw.PreferencesGroup(
            title="Kebijakan Hemat Daya STB",
            description="Default On-Demand (0% Loop): STB tidak pernah di-ping otomatis di latar belakang.",
        )
        self.auto_ref_row = Adw.SwitchRow(
            title="Auto-Refresh Berkala (Opsional)",
            subtitle="Biarkan mati agar 0% loop dan tidak membebani STB",
        )
        self.auto_ref_row.connect("notify::active", self._on_settings_changed)
        pwr_group.add(self.auto_ref_row)

        self.pause_unfocus_row = Adw.SwitchRow(
            title="Jeda Auto-Refresh Saat Jendela Tidak Fokus",
            subtitle="Hanya berlaku jika Auto-Refresh diaktifkan",
        )
        self.pause_unfocus_row.connect("notify::active", self._on_settings_changed)
        pwr_group.add(self.pause_unfocus_row)

        self.interval_row = Adw.SpinRow.new_with_range(10, 180, 5)
        self.interval_row.set_title("Interval Auto-Refresh (detik)")
        self.interval_row.connect("notify::value", self._on_settings_changed)
        pwr_group.add(self.interval_row)

        self.hw_accel_row = Adw.SwitchRow(
            title="Akselerasi Perangkat Keras (GPU)",
            subtitle="Gunakan renderer GPU hardware agar animasi dan antarmuka lebih ringan dan sat-set (berlaku setelah buka ulang aplikasi)",
        )
        self.hw_accel_row.connect("notify::active", self._on_settings_changed)
        pwr_group.add(self.hw_accel_row)
        page.add(pwr_group)

        # Adaptive Scrcpy Settings
        scrcpy_group = Adw.PreferencesGroup(
            title="Remote Layar Scrcpy (Tuned Low-Latency)",
            description="Mode Sat-Set (default) memakai buffer 0ms, keyframe cepat, dan resolusi ringan agar responsif di STB Amlogic maupun lewat Tailscale.",
        )
        self.preset_keys = ["fast", "ultra", "balanced", "hd", "custom"]
        self.preset_row = Adw.ComboRow(title="Profil Performa Scrcpy")
        self.preset_row.set_model(
            Gtk.StringList.new(
                [
                    "Sat-Set / Ringan (Disarankan — responsif dan hemat CPU STB)",
                    "Ultra Cepat (480p / 1 Mbps / 20 FPS — koneksi pelan atau relay)",
                    "Seimbang (720p / 2 Mbps / 30 FPS)",
                    "Tajam HD (1080p / 6 Mbps / 30 FPS — khusus LAN cepat)",
                    "Custom (Atur Manual di bawah)",
                ]
            )
        )
        self.preset_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.preset_row)

        self.codec_keys = ["auto", "vp8", "h264_sw", "h264", "h265"]
        self.codec_row = Adw.ComboRow(title="Video Encoder")
        self.codec_row.set_model(
            Gtk.StringList.new(
                [
                    "Otomatis (Disarankan — adaptif chipset)",
                    "VP8 — Google Software (Stabil Amlogic S905X)",
                    "H.264 — Google Software (Alternatif cepat non-HW)",
                    "H.264 — Hardware (STB Modern)",
                    "H.265 — HEVC (STB Modern)",
                ]
            )
        )
        self.codec_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.codec_row)

        self.res_keys = ["480", "540", "640", "720", "1080", "0"]
        self.res_row = Adw.ComboRow(title="Resolusi Maksimal (Mode Custom)")
        self.res_row.set_model(Gtk.StringList.new(["480p (Paling ringan)", "540p", "640p (Ringan)", "720p", "1080p", "Asli (Original)"]))
        self.res_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.res_row)

        self.bitrate_keys = ["1M", "1.5M", "2M", "4M", "8M", "12M"]
        self.bitrate_row = Adw.ComboRow(title="Bitrate Video (Mode Custom)")
        self.bitrate_row.set_model(Gtk.StringList.new(["1 Mbps", "1.5 Mbps", "2 Mbps", "4 Mbps", "8 Mbps", "12 Mbps"]))
        self.bitrate_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.bitrate_row)

        self.fps_keys = ["15", "20", "24", "30", "60"]
        self.fps_row = Adw.ComboRow(title="Maksimal FPS (Mode Custom)")
        self.fps_row.set_model(Gtk.StringList.new(["15 FPS", "20 FPS", "24 FPS", "30 FPS", "60 FPS"]))
        self.fps_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.fps_row)

        self.audio_row = Adw.SwitchRow(
            title="Teruskan Audio TV (Khusus Android 11 ke atas)",
            subtitle="Otomatis dinonaktifkan jika STB terdeteksi Android 9 atau 10",
        )
        self.audio_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.audio_row)

        self.fs_row = Adw.SwitchRow(title="Buka Scrcpy Fullscreen")
        self.fs_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.fs_row)

        self.awake_row = Adw.SwitchRow(title="Tetap Nyala (Stay Awake) saat Remote")
        self.awake_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.awake_row)
        page.add(scrcpy_group)

        # Terminal Settings
        term_group = Adw.PreferencesGroup(title="Terminal STB")
        self.term_keys = ["auto", "kitty", "alacritty", "konsole", "gnome-terminal", "xfce4-terminal", "xterm"]
        self.term_row = Adw.ComboRow(title="Emulator Terminal")
        self.term_row.set_model(
            Gtk.StringList.new(["Otomatis (Deteksi terpasang)", "Kitty", "Alacritty", "Konsole", "GNOME Terminal", "XFCE Terminal", "XTerm"])
        )
        self.term_row.connect("notify::selected", self._on_settings_changed)
        term_group.add(self.term_row)

        self.root_row = Adw.SwitchRow(
            title="Otomatis Masuk Root (Magisk su) jika Tersedia",
            subtitle="Jika STB belum di-root, otomatis menggunakan shell user biasa",
        )
        self.root_row.connect("notify::active", self._on_settings_changed)
        term_group.add(self.root_row)
        page.add(term_group)

        # Backup & Restore Fleet JSON
        bk_group = Adw.PreferencesGroup(
            title="Backup dan Restore Daftar STB (JSON)",
            description="Simpan seluruh daftar STB ke file .json sebelum install ulang PC atau pindah komputer (tanpa kunci rahasia).",
        )
        bk_row = Adw.ActionRow(
            title="Export atau Import Daftar STB",
            subtitle="Pindahkan puluhan STB ke komputer lain dalam 1 klik",
        )
        bk_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bk_btns.set_valign(Gtk.Align.CENTER)
        b_s_exp = self._make_btn("Export JSON", "document-save-symbolic", primary=True)
        b_s_exp.connect("clicked", self._on_export_fleet)
        b_s_imp = self._make_btn("Import JSON", "document-open-symbolic", emerald=True)
        b_s_imp.connect("clicked", self._on_import_fleet_json)
        bk_btns.append(b_s_exp)
        bk_btns.append(b_s_imp)
        bk_row.add_suffix(bk_btns)
        bk_group.add(bk_row)
        page.add(bk_group)

        # Live System Dependency Check
        dep_group = Adw.PreferencesGroup(
            title="Status Dependensi Sistem Linux",
            description="Jika ada alat yang belum terpasang, jalankan ./install.sh di folder project.",
        )
        for dep in check_system_dependencies():
            row = Adw.ActionRow(title=dep.name, subtitle=f"{dep.path} — {dep.hint}")
            badge = Gtk.Label(label="Terpasang" if dep.installed else "Belum Ada")
            badge.add_css_class("badge-online" if dep.installed else "badge-offline")
            badge.set_valign(Gtk.Align.CENTER)
            row.add_suffix(badge)
            dep_group.add(row)
        page.add(dep_group)

        # About
        about_group = Adw.PreferencesGroup(title="Tentang Aplikasi")
        about_row = Adw.ActionRow(
            title=f"{__app_name__} v{__version__}",
            subtitle=f"{__developer__} • Universal Multi-STB Fleet Control untuk Linux (MIT License)",
        )
        about_group.add(about_row)
        page.add(about_group)

        return page

    # ------------------------------------------------------------------
    # UI Component Helpers (Dead-Center Squircle Icon Badges!)
    # ------------------------------------------------------------------
    def _make_icon_badge(self, icon_name: str, color_cls: str, small: bool = False) -> Gtk.Box:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        size = 28 if small else 36
        box.set_size_request(size, size)
        box.set_hexpand(False)
        box.set_vexpand(False)
        box.set_halign(Gtk.Align.CENTER)
        box.set_valign(Gtk.Align.CENTER)
        box.add_css_class("icon-badge-sm" if small else "icon-badge")
        box.add_css_class(color_cls)
        img = Gtk.Image.new_from_icon_name(icon_name)
        img.set_pixel_size(14 if small else 18)
        img.set_halign(Gtk.Align.CENTER)
        img.set_valign(Gtk.Align.CENTER)
        img.set_hexpand(True)
        img.set_vexpand(True)
        box.append(img)
        return box

    def _make_tile_btn(
        self, title: str, subtitle: str, icon_name: str, color_cls: str, danger: bool = False
    ) -> Gtk.Button:
        btn = Gtk.Button()
        btn.add_css_class("tile-btn-danger" if danger else "tile-btn")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.append(self._make_icon_badge(icon_name, color_cls))
        col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        col.set_valign(Gtk.Align.CENTER)
        col.set_hexpand(True)
        tl = Gtk.Label(label=title, xalign=0)
        tl.add_css_class("tile-title")
        sl = Gtk.Label(label=subtitle, xalign=0)
        sl.add_css_class("tile-sub")
        sl.set_ellipsize(3)
        col.append(tl)
        col.append(sl)
        row.append(col)
        btn.set_child(row)
        return btn

    def _make_btn(
        self, label: str, icon_name: str, primary: bool = False, emerald: bool = False, danger: bool = False
    ) -> Gtk.Button:
        btn = Gtk.Button()
        if primary:
            btn.add_css_class("btn-primary")
        elif emerald:
            btn.add_css_class("btn-emerald")
        elif danger:
            btn.add_css_class("btn-danger")
        else:
            btn.add_css_class("btn-secondary")
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        box.set_halign(Gtk.Align.CENTER)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        box.append(Gtk.Label(label=label))
        btn.set_child(box)
        return btn

    def _make_dpad_btn(self, content: str, keycode: str, is_ok: bool = False) -> Gtk.Button:
        if is_ok:
            btn = Gtk.Button(label=content)
            btn.add_css_class("dpad-ok")
        else:
            btn = Gtk.Button(icon_name=content)
            btn.add_css_class("dpad-btn")
        btn.connect("clicked", lambda *_: self._send_key(keycode))
        return btn

    # ------------------------------------------------------------------
    # Config Sync & Probing
    # ------------------------------------------------------------------
    def _apply_config_to_widgets(self) -> None:
        self._loading_cfg = True
        try:
            self.auto_ref_row.set_active(self.cfg.auto_refresh)
            self.pause_unfocus_row.set_active(self.cfg.pause_when_unfocused)
            self.interval_row.set_value(self.cfg.refresh_interval)
            self.hw_accel_row.set_active(self.cfg.hardware_accel)
            self.preset_row.set_selected(self.preset_keys.index(self.cfg.scrcpy_preset) if self.cfg.scrcpy_preset in self.preset_keys else 0)
            self.codec_row.set_selected(self.codec_keys.index(self.cfg.scrcpy_codec) if self.cfg.scrcpy_codec in self.codec_keys else 0)
            self.res_row.set_selected(self.res_keys.index(self.cfg.scrcpy_max_size) if self.cfg.scrcpy_max_size in self.res_keys else 2)
            self.bitrate_row.set_selected(self.bitrate_keys.index(self.cfg.scrcpy_bitrate) if self.cfg.scrcpy_bitrate in self.bitrate_keys else 1)
            self.fps_row.set_selected(self.fps_keys.index(self.cfg.scrcpy_max_fps) if self.cfg.scrcpy_max_fps in self.fps_keys else 2)
            self.audio_row.set_active(self.cfg.scrcpy_audio)
            self.fs_row.set_active(self.cfg.scrcpy_fullscreen)
            self.awake_row.set_active(self.cfg.scrcpy_stay_awake)
            self.term_row.set_selected(self.term_keys.index(self.cfg.terminal_app) if self.cfg.terminal_app in self.term_keys else 0)
            self.root_row.set_active(self.cfg.terminal_root)
            self._sync_scrcpy_custom_rows()
            self._update_mode_labels()
        finally:
            self._loading_cfg = False

    def _sync_scrcpy_custom_rows(self) -> None:
        is_custom = self.cfg.scrcpy_preset == "custom"
        self.res_row.set_sensitive(is_custom)
        self.bitrate_row.set_sensitive(is_custom)
        self.fps_row.set_sensitive(is_custom)

    def _on_settings_changed(self, *_) -> None:
        if getattr(self, "_loading_cfg", False):
            return
        prev_auto = self.cfg.auto_refresh
        prev_int = self.cfg.refresh_interval
        self.cfg.auto_refresh = self.auto_ref_row.get_active()
        self.cfg.pause_when_unfocused = self.pause_unfocus_row.get_active()
        self.cfg.refresh_interval = int(self.interval_row.get_value())
        self.cfg.hardware_accel = self.hw_accel_row.get_active()
        self.cfg.scrcpy_preset = self.preset_keys[self.preset_row.get_selected()]
        self.cfg.scrcpy_codec = self.codec_keys[self.codec_row.get_selected()]
        self.cfg.scrcpy_max_size = self.res_keys[self.res_row.get_selected()]
        self.cfg.scrcpy_bitrate = self.bitrate_keys[self.bitrate_row.get_selected()]
        self.cfg.scrcpy_max_fps = self.fps_keys[self.fps_row.get_selected()]
        self.cfg.scrcpy_audio = self.audio_row.get_active()
        self.cfg.scrcpy_fullscreen = self.fs_row.get_active()
        self.cfg.scrcpy_stay_awake = self.awake_row.get_active()
        self.cfg.terminal_app = self.term_keys[self.term_row.get_selected()]
        self.cfg.terminal_root = self.root_row.get_active()
        self.cfg.save()
        self._sync_scrcpy_custom_rows()
        self._update_mode_labels()
        if prev_auto != self.cfg.auto_refresh or prev_int != self.cfg.refresh_interval:
            self._schedule_auto_refresh()

    def _update_mode_labels(self) -> None:
        if self.cfg.auto_refresh:
            self.header_mode_badge.set_label(f"Auto {self.cfg.refresh_interval} dtk")
        else:
            self.header_mode_badge.set_label("On-Demand • 0% Loop")
        codec, max_sz, br, fps = resolve_scrcpy_profile(self.cfg, self.status)
        res = "Asli" if max_sz == "0" else f"{max_sz}p"
        freq = f"{self.status.cpu_freq_mhz} MHz ({self.status.cpu_gov})" if self.status.cpu_freq_mhz else "—"
        audio_s = "Audio ON" if (self.cfg.scrcpy_audio and self.status.sdk_int >= 30) else "No Audio"
        self.cpu_freq_lbl.set_label(f"CPU: {freq}  •  Scrcpy: {codec.upper()} {res} {br} {fps}fps ({audio_s})")

    def _schedule_auto_refresh(self) -> None:
        if self._refresh_source_id is not None:
            GLib.source_remove(self._refresh_source_id)
            self._refresh_source_id = None
        if self.cfg.auto_refresh:
            self._refresh_source_id = GLib.timeout_add_seconds(max(10, self.cfg.refresh_interval), self._auto_refresh_tick)

    def _auto_refresh_tick(self) -> bool:
        if not self.cfg.auto_refresh:
            return False
        if self.cfg.pause_when_unfocused and not self.is_active():
            return True
        self.refresh_status(manual=False)
        return True

    def refresh_status(self, manual: bool = False) -> None:
        dev = self._active_device()
        if not dev:
            if manual:
                self._toast("Tambahkan STB terlebih dahulu di menu Daftar STB.")
            return
        if self._probing:
            return
        self._probing = True
        self.header_spinner.start()
        if hasattr(self, "dash_loading_bar"):
            self.dash_loading_bar.set_visible(True)
        self._set_status_state("checking", "Memeriksa...")

        def worker() -> None:
            st = probe_device(dev)
            GLib.idle_add(self._on_status_updated, dev, st, manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_status_updated(self, dev: StbDevice, st: StbStatus, manual: bool) -> None:
        self.status = st
        self._fleet_statuses[dev.id] = st
        self._probing = False
        self.header_spinner.stop()
        if hasattr(self, "dash_loading_bar"):
            self.dash_loading_bar.set_visible(False)
        self.hw_sub_lbl.set_label(f"Snapshot {st.checked_at}")
        self.hero_title.set_label(dev.name)

        if st.connected:
            dev.last_model = st.model
            dev.last_android = st.android_ver
            dev.last_sdk = st.sdk_int
            dev.last_abi = st.abi
            dev.last_rooted = st.is_rooted
            self.fleet.save()

            self._set_status_state("online", "Tersambung")
            root_tag = "Root Magisk" if st.is_rooted else "Non-Root"
            self.hero_subtitle.set_label(f"{st.model} • {st.android_ver} (SDK {st.sdk_int}) • {st.abi} • {root_tag}")
            self.chip_ip.set_label(st.serial)
            self.chip_route.set_label(st.via_label)
            ping_str = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else "—"
            self.chip_ping.set_label(f"Ping {ping_str}")
            self.chip_uptime.set_label(f"Uptime {st.uptime_str}")

            self.side_ip_lbl.set_label(f"{dev.name} • {st.active_ip}")
            self.side_meta_lbl.set_label(f"Ping {ping_str} • {st.via_label}")

            self.now_app_lbl.set_label(st.foreground_name or "Home / Launcher")
            act = f" ({st.foreground_activity})" if st.foreground_activity else ""
            self.now_pkg_lbl.set_label(f"{st.foreground_pkg or '—'}{act}")
            self.btn_stop_now.set_sensitive(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())

            for sc_cls in ("now-showcase-ui", "now-showcase-video", "now-showcase-offline"):
                self.now_showcase.remove_css_class(sc_cls)

            if st.foreground_is_video:
                self.live_bars.set_mode("video")
                self.now_showcase.add_css_class("now-showcase-video")
                for c in ("ico-sky", "ico-emerald", "ico-amber"):
                    self.now_icon_badge.remove_css_class(c)
                self.now_icon_badge.add_css_class("ico-amber")
                self.now_mode_badge.set_label("Video Hardware")
                for c in ("badge-online", "badge-offline", "badge-neutral"):
                    self.now_mode_badge.remove_css_class(c)
                self.now_mode_badge.add_css_class("badge-amber")
                if st.is_amlogic:
                    self.now_hint_lbl.set_label(
                        "Video fullscreen Amlogic (/dev/amvideo) tampil hitam di Scrcpy/Screenshot. Klik 'Ke Home TV' untuk menampilkan menu."
                    )
                    self.now_hint_box.set_visible(True)
                else:
                    self.now_hint_box.set_visible(False)
            else:
                self.live_bars.set_mode("ui")
                self.now_showcase.add_css_class("now-showcase-ui")
                for c in ("ico-sky", "ico-emerald", "ico-amber"):
                    self.now_icon_badge.remove_css_class(c)
                self.now_icon_badge.add_css_class("ico-emerald")
                self.now_mode_badge.set_label("UI Aktif")
                for c in ("badge-amber", "badge-offline", "badge-neutral"):
                    self.now_mode_badge.remove_css_class(c)
                self.now_mode_badge.add_css_class("badge-online")
                self.now_hint_box.set_visible(False)

            ch = self.recent_apps_flow.get_first_child()
            while ch is not None:
                nxt = ch.get_next_sibling()
                self.recent_apps_flow.remove(ch)
                ch = nxt
            if st.recent_apps:
                for pkg in st.recent_apps:
                    fname, _ = friendly_app_info(pkg)
                    chip = Gtk.Button(label=fname)
                    chip.add_css_class("recent-chip")
                    chip.set_tooltip_text(f"Buka {pkg}")
                    chip.connect("clicked", lambda _, p=pkg: self._run_bg(lambda: launch_app(st.serial, p)))
                    self.recent_apps_flow.append(chip)
                self.recent_apps_wrap.set_visible(True)
            else:
                self.recent_apps_wrap.set_visible(False)

            if st.cpu_temp_c is not None:
                if st.cpu_temp_c >= 78:
                    self.gauge_temp.set_colors((0.96, 0.35, 0.45), (0.88, 0.11, 0.28))
                    tsub = "Panas"
                elif st.cpu_temp_c >= 65:
                    self.gauge_temp.set_colors((0.96, 0.62, 0.04), (0.98, 0.45, 0.09))
                    tsub = "Hangat"
                else:
                    self.gauge_temp.set_colors((0.06, 0.78, 0.56), (0.22, 0.74, 0.97))
                    tsub = "Normal"
                self.gauge_temp.set_value(st.cpu_temp_c / 95.0, f"{st.cpu_temp_c:.1f}°C", tsub)
            else:
                self.gauge_temp.set_value(0.0, "N/A", "Sensor tidak tersedia")

            if st.ram_total_mb > 0:
                self.gauge_ram.set_value(st.ram_percent, f"{int(st.ram_percent * 100)}%", f"{st.ram_used_mb}/{st.ram_total_mb} MB")
            self.gauge_disk.set_value(st.storage_percent, f"{int(st.storage_percent * 100)}%", f"{st.storage_used}/{st.storage_total}")
            self._update_mode_labels()
            self._refresh_device_switcher()
            self._render_fleet_list()

            self._log(f"Tersambung ke {dev.name} ({st.serial}, {st.via_label}, {ping_str}) — Layar: {st.foreground_name}")
            if manual:
                self._toast(f"{dev.name} tersambung ({ping_str})")
        else:
            self._set_status_state("offline", "Terputus")
            self.offline_banner_title.set_label(f"{dev.name} Sedang Mati / Offline")
            self.offline_banner_sub.set_label(
                f"{st.error or 'STB tidak merespons.'} Semua tombol kontrol di Dashboard dinonaktifkan sementara."
            )
            self.live_bars.set_mode("offline")
            for sc_cls in ("now-showcase-ui", "now-showcase-video", "now-showcase-offline"):
                self.now_showcase.remove_css_class(sc_cls)
            self.now_showcase.add_css_class("now-showcase-offline")
            for c in ("ico-sky", "ico-emerald", "ico-amber"):
                self.now_icon_badge.remove_css_class(c)
            self.now_icon_badge.add_css_class("ico-sky")
            self.now_mode_badge.set_label("Offline")
            for c in ("badge-online", "badge-amber", "badge-neutral"):
                self.now_mode_badge.remove_css_class(c)
            self.now_mode_badge.add_css_class("badge-offline")
            self.hero_subtitle.set_label(dev.endpoint_summary())
            self.chip_ip.set_label(dev.preferred_ip() or "—")
            self.chip_route.set_label("Offline")
            self.chip_ping.set_label("Ping: —")
            self.chip_uptime.set_label("Uptime: —")
            self.side_ip_lbl.set_label(dev.name)
            self.side_meta_lbl.set_label("Tidak tersambung")
            self.now_app_lbl.set_label("STB Tidak Tersambung")
            self.now_pkg_lbl.set_label(st.error or "Pastikan STB menyala dan koneksi aktif.")
            self.now_hint_box.set_visible(False)
            self.recent_apps_wrap.set_visible(False)
            self.gauge_temp.set_value(0.0, "—", "Offline")
            self.gauge_ram.set_value(0.0, "—", "Offline")
            self.gauge_disk.set_value(0.0, "—", "Offline")
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._log(f"{dev.name} offline: {st.error}")
            if manual:
                self._toast(f"{dev.name} tidak tersambung")

    def _set_status_state(self, state: str, label: str) -> None:
        self.status_badge.set_label(label)
        self.side_status_txt.set_label(label)
        self.hero_wave.set_state(state)
        for cls in ("badge-online", "badge-offline", "badge-checking"):
            self.status_badge.remove_css_class(cls)
        self.status_badge.add_css_class(f"badge-{state}")
        for cls in ("dot-online", "dot-offline", "dot-checking"):
            self.side_dot.remove_css_class(cls)
        self.side_dot.add_css_class(f"dot-{state}")

        # Sidebar Control Section live pill (Siap / Offline / Cek...) & per-item dots
        for cls in ("nav-pill-ready", "nav-pill-offline", "nav-pill-checking"):
            self.sidebar_ctrl_pill.remove_css_class(cls)
        if state == "online":
            self.sidebar_ctrl_pill.set_label("● Siap")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-ready")
        elif state == "checking":
            self.sidebar_ctrl_pill.set_label("● Cek...")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-checking")
        else:
            self.sidebar_ctrl_pill.set_label("● Offline")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-offline")

        for k, dot in self._ctrl_nav_dots.items():
            for cls in ("nav-dot-online", "nav-dot-offline", "nav-dot-checking"):
                dot.remove_css_class(cls)
            dot.add_css_class(f"nav-dot-{state}")
            btn = self._nav_buttons.get(k)
            if btn:
                if state == "offline":
                    btn.add_css_class("nav-btn-offline")
                else:
                    btn.remove_css_class("nav-btn-offline")

        # Hero offline highlight + Offline banner + Disable/Enable Dashboard control buttons
        is_online = state == "online"
        if hasattr(self, "hero_shell"):
            if state == "offline":
                self.hero_shell.add_css_class("hero-shell-offline")
            else:
                self.hero_shell.remove_css_class("hero-shell-offline")
        if hasattr(self, "offline_banner"):
            self.offline_banner.set_visible(state == "offline")
        for w in self._dash_ctrl_widgets:
            w.set_sensitive(is_online)

    def _active_serial(self) -> str:
        if self.status.connected and self.status.serial:
            return self.status.serial
        dev = self._active_device()
        if dev and dev.preferred_ip():
            return f"{dev.preferred_ip()}:{dev.adb_port}"
        return ""

    # ------------------------------------------------------------------
    # APK Installer (Single / Multi-APK for Active STB)
    # ------------------------------------------------------------------
    def _on_install_apk(self, *_) -> None:
        if self._installing_apk:
            self._toast("Proses install APK masih berlangsung...")
            return
        serial = self._require_connected()
        if not serial:
            return
        dialog = Gtk.FileDialog(title="Pilih 1 atau Beberapa File APK (Install / Update)")
        filt = Gtk.FileFilter()
        filt.set_name("Android Package (*.apk)")
        filt.add_pattern("*.apk")
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(filt)
        dialog.set_filters(fl)

        def on_sel(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                files = dlg.open_multiple_finish(res)
            except Exception:
                return
            paths = [files.get_item(i).get_path() for i in range(files.get_n_items()) if files and files.get_item(i) and files.get_item(i).get_path()]
            if paths:
                self._start_apk_batch(serial, paths)

        dialog.open_multiple(self, None, on_sel)

    def _start_apk_batch(self, serial: str, apk_paths: list[str]) -> None:
        self._installing_apk = True
        self._switch_page("apk")
        self.apk_pick_btn.set_sensitive(False)
        self.apk_prog_card.set_visible(True)
        self.apk_result_lbl.set_visible(False)
        self.apk_spinner.start()
        rooted = self.status.is_rooted

        def worker() -> None:
            total = len(apk_paths)
            ok_count = 0
            last_msg = ""
            for idx, apk_path in enumerate(apk_paths, start=1):
                p = Path(apk_path)
                size_mb = p.stat().st_size / (1024 * 1024)
                prefix = f"[{idx}/{total}] " if total > 1 else ""
                GLib.idle_add(self.apk_file_lbl.set_label, f"{prefix}{p.name} ({size_mb:.1f} MB)")
                GLib.idle_add(self._log, f"Memulai install/update: {p.name} ({size_mb:.1f} MB)")

                def on_prog(frac: float, stage: str, pref=prefix) -> None:
                    GLib.idle_add(self._update_apk_progress, frac, pref + stage)

                ok, msg = install_apk_silent_streaming(serial, apk_path, is_rooted=rooted, on_progress=on_prog)
                if ok:
                    ok_count += 1
                last_msg = msg
                GLib.idle_add(self._append_apk_history, p.name, size_mb, ok, msg)
            GLib.idle_add(self._finish_apk_batch, total, ok_count, last_msg)

        threading.Thread(target=worker, daemon=True).start()

    def _update_apk_progress(self, frac: float, stage: str) -> None:
        self.apk_bar.set_fraction(max(0.0, min(1.0, frac)))
        self.apk_pct_lbl.set_label(f"{int(frac * 100)}%")
        self.apk_stage_lbl.set_label(stage)

    def _append_apk_history(self, filename: str, size_mb: float, ok: bool, msg: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        row.add_css_class("list-row-pad")
        badge = Gtk.Label(label="Berhasil" if ok else "Gagal")
        badge.add_css_class("badge-online" if ok else "badge-offline")
        nl = Gtk.Label(label=f"{filename} ({size_mb:.1f} MB)", xalign=0)
        nl.set_hexpand(True)
        nl.set_ellipsize(3)
        tl = Gtk.Label(label=ts)
        tl.add_css_class("card-muted")
        row.append(badge)
        row.append(nl)
        row.append(tl)
        self.apk_history_list.prepend(row)
        self._log(("OK: " if ok else "ERROR: ") + msg)

    def _finish_apk_batch(self, total: int, ok_count: int, last_msg: str) -> None:
        self._installing_apk = False
        self.apk_pick_btn.set_sensitive(True)
        self.apk_spinner.stop()
        all_ok = ok_count == total
        self.apk_bar.set_fraction(1.0 if all_ok else self.apk_bar.get_fraction())
        self.apk_pct_lbl.set_label("100%" if all_ok else f"{ok_count}/{total}")
        self.apk_result_lbl.remove_css_class("result-ok")
        self.apk_result_lbl.remove_css_class("result-err")
        if all_ok:
            self.apk_result_lbl.add_css_class("result-ok")
            self.apk_result_lbl.set_label(last_msg if total == 1 else f"Semua {total} APK berhasil diinstall/diperbarui.")
        else:
            self.apk_result_lbl.add_css_class("result-err")
            self.apk_result_lbl.set_label(last_msg if total == 1 else f"{ok_count}/{total} berhasil. Terakhir: {last_msg}")
        self.apk_result_lbl.set_visible(True)
        self._toast("Install APK selesai" if all_ok else "Install APK ada yang gagal")
        self._installed_apps = []

    # ------------------------------------------------------------------
    # Scrcpy, Record, & Terminal
    # ------------------------------------------------------------------
    def _on_scrcpy_clicked(self, *_) -> None:
        if self._scrcpy_proc and self._scrcpy_proc.poll() is None:
            self._scrcpy_proc.terminate()
            self._log("Menghentikan Scrcpy...")
            return
        dev = self._active_device()
        serial = self._active_serial()
        if not dev or not serial:
            self._toast("Pilih STB terlebih dahulu.")
            return
        try:
            cmd = build_scrcpy_command(self.cfg, serial, dev.name, status=self.status)
        except Exception as exc:
            self._toast(str(exc))
            return

        self._toast(f"Membuka Scrcpy untuk {dev.name}...")
        self._log(f"Menjalankan Scrcpy ke {dev.name} ({serial})...")

        def run_scrcpy() -> None:
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            except Exception as exc:
                GLib.idle_add(self._toast, f"Gagal membuka Scrcpy: {exc}")
                return
            self._scrcpy_proc = proc
            GLib.idle_add(self._set_scrcpy_running, True)
            _, err = proc.communicate()
            rc = proc.returncode
            self._scrcpy_proc = None
            GLib.idle_add(self._set_scrcpy_running, False)
            if rc not in (0, -15, 143):
                last_err = (err or "").strip().splitlines()[-1:] or [f"Exit {rc}"]
                GLib.idle_add(self._log, f"Scrcpy berhenti: {last_err[0]}")
                GLib.idle_add(self._toast, f"Scrcpy berhenti: {last_err[0]}")
            else:
                GLib.idle_add(self._log, "Sesi Scrcpy ditutup.")

        threading.Thread(target=run_scrcpy, daemon=True).start()

    def _set_scrcpy_running(self, running: bool) -> None:
        if running:
            self.scrcpy_btn_lbl.set_label("Hentikan Scrcpy")
            self.scrcpy_btn.remove_css_class("btn-primary")
            self.scrcpy_btn.add_css_class("btn-danger-solid")
        else:
            self.scrcpy_btn_lbl.set_label("Buka Scrcpy")
            self.scrcpy_btn.remove_css_class("btn-danger-solid")
            self.scrcpy_btn.add_css_class("btn-primary")

    def _on_record_clicked(self, *_) -> None:
        if self._record_proc and self._record_proc.poll() is None:
            self._record_proc.terminate()
            return
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        vid_dir = Path.home() / "Videos" / "RIF-STB-Control"
        vid_dir.mkdir(parents=True, exist_ok=True)
        out_path = str(vid_dir / f"stb-{datetime.now().strftime('%Y%m%d-%H%M%S')}.mkv")
        try:
            cmd = build_scrcpy_command(self.cfg, serial, dev.name, status=self.status, record_path=out_path)
        except Exception as exc:
            self._toast(str(exc))
            return
        self._toast("Merekam layar STB...")

        def run_rec() -> None:
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            self._record_proc = proc
            GLib.idle_add(self._set_record_running, True)
            proc.communicate()
            self._record_proc = None
            GLib.idle_add(self._set_record_running, False)
            GLib.idle_add(self._log, f"Rekaman tersimpan: {out_path}")
            GLib.idle_add(self._toast, "Rekaman tersimpan di ~/Videos/RIF-STB-Control/")

        threading.Thread(target=run_rec, daemon=True).start()

    def _set_record_running(self, running: bool) -> None:
        box = self.record_btn.get_child()
        if isinstance(box, Gtk.Box):
            lbl = box.get_last_child()
            if isinstance(lbl, Gtk.Label):
                lbl.set_label("Stop Rekam" if running else "Rekam Layar")
        if running:
            self.record_btn.remove_css_class("now-dock-rec")
            self.record_btn.add_css_class("now-dock-rec-active")
        else:
            self.record_btn.remove_css_class("now-dock-rec-active")
            self.record_btn.add_css_class("now-dock-rec")

    def _on_terminal_clicked(self, *_) -> None:
        dev = self._active_device()
        serial = self._active_serial()
        if not dev or not serial:
            self._toast("Pilih STB terlebih dahulu.")
            return
        ok, msg = launch_terminal_shell(self.cfg, serial, dev.name)
        self._log(msg)
        self._toast(msg)

    # ------------------------------------------------------------------
    # Quick Actions, Remote, Files, System Details
    # ------------------------------------------------------------------
    def _run_bg(
        self,
        fn: Callable[[], tuple[bool, str]],
        start_msg: str = "",
        on_done: Optional[Callable[[bool, str], None]] = None,
    ) -> None:
        if start_msg:
            self._log(start_msg)
            self._toast(start_msg)

        def worker() -> None:
            ok, msg = fn()
            GLib.idle_add(self._log, ("OK: " if ok else "ERROR: ") + msg)
            GLib.idle_add(self._toast, msg)
            if on_done:
                GLib.idle_add(on_done, ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _require_connected(self) -> Optional[str]:
        if not self.status.connected or not self.status.serial:
            self._toast("STB aktif belum tersambung. Klik 'Perbarui' atau pilih STB di Daftar STB.")
            return None
        return self.status.serial

    def _send_key(self, keycode: str) -> None:
        serial = self._require_connected()
        if not serial:
            return
        threading.Thread(target=lambda: send_keyevent(serial, keycode), daemon=True).start()
        self._log(f"Remote key: {keycode}")
        if keycode in ("KEYCODE_HOME", "KEYCODE_BACK"):
            GLib.timeout_add(1200, lambda: (self.refresh_status(manual=False), False)[1])

    def _on_stop_foreground_app(self, *_) -> None:
        serial = self._require_connected()
        if not serial or not self.status.foreground_pkg:
            return
        pkg = self.status.foreground_pkg
        self._run_bg(
            lambda: force_stop_app(serial, pkg),
            f"Menghentikan {self.status.foreground_name}...",
            on_done=lambda ok, _: GLib.timeout_add(900, lambda: (self.refresh_status(manual=False), False)[1]) if ok else None,
        )

    def _on_open_tv_settings(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: open_android_settings(serial))

    def _on_send_text(self, press_enter: bool = False) -> None:
        serial = self._require_connected()
        if not serial:
            return
        text = self.tv_text_entry.get_text()
        if not text:
            return
        self.tv_text_entry.set_text("")
        self._run_bg(lambda: send_text(serial, text, press_enter=press_enter))

    def _on_open_url(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        url = self.tv_url_entry.get_text().strip()
        if not url:
            return
        self.tv_url_entry.set_text("")
        self._run_bg(lambda: open_url_on_tv(serial, url))

    def _on_screenshot(self, *_) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        self._toast("Mengambil screenshot...")

        def worker() -> None:
            ok, path_or_err, is_black = take_screenshot(serial, dev.name)
            GLib.idle_add(self._on_screenshot_done, ok, path_or_err, is_black)

        threading.Thread(target=worker, daemon=True).start()

    def _on_screenshot_done(self, ok: bool, path_or_err: str, is_black: bool) -> None:
        if not ok:
            self._log(f"ERROR: {path_or_err}")
            self._toast(path_or_err)
            return
        self._last_screenshot_path = path_or_err
        self.open_ss_btn.set_visible(True)
        if is_black:
            self._log(f"Screenshot tersimpan ({Path(path_or_err).name}) — hitam karena video HW aktif.")
            self._toast("Screenshot tersimpan (video HW tampil hitam)")
        else:
            self._log(f"OK: Screenshot tersimpan di {path_or_err}")
            self._toast(f"Screenshot tersimpan: {Path(path_or_err).name}")

    def _on_open_last_screenshot(self, *_) -> None:
        if self._last_screenshot_path and Path(self._last_screenshot_path).exists():
            subprocess.Popen(["xdg-open", self._last_screenshot_path], start_new_session=True)

    def _on_push_file(self, *_, target_dir: str = "/sdcard/Download") -> None:
        serial = self._require_connected()
        if not serial:
            return
        dialog = Gtk.FileDialog(title=f"Pilih File untuk Dikirim ke {target_dir}")

        def on_sel(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.open_finish(res)
            except Exception:
                return
            if f and f.get_path():
                p = f.get_path()
                self._run_bg(
                    lambda: push_file(serial, p, remote_dir=target_dir),
                    f"Mengirim {Path(p).name} ke {target_dir}...",
                    on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None,
                )

        dialog.open(self, None, on_sel)

    def _on_clear_ram(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: clear_ram_cache(serial), "Membersihkan RAM...", on_done=lambda ok, _: self.refresh_status(manual=False) if ok else None)

    def _on_trim_caches(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: trim_all_caches(serial), "Memangkas cache semua aplikasi...", on_done=lambda ok, _: self.refresh_status(manual=False) if ok else None)

    def _on_restart_tailscale(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: restart_tailscale_on_stb(serial), "Me-restart Tailscale di STB...")

    def _on_reboot_stb(self, *_) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        dlg = Adw.AlertDialog(heading=f"Reboot {dev.name}?", body="STB akan restart dan kembali online otomatis.")
        dlg.add_response("cancel", "Batal")
        dlg.add_response("reboot", "Reboot")
        dlg.set_response_appearance("reboot", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "reboot":
                self._run_bg(lambda: reboot_stb(serial, recovery=False), f"Mengirim reboot ke {dev.name}...")

        dlg.choose(self, None, on_resp)

    def _on_reboot_recovery(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dlg = Adw.AlertDialog(heading="Reboot ke Mode Recovery?", body="STB akan masuk ke mode Recovery.")
        dlg.add_response("cancel", "Batal")
        dlg.add_response("rec", "Reboot Recovery")
        dlg.set_response_appearance("rec", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "rec":
                self._run_bg(lambda: reboot_stb(serial, recovery=True), "Reboot ke Recovery...")

        dlg.choose(self, None, on_resp)

    def _on_file_go_up(self, *_) -> None:
        cur = self._current_remote_dir.rstrip("/")
        if cur and cur != "/":
            self._load_remote_dir(str(Path(cur).parent))

    def _load_remote_dir(self, directory: str) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._current_remote_dir = directory
        self.path_lbl.set_label(directory)
        self.files_loading.set_loading(True, f"Membaca {directory}...", "Mengambil daftar file dari penyimpanan STB...")

        def worker() -> None:
            items = list_remote_dir(serial, directory)
            GLib.idle_add(self._render_remote_dir, serial, items)

        threading.Thread(target=worker, daemon=True).start()

    def _render_remote_dir(self, serial: str, items: list[RemoteFileEntry]) -> None:
        self.files_loading.set_loading(False)
        child = self.files_listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.files_listbox.remove(child)
            child = nxt
        if not items:
            lbl = Gtk.Label(label="Folder kosong atau tidak dapat diakses.")
            lbl.add_css_class("card-muted")
            lbl.set_margin_top(20)
            lbl.set_margin_bottom(20)
            self.files_listbox.append(lbl)
            return
        for entry in items:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("list-row-pad")
            row.append(Gtk.Image.new_from_icon_name("folder-symbolic" if entry.is_dir else "text-x-generic-symbolic"))
            nl = Gtk.Label(label=entry.name, xalign=0)
            nl.set_hexpand(True)
            nl.set_ellipsize(3)
            row.append(nl)
            sl = Gtk.Label(label=entry.size)
            sl.add_css_class("card-muted")
            row.append(sl)
            if entry.is_dir:
                b = Gtk.Button(label="Buka")
                b.add_css_class("btn-secondary")
                b.connect("clicked", lambda _, p=entry.full_path: self._load_remote_dir(p))
                row.append(b)
            else:
                b = Gtk.Button(label="Unduh")
                b.add_css_class("btn-secondary")
                b.connect("clicked", lambda _, p=entry.full_path: self._run_bg(lambda: pull_file(serial, p), f"Mengunduh {Path(p).name}..."))
                row.append(b)
            rm = Gtk.Button(icon_name="user-trash-symbolic")
            rm.add_css_class("flat")
            rm.connect("clicked", lambda _, e=entry: self._confirm_delete_file(serial, e))
            row.append(rm)
            self.files_listbox.append(row)

    def _confirm_delete_file(self, serial: str, entry: RemoteFileEntry) -> None:
        dlg = Adw.AlertDialog(heading="Hapus File di STB?", body=f"Hapus permanen '{entry.full_path}'?")
        dlg.add_response("cancel", "Batal")
        dlg.add_response("del", "Hapus")
        dlg.set_response_appearance("del", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "del":
                self._run_bg(
                    lambda: delete_remote_file(serial, entry.full_path),
                    f"Menghapus {entry.name}...",
                    on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None,
                )

        dlg.choose(self, None, on_resp)

    def _load_device_details(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.sys_loading.set_loading(True)

        def worker() -> None:
            d = get_device_details(serial)
            GLib.idle_add(self._render_device_details, d)

        threading.Thread(target=worker, daemon=True).start()

    def _render_device_details(self, d: StbDeviceDetails) -> None:
        self.sys_loading.set_loading(False)
        self._sys_vals["model"].set_label(d.model)
        self._sys_vals["board"].set_label(d.board)
        self._sys_vals["android"].set_label(f"{d.android_ver} ({d.sdk})")
        self._sys_vals["abi"].set_label(d.abi)
        self._sys_vals["kernel"].set_label(d.kernel)
        self._sys_vals["cpu"].set_label(d.cpu_info)
        self._sys_vals["res"].set_label(d.resolution)
        self._sys_vals["lan_ip"].set_label(d.lan_ip)
        self._sys_vals["ts_ip"].set_label(d.tailscale_ip)
        self._sys_vals["root"].set_label(d.root_info)
        self._sys_vals["tailscaled"].set_label(d.tailscaled_info)

    def _on_view_tailscale_log(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            threading.Thread(target=lambda: GLib.idle_add(self._show_text_dialog, "Log Tailscale STB", get_tailscale_log(serial)), daemon=True).start()

    def _on_view_magisk_log(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            threading.Thread(target=lambda: GLib.idle_add(self._show_text_dialog, "Log Magisk STB", get_magisk_log(serial)), daemon=True).start()

    def _show_text_dialog(self, title: str, content: str) -> None:
        win = Adw.Window(transient_for=self, title=title, default_width=760, default_height=460)
        tv = Adw.ToolbarView()
        tv.add_top_bar(Adw.HeaderBar())
        sc = Gtk.ScrolledWindow()
        sc.set_margin_top(12)
        sc.set_margin_bottom(12)
        sc.set_margin_start(12)
        sc.set_margin_end(12)
        view = Gtk.TextView()
        view.set_editable(False)
        view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        view.add_css_class("log-box")
        view.get_buffer().set_text(content)
        sc.set_child(view)
        tv.set_content(sc)
        win.set_content(tv)
        win.present()

    def _log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, f"[{ts}] {text}\n")
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, False, 0.0, 0.0)

    def _toast(self, message: str) -> None:
        self.toast_overlay.add_toast(Adw.Toast(title=message, timeout=3))


class RifStbControlApp(Adw.Application):
    def __init__(self) -> None:
        super().__init__(application_id=__app_id__)
        GLib.set_prgname("rif-stb-control")
        GLib.set_application_name(__app_name__)

    def do_activate(self) -> None:
        style_mgr = Adw.StyleManager.get_default()
        style_mgr.set_color_scheme(Adw.ColorScheme.FORCE_DARK)

        css_provider = Gtk.CssProvider()
        css_provider.load_from_data(APP_CSS.encode("utf-8"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(),
            css_provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

        win = self.props.active_window
        if not win:
            win = RifStbControlWindow(self)
        win.present()


def main() -> int:
    return RifStbControlApp().run(None)
