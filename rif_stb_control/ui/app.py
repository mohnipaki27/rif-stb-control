from __future__ import annotations

import re
import subprocess
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Pango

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
    diagnose_scrcpy_exit,
    force_stop_app,
    friendly_app_info,
    get_device_details,
    get_magisk_log,
    get_tailscale_log,
    install_apk_silent_streaming,
    install_remote_apk,
    launch_app,
    launch_tailscale_installer,
    launch_terminal_shell,
    list_installed_apps,
    list_remote_dir,
    mkdir_remote,
    open_android_settings,
    open_url_on_tv,
    probe_device,
    pull_file,
    push_file,
    reboot_stb,
    reconnect_adb_serial,
    reload_app_for_live_video,
    rename_remote,
    resolve_scrcpy_plan,
    resolve_scrcpy_profile,
    restart_tailscale_on_stb,
    send_keyevent,
    send_text,
    set_amlogic_osd_video_mode,
    start_scrcpy_monitored,
    take_screenshot,
    trim_all_caches,
    uninstall_app,
)
from ..core.apk_inspector import ApkComparison, ApkMetadata, compare_apk_with_installed, inspect_apk_file
from ..core.app_icons import app_monogram_info, fetch_app_icon, get_cached_app_icon
from ..core.billing import (
    evaluate_billing,
    format_date_id,
    format_rupiah,
    mark_device_paid,
    parse_iso_date,
    summarize_fleet_billing,
)
from ..core.config import AppConfig, FleetStore, StbDevice
from ..core.fleet import (
    TailscaleAccountInfo,
    batch_billing_lock,
    batch_install_apk,
    batch_install_apk_bundle,
    batch_run_action,
    batch_send_tv_banner,
    get_tailscale_account_info,
    login_pc_tailscale_cli,
    probe_fleet_parallel,
)
from ..core.locker import (
    LockState,
    cancel_countdown_timer,
    dismiss_tv_banner,
    get_lock_state,
    lock_stb,
    set_night_schedule,
    show_tv_banner,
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
from ..core.stb_tools import (
    StbDisplayInfo,
    StbNetworkInfo,
    UpdateCheckResult,
    backup_app_data,
    check_app_update,
    download_and_install_update,
    get_boot_app,
    get_display_info,
    get_recent_logcat,
    get_stb_network_info,
    parse_release_highlights,
    relaunch_linux_app,
    restore_app_data,
    run_stb_ping_test,
    set_boot_app,
    set_display_density,
    set_display_size,
    set_stb_private_dns,
)
from ..core.wallpaper import (
    PRESET_WALLPAPERS,
    PresetWallpaper,
    StbWallpaperItem,
    WallpaperInfo,
    apply_wallpaper_from_local,
    apply_wallpaper_from_stb,
    delete_stb_wallpaper,
    fetch_current_wallpaper_preview,
    get_wallpaper_metadata,
    list_stb_wallpapers,
    pull_stb_wallpaper_preview,
    render_preset_wallpaper,
    restore_original_wallpaper,
)
from .dialogs import (
    BatchOperationWindow,
    DeviceEditorDialog,
    LanScanDialog,
    TailscaleImportDialog,
)
from .style import APP_CSS
from .widgets import (
    AnimatedAppIcon,
    HeroWaveCanvas,
    LiveActivityBars,
    ModernLoadingBanner,
    ModernLoadingBar,
    ModernLoadingSpinner,
    ScheduleTimelineBar,
    StudioGauge,
)

ASSETS_DIR = Path(__file__).resolve().parent.parent.parent / "assets"
ICON_PNG = ASSETS_DIR / "rif-stb-control-256.png"
SUPPORT_QRIS_PATH = ASSETS_DIR / "support-qris.jpeg"


class RifStbControlWindow(Adw.ApplicationWindow):
    def __init__(self, app: Adw.Application) -> None:
        super().__init__(application=app, title=__app_name__)
        self.set_default_size(1180, 750)
        self.set_size_request(620, 500)
        self._resp_tier: str = ""
        self._resp_timer_id: Optional[int] = None
        self._sidebar_user_override: Optional[bool] = None
        self._fleet_row_splits: list[Gtk.Box] = []
        self._billing_row_splits: list[Gtk.Box] = []
        self._apps_row_splits: list[Gtk.Box] = []
        self._wp_preview_dims: tuple[int, int] = (384, 216)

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
        self._scrcpy_launching: bool = False
        self._scrcpy_launch_gen: int = 0
        self._scrcpy_dash_gen: int = 0
        self._scrcpy_launching_proc: Optional[subprocess.Popen] = None
        self._scrcpy_launching_is_dash: bool = False
        self._scrcpy_app_procs: list[subprocess.Popen] = []
        self._scrcpy_cancel_ev: Optional[threading.Event] = None
        self._scrcpy_launch_timer_id: Optional[int] = None
        self._scrcpy_launch_t0: float = 0.0
        self._record_proc: Optional[subprocess.Popen] = None
        self._amlogic_auto_osd_applied: set[str] = set()
        self._wp_active_fetches: int = 0
        self._wp_active_fetch_key: str = ""
        self._wp_preview_gen: int = 0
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
        self._billing_filter: str = "all"
        self._billing_filter_btns: dict[str, Gtk.Button] = {}
        self._lock_mode_selected: str = "banner"  # "banner" | "sleep"
        self._lock_state_cache: LockState = LockState()
        self._lock_selected_pkgs: set[str] = set()
        self._lock_use_selective: bool = False
        self._lock_image_path: str = ""
        self._ts_account_info: Optional[TailscaleAccountInfo] = None
        self._dir_entries_cache: list[RemoteFileEntry] = []
        self._apk_queue_paths: list[str] = []
        self._quick_msg_image: str = ""
        self._prov_auth_mode: str = "browser"
        self._prov_last_auth_url: str = ""
        self._current_page_key: str = "dashboard"
        self._latest_update_url: str = ""
        self._latest_update_result: Optional[UpdateCheckResult] = None
        self._updating_app: bool = False
        self._update_poll_id: Optional[int] = None
        self._support_popup_shown = False
        self._wp_loading = False
        self._wp_info: WallpaperInfo = WallpaperInfo()
        self._wp_items: list[StbWallpaperItem] = []
        self._wp_selected_local = ""
        self._wp_selected_remote = ""
        self._wp_selected_preset: Optional[PresetWallpaper] = None
        self._wp_selected_label = ""
        self._checking_update: bool = False
        self._boot_app_pkg: str = ""

        self.connect("close-request", self._on_close_request)

        # Keyboard shortcut controller for Remote TV page (arrows, Enter, Backspace, +/-)
        key_ctrl = Gtk.EventControllerKey()
        key_ctrl.connect("key-pressed", self._on_window_key_pressed)
        self.add_controller(key_ctrl)

        # Ensure active device is valid if fleet is non-empty
        if self.fleet.devices and not self.fleet.get(self.cfg.active_device_id):
            self.cfg.active_device_id = self.fleet.devices[0].id
            self.cfg.save()

        self._build_ui()
        self._apply_config_to_widgets()
        self._refresh_device_switcher()
        self._render_fleet_list()
        self._render_billing_page()

        mode_desc = (
            f"Live {self.cfg.refresh_interval} dtk (Hemat: jeda saat tak fokus & 60 dtk saat Sleep)"
            if self.cfg.auto_refresh
            else "Mode On-Demand • 0% Loop"
        )
        self._log(
            f"{__app_name__} v{__version__} ({__developer__}) siap — "
            f"{mode_desc} ({len(self.fleet.devices)} perangkat terdaftar)."
        )

        if self.fleet.devices:
            self._switch_page("dashboard")
            self.refresh_status(manual=False)
        else:
            self._switch_page("fleet")
            self._set_status_state("offline", "Belum ada STB")

        self._schedule_auto_refresh()
        self._refresh_tailscale_account()
        if self.cfg.check_updates_on_start:
            self._check_for_updates(manual=False)
            self._update_poll_id = GLib.timeout_add_seconds(90, self._realtime_update_poll_tick)
        GLib.timeout_add(450, self._show_support_qris_popup_once)

    def _show_support_qris_popup_once(self) -> bool:
        if not self._support_popup_shown:
            self._support_popup_shown = True
            self._show_support_qris_popup()
        return False

    def _show_support_qris_popup(self) -> None:
        if not SUPPORT_QRIS_PATH.exists():
            return
        win = Adw.Window(title="Traktir Kopi — RIF STB Control")
        win.set_transient_for(self)
        win.set_modal(True)
        win.set_default_size(680, 415)
        win.set_resizable(False)
        win.add_css_class("support-shell")

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_show_end_title_buttons(True)
        hb.set_title_widget(Gtk.Label(label="Dukungan Pengembangan"))
        tv.add_top_bar(hb)

        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        outer.set_margin_top(10)
        outer.set_margin_bottom(16)
        outer.set_margin_start(16)
        outer.set_margin_end(16)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=22)
        card.add_css_class("support-card")

        # Left column: warm copy + 100% gratis note + buttons
        left = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        left.set_hexpand(True)
        left.set_valign(Gtk.Align.FILL)

        pill_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pill = Gtk.Label(label="100% GRATIS & OPEN-SOURCE")
        pill.add_css_class("support-gratis-pill")
        pill_row.append(pill)
        left.append(pill_row)

        ttl = Gtk.Label(label="Traktir Kopi untuk Developer ☕", xalign=0, wrap=True)
        ttl.add_css_class("support-title")
        left.append(ttl)

        body_txt = (
            "RIF STB Control 100% Gratis selamanya — tanpa iklan, tanpa batasan jumlah STB, "
            "dan tanpa biaya langganan.\n\n"
            "Pop-up ini murni sukarela buat kamu yang merasa terbantu dan ingin mentraktir kopi "
            "agar pengembangan fitur baru serta perbaikan bug terus jalan. Tidak wajib sama sekali — "
            "langsung pakai sepuasnya!"
        )
        body_lbl = Gtk.Label(label=body_txt, xalign=0, wrap=True)
        body_lbl.add_css_class("support-body")
        left.append(body_lbl)

        note_lbl = Gtk.Label(
            label="Developed by Ruang Rifai • Terima kasih sudah ikut memakai & meramaikan komunitas STB!",
            xalign=0,
            wrap=True,
        )
        note_lbl.add_css_class("support-note")
        left.append(note_lbl)

        sp = Gtk.Box()
        sp.set_vexpand(True)
        left.append(sp)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        b_later = Gtk.Button(label="Nanti Saja")
        b_later.add_css_class("btn-secondary")
        b_later.set_hexpand(True)
        b_later.connect("clicked", lambda *_: win.close())

        b_ok = Gtk.Button(label="Oke, Siap!")
        b_ok.add_css_class("btn-primary")
        b_ok.set_hexpand(True)
        b_ok.connect("clicked", lambda *_: win.close())

        btn_row.append(b_later)
        btn_row.append(b_ok)
        left.append(btn_row)
        card.append(left)

        # Right column: crisp white clickable QRIS frame (click to zoom!)
        right = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        right.set_valign(Gtk.Align.CENTER)
        right.set_halign(Gtk.Align.CENTER)

        qris_btn = Gtk.Button()
        qris_btn.add_css_class("support-qris-btn")
        qris_btn.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        qris_btn.set_tooltip_text("Klik gambar QRIS untuk memperbesar")
        qris_frame = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        qris_frame.add_css_class("support-qris-frame")
        pic = Gtk.Picture.new_for_filename(str(SUPPORT_QRIS_PATH))
        pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        pic.set_can_shrink(True)
        pic.set_size_request(214, 300)
        qris_frame.append(pic)
        qris_btn.set_child(qris_frame)
        qris_btn.connect("clicked", lambda *_: self._open_qris_zoom_window(win))
        right.append(qris_btn)

        cap = Gtk.Label(label="Klik gambar untuk memperbesar • Scan QRIS", xalign=0.5)
        cap.add_css_class("support-qris-cap")
        right.append(cap)
        card.append(right)

        outer.append(card)
        tv.set_content(outer)
        win.set_content(tv)
        win.present()

    def _open_qris_zoom_window(self, parent_win: Adw.Window) -> None:
        if not SUPPORT_QRIS_PATH.exists():
            return
        zwin = Adw.Window(title="QRIS Traktir Kopi — RIF STB Control")
        zwin.set_transient_for(parent_win)
        zwin.set_modal(True)
        zwin.set_default_size(500, 720)
        zwin.add_css_class("support-shell")

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        hb.set_title_widget(Gtk.Label(label="QRIS Dukungan • Rifai Store"))
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(12)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)
        box.set_halign(Gtk.Align.CENTER)

        qbtn = Gtk.Button()
        qbtn.add_css_class("support-qris-btn")
        qbtn.set_cursor(Gdk.Cursor.new_from_name("pointer"))
        qbtn.set_tooltip_text("Klik untuk menutup perbesaran")
        qframe = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        qframe.add_css_class("support-qris-frame")
        zpic = Gtk.Picture.new_for_filename(str(SUPPORT_QRIS_PATH))
        zpic.set_content_fit(Gtk.ContentFit.CONTAIN)
        zpic.set_can_shrink(True)
        zpic.set_size_request(430, 595)
        qframe.append(zpic)
        qbtn.set_child(qframe)
        qbtn.connect("clicked", lambda *_: zwin.close())
        box.append(qbtn)

        hint = Gtk.Label(label="Scan pakai GoPay, OVO, DANA, ShopeePay, SeaBank, BCA, BRI, Mandiri, dll.", xalign=0.5, wrap=True)
        hint.add_css_class("support-qris-cap")
        box.append(hint)

        b_close = Gtk.Button(label="Tutup Perbesaran")
        b_close.add_css_class("btn-primary")
        b_close.connect("clicked", lambda *_: zwin.close())
        box.append(b_close)

        tv.set_content(box)
        zwin.set_content(tv)
        zwin.present()

    def _realtime_update_poll_tick(self) -> bool:
        if self.cfg.check_updates_on_start and not self._updating_app and not self._checking_update:
            self._check_for_updates(manual=False)
        return True

    def _on_close_request(self, *_) -> bool:
        if self._refresh_source_id is not None:
            GLib.source_remove(self._refresh_source_id)
            self._refresh_source_id = None
        if self._update_poll_id is not None:
            GLib.source_remove(self._update_poll_id)
            self._update_poll_id = None
        def_id = getattr(self, "_deferred_refresh_id", None)
        if def_id is not None:
            try:
                GLib.source_remove(def_id)
            except Exception:
                pass
            self._deferred_refresh_id = None
        if self._scrcpy_launch_timer_id is not None:
            try:
                GLib.source_remove(self._scrcpy_launch_timer_id)
            except Exception:
                pass
            self._scrcpy_launch_timer_id = None
        self._scrcpy_user_stopped = True
        if self._scrcpy_cancel_ev is not None:
            self._scrcpy_cancel_ev.set()
        for proc in (self._scrcpy_proc, self._scrcpy_launching_proc, self._record_proc, *self._scrcpy_app_procs):
            if proc and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
        temp_osd_ser = getattr(self, "_temp_osd_serial", "")
        if temp_osd_ser:
            self._temp_osd_serial = ""
            try:
                set_amlogic_osd_video_mode(temp_osd_ser, False)
            except Exception:
                pass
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
        self.sidebar_toggle_btn = Gtk.Button(icon_name="sidebar-show-symbolic")
        self.sidebar_toggle_btn.add_css_class("sidebar-toggle-btn")
        self.sidebar_toggle_btn.set_tooltip_text("Tampilkan / Sembunyikan Menu Sidebar (hemat ruang di layar kecil)")
        self.sidebar_toggle_btn.connect("clicked", self._on_toggle_sidebar)
        header.pack_start(self.sidebar_toggle_btn)

        self.header_title_lbl = Gtk.Label(label=__app_name__)
        self.header_title_lbl.add_css_class("heading")
        self.header_title_lbl.set_ellipsize(Pango.EllipsizeMode.END)
        header.set_title_widget(self.header_title_lbl)

        right_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.header_spinner = Gtk.Spinner()
        right_box.append(self.header_spinner)

        # Modern Top-Bar Update Pill (appears automatically in realtime when new version is available)
        self.header_update_btn = Gtk.Button()
        self.header_update_btn.add_css_class("header-update-btn")
        self.header_update_btn.set_visible(False)
        ub_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        ub_row.append(Gtk.Image.new_from_icon_name("software-update-available-symbolic"))
        self.header_update_lbl = Gtk.Label(label="Versi Baru")
        ub_row.append(self.header_update_lbl)
        self.header_update_btn.set_child(ub_row)
        self.header_update_btn.set_tooltip_text("Klik untuk melihat catatan rilis dan pasang pembaruan otomatis")
        self.header_update_btn.connect("clicked", lambda *_: self._switch_page("updates"))
        right_box.append(self.header_update_btn)

        ref_btn = Gtk.Button()
        ref_btn.add_css_class("header-refresh-btn")
        rb = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        rb.append(Gtk.Image.new_from_icon_name("view-refresh-symbolic"))
        rb.append(Gtk.Label(label="Refresh STB"))
        ref_btn.set_child(rb)
        ref_btn.set_tooltip_text("Tarik data terbaru dari STB aktif & Tailscale")
        ref_btn.connect("clicked", lambda *_: (self.refresh_status(manual=True), self._refresh_tailscale_account()))
        right_box.append(ref_btn)
        header.pack_end(right_box)
        toolbar_view.add_top_bar(header)

        self._sidebar_widget = self._build_sidebar()

        content_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        content_col.set_hexpand(True)
        content_col.set_vexpand(True)

        self.page_stack = Gtk.Stack()
        self.page_stack.set_hexpand(True)
        self.page_stack.set_vexpand(True)
        self.page_stack.set_hhomogeneous(False)
        self.page_stack.set_vhomogeneous(False)
        self.page_stack.set_transition_type(Gtk.StackTransitionType.SLIDE_UP_DOWN)
        self.page_stack.set_transition_duration(210)

        self.page_stack.add_named(self._build_fleet_page(), "fleet")
        self.page_stack.add_named(self._build_billing_page(), "billing")
        self.page_stack.add_named(self._build_provision_page(), "provision")
        self.page_stack.add_named(self._build_dashboard_page(), "dashboard")
        self.page_stack.add_named(self._build_apps_page(), "apps")
        self.page_stack.add_named(self._build_apk_page(), "apk")
        self.page_stack.add_named(self._build_remote_page(), "remote")
        self.page_stack.add_named(self._build_lock_page(), "lock")
        self.page_stack.add_named(self._build_files_system_page(), "files")
        self.page_stack.add_named(self._build_wallpaper_page(), "wallpaper")
        self.page_stack.add_named(self._build_updates_page(), "updates")
        self.page_stack.add_named(self._build_settings_page(), "settings")

        content_col.append(self.page_stack)

        # Collapsible Responsive Sidebar via Adw.OverlaySplitView (with Gtk.Revealer fallback on older Adw)
        self._split_view = None
        self._sidebar_revealer = None
        if hasattr(Adw, "OverlaySplitView"):
            split = Adw.OverlaySplitView()
            split.set_sidebar(self._sidebar_widget)
            split.set_content(content_col)
            split.set_min_sidebar_width(220)
            split.set_max_sidebar_width(254)
            split.set_pin_sidebar(True)
            split.set_show_sidebar(True)
            self._split_view = split
            toolbar_view.set_content(split)
        else:
            body = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=0)
            rev = Gtk.Revealer()
            rev.set_transition_type(Gtk.RevealerTransitionType.SLIDE_RIGHT)
            rev.set_reveal_child(True)
            rev.set_child(self._sidebar_widget)
            self._sidebar_revealer = rev
            body.append(rev)
            body.append(content_col)
            toolbar_view.set_content(body)

        self.root_overlay = Gtk.Overlay()
        self.root_overlay.set_child(toolbar_view)
        self.scrcpy_launch_overlay = self._build_scrcpy_launch_overlay()
        self.root_overlay.add_overlay(self.scrcpy_launch_overlay)

        self.toast_overlay.set_child(self.root_overlay)
        self.set_content(self.toast_overlay)

        # Listen to all window width/maximize changes (Wayland & X11)
        self.connect("notify::default-width", lambda *_: self._schedule_responsive_layout())
        self.connect("notify::maximized", lambda *_: self._schedule_responsive_layout())
        self.connect("realize", self._on_window_realized)
        GLib.idle_add(self._apply_responsive_layout)

    def _on_window_realized(self, *_args) -> None:
        surf = self.get_surface()
        if surf is not None:
            try:
                surf.connect("notify::width", lambda *_: self._schedule_responsive_layout())
            except Exception:
                pass
        self._schedule_responsive_layout()

    def _on_toggle_sidebar(self, *_args) -> None:
        if self._split_view is not None:
            want = not self._split_view.get_show_sidebar()
            self._sidebar_user_override = want
            self._split_view.set_show_sidebar(want)
        elif self._sidebar_revealer is not None:
            want = not self._sidebar_revealer.get_reveal_child()
            self._sidebar_user_override = want
            self._sidebar_revealer.set_reveal_child(want)
        self._resp_tier = ""
        self._schedule_responsive_layout()

    def _schedule_responsive_layout(self) -> None:
        if self._resp_timer_id is not None:
            try:
                GLib.source_remove(self._resp_timer_id)
            except Exception:
                pass
        self._resp_timer_id = GLib.timeout_add(40, self._on_resp_timer)

    def _on_resp_timer(self) -> bool:
        self._resp_timer_id = None
        self._apply_responsive_layout()
        return False

    def _content_width(self) -> int:
        pw = self.page_stack.get_width() if hasattr(self, "page_stack") else 0
        if pw > 120:
            return pw
        w = self.get_width() or self.get_default_size()[0] or 1180
        sb_vis = False
        if self._split_view is not None:
            sb_vis = self._split_view.get_show_sidebar() and not self._split_view.get_collapsed()
        elif self._sidebar_revealer is not None:
            sb_vis = self._sidebar_revealer.get_reveal_child()
        return max(420, w - (242 if sb_vis else 0))

    def _make_wrap_box(self, h_spacing: int = 6, v_spacing: int = 6) -> Gtk.Widget:
        """Cross-version wrapping container: Adw.WrapBox on Libadwaita >=1.7, Gtk.FlowBox fallback."""
        if hasattr(Adw, "WrapBox"):
            wb = Adw.WrapBox(child_spacing=h_spacing, line_spacing=v_spacing)
            wb.set_hexpand(True)
            return wb
        fb = Gtk.FlowBox()
        fb.add_css_class("wrap-flow")
        fb.set_selection_mode(Gtk.SelectionMode.NONE)
        fb.set_homogeneous(False)
        fb.set_column_spacing(h_spacing)
        fb.set_row_spacing(v_spacing)
        fb.set_min_children_per_line(1)
        fb.set_max_children_per_line(20)
        fb.set_halign(Gtk.Align.FILL)
        fb.set_hexpand(True)
        return fb

    def _apply_responsive_layout(self) -> bool:
        win_w = self.get_width() or self.get_default_size()[0] or 1180
        if win_w < 300:
            win_w = 1180

        # Auto-collapse sidebar into overlay drawer on narrow / half-tiled windows (<960px)
        narrow_shell = win_w < 960
        if self._split_view is not None:
            if self._split_view.get_collapsed() != narrow_shell:
                self._split_view.set_collapsed(narrow_shell)
                if self._sidebar_user_override is None:
                    self._split_view.set_show_sidebar(not narrow_shell)
        elif self._sidebar_revealer is not None:
            want = (not narrow_shell) if self._sidebar_user_override is None else self._sidebar_user_override
            if self._sidebar_revealer.get_reveal_child() != want:
                self._sidebar_revealer.set_reveal_child(want)

        sb_pinned = (
            (self._split_view.get_show_sidebar() and not self._split_view.get_collapsed())
            if self._split_view is not None
            else (self._sidebar_revealer.get_reveal_child() if self._sidebar_revealer is not None else True)
        )
        cw = max(420, win_w - (242 if sb_pinned else 0))

        hero_vert = cw < 860
        dash_mid_vert = cw < 840
        gauge_sz = 128 if cw >= 1040 else (106 if cw >= 840 else 96)
        fleet_tb_vert = cw < 760
        fleet_row_vert = cw < 900
        bill_row_vert = cw < 900
        apps_hdr_vert = cw < 780
        apps_tb_vert = cw < 760
        apps_row_vert = cw < 1040
        apk_hdr_vert = cw < 740
        remote_vert = cw < 820
        lock_top_vert = cw < 860
        lock_cols_vert = cw < 840
        files_path_vert = cw < 680
        files_net_vert = cw < 920
        wp_top_vert = cw < 860
        wp_studio_vert = cw < 860
        wp_prev_dims = (384, 216) if cw >= 680 else (288, 162)
        upd_top_vert = cw < 820
        upd_meta_vert = cw < 700
        compact_pad = cw < 920

        tier = (
            f"{int(hero_vert)}|{int(dash_mid_vert)}|{gauge_sz}|{int(fleet_tb_vert)}|"
            f"{int(fleet_row_vert)}|{int(bill_row_vert)}|{int(apps_hdr_vert)}|{int(apps_tb_vert)}|"
            f"{int(apps_row_vert)}|{int(apk_hdr_vert)}|{int(remote_vert)}|{int(lock_top_vert)}|"
            f"{int(lock_cols_vert)}|{int(files_path_vert)}|{int(files_net_vert)}|{int(wp_top_vert)}|"
            f"{int(wp_studio_vert)}|{wp_prev_dims[0]}|{int(upd_top_vert)}|{int(upd_meta_vert)}|{int(compact_pad)}"
        )
        if tier == self._resp_tier:
            return False
        self._resp_tier = tier

        H, V = Gtk.Orientation.HORIZONTAL, Gtk.Orientation.VERTICAL

        # 1. Dashboard
        if hasattr(self, "_dash_root_box"):
            m = 12 if compact_pad else 20
            self._dash_root_box.set_margin_start(m)
            self._dash_root_box.set_margin_end(m)
        if hasattr(self, "_dash_hero_strip"):
            self._dash_hero_strip.set_orientation(V if hero_vert else H)
        if hasattr(self, "_dash_offline_banner"):
            self._dash_offline_banner.set_orientation(V if cw < 680 else H)
        if hasattr(self, "_dash_mid_row"):
            self._dash_mid_row.set_orientation(V if dash_mid_vert else H)
        for g_attr in ("gauge_temp", "gauge_ram", "gauge_disk"):
            g = getattr(self, g_attr, None)
            if g is not None:
                g.set_gauge_size(gauge_sz)

        # 2. Fleet
        if hasattr(self, "_fleet_tb_box"):
            self._fleet_tb_box.set_orientation(V if fleet_tb_vert else H)
        self._sync_gtk_row_splits(self._fleet_row_splits, fleet_row_vert)

        # 3. Billing
        self._sync_gtk_row_splits(self._billing_row_splits, bill_row_vert)

        # 4. Apps
        if hasattr(self, "_apps_hdr_box"):
            self._apps_hdr_box.set_orientation(V if apps_hdr_vert else H)
        if hasattr(self, "_apps_tb_box"):
            self._apps_tb_box.set_orientation(V if apps_tb_vert else H)
        self._sync_gtk_row_splits(self._apps_row_splits, apps_row_vert)

        # 5. APK
        if hasattr(self, "_apk_hdr_card"):
            self._apk_hdr_card.set_orientation(V if apk_hdr_vert else H)

        # 6. Remote
        if hasattr(self, "_remote_outer_box") and hasattr(self, "_remote_left_card"):
            self._remote_outer_box.set_orientation(V if remote_vert else H)
            self._remote_left_card.set_size_request(-1 if remote_vert else 320, -1)

        # 7. Lock & Schedule
        if hasattr(self, "_lock_top_row"):
            self._lock_top_row.set_orientation(V if lock_top_vert else H)
        if hasattr(self, "_lock_reason_row"):
            self._lock_reason_row.set_orientation(V if cw < 780 else H)
        if hasattr(self, "_lock_img_row"):
            self._lock_img_row.set_orientation(V if cw < 760 else H)
        if hasattr(self, "_lock_cols_box"):
            self._lock_cols_box.set_orientation(V if lock_cols_vert else H)
            self._lock_cols_box.set_homogeneous(not lock_cols_vert)

        # 8. Files, Network & System
        if hasattr(self, "_files_path_row"):
            self._files_path_row.set_orientation(V if files_path_vert else H)
        if hasattr(self, "_files_net_cols"):
            self._files_net_cols.set_orientation(V if files_net_vert else H)
            self._files_net_cols.set_homogeneous(not files_net_vert)

        # 9. Wallpaper
        if hasattr(self, "_wp_top_box"):
            self._wp_top_box.set_orientation(V if wp_top_vert else H)
        if hasattr(self, "_wp_studio_row"):
            self._wp_studio_row.set_orientation(V if wp_studio_vert else H)
        if hasattr(self, "_wp_ov_box") and wp_prev_dims != self._wp_preview_dims:
            self._wp_preview_dims = wp_prev_dims
            pw, ph = wp_prev_dims
            self._wp_ov_box.set_size_request(pw, ph)
            self.wp_preview_pic.set_size_request(pw, ph)

        # 10. Updates
        if hasattr(self, "_upd_hero_top"):
            self._upd_hero_top.set_orientation(V if upd_top_vert else H)
        if hasattr(self, "_upd_meta_row"):
            self._upd_meta_row.set_orientation(V if upd_meta_vert else H)
            self._upd_meta_row.set_homogeneous(not upd_meta_vert)

        return False

    def _sync_gtk_row_splits(self, splits: list[Gtk.Box], vertical: bool) -> None:
        orient = Gtk.Orientation.VERTICAL if vertical else Gtk.Orientation.HORIZONTAL
        alive: list[Gtk.Box] = []
        for box in splits:
            if box.get_parent() is not None:
                box.set_orientation(orient)
                alive.append(box)
        splits[:] = alive

    def _build_scrcpy_launch_overlay(self) -> Gtk.Widget:
        backdrop = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        backdrop.add_css_class("scrcpy-launch-backdrop")
        backdrop.set_hexpand(True)
        backdrop.set_vexpand(True)
        backdrop.set_halign(Gtk.Align.FILL)
        backdrop.set_valign(Gtk.Align.FILL)
        backdrop.set_visible(False)

        center = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        center.set_hexpand(True)
        center.set_vexpand(True)
        center.set_halign(Gtk.Align.CENTER)
        center.set_valign(Gtk.Align.CENTER)

        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        card.add_css_class("scrcpy-launch-card")
        card.set_size_request(400, -1)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        top.set_valign(Gtk.Align.CENTER)
        self._scrcpy_ov_spinner = ModernLoadingSpinner(size=42)
        top.append(self._scrcpy_ov_spinner)

        tcol = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        tcol.set_hexpand(True)
        self._scrcpy_ov_title = Gtk.Label(label="Membuka Layar STB...", xalign=0)
        self._scrcpy_ov_title.add_css_class("scrcpy-launch-title")
        self._scrcpy_ov_stage = Gtk.Label(label="Menghubungkan ke STB...", xalign=0, wrap=True)
        self._scrcpy_ov_stage.add_css_class("scrcpy-launch-stage")
        tcol.append(self._scrcpy_ov_title)
        tcol.append(self._scrcpy_ov_stage)
        top.append(tcol)
        card.append(top)

        self._scrcpy_ov_sub = Gtk.Label(
            label="Mohon tunggu sebentar — loading otomatis hilang saat jendela Scrcpy muncul.",
            xalign=0,
            wrap=True,
        )
        self._scrcpy_ov_sub.add_css_class("scrcpy-launch-sub")
        card.append(self._scrcpy_ov_sub)

        self._scrcpy_ov_bar = ModernLoadingBar()
        card.append(self._scrcpy_ov_bar)

        foot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._scrcpy_ov_plan = Gtk.Label(label="Scrcpy Pintar")
        self._scrcpy_ov_plan.add_css_class("scrcpy-launch-plan")
        self._scrcpy_ov_plan.set_ellipsize(Pango.EllipsizeMode.END)
        self._scrcpy_ov_plan.set_max_width_chars(30)
        self._scrcpy_ov_timer = Gtk.Label(label="00:00")
        self._scrcpy_ov_timer.add_css_class("scrcpy-launch-timer")
        spacer = Gtk.Box()
        spacer.set_hexpand(True)
        b_cancel = Gtk.Button(label="Batal")
        b_cancel.add_css_class("btn-secondary")
        b_cancel.connect("clicked", lambda *_: self._cancel_scrcpy_launch())
        foot.append(self._scrcpy_ov_plan)
        foot.append(spacer)
        foot.append(self._scrcpy_ov_timer)
        foot.append(b_cancel)
        card.append(foot)

        center.append(card)
        backdrop.append(center)
        return backdrop

    def _build_sidebar(self) -> Gtk.Widget:
        rail = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        rail.add_css_class("sidebar-rail")
        rail.set_size_request(238, -1)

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

        # Section 1: Armada & Tagihan STB
        s0 = Gtk.Label(label="ARMADA & TAGIHAN", xalign=0)
        s0.add_css_class("sidebar-section-label")
        rail.append(s0)
        rail.append(self._make_nav_button("fleet", "Daftar STB (Multi-STB)", "network-workgroup-symbolic"))
        billing_btn = self._make_nav_button("billing", "Tagihan & Sewa STB", "x-office-calendar-symbolic")
        self.sidebar_billing_badge = Gtk.Label(label="0")
        self.sidebar_billing_badge.add_css_class("nav-badge-danger")
        self.sidebar_billing_badge.set_valign(Gtk.Align.CENTER)
        self.sidebar_billing_badge.set_visible(False)
        billing_btn.get_child().append(self.sidebar_billing_badge)
        rail.append(billing_btn)
        rail.append(self._make_nav_button("provision", "Setup STB Baru (1-Klik)", "network-vpn-symbolic"))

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
            ("remote", "Remote & Pesan TV", "input-gaming-symbolic"),
            ("lock", "Kunci & Jadwal", "changes-prevent-symbolic"),
            ("files", "File, Jaringan & Sistem", "folder-symbolic"),
            ("wallpaper", "Wallpaper", "preferences-desktop-wallpaper-symbolic"),
        ]:
            rail.append(self._make_nav_button(key, label, icon_name, track_status=True))

        # Section 3: Aplikasi
        s2 = Gtk.Label(label="APLIKASI", xalign=0)
        s2.add_css_class("sidebar-section-label")
        rail.append(s2)
        upd_btn = self._make_nav_button("updates", "Cek Pembaruan", "software-update-available-symbolic")
        self.sidebar_update_badge = Gtk.Label(label="NEW")
        self.sidebar_update_badge.add_css_class("nav-pill-ready")
        self.sidebar_update_badge.set_valign(Gtk.Align.CENTER)
        self.sidebar_update_badge.set_visible(False)
        upd_btn.get_child().append(self.sidebar_update_badge)
        rail.append(upd_btn)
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

        self.ts_login_btn = self._make_btn("Login Tailscale PC (CLI)", "web-browser-symbolic", primary=True)
        self.ts_login_btn.set_visible(False)
        self.ts_login_btn.connect("clicked", self._on_login_tailscale_pc)
        self.ts_card.append(self.ts_login_btn)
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
        self._ts_account_info = info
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
            self._sync_tailscale_relay_label()
            self.ts_hint_lbl.set_visible(False)
            self.ts_install_btn.set_visible(False)
            self.ts_login_btn.set_visible(False)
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
            self.ts_hint_lbl.set_label(info.error or "Klik tombol di bawah untuk login Tailscale di PC.")
            self.ts_hint_lbl.set_visible(True)
            self.ts_install_btn.set_visible(False)
            self.ts_login_btn.set_visible(True)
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
            self.ts_login_btn.set_visible(False)
            if manual:
                self._toast("Tailscale belum terpasang di komputer ini.")

    def _on_login_tailscale_pc(self, *_) -> None:
        self._toast("Membuka login Tailscale PC via CLI...")

        def on_url(u: str) -> None:
            GLib.idle_add(self._open_web_url, u)

        def worker() -> None:
            ok, msg = login_pc_tailscale_cli(on_auth_url=on_url)
            GLib.idle_add(self._toast, msg)
            GLib.idle_add(self._log, msg)
            if ok:
                GLib.idle_add(self._refresh_tailscale_account, False)

        threading.Thread(target=worker, daemon=True).start()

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
            "billing": "Tagihan & Sewa STB",
            "provision": "Setup STB Baru (1-Klik Tailscale)",
            "dashboard": "Dashboard",
            "apps": "Aplikasi Terinstall",
            "apk": "Install & Update APK",
            "remote": "Remote TV & Pesan Layar",
            "lock": "Kunci STB & Jadwal (Sewa / Parental)",
            "files": "File, Jaringan & Sistem STB",
            "wallpaper": "Wallpaper STB",
            "updates": "Cek Pembaruan Aplikasi",
            "settings": "Pengaturan",
        }
        self._current_page_key = page_key
        self.page_stack.set_visible_child_name(page_key)
        self.header_title_lbl.set_label(titles.get(page_key, __app_name__))
        for k, btn in self._nav_buttons.items():
            if k == page_key:
                btn.add_css_class("nav-btn-active")
            else:
                btn.remove_css_class("nav-btn-active")
        if page_key == "billing":
            self._render_billing_page()
        elif page_key == "apps" and not self._installed_apps and self.status.connected:
            self._load_installed_apps()
        elif page_key == "lock":
            self._sync_lock_hero_meta()
            if self.status.connected:
                self._load_lock_state()
        elif page_key == "files" and self.status.connected:
            self._load_network_and_display_info()
        elif page_key == "wallpaper" and self.status.connected:
            self._load_wallpaper_page_data()
        elif page_key == "updates":
            self._check_for_updates(manual=False, force=True)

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

        hdr_acts = self._make_wrap_box(8, 6)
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

        # Toolbar: Search + Group Filter + Backup/Restore (wraps cleanly at any width!)
        tb = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        tb.add_css_class("surface-card-tight")
        self._fleet_tb_box = tb

        self.fleet_search_entry = Gtk.SearchEntry()
        self.fleet_search_entry.set_placeholder_text("Cari nama klien, IP, grup, atau model STB...")
        self.fleet_search_entry.set_hexpand(True)
        tb.append(self.fleet_search_entry)
        self.fleet_search_entry.connect("search-changed", lambda *_: self._render_fleet_list())

        tb_r = self._make_wrap_box(6, 6)
        self.fleet_group_dropdown = Gtk.DropDown.new_from_strings(["Semua Grup"])
        self.fleet_group_dropdown.connect("notify::selected", self._on_fleet_group_changed)
        tb_r.append(self.fleet_group_dropdown)

        b_exp = self._make_btn("Export JSON", "document-save-symbolic")
        b_exp.set_tooltip_text("Backup seluruh daftar STB ke file JSON (aman untuk pindah / install ulang PC)")
        b_exp.connect("clicked", self._on_export_fleet)
        tb_r.append(b_exp)

        b_imp = self._make_btn("Import JSON", "document-open-symbolic")
        b_imp.set_tooltip_text("Restore daftar STB dari file backup JSON")
        b_imp.connect("clicked", self._on_import_fleet_json)
        tb_r.append(b_imp)
        tb.append(tb_r)
        root.append(tb)

        # Batch Action Bar (wraps cleanly so 7 batch buttons never overflow narrow screens!)
        self.batch_bar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.batch_bar.add_css_class("batch-bar")
        self.batch_bar.set_visible(False)

        self.batch_sel_lbl = Gtk.Label(label="0 STB dipilih", xalign=0)
        self.batch_sel_lbl.add_css_class("card-title")
        self.batch_bar.append(self.batch_sel_lbl)

        bb_wrap = self._make_wrap_box(6, 6)
        for lbl, ico, cb, style in [
            ("Batch APK (Multi)", "package-x-generic-symbolic", self._on_batch_apk, "emerald"),
            ("Batch Pesan TV", "mail-send-symbolic", self._on_batch_tv_banner, "primary"),
            ("Batch Kunci", "changes-prevent-symbolic", self._on_batch_lock, "danger"),
            ("Batch Buka Kunci", "changes-allow-symbolic", lambda *_: self._run_batch_action("unlock", "Batch Buka Kunci STB"), "secondary"),
            ("Batch RAM", "edit-clear-all-symbolic", lambda *_: self._run_batch_action("clear_ram", "Batch Bersihkan RAM"), "secondary"),
            ("Batch Reboot", "system-reboot-symbolic", self._on_batch_reboot, "danger"),
        ]:
            b = self._make_btn(
                lbl,
                ico,
                primary=(style == "primary"),
                emerald=(style == "emerald"),
                danger=(style == "danger"),
            )
            b.connect("clicked", cb)
            bb_wrap.append(b)

        b_clr_sel = Gtk.Button(label="Batal Pilih")
        b_clr_sel.add_css_class("flat")
        b_clr_sel.connect("clicked", self._clear_fleet_selection)
        bb_wrap.append(b_clr_sel)
        self.batch_bar.append(bb_wrap)
        root.append(self.batch_bar)

        # Device List Container
        list_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        list_card.add_css_class("surface-card")
        list_card.set_vexpand(True)

        # Select-all top strip (wraps smoothly on small screens)
        sel_row = self._make_wrap_box(8, 4)
        sel_row.set_margin_bottom(8)
        self.fleet_select_all_chk = Gtk.CheckButton(label="Pilih semua STB untuk Aksi Massal")
        self.fleet_select_all_chk.connect("toggled", self._on_fleet_select_all_toggled)
        sel_row.append(self.fleet_select_all_chk)

        self.fleet_count_badge = Gtk.Label(label="0 STB")
        self.fleet_count_badge.add_css_class("badge-neutral")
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

        self._fleet_row_splits = []
        fleet_vert = self._content_width() < 900
        for dev in devs:
            st = self._fleet_statuses.get(dev.id)
            row = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL if fleet_vert else Gtk.Orientation.HORIZONTAL,
                spacing=10,
            )
            row.add_css_class("list-row-pad")
            if dev.id == active_id:
                row.add_css_class("fleet-row-active")
            self._fleet_row_splits.append(row)

            info_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            info_top.set_hexpand(True)

            chk = Gtk.CheckButton()
            chk.set_active(dev.id in self._fleet_selected_ids)
            chk.connect("toggled", self._on_fleet_row_checked, dev.id)
            info_top.append(chk)

            ico_cls = "ico-emerald" if (st and st.connected) else ("ico-coral" if st else "ico-sky")
            info_top.append(self._make_icon_badge("tv-symbolic", ico_cls))

            info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            info.set_hexpand(True)

            line1 = self._make_wrap_box(6, 4)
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
            info_top.append(info)
            row.append(info_top)

            # Row actions
            acts = self._make_wrap_box(6, 5)
            acts.set_valign(Gtk.Align.CENTER)
            acts.set_hexpand(False)

            b_sc = self._make_btn("Scrcpy", "computer-symbolic", emerald=True)
            b_sc.set_tooltip_text(f"Langsung buka layar Scrcpy untuk {dev.name}")
            b_sc.connect("clicked", lambda _, d=dev: self._launch_scrcpy_for_fleet_device(d))
            acts.append(b_sc)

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
            self._render_billing_page()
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
            self._render_billing_page()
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
            self._render_billing_page()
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
            self._render_billing_page()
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
        dialog = Gtk.FileDialog(title=f"Pilih 1 atau Banyak File APK untuk Batch Install ke {len(devs)} STB")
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
            paths = [files.get_item(i).get_path() for i in range(files.get_n_items()) if files.get_item(i) and files.get_item(i).get_path()]
            if not paths:
                return
            title_s = (
                f"Batch Install APK ({Path(paths[0]).name})"
                if len(paths) == 1
                else f"Batch Install Bundel ({len(paths)} APK → {len(devs)} STB)"
            )
            win = BatchOperationWindow(self, title_s, devs)
            win.present()

            def worker() -> None:
                if len(paths) == 1:
                    ok_c, fail_c = batch_install_apk(
                        devs,
                        paths[0],
                        lambda d, stage, ok, msg: GLib.idle_add(win.update_device, d.id, msg or stage, ok),
                    )
                else:
                    ok_c, fail_c = batch_install_apk_bundle(
                        devs,
                        paths,
                        lambda d, stage, ok, msg: GLib.idle_add(win.update_device, d.id, msg or stage, ok),
                    )
                GLib.idle_add(win.mark_finished, ok_c, fail_c)
                GLib.idle_add(self._log, f"{title_s}: {ok_c} berhasil, {fail_c} gagal.")

            threading.Thread(target=worker, daemon=True).start()

        dialog.open_multiple(self, None, on_sel)

    def _on_batch_tv_banner(self, *_) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        names_preview = ", ".join(d.name for d in devs[:5]) + (f" (+{len(devs) - 5} lagi)" if len(devs) > 5 else "")
        dlg = Adw.AlertDialog(
            heading=f"Kirim Pengumuman ke {len(devs)} Layar TV",
            body=f"Target: {names_preview}\n\nPesan akan tampil sebagai banner modern di layar TV tanpa mengunci aplikasi.",
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        e_title = Gtk.Entry()
        e_title.set_placeholder_text("Judul pengumuman (mis. Info Maintenance STB)")
        e_title.set_text("Pemberitahuan Admin STB")
        e_msg = Gtk.Entry()
        e_msg.set_placeholder_text("Isi pesan yang tampil di TV klien...")
        box.append(e_title)
        box.append(e_msg)
        dlg.set_extra_child(box)
        dlg.add_response("cancel", "Batal")
        dlg.add_response("send", "Kirim ke Semua TV")
        dlg.set_response_appearance("send", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "send":
                return
            t = e_title.get_text().strip() or "Pemberitahuan Admin STB"
            m = e_msg.get_text().strip() or "Pesan dari admin perangkat STB."
            win = BatchOperationWindow(self, f"Batch Pesan TV ({len(devs)} STB)", devs)
            win.present()

            def worker() -> None:
                ok_c, fail_c = batch_send_tv_banner(
                    devs, t, m, self.cfg, lambda dev, ok, msg: GLib.idle_add(win.update_device, dev.id, msg, ok)
                )
                GLib.idle_add(win.mark_finished, ok_c, fail_c)
                GLib.idle_add(self._log, f"Batch Pesan TV: {ok_c} berhasil, {fail_c} gagal.")

            threading.Thread(target=worker, daemon=True).start()

        dlg.choose(self, None, on_resp)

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
        listed = "\n".join(f"• {d.name} ({d.preferred_ip() or '-'})" for d in devs[:8])
        if len(devs) > 8:
            listed += f"\n... dan {len(devs) - 8} STB lainnya"
        dlg = Adw.AlertDialog(
            heading=f"Konfirmasi Kunci {len(devs)} STB",
            body=(
                f"Pastikan daftar STB berikut BENAR agar tidak salah kunci:\n\n{listed}\n\n"
                "Pilih mode kunci (Tailscale & akses admin tetap aktif 100%):"
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("sleep", "Kunci + Sleep")
        dlg.add_response("banner", "Kunci + Banner Tagihan (TV Nyala)")
        dlg.set_response_appearance("banner", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            choice = d.choose_finish(res)
            if choice == "sleep":
                self._run_batch_action("lock", f"Batch Kunci + Sleep ({len(devs)} STB)")
            elif choice == "banner":
                win = BatchOperationWindow(self, f"Batch Kunci Banner Tagihan ({len(devs)} STB)", devs)
                win.present()

                def worker() -> None:
                    def on_upd(dev: StbDevice, ok: bool, msg: str) -> None:
                        if ok:
                            dev.is_locked = True
                            dev.lock_mode = "banner"
                        GLib.idle_add(win.update_device, dev.id, msg, ok)

                    ok_c, fail_c = batch_billing_lock(devs, self.cfg, on_upd)
                    self.fleet.save()
                    GLib.idle_add(win.mark_finished, ok_c, fail_c)
                    GLib.idle_add(self._render_fleet_list)
                    GLib.idle_add(self._render_billing_page)
                    GLib.idle_add(self._log, f"Batch Kunci Banner Tagihan: {ok_c} berhasil, {fail_c} gagal.")

                threading.Thread(target=worker, daemon=True).start()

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
                    self._render_billing_page()
                    self._toast(f"Import selesai: {added} ditambahkan, {skipped} duplikat dilewati.")
                except Exception as exc:
                    self._toast(f"Gagal membaca JSON: {exc}")

        dialog.open(self, None, on_open)

    # ------------------------------------------------------------------
    # PAGE 0B: TAGIHAN & SEWA STB (BILLING DASHBOARD FOR TECHNICIANS)
    # ------------------------------------------------------------------
    def _build_billing_page(self) -> Gtk.Widget:
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(18)
        root.set_margin_bottom(18)
        root.set_margin_start(22)
        root.set_margin_end(22)

        # Header
        hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        hdr_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hdr_top.append(self._make_icon_badge("x-office-calendar-symbolic", "ico-amber"))
        ht = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        ht.set_hexpand(True)
        t1 = Gtk.Label(label="Tagihan & Monitoring Sewa STB", xalign=0)
        t1.add_css_class("page-title")
        t2 = Gtk.Label(
            label="Pantau siapa yang telat bayar, hampir jatuh tempo, atau sudah lunas. Kunci Banner Tagihan menampilkan layar info pembayaran di TV (layar tetap hidup) dengan verifikasi ketat per STB agar tidak pernah salah kunci.",
            xalign=0,
            wrap=True,
        )
        t2.add_css_class("page-subtitle")
        ht.append(t1)
        ht.append(t2)
        hdr_top.append(ht)
        hdr.append(hdr_top)

        hdr_acts = self._make_wrap_box(8, 6)
        b_lock_due = self._make_btn("Kunci Semua Telat (Banner TV)", "changes-prevent-symbolic", danger=True)
        b_lock_due.connect("clicked", self._on_billing_lock_all_overdue)
        b_rem_soon = self._make_btn("Kirim Pengingat H-3 ke TV", "mail-send-symbolic", primary=True)
        b_rem_soon.connect("clicked", self._on_billing_remind_due_soon)
        b_tmpl = self._make_btn("Template Banner & Kontak Admin", "document-edit-symbolic")
        b_tmpl.connect("clicked", self._open_billing_template_dialog)
        for b in (b_lock_due, b_rem_soon, b_tmpl):
            hdr_acts.append(b)
        hdr.append(hdr_acts)
        root.append(hdr)

        # 4 KPI Cards Row (FlowBox auto-reflows 4x1 on desktop -> 2x2 on laptop!)
        kpi_row = Gtk.FlowBox()
        kpi_row.add_css_class("wrap-flow")
        kpi_row.set_selection_mode(Gtk.SelectionMode.NONE)
        kpi_row.set_homogeneous(True)
        kpi_row.set_column_spacing(10)
        kpi_row.set_row_spacing(10)
        kpi_row.set_min_children_per_line(2)
        kpi_row.set_max_children_per_line(4)

        def _make_kpi(cls: str, kicker: str) -> tuple[Gtk.Label, Gtk.Label]:
            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            card.add_css_class("kpi-card")
            card.add_css_class(cls)
            k = Gtk.Label(label=kicker, xalign=0, wrap=True)
            k.add_css_class("card-kicker")
            num = Gtk.Label(label="0", xalign=0)
            num.add_css_class("kpi-num")
            sub = Gtk.Label(label="—", xalign=0)
            sub.add_css_class("kpi-sub")
            sub.set_ellipsize(3)
            card.append(k)
            card.append(num)
            card.append(sub)
            kpi_row.append(card)
            return num, sub

        self.kpi_overdue_num, self.kpi_overdue_sub = _make_kpi("kpi-danger", "TELAT BAYAR")
        self.kpi_soon_num, self.kpi_soon_sub = _make_kpi("kpi-amber", "SEGERA JATUH TEMPO (H-3)")
        self.kpi_active_num, self.kpi_active_sub = _make_kpi("kpi-emerald", "AKTIF / LUNAS")
        self.kpi_locked_num, self.kpi_locked_sub = _make_kpi("kpi-sky", "DIKUNCI BANNER / SLEEP")
        root.append(kpi_row)

        # Filter + Search Bar (wrapping pills + full-width search so it never clips!)
        fbar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        fbar.add_css_class("surface-card-tight")
        seg = self._make_wrap_box(4, 4)
        for key, lbl in [
            ("all", "Semua Sewa"),
            ("overdue", "Telat Bayar"),
            ("due_soon", "Segera (H-3)"),
            ("active", "Lunas"),
            ("locked", "Terkunci"),
            ("unconfigured", "Belum Diatur"),
            ("private", "STB Pribadi"),
        ]:
            b = Gtk.Button(label=lbl)
            b.add_css_class("seg-btn")
            b.connect("clicked", lambda _, k=key: self._set_billing_filter(k))
            seg.append(b)
            self._billing_filter_btns[key] = b
        self._billing_filter_btns["all"].add_css_class("seg-btn-active")
        fbar.append(seg)

        self.billing_search_entry = Gtk.SearchEntry()
        self.billing_search_entry.set_placeholder_text("Cari nama klien, grup, no WA, atau IP...")
        self.billing_search_entry.set_hexpand(True)
        self.billing_search_entry.connect("search-changed", lambda *_: self._render_billing_page())
        fbar.append(self.billing_search_entry)
        root.append(fbar)

        # Billing Device List
        list_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        list_card.add_css_class("surface-card")
        list_card.set_vexpand(True)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        self.billing_listbox = Gtk.ListBox()
        self.billing_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.billing_listbox.add_css_class("boxed-list")

        ph = Gtk.Label(label="Belum ada STB sesuai filter. Tambahkan STB & atur tanggal jatuh tempo sewa di menu Daftar STB atau klik 'Atur Sewa'.")
        ph.add_css_class("card-muted")
        ph.set_wrap(True)
        ph.set_margin_top(32)
        ph.set_margin_bottom(32)
        self.billing_listbox.set_placeholder(ph)
        sc.set_child(self.billing_listbox)
        list_card.append(sc)
        root.append(list_card)
        return root

    def _set_billing_filter(self, key: str) -> None:
        self._billing_filter = key
        for k, b in self._billing_filter_btns.items():
            if k == key:
                b.add_css_class("seg-btn-active")
            else:
                b.remove_css_class("seg-btn-active")
        self._render_billing_page()

    def _update_sidebar_billing_badge(self) -> None:
        if not hasattr(self, "sidebar_billing_badge"):
            return
        summary = summarize_fleet_billing(self.fleet.devices)
        if summary.overdue_count > 0:
            self.sidebar_billing_badge.set_label(str(summary.overdue_count))
            self.sidebar_billing_badge.set_visible(True)
        else:
            self.sidebar_billing_badge.set_visible(False)

    def _render_billing_page(self) -> None:
        self._update_sidebar_billing_badge()
        if not hasattr(self, "billing_listbox"):
            return

        summary = summarize_fleet_billing(self.fleet.devices)
        self.kpi_overdue_num.set_label(f"{summary.overdue_count} STB")
        self.kpi_overdue_sub.set_label(
            f"Tertunggak: {format_rupiah(summary.overdue_amount)}" if summary.overdue_amount else "Semua lancar / tanpa tunggakan"
        )
        self.kpi_soon_num.set_label(f"{summary.due_soon_count} STB")
        self.kpi_soon_sub.set_label("Perlu pengingat pembayaran segera")
        self.kpi_active_num.set_label(f"{summary.active_count} STB")
        self.kpi_active_sub.set_label(
            f"Estimasi aktif: {format_rupiah(summary.active_revenue)}/bln" if summary.active_revenue else "Tarif belum diisi"
        )
        self.kpi_locked_num.set_label(f"{summary.locked_total_count} STB")
        self.kpi_locked_sub.set_label(f"{summary.locked_banner_count} mode Banner TV aktif")

        rental_devs = [d for d in self.fleet.devices if not getattr(d, "exclude_from_billing", False)]
        self._billing_filter_btns["all"].set_label(f"Semua Sewa ({len(rental_devs)})")
        self._billing_filter_btns["overdue"].set_label(f"Telat ({summary.overdue_count})")
        self._billing_filter_btns["due_soon"].set_label(f"H-3 ({summary.due_soon_count})")
        self._billing_filter_btns["active"].set_label(f"Lunas ({summary.active_count})")
        self._billing_filter_btns["locked"].set_label(f"Terkunci ({summary.locked_total_count})")
        self._billing_filter_btns["unconfigured"].set_label(f"Belum Diatur ({summary.unconfigured_count})")
        self._billing_filter_btns["private"].set_label(f"STB Pribadi ({summary.private_count})")

        ch = self.billing_listbox.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            self.billing_listbox.remove(ch)
            ch = nxt

        q = self.billing_search_entry.get_text().strip().lower()
        prio = {"overdue": 0, "due_soon": 1, "active": 2, "unconfigured": 3}
        rows_data = []
        for dev in self.fleet.devices:
            is_priv = bool(getattr(dev, "exclude_from_billing", False))
            if self._billing_filter == "private":
                if not is_priv:
                    continue
            else:
                if is_priv:
                    continue
            ev = evaluate_billing(dev)
            if self._billing_filter == "locked":
                if not dev.is_locked:
                    continue
            elif self._billing_filter not in ("all", "private") and ev.status != self._billing_filter:
                continue
            hay = f"{dev.name} {dev.group} {dev.customer_phone} {dev.tailscale_ip} {dev.lan_ip} {dev.notes}".lower()
            if q and q not in hay:
                continue
            rows_data.append((prio.get(ev.status, 9), ev.days_remaining if ev.days_remaining is not None else 9999, dev, ev))
        rows_data.sort(key=lambda x: (x[0], x[1], x[2].name.lower()))

        self._billing_row_splits = []
        bill_vert = self._content_width() < 900
        for _, _, dev, ev in rows_data:
            row = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL if bill_vert else Gtk.Orientation.HORIZONTAL,
                spacing=10,
            )
            row.add_css_class("list-row-pad")
            self._billing_row_splits.append(row)

            info_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            info_top.set_hexpand(True)

            tone = "ico-coral" if ev.is_overdue else ("ico-amber" if ev.is_due_soon else ("ico-emerald" if ev.status == "active" else "ico-sky"))
            ico_n = "changes-prevent-symbolic" if dev.is_locked else ("dialog-warning-symbolic" if ev.is_overdue else "x-office-calendar-symbolic")
            info_top.append(self._make_icon_badge(ico_n, tone))

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            col.set_hexpand(True)

            top_l = self._make_wrap_box(6, 4)
            nm = Gtk.Label(label=dev.name, xalign=0)
            nm.add_css_class("card-title")
            top_l.append(nm)

            grp = Gtk.Label(label=dev.group or "Umum")
            grp.add_css_class("badge-user")
            top_l.append(grp)

            b_ev = Gtk.Label(label=ev.badge_text)
            b_ev.add_css_class(
                "badge-offline" if ev.is_overdue else ("badge-amber" if ev.is_due_soon else ("badge-online" if ev.status == "active" else "badge-neutral"))
            )
            top_l.append(b_ev)

            if dev.is_locked:
                lm_lbl = "Terkunci Banner TV" if dev.lock_mode == "banner" else "Terkunci Sleep"
                lb = Gtk.Label(label=lm_lbl)
                lb.add_css_class("badge-offline")
                top_l.append(lb)
            col.append(top_l)

            meta_parts = [ev.detail_text]
            if dev.rental_price:
                meta_parts.append(f"Tarif: {format_rupiah(dev.rental_price)}/{dev.rental_cycle_days or 30}h")
            if dev.customer_phone:
                meta_parts.append(f"WA: {dev.customer_phone}")
            if dev.last_paid_date:
                meta_parts.append(f"Bayar terakhir: {format_date_id(parse_iso_date(dev.last_paid_date))}")
            meta_parts.append(dev.preferred_ip() or "Belum ada IP")
            sub = Gtk.Label(label="  •  ".join(meta_parts), xalign=0)
            sub.add_css_class("card-muted")
            sub.set_ellipsize(3)
            col.append(sub)
            info_top.append(col)
            row.append(info_top)

            acts = self._make_wrap_box(6, 5)
            acts.set_valign(Gtk.Align.CENTER)
            acts.set_hexpand(False)

            b_paid = self._make_btn(
                f"Lunas (+{dev.rental_cycle_days or 30}h)",
                "emblem-ok-symbolic",
                emerald=True,
            )
            b_paid.set_tooltip_text("Catat pembayaran lunas, perpanjang tanggal jatuh tempo, & otomatis buka kunci jika terkunci")
            b_paid.connect("clicked", lambda _, d=dev: self._on_billing_mark_paid(d))
            acts.append(b_paid)

            if dev.is_locked:
                b_lk = self._make_btn("Buka Kunci", "changes-allow-symbolic", primary=True)
                b_lk.connect("clicked", lambda _, d=dev: self._on_billing_toggle_lock(d, unlock=True))
            else:
                b_lk = self._make_btn("Kunci Banner", "changes-prevent-symbolic", danger=True)
                b_lk.set_tooltip_text("Kunci aplikasi hiburan & tampilkan Banner Jatuh Tempo (layar TV tetap menyala)")
                b_lk.connect("clicked", lambda _, d=dev: self._on_billing_toggle_lock(d, unlock=False))
            acts.append(b_lk)

            b_rem = Gtk.Button(icon_name="mail-send-symbolic")
            b_rem.add_css_class("btn-secondary")
            b_rem.set_tooltip_text("Kirim banner pengingat sopan ke TV klien (tanpa mengunci app)")
            b_rem.connect("clicked", lambda _, d=dev: self._on_billing_send_reminder(d))
            acts.append(b_rem)

            b_ed = Gtk.Button(icon_name="document-edit-symbolic")
            b_ed.add_css_class("btn-secondary")
            b_ed.set_tooltip_text("Atur tanggal jatuh tempo, tarif sewa, dan nomor WA klien")
            b_ed.connect("clicked", lambda _, d=dev: self._open_device_editor(d))
            acts.append(b_ed)

            is_priv_dev = bool(getattr(dev, "exclude_from_billing", False))
            b_priv = Gtk.Button(label="Masuk Sewa" if is_priv_dev else "Pribadi")
            b_priv.add_css_class("btn-secondary")
            b_priv.set_tooltip_text(
                "Masukkan kembali STB ini ke daftar monitoring sewa"
                if is_priv_dev
                else "Tandai sebagai STB Pribadi (keluarkan dari daftar tagihan sewa)"
            )
            b_priv.connect("clicked", lambda _, d=dev: self._toggle_device_billing_exclude(d))
            acts.append(b_priv)

            row.append(acts)
            self.billing_listbox.append(row)

    def _toggle_device_billing_exclude(self, dev: StbDevice) -> None:
        dev.exclude_from_billing = not bool(getattr(dev, "exclude_from_billing", False))
        self.fleet.save()
        self._render_billing_page()
        if dev.exclude_from_billing:
            self._toast(f"{dev.name} dipindahkan ke 'STB Pribadi' (dikeluarkan dari daftar sewa).")
        else:
            self._toast(f"{dev.name} dimasukkan kembali ke daftar Tagihan & Sewa.")

    def _on_billing_mark_paid(self, dev: StbDevice) -> None:
        cycle = dev.rental_cycle_days or 30
        extra_note = "\n\nSTB sedang dalam status TERKUNCI — aplikasi juga akan otomatis dibuka kuncinya & banner TV ditutup!" if dev.is_locked else ""
        dlg = Adw.AlertDialog(
            heading=f"Tandai Lunas — {dev.name}?",
            body=(
                f"Perangkat: {dev.name} ({dev.preferred_ip() or '-'})\n"
                f"Tarif: {format_rupiah(dev.rental_price)}\n"
                f"Masa sewa akan diperpanjang +{cycle} hari.{extra_note}"
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("paid", f"Tandai Lunas (+{cycle}h)")
        dlg.set_response_appearance("paid", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "paid":
                return
            was_locked = dev.is_locked
            new_due = mark_device_paid(dev, extra_days=cycle)
            self.fleet.save()
            self._render_fleet_list()
            self._render_billing_page()
            self._toast(f"{dev.name} ditandai LUNAS s/d {format_date_id(parse_iso_date(new_due))}!")
            if was_locked:
                self._on_billing_toggle_lock(dev, unlock=True, skip_confirm=True)

        dlg.choose(self, None, on_resp)

    def _on_billing_toggle_lock(self, dev: StbDevice, unlock: bool, skip_confirm: bool = False) -> None:
        ev = evaluate_billing(dev)

        def do_exec() -> None:
            def worker() -> None:
                st = probe_device(dev)
                if not st.connected:
                    GLib.idle_add(self._toast, f"{dev.name} sedang offline ({st.error or 'tidak terjangkau'}).")
                    return
                if unlock:
                    ok, msg = unlock_stb(st.serial, wake_screen=True)
                    if ok:
                        dev.is_locked = False
                        dev.lock_mode = ""
                else:
                    ok, msg = lock_stb(
                        st.serial,
                        reason=f"Jatuh tempo ({ev.due_date_str})",
                        sleep_screen=False,
                        billing_banner=True,
                        banner_title=self.cfg.billing_banner_title,
                        banner_message=self.cfg.billing_banner_message,
                        customer_name=dev.name,
                        due_date_text=ev.due_date_str,
                        amount_text=format_rupiah(dev.rental_price),
                        admin_name=self.cfg.billing_admin_name,
                        admin_contact=self.cfg.billing_admin_contact,
                        image_path=self.cfg.billing_banner_image,
                        excluded_packages=dev.lock_excluded_pkgs,
                    )
                    if ok:
                        dev.is_locked = True
                        dev.lock_mode = "banner"
                self.fleet.save()
                GLib.idle_add(self._render_fleet_list)
                GLib.idle_add(self._render_billing_page)
                GLib.idle_add(self._toast, f"[{dev.name}] {msg}")
                GLib.idle_add(self._log, f"[{'OK' if ok else 'ERR'}] {dev.name}: {msg}")

            self._toast(f"{'Membuka kunci' if unlock else 'Mengunci dengan Banner TV'} {dev.name}...")
            threading.Thread(target=worker, daemon=True).start()

        if skip_confirm:
            do_exec()
            return

        dlg = Adw.AlertDialog(
            heading=f"{'Buka Kunci' if unlock else 'Kunci Banner Jatuh Tempo'} — {dev.name}?",
            body=(
                f"Perangkat : {dev.name}\n"
                f"Grup      : {dev.group or 'Umum'}\n"
                f"Alamat IP : {dev.preferred_ip() or '-'}\n"
                f"Status    : {ev.detail_text}\n\n"
                + (
                    "Semua aplikasi hiburan akan dipulihkan normal dan banner di TV akan ditutup."
                    if unlock
                    else "Aplikasi hiburan pada STB INI SAJA akan dibekukan dan layar TV akan tetap menyala menampilkan Banner Jatuh Tempo + kontak admin. STB lain tidak akan terpengaruh."
                )
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", "Buka Kunci Sekarang" if unlock else "Kunci & Tampilkan Banner TV")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED if unlock else Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "go":
                do_exec()

        dlg.choose(self, None, on_resp)

    def _on_billing_send_reminder(self, dev: StbDevice) -> None:
        ev = evaluate_billing(dev)

        def worker() -> None:
            st = probe_device(dev)
            if not st.connected:
                GLib.idle_add(self._toast, f"{dev.name} sedang offline.")
                return
            msg_txt = (
                f"Pengingat ramah: masa sewa STB atas nama {dev.name} jatuh tempo pada {ev.due_date_str}. "
                "Silakan konfirmasi pembayaran ke admin agar layanan tidak terganggu."
            )
            ok, msg = show_tv_banner(
                st.serial,
                title="PENGINGAT PERPANJANGAN SEWA STB",
                message=msg_txt,
                theme="announcement",
                customer_name=dev.name,
                due_date_text=ev.due_date_str,
                amount_text=format_rupiah(dev.rental_price),
                admin_name=self.cfg.billing_admin_name,
                admin_contact=self.cfg.billing_admin_contact,
                image_path=self.cfg.billing_banner_image,
            )
            GLib.idle_add(self._toast, f"[{dev.name}] {msg}")

        self._toast(f"Mengirim pengingat ke layar TV {dev.name}...")
        threading.Thread(target=worker, daemon=True).start()

    def _on_billing_lock_all_overdue(self, *_) -> None:
        targets = [
            d for d in self.fleet.devices
            if not getattr(d, "exclude_from_billing", False) and evaluate_billing(d).is_overdue and not d.is_locked
        ]
        if not targets:
            self._toast("Tidak ada STB telat bayar yang belum dikunci.")
            return
        listed = "\n".join(f"• {d.name} ({d.preferred_ip() or '-'}) — {evaluate_billing(d).badge_text}" for d in targets[:10])
        if len(targets) > 10:
            listed += f"\n... dan {len(targets) - 10} STB lainnya"
        dlg = Adw.AlertDialog(
            heading=f"Kunci Banner {len(targets)} STB yang Telat Bayar?",
            body=(
                f"Hanya daftar STB TELAT BAYAR berikut yang akan dikunci dengan Banner Jatuh Tempo:\n\n{listed}\n\n"
                "STB yang berstatus Lunas / Belum Diatur TIDAK disentuh sama sekali."
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", f"Kunci {len(targets)} STB Telat")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "go":
                return
            win = BatchOperationWindow(self, f"Kunci Banner Telat Bayar ({len(targets)} STB)", targets)
            win.present()

            def worker() -> None:
                def on_upd(dev: StbDevice, ok: bool, msg: str) -> None:
                    if ok:
                        dev.is_locked = True
                        dev.lock_mode = "banner"
                    GLib.idle_add(win.update_device, dev.id, msg, ok)

                ok_c, fail_c = batch_billing_lock(targets, self.cfg, on_upd)
                self.fleet.save()
                GLib.idle_add(win.mark_finished, ok_c, fail_c)
                GLib.idle_add(self._render_fleet_list)
                GLib.idle_add(self._render_billing_page)

            threading.Thread(target=worker, daemon=True).start()

        dlg.choose(self, None, on_resp)

    def _on_billing_remind_due_soon(self, *_) -> None:
        targets = [
            d for d in self.fleet.devices
            if not getattr(d, "exclude_from_billing", False) and evaluate_billing(d).is_due_soon
        ]
        if not targets:
            self._toast("Tidak ada STB yang jatuh tempo dalam 3 hari ke depan (H-3).")
            return
        win = BatchOperationWindow(self, f"Kirim Pengingat H-3 ({len(targets)} STB)", targets)
        win.present()

        def worker() -> None:
            ok_c, fail_c = batch_send_tv_banner(
                targets,
                "PENGINGAT JATUH TEMPO SEWA STB",
                "Masa sewa STB Anda akan segera berakhir. Mohon lakukan perpanjangan sebelum jatuh tempo agar layanan tetap lancar.",
                self.cfg,
                lambda dev, ok, msg: GLib.idle_add(win.update_device, dev.id, msg, ok),
                image_path=self.cfg.billing_banner_image,
            )
            GLib.idle_add(win.mark_finished, ok_c, fail_c)

        threading.Thread(target=worker, daemon=True).start()

    def _open_billing_template_dialog(self, *_) -> None:
        dlg = Adw.AlertDialog(
            heading="Template Banner Jatuh Tempo & Foto QRIS",
            body="Teks & foto QRIS/rekening ini otomatis ditampilkan di layar TV saat Anda mengunci STB dengan Mode Banner Jatuh Tempo.",
        )
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        e_admin = Gtk.Entry(text=self.cfg.billing_admin_name)
        e_admin.set_placeholder_text("Nama Admin / Usaha (mis. Ruang Rifai STB)")
        e_contact = Gtk.Entry(text=self.cfg.billing_admin_contact)
        e_contact.set_placeholder_text("No. WA / Info Rekening / QRIS (mis. WA 08xx-xxxx-xxxx)")
        e_title = Gtk.Entry(text=self.cfg.billing_banner_title)
        e_title.set_placeholder_text("Judul Banner (mis. LAYANAN STB DITANGGUHKAN)")
        e_msg = Gtk.Entry(text=self.cfg.billing_banner_message)
        e_msg.set_placeholder_text("Pesan instruksi pembayaran untuk klien...")
        for lbl_s, w in [
            ("Nama Admin / Teknisi:", e_admin),
            ("Kontak WA & Info Pembayaran:", e_contact),
            ("Judul Banner di TV:", e_title),
            ("Pesan Tagihan di TV:", e_msg),
        ]:
            kl = Gtk.Label(label=lbl_s, xalign=0)
            kl.add_css_class("kv-key")
            box.append(kl)
            box.append(w)

        img_state = {"path": self.cfg.billing_banner_image or ""}
        kl_img = Gtk.Label(label="Foto QRIS / Info Rekening di TV (Opsional — PNG/JPG):", xalign=0)
        kl_img.add_css_class("kv-key")
        box.append(kl_img)
        img_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        img_lbl = Gtk.Label(
            label=(Path(img_state["path"]).name if img_state["path"] and Path(img_state["path"]).exists() else "Belum ada foto QRIS"),
            xalign=0,
        )
        img_lbl.add_css_class("card-muted")
        img_lbl.set_hexpand(True)
        img_lbl.set_ellipsize(3)
        b_pick_img = self._make_btn("Upload Foto QRIS", "insert-image-symbolic", primary=True)
        b_clr_img = Gtk.Button(label="Hapus")
        b_clr_img.add_css_class("btn-secondary")
        b_clr_img.set_visible(bool(img_state["path"]))

        def pick_qris(*_) -> None:
            fd = Gtk.FileDialog(title="Pilih Foto QRIS / Info Pembayaran (PNG / JPG)")
            flt = Gtk.FileFilter()
            flt.set_name("Gambar (*.png, *.jpg, *.jpeg, *.webp)")
            for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
                flt.add_pattern(pat)
            fl = Gio.ListStore.new(Gtk.FileFilter)
            fl.append(flt)
            fd.set_filters(fl)

            def on_f(d_f: Gtk.FileDialog, r_f: Gio.AsyncResult) -> None:
                try:
                    f = d_f.open_finish(r_f)
                except Exception:
                    return
                if f and f.get_path():
                    img_state["path"] = f.get_path()
                    img_lbl.set_label(Path(img_state["path"]).name)
                    b_clr_img.set_visible(True)

            fd.open(self, None, on_f)

        def clr_qris(*_) -> None:
            img_state["path"] = ""
            img_lbl.set_label("Belum ada foto QRIS")
            b_clr_img.set_visible(False)

        b_pick_img.connect("clicked", pick_qris)
        b_clr_img.connect("clicked", clr_qris)
        img_row.append(img_lbl)
        img_row.append(b_pick_img)
        img_row.append(b_clr_img)
        box.append(img_row)

        dlg.set_extra_child(box)
        dlg.add_response("cancel", "Batal")
        dlg.add_response("save", "Simpan Template")
        dlg.set_response_appearance("save", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "save":
                return
            self.cfg.billing_admin_name = e_admin.get_text().strip() or "Admin Layanan STB"
            self.cfg.billing_admin_contact = e_contact.get_text().strip()
            self.cfg.billing_banner_title = e_title.get_text().strip() or "LAYANAN STB DITANGGUHKAN"
            self.cfg.billing_banner_message = e_msg.get_text().strip() or self.cfg.billing_banner_message
            self.cfg.billing_banner_image = img_state["path"]
            self.cfg.save()
            self._apply_config_to_widgets()
            self._toast("Template Banner Tagihan & Foto QRIS tersimpan.")

        dlg.choose(self, None, on_resp)

    # ------------------------------------------------------------------
    # PAGE 1: 1-CLICK TAILSCALE & MAGISK STB PROVISIONING WIZARD
    # ------------------------------------------------------------------
    def _build_provision_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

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
        b_ts_inst = self._make_btn("Pasang Tailscale PC", "network-vpn-symbolic")
        b_ts_inst.connect("clicked", self._on_install_tailscale_pc)
        b_ts_login = self._make_btn("Login Tailscale PC (CLI)", "web-browser-symbolic", emerald=True)
        b_ts_login.connect("clicked", self._on_login_tailscale_pc)
        b_machines = self._make_btn("Buka Daftar Mesin Tailscale", "network-server-symbolic")
        b_machines.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/machines"))
        s0_btns.append(b_ts_inst)
        s0_btns.append(b_ts_login)
        s0_btns.append(b_machines)
        step0.append(s0_btns)

        s0_note = Gtk.Label(
            label="Alur Super Simpel (Mode Pemula): 1) Pastikan Tailscale PC aktif & login • 2) Scan/pilih STB di Wi-Fi/LAN yang sama • 3) Klik 'Pasang Tailscale (Login Browser 1-Klik)' → klik 'Connect' di browser → SELESAI! Tanpa bikin Auth Key & tanpa edit JSON.",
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

        # Step 2: Client Identity & Tailscale Mode (Pemula Browser CLI vs Teknisi Auth Key)
        step2 = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        step2.add_css_class("surface-card")
        s2_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        s2_top.append(self._make_icon_badge("network-vpn-symbolic", "ico-emerald", small=True))
        s2_k = Gtk.Label(label="LANGKAH 2 — IDENTITAS STB & METODE LOGIN TAILSCALE", xalign=0)
        s2_k.add_css_class("card-kicker")
        s2_top.append(s2_k)
        step2.append(s2_top)

        mode_sw = self._make_wrap_box(8, 6)
        self.prov_mode_browser_btn = Gtk.Button(label="Mode Pemula — Login Browser 1-Klik (0 Auth Key)")
        self.prov_mode_browser_btn.add_css_class("mode-pill")
        self.prov_mode_browser_btn.add_css_class("mode-pill-active")
        self.prov_mode_browser_btn.connect("clicked", lambda *_: self._set_prov_auth_mode("browser"))

        self.prov_mode_key_btn = Gtk.Button(label="Mode Teknisi Massal — Pakai Auth Key (10–100+ STB)")
        self.prov_mode_key_btn.add_css_class("mode-pill")
        self.prov_mode_key_btn.connect("clicked", lambda *_: self._set_prov_auth_mode("authkey"))
        mode_sw.append(self.prov_mode_browser_btn)
        mode_sw.append(self.prov_mode_key_btn)
        step2.append(mode_sw)

        self.prov_mode_hint = Gtk.Label(
            label="Disarankan untuk semua pengguna: tidak perlu buat Auth Key atau edit JSON! Cukup klik Pasang di bawah, browser otomatis terbuka, lalu klik 'Connect'.",
            xalign=0,
            wrap=True,
        )
        self.prov_mode_hint.add_css_class("card-muted")
        step2.append(self.prov_mode_hint)

        grid = Gtk.Grid(row_spacing=10, column_spacing=12)
        grid.set_column_homogeneous(True)

        self.prov_name_entry = Gtk.Entry()
        self.prov_name_entry.set_placeholder_text("Nama Klien / Label (mis. STB Ruang Tamu / Pak Budi)")
        self.prov_group_entry = Gtk.Entry()
        self.prov_group_entry.set_placeholder_text("Grup (mis. Rumah / Klien)")
        self.prov_group_entry.set_text("Klien")
        self.prov_host_entry = Gtk.Entry()
        self.prov_host_entry.set_placeholder_text("Hostname Tailscale (mis. stb-pak-budi)")
        self.prov_tags_entry = Gtk.Entry()
        self.prov_tags_entry.set_placeholder_text("Opsional Tag (mis. tag:stb — otomatis tanpa expiry!)")

        for idx, (lbl, widget) in enumerate([
            ("Nama di Daftar Aplikasi", self.prov_name_entry),
            ("Grup / Lokasi", self.prov_group_entry),
            ("Hostname Tailscale", self.prov_host_entry),
        ]):
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            kl = Gtk.Label(label=lbl, xalign=0)
            kl.add_css_class("kv-key")
            box.append(kl)
            box.append(widget)
            grid.attach(box, idx % 2, idx // 2, 1, 1)
        step2.append(grid)

        # Auth Key + Tag section (shown ONLY in Mode Teknisi Massal!)
        self.prov_authkey_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.prov_authkey_wrap.add_css_class("sub-panel")
        self.prov_authkey_wrap.set_visible(False)

        ak_tools = self._make_wrap_box(6, 6)
        b_acl = self._make_btn("1. Buka Web JSON Editor", "web-browser-symbolic")
        b_acl.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/acls/file"))
        b_copy_tag = self._make_btn("2. Salin JSON tag:stb", "edit-copy-symbolic", primary=True)
        b_copy_tag.connect("clicked", self._on_copy_tag_json)
        b_keys = self._make_btn("3. Buat Auth Key di Web", "dialog-password-symbolic", emerald=True)
        b_keys.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/settings/keys"))
        ak_tools.append(b_acl)
        ak_tools.append(b_copy_tag)
        ak_tools.append(b_keys)
        self.prov_authkey_wrap.append(ak_tools)

        tk_l = Gtk.Label(label="Tailscale Tag (Opsional — mis. tag:stb agar otomatis bebas expiry):", xalign=0)
        tk_l.add_css_class("kv-key")
        self.prov_authkey_wrap.append(tk_l)
        self.prov_authkey_wrap.append(self.prov_tags_entry)

        key_lbl = Gtk.Label(
            label="Tailscale Reusable Auth Key (rahasia — hanya dipakai sekali di RAM, tidak pernah disimpan ke disk):",
            xalign=0,
        )
        key_lbl.add_css_class("kv-key")
        self.prov_key_entry = Gtk.PasswordEntry()
        self.prov_key_entry.set_show_peek_icon(True)
        self.prov_key_entry.set_property("placeholder-text", "tskey-auth-...")
        self.prov_authkey_wrap.append(key_lbl)
        self.prov_authkey_wrap.append(self.prov_key_entry)
        step2.append(self.prov_authkey_wrap)

        act_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        act_row.set_margin_top(6)
        self.prov_run_btn = self._make_btn("Pasang Tailscale (Login Browser 1-Klik)", "network-vpn-symbolic", emerald=True)
        self.prov_run_btn.connect("clicked", self._on_prov_run)
        act_row.append(self.prov_run_btn)

        b_rm_ts = self._make_btn("Hapus Tailscale dari STB", "user-trash-symbolic", danger=True)
        b_rm_ts.connect("clicked", self._on_prov_remove_ts)
        act_row.append(b_rm_ts)
        step2.append(act_row)
        root.append(step2)

        # Progress Card + Interactive Browser Auth Box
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

        self.prov_auth_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.prov_auth_box.add_css_class("update-banner")
        self.prov_auth_box.set_visible(False)
        pa_t = Gtk.Label(label="Klik tombol 'Connect' pada halaman Tailscale yang baru terbuka di browser Anda!", xalign=0, wrap=True)
        pa_t.add_css_class("card-title")
        self.prov_auth_url_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.prov_auth_url_lbl.add_css_class("mono-chip")
        self.prov_auth_url_lbl.set_selectable(True)
        pa_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_open_auth = self._make_btn("Buka Link di Browser", "web-browser-symbolic", primary=True)
        b_open_auth.connect("clicked", lambda *_: self._prov_last_auth_url and self._open_web_url(self._prov_last_auth_url))
        b_copy_auth = self._make_btn("Salin Link (untuk HP)", "edit-copy-symbolic")
        b_copy_auth.connect("clicked", self._on_copy_prov_auth_url)
        pa_btns.append(b_open_auth)
        pa_btns.append(b_copy_auth)
        self.prov_auth_box.append(pa_t)
        self.prov_auth_box.append(self.prov_auth_url_lbl)
        self.prov_auth_box.append(pa_btns)
        self.prov_prog_card.append(self.prov_auth_box)

        self.prov_result_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.prov_result_lbl.set_visible(False)
        self.prov_prog_card.append(self.prov_result_lbl)

        self.prov_expiry_btn = self._make_btn(
            "Jadikan Permanen (Buka Web Tailscale → klik ⋯ → Disable key expiry)",
            "emblem-ok-symbolic",
            primary=True,
        )
        self.prov_expiry_btn.set_visible(False)
        self.prov_expiry_btn.connect("clicked", lambda *_: self._open_web_url("https://login.tailscale.com/admin/machines"))
        self.prov_prog_card.append(self.prov_expiry_btn)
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

    def _set_prov_auth_mode(self, mode: str) -> None:
        self._prov_auth_mode = "authkey" if mode == "authkey" else "browser"
        is_key = self._prov_auth_mode == "authkey"
        self.prov_authkey_wrap.set_visible(is_key)
        if is_key:
            self.prov_mode_key_btn.add_css_class("mode-pill-active")
            self.prov_mode_browser_btn.remove_css_class("mode-pill-active")
            self.prov_mode_hint.set_label(
                "Mode Teknisi Massal: pakai Reusable Auth Key (+ opsional tag:stb) agar bisa pasang 10–100+ STB tanpa klik browser berulang kali."
            )
        else:
            self.prov_mode_browser_btn.add_css_class("mode-pill-active")
            self.prov_mode_key_btn.remove_css_class("mode-pill-active")
            self.prov_mode_hint.set_label(
                "Disarankan untuk semua pengguna: tidak perlu buat Auth Key atau edit JSON! Cukup klik Pasang di bawah, browser otomatis terbuka, lalu klik 'Connect'."
            )
        b_ch = self.prov_run_btn.get_child()
        if isinstance(b_ch, Gtk.Box):
            lbl = b_ch.get_last_child()
            if isinstance(lbl, Gtk.Label):
                lbl.set_label("Pasang Tailscale (Auth Key 1-Klik)" if is_key else "Pasang Tailscale (Login Browser 1-Klik)")

    def _on_copy_prov_auth_url(self, *_) -> None:
        if not self._prov_last_auth_url:
            return
        try:
            Gdk.Display.get_default().get_clipboard().set(self._prov_last_auth_url)
            self._toast("Link login Tailscale disalin! Tempel di browser HP/PC lalu klik Connect.")
        except Exception:
            pass

    def _on_prov_auth_url(self, url: str) -> None:
        self._prov_last_auth_url = url
        self.prov_auth_url_lbl.set_label(url)
        self.prov_auth_box.set_visible(True)
        self._log(f"Link login Tailscale STB siap: {url}")
        self._open_web_url(url)

    def _on_prov_run(self, *_) -> None:
        if self._provisioning:
            return
        ip = self.prov_ip_entry.get_text().strip()
        port = self._safe_prov_port()
        name = self.prov_name_entry.get_text().strip() or f"STB {ip}"
        group = self.prov_group_entry.get_text().strip() or "Klien"
        hostname = self.prov_host_entry.get_text().strip() or name
        mode = self._prov_auth_mode
        tags = self.prov_tags_entry.get_text().strip() if mode == "authkey" else ""
        auth_key = self.prov_key_entry.get_text().strip() if mode == "authkey" else ""

        if not ip:
            self._toast("Isi IP LAN STB terlebih dahulu.")
            return
        if mode == "authkey" and not auth_key.startswith("tskey-"):
            self._toast("Masukkan Tailscale Auth Key yang valid (tskey-auth-...), atau pindah ke Mode Pemula tanpa Auth Key!")
            return

        self._provisioning = True
        self._prov_last_auth_url = ""
        self.prov_run_btn.set_sensitive(False)
        self.prov_prog_card.set_visible(True)
        self.prov_auth_box.set_visible(False)
        self.prov_result_lbl.set_visible(False)
        self.prov_expiry_btn.set_visible(False)
        self.prov_spinner.start()

        def worker() -> None:
            def on_p(frac: float, stage: str) -> None:
                GLib.idle_add(self._update_prov_progress, frac, stage)

            def on_u(u: str) -> None:
                GLib.idle_add(self._on_prov_auth_url, u)

            res = provision_tailscale_on_stb(
                ip,
                port,
                hostname,
                auth_key,
                tags=tags,
                on_progress=on_p,
                auth_mode=mode,
                on_auth_url=on_u,
            )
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
        self.prov_auth_box.set_visible(False)
        self.prov_result_lbl.remove_css_class("result-ok")
        self.prov_result_lbl.remove_css_class("result-err")
        if res.ok:
            self.prov_result_lbl.add_css_class("result-ok")
            exp_note = (
                "\nTips agar permanen seumur hidup (bebas batas 6 bulan): klik tombol di bawah lalu pilih '⋯ → Disable key expiry' pada STB ini."
                if res.auth_mode == "browser"
                else ""
            )
            self.prov_result_lbl.set_label(
                f"{res.message}\nSTB otomatis disimpan ke Daftar STB (Tailscale: {res.tailscale_ip}, LAN: {lan_ip}).{exp_note}"
            )
            self.prov_expiry_btn.set_visible(res.auth_mode == "browser")
            # Keep Reusable Auth Key in RAM for bulk provisioning in authkey mode; clear otherwise
            if res.auth_mode != "authkey":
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
            self._render_billing_page()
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
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)
        self._dash_root_box = root

        # Row 1: Animated Hero Banner
        self.hero_shell = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.hero_shell.add_css_class("hero-shell")
        self.hero_shell.set_overflow(Gtk.Overflow.HIDDEN)
        hero_shell = self.hero_shell

        hero_overlay = Gtk.Overlay()
        self.hero_wave = HeroWaveCanvas()
        hero_overlay.set_child(self.hero_wave)

        top_strip = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        top_strip.add_css_class("hero-content")
        self._dash_hero_strip = top_strip

        hero_left_grp = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        hero_left_grp.set_hexpand(True)

        if ICON_PNG.exists():
            hero_ico = Gtk.Image.new_from_file(str(ICON_PNG))
            hero_ico.set_pixel_size(52)
            hero_ico.set_valign(Gtk.Align.START)
            hero_left_grp.append(hero_ico)

        left_info = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        left_info.set_hexpand(True)
        left_info.set_valign(Gtk.Align.CENTER)

        title_line = self._make_wrap_box(8, 4)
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

        self.hero_subtitle = Gtk.Label(label="Pilih perangkat STB dari Daftar STB untuk mulai mengontrol.", xalign=0, wrap=True)
        self.hero_subtitle.add_css_class("page-subtitle")
        left_info.append(self.hero_subtitle)

        chips = self._make_wrap_box(6, 5)
        chips.set_margin_top(4)
        self.chip_ip = Gtk.Label(label="IP: —")
        self.chip_ip.add_css_class("mono-chip")
        self.chip_route = Gtk.Label(label="Jalur: —")
        self.chip_route.add_css_class("mono-chip")
        self.chip_ping = Gtk.Label(label="Ping: —")
        self.chip_ping.add_css_class("mono-chip")
        self.chip_uptime = Gtk.Label(label="Uptime: —")
        self.chip_uptime.add_css_class("chip-uptime")
        for c in (self.chip_ip, self.chip_route, self.chip_ping, self.chip_uptime):
            chips.append(c)
        left_info.append(chips)
        hero_left_grp.append(left_info)
        top_strip.append(hero_left_grp)

        hero_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        hero_actions.set_valign(Gtk.Align.CENTER)

        self.scrcpy_btn = Gtk.Button()
        self.scrcpy_btn.add_css_class("btn-primary")
        self.scrcpy_btn_lbl = Gtk.Label(label="Akses Layar STB")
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
        self._dash_offline_banner = self.offline_banner
        ob_l = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        ob_l.set_hexpand(True)
        ob_l.append(self._make_icon_badge("dialog-warning-symbolic", "ico-coral"))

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
        ob_l.append(ob_txt)
        self.offline_banner.append(ob_l)

        b_retry = self._make_btn("Coba Sambungkan Ulang", "view-refresh-symbolic", primary=True)
        b_retry.set_valign(Gtk.Align.CENTER)
        b_retry.connect("clicked", lambda *_: self.refresh_status(manual=True))
        self.offline_banner.append(b_retry)
        root.append(self.offline_banner)

        # Row 2: Active TV App + Hardware Gauges (auto-stacks vertically on narrow screens!)
        mid_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._dash_mid_row = mid_row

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
        self.now_app_icon = AnimatedAppIcon(size=54)
        now_title_row.append(self.now_app_icon)

        now_name_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        now_name_col.set_hexpand(True)
        name_bar_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.now_app_lbl = Gtk.Label(label="—", xalign=0)
        self.now_app_lbl.add_css_class("now-app-title")
        self.now_app_lbl.set_ellipsize(3)
        self.now_app_lbl.set_hexpand(True)
        name_bar_row.append(self.now_app_lbl)
        self.live_bars = LiveActivityBars()
        name_bar_row.append(self.live_bars)
        now_name_col.append(name_bar_row)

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
        self.now_fix_video_btn = Gtk.Button(label="Fix Live Video")
        self.now_fix_video_btn.add_css_class("now-fix-btn")
        self.now_fix_video_btn.set_valign(Gtk.Align.CENTER)
        self.now_fix_video_btn.set_visible(False)
        self.now_fix_video_btn.set_tooltip_text(
            "Aktifkan mode OSD/ionvideo Amlogic & muat ulang app agar YouTube/IPTV tampil live di Scrcpy"
        )
        self.now_fix_video_btn.connect("clicked", self._on_fix_amlogic_live_video)
        self.now_hint_box.append(self.now_fix_video_btn)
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
        self.btn_home_now.connect("clicked", self._on_home_or_wake_now)
        self.btn_stop_now = _make_dock_btn("Hentikan App", "process-stop-symbolic", "now-dock-stop")
        self.btn_stop_now.connect("clicked", self._on_stop_foreground_app)
        self.record_btn = _make_dock_btn("Rekam Layar", "media-record-symbolic", "now-dock-rec")
        self.record_btn.connect("clicked", self._on_record_clicked)
        now_btns.append(self.btn_home_now)
        now_btns.append(self.btn_stop_now)
        now_btns.append(self.record_btn)
        self._dash_ctrl_widgets.extend([self.btn_home_now, self.btn_stop_now, self.record_btn])
        now_card.append(now_btns)

        # Clean Single-Line Recent Apps Shelf
        self.recent_apps_wrap = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.recent_apps_wrap.add_css_class("now-recent-sep")
        self.recent_apps_wrap.set_visible(False)
        rk = Gtk.Label(label="TERAKHIR DIBUKA", xalign=0)
        rk.add_css_class("card-kicker")
        self.recent_apps_wrap.append(rk)
        recent_sc = Gtk.ScrolledWindow()
        recent_sc.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
        recent_sc.set_propagate_natural_height(True)
        recent_sc.set_hexpand(True)
        self.recent_apps_flow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.recent_apps_flow.set_hexpand(False)
        self.recent_apps_flow.set_halign(Gtk.Align.START)
        recent_sc.set_child(self.recent_apps_flow)
        self.recent_apps_wrap.append(recent_sc)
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

        self.cpu_freq_lbl = Gtk.Label(label="CPU: —  •  Scrcpy: Auto", xalign=0, wrap=True)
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
            ("Sleep / Wake", "Tidurkan / bangunkan TV", "weather-clear-night-symbolic", "ico-amber", self._on_toggle_sleep_wake, False),
            ("Reboot STB", "Restart perangkat", "system-reboot-symbolic", "ico-coral", self._on_reboot_stb, True),
            ("Matikan STB", "Power Off total", "system-shutdown-symbolic", "ico-coral", self._on_shutdown_stb, True),
            ("Kunci STB", "Banner tagihan / sleep", "changes-prevent-symbolic", "ico-coral", lambda *_: self._switch_page("lock"), False),
            ("Kirim Pesan", "Pesan, timer & foto TV", "mail-send-symbolic", "ico-emerald", self._open_quick_message_dialog, False),
            ("Cek Pembaruan", "Update otomatis 1-klik", "software-update-available-symbolic", "ico-sky", lambda *_: (self._switch_page("updates"), self._check_for_updates(manual=True)), False),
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
        root.set_margin_top(14)
        root.set_margin_bottom(16)
        root.set_margin_start(18)
        root.set_margin_end(18)

        hdr = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self._apps_hdr_box = hdr
        hdr_l = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        hdr_l.set_hexpand(True)
        hdr_l.append(self._make_icon_badge("application-x-executable-symbolic", "ico-blue"))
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
        hdr_l.append(ht)
        hdr.append(hdr_l)

        hdr_btns = self._make_wrap_box(6, 6)
        hdr_btns.set_hexpand(False)
        hdr_btns.set_valign(Gtk.Align.CENTER)
        inst_btn = self._make_btn("Install / Update APK", "list-add-symbolic", emerald=True)
        inst_btn.connect("clicked", lambda *_: (self._switch_page("apk"), self._on_install_apk()))
        hdr_btns.append(inst_btn)

        ref_btn = self._make_btn("Muat Ulang", "view-refresh-symbolic")
        ref_btn.connect("clicked", lambda *_: self._load_installed_apps())
        hdr_btns.append(ref_btn)
        hdr.append(hdr_btns)
        root.append(hdr)

        toolbar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        toolbar.add_css_class("surface-card-tight")
        self._apps_tb_box = toolbar

        seg = self._make_wrap_box(4, 4)
        seg.set_hexpand(False)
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

        srow = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        srow.set_hexpand(True)
        self.app_search_entry = Gtk.SearchEntry()
        self.app_search_entry.set_placeholder_text("Cari nama aplikasi, paket, atau versi...")
        self.app_search_entry.set_hexpand(True)
        self.app_search_entry.connect("search-changed", lambda *_: self._render_installed_apps())
        srow.append(self.app_search_entry)

        self.apps_count_badge = Gtk.Label(label="0 aplikasi")
        self.apps_count_badge.add_css_class("badge-neutral")
        srow.append(self.apps_count_badge)
        toolbar.append(srow)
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
            try:
                apps = list_installed_apps(serial)
            except Exception:
                apps = []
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
            img = Gtk.Image.new_from_file(img_path)
            img.set_pixel_size(36)
            ch = slot.get_first_child()
            while ch is not None:
                nxt = ch.get_next_sibling()
                slot.remove(ch)
                ch = nxt
            for cls in ("icon-badge", "ico-sky", "ico-emerald", "ico-amber", "ico-coral", "ico-teal", "ico-blue"):
                slot.remove_css_class(cls)
            slot.add_css_class("app-icon-frame")
            slot.append(img)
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
                img = Gtk.Image.new_from_file(str(cached))
                img.set_pixel_size(36)
                slot.add_css_class("app-icon-frame")
                slot.append(img)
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
        if self._scrcpy_launching:
            return
        try:
            plan = resolve_scrcpy_plan(self.cfg, self.status)
            cmd = build_scrcpy_app_command(
                self.cfg, serial, app.name, app.package, status=self.status, virtual_display=virtual_display
            )
        except Exception as exc:
            self._toast(str(exc))
            return
        mode_s = "mandiri (Virtual Display tanpa mengganggu TV)" if virtual_display else "di layar TV"
        self._log(f"Membuka {app.name} via Scrcpy {mode_s}...")
        self._scrcpy_launch_gen += 1
        my_gen = self._scrcpy_launch_gen
        cancel_ev = threading.Event()
        self._scrcpy_cancel_ev = cancel_ev
        self._scrcpy_launching_proc = None
        self._scrcpy_launching_is_dash = False
        self._show_scrcpy_launch_overlay(
            f"Membuka {app.name}...",
            "Menyiapkan sesi Scrcpy aplikasi...",
            plan.summary_short(),
            gen=my_gen,
        )
        st_snap = self.status
        osd_key = f"{serial}|{st_snap.boot_since_str}"

        def runner() -> None:
            app_proc: Optional[subprocess.Popen] = None
            osd_activated = False
            try:
                if (
                    st_snap.is_amlogic
                    and st_snap.is_rooted
                    and self.cfg.scrcpy_amlogic_osd_video
                    and st_snap.amlogic_osd_video_mode is not True
                ):
                    GLib.idle_add(
                        self._update_scrcpy_launch_stage,
                        "Mengaktifkan Anti-Blank Live Video (Sementara)...",
                        "Mengalihkan decoder ke OSD/ionvideo selama Scrcpy aktif (otomatis adem saat ditutup)",
                        my_gen,
                    )
                    ok_osd, _ = set_amlogic_osd_video_mode(serial, True)
                    if ok_osd:
                        osd_activated = True
                        self._temp_osd_serial = serial
                        GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", True)
                if cancel_ev.is_set():
                    return

                def _on_proc(p: subprocess.Popen) -> None:
                    nonlocal app_proc
                    app_proc = p
                    if self._scrcpy_launch_gen == my_gen:
                        self._scrcpy_launching_proc = p
                    self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                    self._scrcpy_app_procs.append(p)

                rc, out_txt = start_scrcpy_monitored(
                    cmd,
                    on_proc=_on_proc,
                    on_stage=lambda t, d: GLib.idle_add(self._update_scrcpy_launch_stage, t, d, my_gen),
                    on_window_ready=lambda: GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen),
                    cancel_event=cancel_ev,
                )
                if not cancel_ev.is_set() and rc not in (0, -15, 143):
                    last = (out_txt or "").strip().splitlines()[-1:] or [f"Exit {rc}"]
                    GLib.idle_add(self._toast, f"Scrcpy ({app.name}): {last[0]}")
            except Exception as exc:
                GLib.idle_add(self._toast, f"Gagal membuka Scrcpy: {exc}")
            finally:
                if app_proc is not None and self._scrcpy_launching_proc is app_proc:
                    self._scrcpy_launching_proc = None
                self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                if osd_activated and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    ok_cool, _ = set_amlogic_osd_video_mode(serial, False)
                    if ok_cool:
                        GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", False)
                        GLib.idle_add(self._log, "Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis setelah Scrcpy ditutup.")
                GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)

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

        self._apps_row_splits = []
        apps_vert = self._content_width() < 1040
        for app in filtered:
            row = Gtk.Box(
                orientation=Gtk.Orientation.VERTICAL if apps_vert else Gtk.Orientation.HORIZONTAL,
                spacing=10,
            )
            row.add_css_class("list-row-pad")
            self._apps_row_splits.append(row)

            info_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            info_top.set_hexpand(True)
            info_top.append(self._make_app_icon_slot(app))

            info_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            info_col.set_hexpand(True)

            name_line = self._make_wrap_box(6, 3)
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
            info_top.append(info_col)
            row.append(info_top)

            act = self._make_wrap_box(5, 5)
            act.set_valign(Gtk.Align.CENTER)
            act.set_hexpand(False)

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
                b_upd_apk = self._make_btn("Update APK", "document-send-symbolic", emerald=True)
                b_upd_apk.set_tooltip_text(
                    f"Upload file .apk untuk mencocokkan Package ID ({app.package}) & versi sebelum update"
                )
                b_upd_apk.connect("clicked", lambda _, a=app: self._on_upload_apk_for_row(serial, a))
                act.append(b_upd_apk)

                b_boot = Gtk.Button(icon_name="media-playback-start-symbolic")
                b_boot.add_css_class("btn-secondary")
                b_boot.set_tooltip_text(f"Jadikan {app.name} otomatis terbuka saat STB boot (Auto-Start)")
                b_boot.connect("clicked", lambda _, a=app: self._on_set_boot_app_pkg(serial, a.package, a.name))
                act.append(b_boot)

                b_bk = Gtk.Button(icon_name="document-save-symbolic")
                b_bk.add_css_class("btn-secondary")
                b_bk.set_tooltip_text(f"Backup data/pengaturan {app.name} (Root .tar.gz)")
                b_bk.connect("clicked", lambda _, a=app: self._on_backup_app_data(serial, a))
                act.append(b_bk)

                b_rs = Gtk.Button(icon_name="document-open-symbolic")
                b_rs.add_css_class("btn-secondary")
                b_rs.set_tooltip_text(f"Restore data/pengaturan {app.name} dari file backup .tar.gz")
                b_rs.connect("clicked", lambda _, a=app: self._on_restore_app_data(serial, a))
                act.append(b_rs)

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

    def _on_set_boot_app_pkg(self, serial: str, pkg: str, label: str) -> None:
        self._run_bg(
            lambda: set_boot_app(serial, pkg),
            f"Mengatur Auto-Start Boot untuk {label}..." if pkg else "Menonaktifkan Auto-Start Boot App...",
            on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
        )

    def _on_backup_app_data(self, serial: str, app: InstalledApp) -> None:
        dialog = Gtk.FileDialog(
            title=f"Simpan Backup Data {app.name}",
            initial_name=f"{app.package}-backup.tar.gz",
        )

        def on_save(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.save_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self._run_bg(
                    lambda: backup_app_data(serial, app.package, f.get_path()),
                    f"Mengarsipkan data {app.name}...",
                )

        dialog.save(self, None, on_save)

    def _on_restore_app_data(self, serial: str, app: InstalledApp) -> None:
        dialog = Gtk.FileDialog(title=f"Pilih File Backup (.tar.gz) untuk {app.name}")

        def on_open(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.open_finish(res)
            except Exception:
                return
            if f and f.get_path():
                self._run_bg(
                    lambda: restore_app_data(serial, app.package, f.get_path()),
                    f"Memulihkan data {app.name}...",
                )

        dialog.open(self, None, on_open)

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
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)

        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        card.add_css_class("surface-card")
        self._apk_hdr_card = card
        card_l = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        card_l.set_hexpand(True)
        card_l.append(self._make_icon_badge("package-x-generic-symbolic", "ico-emerald"))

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
        card_l.append(txt)
        card.append(card_l)

        self.apk_pick_btn = self._make_btn("Pilih File APK", "document-open-symbolic", emerald=True)
        self.apk_pick_btn.set_valign(Gtk.Align.CENTER)
        self.apk_pick_btn.connect("clicked", self._on_install_apk)
        card.append(self.apk_pick_btn)
        root.append(card)

        # Smart APK Inspector Queue Card (auto-checks Package ID & Version against STB!)
        self.apk_queue_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.apk_queue_card.add_css_class("surface-card")
        self.apk_queue_card.set_visible(False)

        q_hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        q_hdr.append(self._make_icon_badge("emblem-ok-symbolic", "ico-sky", small=True))
        qk = Gtk.Label(label="HASIL PEMERIKSAAN APK (COCOKKAN ID & VERSI)", xalign=0)
        qk.add_css_class("card-kicker")
        qk.set_hexpand(True)
        q_hdr.append(qk)
        b_q_clr = Gtk.Button(label="Batal")
        b_q_clr.add_css_class("btn-secondary")
        b_q_clr.connect("clicked", self._clear_apk_queue)
        q_hdr.append(b_q_clr)
        self.apk_go_btn = self._make_btn("Pasang Semua APK Sekarang", "emblem-ok-symbolic", emerald=True)
        self.apk_go_btn.connect("clicked", self._confirm_run_apk_queue)
        q_hdr.append(self.apk_go_btn)
        self.apk_queue_card.append(q_hdr)

        self.apk_queue_list = Gtk.ListBox()
        self.apk_queue_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.apk_queue_list.add_css_class("boxed-list")
        self.apk_queue_card.append(self.apk_queue_list)
        root.append(self.apk_queue_card)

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
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        outer.set_margin_top(14)
        outer.set_margin_bottom(20)
        outer.set_margin_start(18)
        outer.set_margin_end(18)
        self._remote_outer_box = outer

        left_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        left_card.add_css_class("surface-card")
        left_card.set_size_request(320, -1)
        self._remote_left_card = left_card

        lhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        lhdr.append(self._make_icon_badge("input-gaming-symbolic", "ico-sky", small=True))
        lk = Gtk.Label(label="NAVIGASI ANDROID TV", xalign=0)
        lk.add_css_class("card-kicker")
        lk.set_hexpand(True)
        lhdr.append(lk)
        kb_badge = Gtk.Label(label="Keyboard PC Aktif")
        kb_badge.add_css_class("badge-online")
        kb_badge.set_tooltip_text("Gunakan tombol panah ↑↓←→, Enter (OK), Backspace/Esc (Kembali), dan +/- (Volume) langsung dari keyboard PC")
        lhdr.append(kb_badge)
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

        # TV Announcement / Message Banner Card
        msg_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        msg_card.add_css_class("surface-card")
        mhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        mhdr.append(self._make_icon_badge("mail-send-symbolic", "ico-emerald", small=True))
        mk = Gtk.Label(label="KIRIM PESAN / PENGUMUMAN KE LAYAR TV", xalign=0)
        mk.add_css_class("card-kicker")
        mhdr.append(mk)
        msg_card.append(mhdr)

        m_sub = Gtk.Label(
            label="Tampilkan pengumuman besar & jelas langsung di layar TV klien (mis. info update, pengingat sewa, atau jadwal restart).",
            xalign=0,
            wrap=True,
        )
        m_sub.add_css_class("card-muted")
        msg_card.append(m_sub)

        self.tv_notice_title = Gtk.Entry()
        self.tv_notice_title.set_placeholder_text("Judul pesan (mis. Pengumuman Admin STB)")
        self.tv_notice_title.set_text("Pemberitahuan Admin STB")
        msg_card.append(self.tv_notice_title)

        self.tv_notice_body = Gtk.Entry()
        self.tv_notice_body.set_placeholder_text("Isi pesan yang tampil di layar TV...")
        self.tv_notice_body.connect("activate", self._on_send_tv_notice)
        msg_card.append(self.tv_notice_body)

        m_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        b_send_nt = self._make_btn("Tampilkan Banner di TV", "mail-send-symbolic", emerald=True)
        b_send_nt.connect("clicked", self._on_send_tv_notice)
        b_cls_nt = self._make_btn("Tutup Banner TV", "window-close-symbolic")
        b_cls_nt.connect("clicked", self._on_dismiss_tv_notice)
        m_btns.append(b_send_nt)
        m_btns.append(b_cls_nt)
        msg_card.append(m_btns)
        right_col.append(msg_card)

        outer.append(right_col)
        scrolled.set_child(outer)
        return scrolled

    def _on_window_key_pressed(self, _ctrl: Gtk.EventControllerKey, keyval: int, _keycode: int, _state: Gdk.ModifierType) -> bool:
        if self._current_page_key != "remote":
            return False
        focus = self.get_focus()
        if isinstance(focus, (Gtk.Editable, Gtk.Text, Gtk.Entry, Gtk.SearchEntry, Gtk.TextView)):
            return False
        key_map = {
            Gdk.KEY_Up: "KEYCODE_DPAD_UP",
            Gdk.KEY_Down: "KEYCODE_DPAD_DOWN",
            Gdk.KEY_Left: "KEYCODE_DPAD_LEFT",
            Gdk.KEY_Right: "KEYCODE_DPAD_RIGHT",
            Gdk.KEY_Return: "KEYCODE_DPAD_CENTER",
            Gdk.KEY_KP_Enter: "KEYCODE_DPAD_CENTER",
            Gdk.KEY_BackSpace: "KEYCODE_BACK",
            Gdk.KEY_Escape: "KEYCODE_BACK",
            Gdk.KEY_plus: "KEYCODE_VOLUME_UP",
            Gdk.KEY_equal: "KEYCODE_VOLUME_UP",
            Gdk.KEY_minus: "KEYCODE_VOLUME_DOWN",
            Gdk.KEY_Home: "KEYCODE_HOME",
        }
        kc = key_map.get(keyval)
        if kc:
            self._send_key(kc)
            return True
        return False

    def _on_send_tv_notice(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        title = self.tv_notice_title.get_text().strip() or "Pemberitahuan Admin STB"
        body = self.tv_notice_body.get_text().strip()
        if not body:
            self._toast("Isi teks pesan terlebih dahulu.")
            return
        dev = self._active_device()
        self._run_bg(
            lambda: show_tv_banner(
                serial,
                title=title,
                message=body,
                theme="announcement",
                customer_name=dev.name if dev else "",
                admin_name=self.cfg.billing_admin_name,
                admin_contact=self.cfg.billing_admin_contact,
            ),
            "Menampilkan banner pesan di layar TV...",
        )

    def _on_dismiss_tv_notice(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: dismiss_tv_banner(serial), "Menutup banner TV...")

    # ------------------------------------------------------------------
    # PAGE 5B: KUNCI STB, TIMER TIDUR & JADWAL JAM MALAM (MODERN v7.0 REDESIGN)
    # ------------------------------------------------------------------
    def _build_lock_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. MODERN LOCK STATUS HERO CARD
        self.lock_hero_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.lock_hero_card.add_css_class("lock-hero-open")

        top_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        self._lock_top_row = top_row
        top_l = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        top_l.set_hexpand(True)
        self.lock_hero_icon = self._make_icon_badge("changes-allow-symbolic", "ico-emerald")
        top_l.append(self.lock_hero_icon)

        htxt = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        htxt.set_hexpand(True)
        h_line = self._make_wrap_box(8, 4)
        self.lock_hero_title = Gtk.Label(label="STB Normal — Semua Aplikasi Aktif", xalign=0)
        self.lock_hero_title.add_css_class("page-title")
        h_line.append(self.lock_hero_title)

        self.lock_status_badge = Gtk.Label(label="Normal / Terbuka")
        self.lock_status_badge.add_css_class("badge-online")
        self.lock_status_badge.set_valign(Gtk.Align.CENTER)
        h_line.append(self.lock_status_badge)
        htxt.append(h_line)

        self.lock_detail_lbl = Gtk.Label(
            label="Tailscale, ADB, & akses admin tetap aktif 100% walaupun STB dikunci. Klik 'Cek Status' untuk membaca status langsung dari STB.",
            xalign=0,
            wrap=True,
        )
        self.lock_detail_lbl.add_css_class("page-subtitle")
        htxt.append(self.lock_detail_lbl)

        self.lock_due_meta_lbl = Gtk.Label(label="", xalign=0, wrap=True)
        self.lock_due_meta_lbl.add_css_class("card-muted")
        htxt.append(self.lock_due_meta_lbl)
        top_l.append(htxt)
        top_row.append(top_l)

        h_acts = self._make_wrap_box(6, 6)
        h_acts.set_valign(Gtk.Align.CENTER)
        h_acts.set_hexpand(False)
        b_chk_lock = self._make_btn("Cek Status", "view-refresh-symbolic")
        b_chk_lock.connect("clicked", lambda *_: self._load_lock_state())
        self.lock_primary_btn = self._make_btn("Kunci STB Sekarang", "changes-prevent-symbolic", danger=True)
        self.lock_primary_btn.connect("clicked", self._on_lock_primary_clicked)
        self.lock_unlock_btn = self._make_btn("Buka Kunci STB", "changes-allow-symbolic", emerald=True)
        self.lock_unlock_btn.connect("clicked", self._on_unlock_stb)
        h_acts.append(b_chk_lock)
        h_acts.append(self.lock_primary_btn)
        h_acts.append(self.lock_unlock_btn)
        top_row.append(h_acts)
        self.lock_hero_card.append(top_row)

        self.lock_loading = ModernLoadingBanner(
            "Membaca Status Kunci & Jadwal STB...",
            "Mengecek aplikasi dibekukan, banner jatuh tempo, timer, dan jadwal jam malam...",
        )
        self.lock_hero_card.append(self.lock_loading)

        # Lock Mode & Reason Panel inside Hero
        cfg_panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        cfg_panel.add_css_class("sub-panel")

        mode_row = self._make_wrap_box(8, 6)
        mk = Gtk.Label(label="MODE KUNCI:", xalign=0)
        mk.add_css_class("card-kicker")
        mk.set_valign(Gtk.Align.CENTER)
        mode_row.append(mk)

        self.lock_mode_banner_btn = Gtk.Button(label="Banner Jatuh Tempo (TV Tetap Hidup)")
        self.lock_mode_banner_btn.add_css_class("mode-pill")
        self.lock_mode_banner_btn.add_css_class("mode-pill-active")
        self.lock_mode_banner_btn.connect("clicked", lambda *_: self._set_lock_mode_ui("banner"))

        self.lock_mode_sleep_btn = Gtk.Button(label="Kunci + Tidurkan Layar (Sleep)")
        self.lock_mode_sleep_btn.add_css_class("mode-pill")
        self.lock_mode_sleep_btn.connect("clicked", lambda *_: self._set_lock_mode_ui("sleep"))

        mode_row.append(self.lock_mode_banner_btn)
        mode_row.append(self.lock_mode_sleep_btn)

        b_shutdown = self._make_btn("Matikan STB", "system-shutdown-symbolic", danger=True)
        b_shutdown.set_tooltip_text("Matikan daya STB total (Shutdown)")
        b_shutdown.connect("clicked", self._on_shutdown_stb)
        mode_row.append(b_shutdown)
        cfg_panel.append(mode_row)

        reason_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._lock_reason_row = reason_row
        self.lock_reason_entry = Gtk.Entry()
        self.lock_reason_entry.set_placeholder_text("Alasan kunci / catatan di banner TV (mis. Masa sewa belum diperpanjang)")
        self.lock_reason_entry.set_hexpand(True)
        reason_row.append(self.lock_reason_entry)
        r_presets = self._make_wrap_box(6, 5)
        r_presets.set_hexpand(False)
        for preset_r in ("Sewa Jatuh Tempo", "Waktunya Tidur", "STB Dalam Perbaikan"):
            rb = Gtk.Button(label=preset_r)
            rb.add_css_class("recent-chip")
            rb.connect("clicked", lambda _, txt=preset_r: self.lock_reason_entry.set_text(txt))
            r_presets.append(rb)
        reason_row.append(r_presets)
        cfg_panel.append(reason_row)

        # Optional Banner Image / Photo Row (e.g. QRIS or "STB Dalam Perbaikan")
        img_lock_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._lock_img_row = img_lock_row
        il_txt = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        il_txt.set_hexpand(True)
        ilk = Gtk.Label(label="GAMBAR BANNER TV (OPSIONAL):", xalign=0)
        ilk.add_css_class("card-kicker")
        ilk.set_valign(Gtk.Align.CENTER)
        il_txt.append(ilk)

        self.lock_img_lbl = Gtk.Label(label="Mengikuti foto QRIS template (atau tanpa gambar)", xalign=0)
        self.lock_img_lbl.add_css_class("card-muted")
        self.lock_img_lbl.set_hexpand(True)
        self.lock_img_lbl.set_ellipsize(3)
        il_txt.append(self.lock_img_lbl)
        img_lock_row.append(il_txt)

        il_btns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_lock_img = self._make_btn("Pilih Gambar / Foto", "insert-image-symbolic", primary=True)
        b_lock_img.set_tooltip_text("Upload gambar QRIS, info perbaikan, atau pengumuman untuk ditampilkan penuh di layar TV saat dikunci")
        b_lock_img.connect("clicked", self._on_pick_lock_image)
        il_btns.append(b_lock_img)

        self.lock_img_clr_btn = Gtk.Button(label="Hapus")
        self.lock_img_clr_btn.add_css_class("btn-secondary")
        self.lock_img_clr_btn.set_visible(False)
        self.lock_img_clr_btn.connect("clicked", self._on_clear_lock_image)
        il_btns.append(self.lock_img_clr_btn)
        img_lock_row.append(il_btns)
        cfg_panel.append(img_lock_row)
        self.lock_hero_card.append(cfg_panel)
        root.append(self.lock_hero_card)

        # 2. TWO BALANCED MODERN CARDS: COUNTDOWN TIMER + 24H NIGHT SCHEDULE
        cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        cols.set_homogeneous(True)
        self._lock_cols_box = cols

        # Left: Autonomous Countdown Timer
        t_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        t_card.add_css_class("surface-card")

        th = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        th.append(self._make_icon_badge("alarm-symbolic", "ico-amber", small=True))
        tk = Gtk.Label(label="TIMER HITUNG MUNDUR (MANDIRI DI STB)", xalign=0)
        tk.add_css_class("card-kicker")
        tk.set_hexpand(True)
        th.append(tk)
        self.timer_pill = Gtk.Label(label="Standby")
        self.timer_pill.add_css_class("badge-neutral")
        th.append(self.timer_pill)
        t_card.append(th)

        t_disp_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.timer_big_lbl = Gtk.Label(label="30 MENIT", xalign=0.5)
        self.timer_big_lbl.add_css_class("timer-big-display")
        self.timer_big_lbl.set_hexpand(True)
        t_disp_row.append(self.timer_big_lbl)

        self.timer_min_spin = Gtk.SpinButton.new_with_range(1, 720, 5)
        self.timer_min_spin.set_value(30)
        self.timer_min_spin.set_valign(Gtk.Align.CENTER)
        self.timer_min_spin.connect("value-changed", self._on_timer_spin_changed)
        t_disp_row.append(self.timer_min_spin)
        t_card.append(t_disp_row)

        t_chips = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        t_chips.set_homogeneous(True)
        for m, lbl_m in [(15, "15 mnt"), (30, "30 mnt"), (60, "1 jam"), (120, "2 jam"), (180, "3 jam")]:
            qb = Gtk.Button(label=lbl_m)
            qb.add_css_class("recent-chip")
            qb.connect("clicked", lambda _, mins=m: self.timer_min_spin.set_value(mins))
            t_chips.append(qb)
        t_card.append(t_chips)

        self.timer_action_keys = ["lock_sleep", "sleep", "shutdown"]
        self.timer_action_dd = Gtk.DropDown.new_from_strings([
            "Kunci Semua App + Tidurkan Layar",
            "Hanya Tidurkan Layar (Sleep)",
            "Matikan STB Total (Shutdown)",
        ])
        t_card.append(self.timer_action_dd)

        self.timer_state_lbl = Gtk.Label(
            label="Tidak ada timer aktif. Timer berjalan mandiri di STB walau PC dimatikan.",
            xalign=0,
            wrap=True,
        )
        self.timer_state_lbl.add_css_class("card-muted")
        t_card.append(self.timer_state_lbl)

        tr2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        tr2.set_homogeneous(True)
        b_start_t = self._make_btn("Mulai Timer", "media-playback-start-symbolic", primary=True)
        b_start_t.connect("clicked", self._on_start_timer)
        b_stop_t = self._make_btn("Batalkan Timer", "process-stop-symbolic")
        b_stop_t.connect("clicked", self._on_cancel_timer)
        tr2.append(b_start_t)
        tr2.append(b_stop_t)
        t_card.append(tr2)
        cols.append(t_card)

        # Right: Daily Curfew / Parental Schedule with 24H Visual Timeline
        s_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=11)
        s_card.add_css_class("surface-card")

        sh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sh.append(self._make_icon_badge("weather-clear-night-symbolic", "ico-sky", small=True))
        sk = Gtk.Label(label="JADWAL JAM MALAM OTOMATIS (PARENTAL)", xalign=0)
        sk.add_css_class("card-kicker")
        sk.set_hexpand(True)
        sh.append(sk)
        self.sched_pill = Gtk.Label(label="Nonaktif")
        self.sched_pill.add_css_class("badge-neutral")
        sh.append(self.sched_pill)
        s_card.append(sh)

        self.sched_timeline = ScheduleTimelineBar("22:00", "06:00", enabled=False)
        s_card.append(self.sched_timeline)

        s_presets = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        s_presets.set_homogeneous(True)
        for lbl_p, lt_p, ut_p in [
            ("Anak 21:00–06:00", "21:00", "06:00"),
            ("Malam 22:00–06:00", "22:00", "06:00"),
            ("Dewasa 23:30–06:00", "23:30", "06:00"),
        ]:
            pb = Gtk.Button(label=lbl_p)
            pb.add_css_class("recent-chip")
            pb.connect("clicked", lambda _, a=lt_p, b=ut_p: self._apply_sched_preset(a, b))
            s_presets.append(pb)
        s_card.append(s_presets)

        sr1 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sr1.add_css_class("sub-panel")
        sr1.set_homogeneous(True)

        box_lt = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        kl1 = Gtk.Label(label="Jam Kunci:", xalign=0)
        kl1.add_css_class("kv-key")
        self.sched_lock_entry = Gtk.Entry()
        self.sched_lock_entry.set_text("22:00")
        self.sched_lock_entry.set_width_chars(6)
        self.sched_lock_entry.set_hexpand(True)
        self.sched_lock_entry.connect("changed", lambda *_: self._refresh_sched_timeline())
        box_lt.append(kl1)
        box_lt.append(self.sched_lock_entry)

        box_ut = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        kl2 = Gtk.Label(label="Jam Buka:", xalign=0)
        kl2.add_css_class("kv-key")
        self.sched_unlock_entry = Gtk.Entry()
        self.sched_unlock_entry.set_text("06:00")
        self.sched_unlock_entry.set_width_chars(6)
        self.sched_unlock_entry.set_hexpand(True)
        self.sched_unlock_entry.connect("changed", lambda *_: self._refresh_sched_timeline())
        box_ut.append(kl2)
        box_ut.append(self.sched_unlock_entry)

        sr1.append(box_lt)
        sr1.append(box_ut)
        s_card.append(sr1)

        self.sched_state_lbl = Gtk.Label(
            label="Otomatis kunci app & tidurkan TV setiap malam dan buka lagi pagi hari (tahan reboot, tidak mengganggu Kunci Tagihan).",
            xalign=0,
            wrap=True,
        )
        self.sched_state_lbl.add_css_class("card-muted")
        s_card.append(self.sched_state_lbl)

        sr2 = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sr2.set_homogeneous(True)
        b_sched_on = self._make_btn("Aktifkan Jadwal", "emblem-ok-symbolic", emerald=True)
        b_sched_on.connect("clicked", lambda *_: self._on_set_schedule(True))
        b_sched_off = self._make_btn("Matikan Jadwal", "process-stop-symbolic")
        b_sched_off.connect("clicked", lambda *_: self._on_set_schedule(False))
        sr2.append(b_sched_on)
        sr2.append(b_sched_off)
        s_card.append(sr2)
        cols.append(s_card)

        root.append(cols)

        # 3. SELECTIVE APP LOCK & WHITELIST CARD
        sel_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sel_card.add_css_class("surface-card")
        sel_h = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        sel_h.append(self._make_icon_badge("application-x-executable-symbolic", "ico-teal", small=True))
        sk2 = Gtk.Label(label="CAKUPAN APLIKASI YANG DIKUNCI (SELECTIVE LOCK & WHITELIST)", xalign=0)
        sk2.add_css_class("card-kicker")
        sk2.set_hexpand(True)
        sel_h.append(sk2)

        b_pick_apps = self._make_btn("Pilih Aplikasi / Whitelist", "document-edit-symbolic")
        b_pick_apps.connect("clicked", self._open_selective_lock_dialog)
        sel_h.append(b_pick_apps)
        sel_card.append(sel_h)

        self.lock_scope_lbl = Gtk.Label(
            label="Mode saat ini: Kunci semua aplikasi hiburan pihak ketiga (Magisk, Tailscale, Launcher, & Viewer Banner selalu dilindungi).",
            xalign=0,
            wrap=True,
        )
        self.lock_scope_lbl.add_css_class("card-muted")
        sel_card.append(self.lock_scope_lbl)
        root.append(sel_card)

        scrolled.set_child(root)
        return scrolled

    def _set_lock_mode_ui(self, mode: str) -> None:
        self._lock_mode_selected = mode
        if mode == "banner":
            self.lock_mode_banner_btn.add_css_class("mode-pill-active")
            self.lock_mode_sleep_btn.remove_css_class("mode-pill-active")
        else:
            self.lock_mode_sleep_btn.add_css_class("mode-pill-active")
            self.lock_mode_banner_btn.remove_css_class("mode-pill-active")

    def _on_timer_spin_changed(self, spin: Gtk.SpinButton) -> None:
        mins = int(spin.get_value())
        if mins >= 60 and mins % 60 == 0:
            self.timer_big_lbl.set_label(f"{mins // 60} JAM ({mins}m)")
        else:
            self.timer_big_lbl.set_label(f"{mins} MENIT")

    def _apply_sched_preset(self, lt: str, ut: str) -> None:
        self.sched_lock_entry.set_text(lt)
        self.sched_unlock_entry.set_text(ut)
        self._refresh_sched_timeline()

    def _refresh_sched_timeline(self) -> None:
        if hasattr(self, "sched_timeline"):
            self.sched_timeline.set_schedule(
                self.sched_lock_entry.get_text().strip(),
                self.sched_unlock_entry.get_text().strip(),
                self._lock_state_cache.schedule_enabled,
            )

    def _sync_lock_hero_meta(self) -> None:
        dev = self._active_device()
        if not dev or not hasattr(self, "lock_due_meta_lbl"):
            return
        ev = evaluate_billing(dev)
        parts = [f"STB Aktif: {dev.name} ({dev.preferred_ip() or '-'})", f"Tagihan: {ev.detail_text}"]
        if dev.rental_price:
            parts.append(f"Tarif: {format_rupiah(dev.rental_price)}")
        self.lock_due_meta_lbl.set_label("  •  ".join(parts))
        if self._lock_use_selective and self._lock_selected_pkgs:
            self.lock_scope_lbl.set_label(
                f"Mode Selektif: Hanya {len(self._lock_selected_pkgs)} aplikasi terpilih yang akan dikunci saat klik Kunci STB."
            )
        elif dev.lock_excluded_pkgs:
            self.lock_scope_lbl.set_label(
                f"Mode Semua Hiburan dengan Whitelist: {len(dev.lock_excluded_pkgs)} aplikasi dikecualikan agar tetap bisa dibuka."
            )
        else:
            self.lock_scope_lbl.set_label(
                "Mode saat ini: Kunci semua aplikasi hiburan pihak ketiga (Magisk, Tailscale, Launcher, & Viewer Banner selalu dilindungi)."
            )

    def _open_selective_lock_dialog(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dev = self._active_device()
        if not self._installed_apps:
            self._toast("Memuat daftar aplikasi STB dulu — klik lagi setelah selesai.")
            self._load_installed_apps()
            return
        user_apps = [a for a in self._installed_apps if not a.is_system]
        if not user_apps:
            self._toast("Tidak ada aplikasi pihak ketiga yang terdeteksi di STB ini.")
            return

        win = Adw.Window(
            transient_for=self,
            modal=True,
            title="Pilih Aplikasi untuk Dikunci / Dikecualikan",
            default_width=520,
            default_height=540,
        )
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        b_c = Gtk.Button(label="Batal")
        b_c.connect("clicked", lambda *_: win.close())
        hb.pack_start(b_c)
        b_ok = Gtk.Button(label="Terapkan")
        b_ok.add_css_class("btn-primary")
        hb.pack_end(b_ok)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(14)
        box.set_margin_bottom(14)
        box.set_margin_start(16)
        box.set_margin_end(16)

        info = Gtk.Label(
            label="Centang aplikasi yang BOLEH DIKUNCI. Aplikasi yang tidak dicentang akan otomatis masuk Whitelist (tetap bisa dibuka saat STB terkunci).",
            xalign=0,
            wrap=True,
        )
        info.add_css_class("card-muted")
        box.append(info)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")

        excluded_set = set(dev.lock_excluded_pkgs if dev else [])
        checks: list[tuple[Gtk.CheckButton, InstalledApp]] = []
        for a in user_apps:
            r = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            r.add_css_class("list-row-pad")
            chk = Gtk.CheckButton(label=f"{a.name}  ({a.package})")
            chk.set_active(a.package not in excluded_set)
            r.append(chk)
            lb.append(r)
            checks.append((chk, a))
        sc.set_child(lb)
        box.append(sc)

        def on_apply(*_) -> None:
            checked = [a.package for c, a in checks if c.get_active()]
            unchecked = [a.package for c, a in checks if not c.get_active()]
            if dev:
                dev.lock_excluded_pkgs = unchecked
                self.fleet.save()
            self._lock_selected_pkgs = set(checked)
            self._lock_use_selective = len(unchecked) > 0
            self._sync_lock_hero_meta()
            self._toast(f"Cakupan kunci disimpan: {len(checked)} dikunci, {len(unchecked)} di-whitelist.")
            win.close()

        b_ok.connect("clicked", on_apply)
        tv.set_content(box)
        win.set_content(tv)
        win.present()

    def _on_lock_primary_clicked(self, *_) -> None:
        use_banner = self._lock_mode_selected == "banner"
        self._on_lock_stb(sleep_screen=(not use_banner), shutdown_after=False, billing_banner=use_banner)

    def _load_lock_state(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._sync_lock_hero_meta()
        self.header_spinner.start()
        self.lock_loading.set_loading(True)
        threading.Thread(target=lambda: GLib.idle_add(self._render_lock_state, get_lock_state(serial)), daemon=True).start()

    def _render_lock_state(self, st: LockState) -> None:
        self._lock_state_cache = st
        self.header_spinner.stop()
        self.lock_loading.set_loading(False)
        dev = self._active_device()
        if dev and (dev.is_locked != st.is_locked or dev.lock_mode != st.lock_mode):
            dev.is_locked = st.is_locked
            dev.lock_mode = st.lock_mode
            self.fleet.save()
            self._render_fleet_list()
            self._render_billing_page()

        for cls in ("lock-hero-open", "lock-hero-locked"):
            self.lock_hero_card.remove_css_class(cls)
        for cls in ("badge-online", "badge-offline"):
            self.lock_status_badge.remove_css_class(cls)

        if st.is_locked:
            self.lock_hero_card.add_css_class("lock-hero-locked")
            mode_txt = "BANNER JATUH TEMPO" if st.lock_mode == "banner" else "MODE SLEEP"
            self.lock_hero_title.set_label(f"STB TERKUNCI — {mode_txt}")
            self.lock_status_badge.set_label(f"TERKUNCI ({st.disabled_count} app)")
            self.lock_status_badge.add_css_class("badge-offline")
            self.lock_detail_lbl.set_label(
                f"{st.disabled_count} aplikasi hiburan dibekukan • Alasan: {st.reason or '-'}"
            )
        else:
            self.lock_hero_card.add_css_class("lock-hero-open")
            self.lock_hero_title.set_label("STB Normal — Semua Aplikasi Aktif")
            self.lock_status_badge.set_label("Normal / Terbuka")
            self.lock_status_badge.add_css_class("badge-online")
            self.lock_detail_lbl.set_label("STB dalam kondisi normal (semua aplikasi hiburan dapat dibuka).")

        self._sync_lock_hero_meta()

        for cls in ("badge-amber", "badge-neutral"):
            self.timer_pill.remove_css_class(cls)
        if st.timer_active:
            self.timer_pill.set_label("Aktif")
            self.timer_pill.add_css_class("badge-amber")
            self.timer_state_lbl.set_label(f"Timer berjalan di STB: {st.timer_desc}")
        else:
            self.timer_pill.set_label("Standby")
            self.timer_pill.add_css_class("badge-neutral")
            self.timer_state_lbl.set_label("Tidak ada timer aktif. Timer berjalan mandiri di STB walau PC dimatikan.")

        self.sched_lock_entry.set_text(st.schedule_lock_time)
        self.sched_unlock_entry.set_text(st.schedule_unlock_time)
        for cls in ("badge-online", "badge-neutral"):
            self.sched_pill.remove_css_class(cls)
        if st.schedule_enabled:
            self.sched_pill.set_label("Aktif")
            self.sched_pill.add_css_class("badge-online")
            self.sched_state_lbl.set_label(
                f"Jadwal AKTIF di STB: kunci otomatis jam {st.schedule_lock_time}, buka kembali jam {st.schedule_unlock_time}."
            )
        else:
            self.sched_pill.set_label("Nonaktif")
            self.sched_pill.add_css_class("badge-neutral")
            self.sched_state_lbl.set_label("Jadwal jam malam belum aktif. Pilih preset atau atur jam lalu klik 'Aktifkan Jadwal'.")
        self.sched_timeline.set_schedule(st.schedule_lock_time, st.schedule_unlock_time, st.schedule_enabled)

    def _on_lock_stb(self, sleep_screen: bool = True, shutdown_after: bool = False, billing_banner: bool = False) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dev = self._active_device()
        dev_name = dev.name if dev else serial
        ev = evaluate_billing(dev) if dev else None
        reason = self.lock_reason_entry.get_text().strip() or (
            f"Jatuh tempo ({ev.due_date_str})" if (billing_banner and ev and ev.due_date_str != "—") else "Dikunci oleh admin"
        )
        mode_desc = (
            "Layar TV tetap MENYALA menampilkan Banner Jatuh Tempo + kontak pembayaran admin"
            if billing_banner
            else "Layar TV akan ditidurkan (Sleep)"
        )
        dlg = Adw.AlertDialog(
            heading=f"Konfirmasi Kunci — {dev_name}?",
            body=(
                f"Target STB : {dev_name} ({serial})\n"
                f"Mode Kunci : {mode_desc}\n"
                f"Alasan     : {reason}\n\n"
                "Pastikan nama STB di atas sudah benar. Tailscale & akses admin tetap aktif 100%."
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", "Kunci STB Ini")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "go":
                return
            sel_pkgs = list(self._lock_selected_pkgs) if (self._lock_use_selective and self._lock_selected_pkgs) else None
            excl_pkgs = dev.lock_excluded_pkgs if dev else None
            eff_img = self._lock_image_path or self.cfg.billing_banner_image
            self._run_bg(
                lambda: lock_stb(
                    serial,
                    reason=reason,
                    sleep_screen=sleep_screen,
                    shutdown_after=shutdown_after,
                    billing_banner=billing_banner,
                    banner_title=self.cfg.billing_banner_title,
                    banner_message=reason if (self._lock_image_path and reason) else self.cfg.billing_banner_message,
                    customer_name=dev_name,
                    due_date_text=ev.due_date_str if ev else "",
                    amount_text=format_rupiah(dev.rental_price) if dev else "",
                    admin_name=self.cfg.billing_admin_name,
                    admin_contact=self.cfg.billing_admin_contact,
                    image_path=eff_img,
                    selected_packages=sel_pkgs,
                    excluded_packages=excl_pkgs,
                ),
                "Mengunci STB & menampilkan Banner TV..." if billing_banner else "Mengunci aplikasi hiburan di STB...",
                on_done=lambda ok, _: self._load_lock_state() if ok and not shutdown_after else None,
            )

        dlg.choose(self, None, on_resp)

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
        dev = self._active_device()
        if not serial:
            return
        nm = dev.name if dev else serial
        dlg = Adw.AlertDialog(
            heading=f"Matikan Total (Power Off) {nm}?",
            body=(
                f"Target STB: {nm} ({serial})\n\n"
                "STB akan dimatikan TOTAL (Power Off — bukan Sleep). "
                "STB tidak akan bisa diakses lewat jaringan sampai tombol power / adaptor listrik dinyalakan kembali di lokasi."
            ),
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("off", "Matikan Total (Power Off)")
        dlg.set_response_appearance("off", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "off":
                self._run_bg(lambda: shutdown_stb(serial), f"Mematikan total {nm}...")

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
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)

        file_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        file_card.add_css_class("surface-card")

        f_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        f_top.append(self._make_icon_badge("folder-symbolic", "ico-sky", small=True))
        fk = Gtk.Label(label="FILE EXPLORER STB", xalign=0)
        fk.add_css_class("card-kicker")
        fk.set_hexpand(True)
        f_top.append(fk)

        b_mkdir = self._make_btn("Folder Baru", "folder-new-symbolic")
        b_mkdir.connect("clicked", self._on_mkdir_remote)
        f_top.append(b_mkdir)

        up_here = self._make_btn("Upload", "document-send-symbolic", primary=True)
        up_here.connect("clicked", lambda *_: self._on_push_file(target_dir=self._current_remote_dir))
        f_top.append(up_here)
        file_card.append(f_top)

        qdirs = self._make_wrap_box(6, 5)
        for label, d in [
            ("Download", "/sdcard/Download"),
            ("Internal", "/sdcard"),
            ("DCIM", "/sdcard/DCIM"),
            ("Tmp", "/data/local/tmp"),
            ("Tailscale", "/data/adb/tailscale"),
        ]:
            b = Gtk.Button(label=label)
            b.add_css_class("btn-secondary")
            b.connect("clicked", lambda _, target=d: self._load_remote_dir(target))
            qdirs.append(b)
        file_card.append(qdirs)

        self.files_loading = ModernLoadingBanner(
            "Membaca Isi Folder STB...",
            "Mengambil daftar berkas dari penyimpanan STB...",
        )
        file_card.append(self.files_loading)

        path_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._files_path_row = path_row
        p_left = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        p_left.set_hexpand(True)
        go_up = Gtk.Button(icon_name="go-up-symbolic")
        go_up.add_css_class("btn-secondary")
        go_up.set_tooltip_text("Naik ke folder induk")
        go_up.connect("clicked", self._on_file_go_up)
        p_left.append(go_up)

        self.path_lbl = Gtk.Label(label=self._current_remote_dir, xalign=0)
        self.path_lbl.add_css_class("path-chip")
        self.path_lbl.set_ellipsize(Pango.EllipsizeMode.START)
        self.path_lbl.set_hexpand(True)
        p_left.append(self.path_lbl)
        path_row.append(p_left)

        p_right = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self.files_search_entry = Gtk.SearchEntry()
        self.files_search_entry.set_placeholder_text("Cari file/folder...")
        self.files_search_entry.set_hexpand(True)
        self.files_search_entry.connect("search-changed", lambda *_: self._filter_remote_dir_ui())
        p_right.append(self.files_search_entry)

        ref_dir = Gtk.Button(icon_name="view-refresh-symbolic")
        ref_dir.add_css_class("btn-secondary")
        ref_dir.set_tooltip_text("Muat ulang folder")
        ref_dir.connect("clicked", lambda *_: self._load_remote_dir(self._current_remote_dir))
        p_right.append(ref_dir)
        path_row.append(p_right)
        file_card.append(path_row)

        f_scroll = Gtk.ScrolledWindow()
        f_scroll.set_min_content_height(260)
        f_scroll.set_max_content_height(340)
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

        grid = Gtk.FlowBox()
        grid.add_css_class("wrap-flow")
        grid.set_selection_mode(Gtk.SelectionMode.NONE)
        grid.set_homogeneous(True)
        grid.set_row_spacing(10)
        grid.set_column_spacing(14)
        grid.set_min_children_per_line(2)
        grid.set_max_children_per_line(4)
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
        for key, title in fields:
            box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            kl = Gtk.Label(label=title, xalign=0)
            kl.add_css_class("kv-key")
            vl = Gtk.Label(label="—", xalign=0)
            vl.add_css_class("kv-val")
            vl.set_selectable(True)
            vl.set_ellipsize(3)
            box.append(kl)
            box.append(vl)
            grid.append(box)
            self._sys_vals[key] = vl
        sys_card.append(grid)

        maint_row = self._make_wrap_box(6, 6)
        maint_row.set_margin_top(6)
        for label, icon, cb, danger in [
            ("Log Tailscale", "utilities-terminal-symbolic", self._on_view_tailscale_log, False),
            ("Log Magisk", "document-properties-symbolic", self._on_view_magisk_log, False),
            ("Logcat Error", "dialog-warning-symbolic", self._on_view_logcat_error, False),
            ("Pangkas Cache Semua App", "edit-clear-all-symbolic", self._on_trim_caches, False),
            ("Reboot Recovery", "system-reboot-symbolic", self._on_reboot_recovery, True),
        ]:
            b = self._make_btn(label, icon, danger=danger)
            b.connect("clicked", cb)
            maint_row.append(b)
        sys_card.append(maint_row)
        root.append(sys_card)

        # Jaringan, Private DNS AdGuard, Layar HDMI/DPI & Auto-Start Boot App Card
        net_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        net_card.add_css_class("surface-card")

        nhdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        nhdr.append(self._make_icon_badge("network-wireless-symbolic", "ico-teal", small=True))
        nk = Gtk.Label(label="JARINGAN, PRIVATE DNS (BLOKIR IKLAN), LAYAR HDMI & BOOT APP", xalign=0, wrap=True)
        nk.add_css_class("card-kicker")
        nk.set_hexpand(True)
        nhdr.append(nk)
        b_ref_net = self._make_btn("Muat Info", "view-refresh-symbolic")
        b_ref_net.connect("clicked", lambda *_: self._load_network_and_display_info())
        nhdr.append(b_ref_net)
        net_card.append(nhdr)

        net_cols = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        net_cols.set_homogeneous(True)
        self._files_net_cols = net_cols

        # Sub-panel 1: Wi-Fi + Private DNS + Ping Test
        p_wifi = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        p_wifi.add_css_class("sub-panel")
        w_k = Gtk.Label(label="WI-FI, PRIVATE DNS & PING", xalign=0)
        w_k.add_css_class("kv-key")
        p_wifi.append(w_k)
        self.net_wifi_lbl = Gtk.Label(label="Wi-Fi: — • DNS: —", xalign=0, wrap=True)
        self.net_wifi_lbl.add_css_class("kv-val")
        p_wifi.append(self.net_wifi_lbl)

        dns_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl_d, mode_d, host_d in [
            ("AdGuard DNS", "hostname", "dns.adguard-dns.com"),
            ("Cloudflare", "hostname", "1dot1dot1dot1.cloudflare-dns.com"),
            ("DNS Off", "off", ""),
        ]:
            bd = Gtk.Button(label=lbl_d)
            bd.add_css_class("recent-chip")
            bd.connect("clicked", lambda _, m=mode_d, h=host_d: self._on_set_private_dns(m, h))
            dns_row.append(bd)
        p_wifi.append(dns_row)

        b_ping = self._make_btn("Tes Ping Internet STB (1.1.1.1)", "network-transmit-receive-symbolic", primary=True)
        b_ping.connect("clicked", self._on_run_ping_test)
        p_wifi.append(b_ping)
        net_cols.append(p_wifi)

        # Sub-panel 2: HDMI Resolution & DPI
        p_disp = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        p_disp.add_css_class("sub-panel")
        d_k = Gtk.Label(label="LAYAR HDMI & SKALA DPI", xalign=0)
        d_k.add_css_class("kv-key")
        p_disp.append(d_k)
        self.net_disp_lbl = Gtk.Label(label="Resolusi: — • DPI: —", xalign=0, wrap=True)
        self.net_disp_lbl.add_css_class("kv-val")
        p_disp.append(self.net_disp_lbl)

        res_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl_r, sz in [("1080p", "1920x1080"), ("720p", "1280x720"), ("Reset Res", "reset")]:
            br = Gtk.Button(label=lbl_r)
            br.add_css_class("recent-chip")
            br.connect("clicked", lambda _, s=sz: self._on_set_display_size(s))
            res_row.append(br)
        p_disp.append(res_row)

        dpi_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl_dp, dv in [("DPI 240", "240"), ("DPI 320", "320"), ("Reset DPI", "reset")]:
            bdp = Gtk.Button(label=lbl_dp)
            bdp.add_css_class("recent-chip")
            bdp.connect("clicked", lambda _, v=dv: self._on_set_display_dpi(v))
            dpi_row.append(bdp)
        p_disp.append(dpi_row)
        net_cols.append(p_disp)

        # Sub-panel 3: Auto-Start Boot App (Kiosk / IPTV)
        p_boot = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        p_boot.add_css_class("sub-panel")
        b_k = Gtk.Label(label="AUTO-START APP SAAT BOOT", xalign=0)
        b_k.add_css_class("kv-key")
        p_boot.append(b_k)
        self.net_boot_lbl = Gtk.Label(label="Belum diatur (masuk Launcher biasa)", xalign=0, wrap=True)
        self.net_boot_lbl.add_css_class("kv-val")
        p_boot.append(self.net_boot_lbl)

        boot_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        b_go_apps = self._make_btn("Pilih dari Daftar App", "application-x-executable-symbolic", emerald=True)
        b_go_apps.connect("clicked", lambda *_: self._switch_page("apps"))
        b_clr_boot = self._make_btn("Matikan", "process-stop-symbolic")
        b_clr_boot.connect("clicked", lambda *_: self._on_clear_boot_app())
        boot_row.append(b_go_apps)
        boot_row.append(b_clr_boot)
        p_boot.append(boot_row)
        net_cols.append(p_boot)

        net_card.append(net_cols)
        root.append(net_card)

        scrolled.set_child(root)
        return scrolled

    def _load_network_and_display_info(self) -> None:
        serial = self._require_connected()
        if not serial:
            return

        def worker() -> None:
            ni = get_stb_network_info(serial)
            di = get_display_info(serial)
            ba = get_boot_app(serial)
            GLib.idle_add(self._render_network_and_display_info, ni, di, ba)

        threading.Thread(target=worker, daemon=True).start()

    def _render_network_and_display_info(self, ni: StbNetworkInfo, di: StbDisplayInfo, boot_pkg: str) -> None:
        self._boot_app_pkg = boot_pkg
        if not hasattr(self, "net_wifi_lbl"):
            return
        dns_txt = ni.private_dns_host if ni.private_dns_mode == "hostname" else (ni.private_dns_mode or "off")
        spd = f" ({ni.wifi_speed_mbps} Mbps)" if ni.wifi_speed_mbps else ""
        self.net_wifi_lbl.set_label(f"{ni.wifi_ssid} • {ni.wifi_quality}{spd}\nPrivate DNS: {dns_txt}")
        sz = di.override_size or di.physical_size
        dp = di.override_density or di.physical_density
        self.net_disp_lbl.set_label(f"Resolusi: {sz}\nSkala DPI: {dp}")
        self.net_boot_lbl.set_label(f"Aktif: {boot_pkg}" if boot_pkg else "Belum diatur (masuk Launcher biasa)")

    def _on_set_private_dns(self, mode: str, host: str) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(
                lambda: set_stb_private_dns(serial, mode, host),
                "Mengatur Private DNS STB...",
                on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
            )

    def _on_run_ping_test(self, *_) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: run_stb_ping_test(serial, "1.1.1.1", 4), "Menjalankan Ping Test dari STB...")

    def _on_set_display_size(self, sz: str) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(
                lambda: set_display_size(serial, sz),
                f"Mengubah resolusi layar STB ({sz})...",
                on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
            )

    def _on_set_display_dpi(self, dpi: str) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(
                lambda: set_display_density(serial, dpi),
                f"Mengubah skala DPI STB ({dpi})...",
                on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
            )

    def _on_clear_boot_app(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(
                lambda: set_boot_app(serial, ""),
                "Menonaktifkan Auto-Start Boot App...",
                on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
            )

    def _on_view_logcat_error(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._toast("Mengambil log error terbaru (Logcat) dari STB...")
        threading.Thread(
            target=lambda: GLib.idle_add(self._show_text_window, "Diagnostic Logcat Error (STB)", get_recent_logcat(serial, 150, "E")),
            daemon=True,
        ).start()

    # ------------------------------------------------------------------
    # PAGE 6A-2: WALLPAPER STB STUDIO (PREVIEW, PRESET HD & GALERI STB)
    # ------------------------------------------------------------------
    def _build_wallpaper_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # Header & Quick Actions
        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self._wp_top_box = top
        tbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        tbox.set_hexpand(True)
        h1 = Gtk.Label(label="Wallpaper Layar TV STB", xalign=0)
        h1.add_css_class("hero-title")
        sub = Gtk.Label(
            label="Lihat wallpaper aktif, pilih koleksi HD siap pakai, atau unggah gambar sendiri dari PC (aman anti-bootloop, Android 7–14).",
            xalign=0,
            wrap=True,
        )
        sub.add_css_class("hero-subtitle")
        tbox.append(h1)
        tbox.append(sub)
        top.append(tbox)

        wp_acts = self._make_wrap_box(6, 6)
        wp_acts.set_hexpand(False)
        wp_acts.set_valign(Gtk.Align.CENTER)
        b_pick = self._make_btn("Upload Foto PC", "insert-image-symbolic", primary=True)
        b_pick.connect("clicked", self._on_wp_pick_local)
        b_ref = self._make_btn("Refresh", "view-refresh-symbolic")
        b_ref.connect("clicked", lambda *_: self._load_wallpaper_page_data())
        self.wp_save_btn = self._make_btn("Unduh Aktif", "document-save-symbolic")
        self.wp_save_btn.set_sensitive(False)
        self.wp_save_btn.connect("clicked", self._on_wp_download_active)
        self.wp_restore_btn = self._make_btn("Kembalikan Awal", "edit-undo-symbolic")
        self.wp_restore_btn.set_sensitive(False)
        self.wp_restore_btn.connect("clicked", self._on_wp_restore_original)
        for b in (b_pick, b_ref, self.wp_save_btn, self.wp_restore_btn):
            wp_acts.append(b)
        top.append(wp_acts)
        root.append(top)

        self.wp_loading = ModernLoadingBanner()
        root.append(self.wp_loading)

        # Top Studio Grid: Active Preview (Left) + Apply Controls (Right)
        studio_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        studio_row.set_homogeneous(False)
        self._wp_studio_row = studio_row

        prev_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        prev_card.add_css_class("surface-card")
        prev_card.set_hexpand(True)

        pk_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        pk_lbl = Gtk.Label(label="PREVIEW WALLPAPER TV", xalign=0)
        pk_lbl.add_css_class("card-kicker")
        pk_lbl.set_hexpand(True)
        self.wp_mode_pill = Gtk.Label(label="Wallpaper Aktif")
        self.wp_mode_pill.add_css_class("apk-cmp-same")
        pk_row.append(pk_lbl)
        pk_row.append(self.wp_mode_pill)
        prev_card.append(pk_row)

        bezel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        bezel.add_css_class("wp-bezel")
        bezel.set_halign(Gtk.Align.CENTER)
        wp_ov = Gtk.Overlay()
        wp_ov.set_size_request(384, 216)
        self._wp_ov_box = wp_ov

        self.wp_preview_pic = Gtk.Picture()
        self.wp_preview_pic.set_content_fit(Gtk.ContentFit.CONTAIN)
        self.wp_preview_pic.set_can_shrink(True)
        self.wp_preview_pic.set_size_request(384, 216)
        wp_ov.set_child(self.wp_preview_pic)

        # In-bezel modern loading overlay with live percentage + progress bar
        self.wp_preview_loader = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.wp_preview_loader.add_css_class("wp-preview-overlay")
        self.wp_preview_loader.set_halign(Gtk.Align.FILL)
        self.wp_preview_loader.set_valign(Gtk.Align.FILL)
        self.wp_preview_loader.set_visible(False)
        ldr_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ldr_inner.set_halign(Gtk.Align.CENTER)
        ldr_inner.set_valign(Gtk.Align.CENTER)
        ldr_inner.set_vexpand(True)
        self._wp_ov_spinner = ModernLoadingSpinner(size=32)
        self._wp_ov_spinner.set_halign(Gtk.Align.CENTER)
        self.wp_preview_ldr_title = Gtk.Label(label="Mengunduh Preview Wallpaper...")
        self.wp_preview_ldr_title.add_css_class("wp-preview-title")
        self.wp_preview_ldr_sub = Gtk.Label(label="Menghubungkan ke STB...")
        self.wp_preview_ldr_sub.add_css_class("wp-preview-sub")
        self.wp_preview_progress = Gtk.ProgressBar()
        self.wp_preview_progress.add_css_class("wp-preview-progress")
        self.wp_preview_progress.set_size_request(240, -1)
        ldr_inner.append(self._wp_ov_spinner)
        ldr_inner.append(self.wp_preview_ldr_title)
        ldr_inner.append(self.wp_preview_ldr_sub)
        ldr_inner.append(self.wp_preview_progress)
        self.wp_preview_loader.append(ldr_inner)
        wp_ov.add_overlay(self.wp_preview_loader)

        # In-bezel retry state (never leave an unexplained black box!)
        self.wp_preview_err_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.wp_preview_err_box.add_css_class("wp-preview-overlay")
        self.wp_preview_err_box.set_halign(Gtk.Align.FILL)
        self.wp_preview_err_box.set_valign(Gtk.Align.FILL)
        self.wp_preview_err_box.set_visible(False)
        err_inner = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        err_inner.set_halign(Gtk.Align.CENTER)
        err_inner.set_valign(Gtk.Align.CENTER)
        err_inner.set_vexpand(True)
        err_ico = Gtk.Image.new_from_icon_name("image-missing-symbolic")
        err_ico.set_pixel_size(28)
        self.wp_preview_err_lbl = Gtk.Label(label="Preview belum dimuat.", wrap=True, justify=Gtk.Justification.CENTER)
        self.wp_preview_err_lbl.add_css_class("hero-subtitle")
        self.wp_preview_err_lbl.set_max_width_chars(36)
        b_retry_prev = self._make_btn("Muat Ulang Preview", "view-refresh-symbolic")
        b_retry_prev.set_halign(Gtk.Align.CENTER)
        b_retry_prev.connect("clicked", lambda *_: self._retry_wp_active_preview())
        err_inner.append(err_ico)
        err_inner.append(self.wp_preview_err_lbl)
        err_inner.append(b_retry_prev)
        self.wp_preview_err_box.append(err_inner)
        wp_ov.add_overlay(self.wp_preview_err_box)

        bezel.append(wp_ov)
        prev_card.append(bezel)

        self.wp_meta_lbl = Gtk.Label(label="Klik Refresh untuk memuat wallpaper aktif dari STB.", xalign=0, wrap=True)
        self.wp_meta_lbl.add_css_class("hero-subtitle")
        prev_card.append(self.wp_meta_lbl)
        studio_row.append(prev_card)

        ctrl_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        ctrl_card.add_css_class("surface-card")
        ctrl_card.set_hexpand(True)

        ck_lbl = Gtk.Label(label="PENGATURAN & TERAPKAN WALLPAPER", xalign=0)
        ck_lbl.add_css_class("card-kicker")
        ctrl_card.append(ck_lbl)

        self.wp_selected_lbl = Gtk.Label(
            label="Belum ada gambar baru dipilih. Pilih foto dari PC, preset HD, atau koleksi STB di bawah.",
            xalign=0,
            wrap=True,
        )
        self.wp_selected_lbl.add_css_class("hero-subtitle")
        ctrl_card.append(self.wp_selected_lbl)

        t_lbl = Gtk.Label(label="Target Layar TV:", xalign=0)
        t_lbl.add_css_class("kv-key")
        self.wp_target_dd = Gtk.DropDown.new_from_strings([
            "Layar Utama (Home TV)",
            "Layar Utama + Lockscreen",
        ])
        ctrl_card.append(t_lbl)
        ctrl_card.append(self.wp_target_dd)

        f_lbl = Gtk.Label(label="Mode Penyesuaian Layar 16:9:", xalign=0)
        f_lbl.add_css_class("kv-key")
        self.wp_fit_dd = Gtk.DropDown.new_from_strings([
            "Isi Layar Penuh 16:9 (Cover — Disarankan)",
            "Muat Utuh Tanpa Potong (Fit)",
        ])
        ctrl_card.append(f_lbl)
        ctrl_card.append(self.wp_fit_dd)

        apply_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.wp_apply_btn = self._make_btn("Terapkan Wallpaper ke TV", "emblem-ok-symbolic", emerald=True)
        self.wp_apply_btn.set_hexpand(True)
        self.wp_apply_btn.set_sensitive(False)
        self.wp_apply_btn.connect("clicked", self._on_wp_apply_selected)
        b_pick2 = self._make_btn("Pilih File PC...", "document-open-symbolic")
        b_pick2.connect("clicked", self._on_wp_pick_local)
        apply_row.append(self.wp_apply_btn)
        apply_row.append(b_pick2)
        ctrl_card.append(apply_row)

        safe_lbl = Gtk.Label(
            label="Aman 100% Anti-Bootloop • Otomatis dinormalisasi ke 1920×1080 JPEG, backup wallpaper awal otomatis, izin & konteks SELinux Android 7–14 terjaga, tanpa sentuh partisi /system.",
            xalign=0,
            wrap=True,
        )
        safe_lbl.add_css_class("wp-safe-note")
        ctrl_card.append(safe_lbl)
        studio_row.append(ctrl_card)
        root.append(studio_row)

        # Section 2: Built-in Studio HD Presets
        preset_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        preset_card.add_css_class("surface-card")
        pk2 = Gtk.Label(label="KOLEKSI WALLPAPER STUDIO SIAP PAKAI (FULL HD 1920×1080)", xalign=0)
        pk2.add_css_class("card-kicker")
        preset_card.append(pk2)

        pgrid = Gtk.FlowBox()
        pgrid.add_css_class("wrap-flow")
        pgrid.set_selection_mode(Gtk.SelectionMode.NONE)
        pgrid.set_homogeneous(True)
        pgrid.set_row_spacing(10)
        pgrid.set_column_spacing(10)
        pgrid.set_min_children_per_line(1)
        pgrid.set_max_children_per_line(3)
        for idx, preset in enumerate(PRESET_WALLPAPERS):
            thumb_p = render_preset_wallpaper(preset, 260, 146)
            pc = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
            pc.add_css_class("wp-preset-card")

            tf = Gtk.Box()
            tf.add_css_class("wp-thumb-frame")
            tp = Gtk.Picture.new_for_filename(str(thumb_p))
            tp.set_content_fit(Gtk.ContentFit.COVER)
            tp.set_can_shrink(True)
            tp.set_size_request(180, 102)
            tp.set_hexpand(True)
            tf.append(tp)
            pc.append(tf)

            pt = Gtk.Label(label=preset.title, xalign=0)
            pt.add_css_class("app-row-title")
            ps = Gtk.Label(label=preset.subtitle, xalign=0, wrap=True)
            ps.add_css_class("brand-device")
            pc.append(pt)
            pc.append(ps)

            pb_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
            b_prv = Gtk.Button(label="Preview")
            b_prv.add_css_class("btn-secondary")
            b_prv.set_hexpand(True)
            b_prv.connect("clicked", lambda _, pr=preset: self._on_wp_select_preset(pr, apply_now=False))
            b_use = Gtk.Button(label="Terapkan")
            b_use.add_css_class("btn-primary")
            b_use.set_hexpand(True)
            b_use.connect("clicked", lambda _, pr=preset: self._on_wp_select_preset(pr, apply_now=True))
            pb_row.append(b_prv)
            pb_row.append(b_use)
            pc.append(pb_row)
            pgrid.append(pc)
        preset_card.append(pgrid)
        root.append(preset_card)

        # Section 3: Wallpapers stored on the STB internal storage (/sdcard/)
        stb_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        stb_card.add_css_class("surface-card")
        sh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        sk = Gtk.Label(label="DAFTAR GAMBAR DI INTERNAL STORAGE STB (/sdcard/ — JPG, JPEG, PNG, WebP)", xalign=0)
        sk.add_css_class("card-kicker")
        sk.set_hexpand(True)
        self.wp_count_lbl = Gtk.Label(label="0 file")
        self.wp_count_lbl.add_css_class("hero-subtitle")
        sh.append(sk)
        sh.append(self.wp_count_lbl)
        stb_card.append(sh)

        self.wp_search_entry = Gtk.Entry()
        self.wp_search_entry.set_placeholder_text("Cari nama file gambar atau folder di internal storage STB...")
        self.wp_search_entry.connect("changed", lambda *_: self._render_wp_stb_list())
        stb_card.append(self.wp_search_entry)

        self.wp_list_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        stb_card.append(self.wp_list_box)
        root.append(stb_card)

        scrolled.set_child(root)
        return scrolled

    def _set_wp_preview_state(self, state: str, title: str = "", sub: str = "", frac: float = 0.0) -> bool:
        """Controls the in-bezel preview state: 'image' | 'loading' | 'error'."""
        if state == "loading":
            self.wp_preview_err_box.set_visible(False)
            self.wp_preview_loader.set_visible(True)
            if title:
                self.wp_preview_ldr_title.set_label(title)
            if sub:
                self.wp_preview_ldr_sub.set_label(sub)
            if frac > 0:
                self.wp_preview_progress.set_fraction(min(1.0, max(0.0, frac)))
            else:
                self.wp_preview_progress.pulse()
        elif state == "error":
            self.wp_preview_loader.set_visible(False)
            self.wp_preview_err_box.set_visible(True)
            if sub or title:
                self.wp_preview_err_lbl.set_label(sub or title)
        else:
            self.wp_preview_loader.set_visible(False)
            self.wp_preview_err_box.set_visible(False)
        return False

    def _on_wp_stream_progress(
        self,
        received: int,
        total: int,
        label: str = "Mengunduh Wallpaper Aktif...",
        *,
        expected_gen: Optional[int] = None,
        active_only: bool = False,
    ) -> None:
        if total > 0:
            frac = min(1.0, received / total)
            pct = int(frac * 100)
            rec_s = f"{received / (1024 * 1024):.2f}" if total >= 1024 * 1024 else f"{received / 1024:.0f}"
            tot_s = f"{total / (1024 * 1024):.2f} MB" if total >= 1024 * 1024 else f"{total / 1024:.0f} KB"
            sub = f"{pct}%  •  {rec_s} / {tot_s}"
        else:
            frac = 0.0
            sub = f"{received / 1024:.0f} KB diterima..."

        def _apply() -> bool:
            if expected_gen is not None and expected_gen != self._wp_preview_gen:
                return False
            if active_only and (self._wp_selected_local or self._wp_selected_preset or self._wp_selected_remote):
                return False
            self._set_wp_preview_state("loading", label, sub, frac)
            return False

        GLib.idle_add(_apply)

    def _retry_wp_active_preview(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        info = self._wp_info
        if not info.exists_on_stb:
            self._load_wallpaper_page_data()
            return
        fetch_key = f"{serial}|{info.sig or info.size_bytes}"
        if self._wp_active_fetch_key == fetch_key:
            return
        self._wp_active_fetch_key = fetch_key
        self._wp_active_fetches += 1
        self._set_wp_preview_state("loading", "Mengunduh Wallpaper Aktif...", "Menghubungkan ke STB...", 0.02)

        def worker() -> None:
            try:
                info2 = fetch_current_wallpaper_preview(
                    serial,
                    info,
                    on_progress=lambda r, t: self._on_wp_stream_progress(
                        r, t, "Mengunduh Wallpaper Aktif...", active_only=True
                    ),
                )
            except Exception as exc:
                info2 = info
                info2.error = str(exc)
            finally:
                self._wp_active_fetches = max(0, self._wp_active_fetches - 1)
                if self._wp_active_fetch_key == fetch_key:
                    self._wp_active_fetch_key = ""
            GLib.idle_add(self._render_wallpaper_preview_only, info2)

        threading.Thread(target=worker, daemon=True).start()

    def _load_wallpaper_page_data(self) -> None:
        serial = self._require_connected()
        if not serial or self._wp_loading:
            return
        self._wp_loading = True
        self.wp_loading.set_loading(True, "Memindai Internal Storage & Info Wallpaper STB...", "Membaca daftar gambar JPG/PNG di /sdcard/ dan metadata wallpaper aktif")
        if (
            not self._wp_info.has_wallpaper
            and not self._wp_selected_local
            and not self._wp_selected_preset
            and not self._wp_selected_remote
        ):
            self._set_wp_preview_state("loading", "Memindai Wallpaper STB...", "Membaca info wallpaper aktif...", 0.0)

        def worker() -> None:
            try:
                # Phase 1 (<1s): fast metadata + full internal storage image scan (never blocked by big pull!)
                info = get_wallpaper_metadata(serial)
                items = list_stb_wallpapers(serial)
            except Exception as exc:
                info = WallpaperInfo(error=str(exc))
                items = []
            GLib.idle_add(self._render_wallpaper_page, info, items, False)

            # Phase 2 (background, non-blocking): fast exec-out stream with live progress (deduplicated)
            if info.exists_on_stb and not info.has_wallpaper:
                fetch_key = f"{serial}|{info.sig or info.size_bytes}"
                if self._wp_active_fetch_key == fetch_key:
                    return
                self._wp_active_fetch_key = fetch_key
                self._wp_active_fetches += 1
                try:
                    info2 = fetch_current_wallpaper_preview(
                        serial,
                        info,
                        on_progress=lambda r, t: self._on_wp_stream_progress(
                            r, t, "Mengunduh Wallpaper Aktif...", active_only=True
                        ),
                    )
                except Exception as exc:
                    info2 = info
                    info2.error = str(exc)
                finally:
                    self._wp_active_fetches = max(0, self._wp_active_fetches - 1)
                    if self._wp_active_fetch_key == fetch_key:
                        self._wp_active_fetch_key = ""
                GLib.idle_add(self._render_wallpaper_preview_only, info2)

        threading.Thread(target=worker, daemon=True).start()

    def _render_wallpaper_preview_only(self, info: WallpaperInfo) -> bool:
        self._wp_info = info
        self.wp_save_btn.set_sensitive(bool(info.has_wallpaper and info.preview_path))
        if info.has_wallpaper and info.preview_path and Path(info.preview_path).exists():
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self.wp_preview_pic.set_filename(info.preview_path)
                self._set_wp_preview_state("image")
                self.wp_mode_pill.set_label("Wallpaper Aktif TV")
            sz_txt = f"{info.size_bytes / 1024:.0f} KB" if info.size_bytes < 1024 * 1024 else f"{info.size_bytes / (1024 * 1024):.2f} MB"
            dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else "Resolusi otomatis"
            bak_txt = "Backup Awal Siap" if info.has_backup else "Backup otomatis saat ganti pertama"
            self.wp_meta_lbl.set_label(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  {bak_txt}")
        else:
            err_msg = info.error or "Preview wallpaper aktif belum tersedia."
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._set_wp_preview_state("error", sub=err_msg)
            sz_txt = f"{info.size_bytes / (1024 * 1024):.2f} MB" if info.size_bytes >= 1024 * 1024 else f"{info.size_bytes / 1024:.0f} KB"
            dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else ""
            prefix = f"{info.launcher_note} ({dim_txt}, {sz_txt}) — " if dim_txt else ""
            self.wp_meta_lbl.set_label(prefix + err_msg)
        return False

    def _render_wallpaper_page(self, info: WallpaperInfo, items: list[StbWallpaperItem], _unused: bool = False) -> bool:
        self._wp_loading = False
        self.wp_loading.set_loading(False)
        self._wp_info = info
        self._wp_items = items

        self.wp_restore_btn.set_sensitive(bool(info.has_backup))
        self.wp_save_btn.set_sensitive(bool(info.has_wallpaper and info.preview_path))

        sz_txt = f"{info.size_bytes / 1024:.0f} KB" if info.size_bytes < 1024 * 1024 else f"{info.size_bytes / (1024 * 1024):.2f} MB"
        dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else "Resolusi otomatis"
        bak_txt = "Backup Awal Siap" if info.has_backup else "Backup otomatis saat ganti pertama"

        if info.has_wallpaper and info.preview_path and Path(info.preview_path).exists():
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self.wp_preview_pic.set_filename(info.preview_path)
                self._set_wp_preview_state("image")
                self.wp_mode_pill.set_label("Wallpaper Aktif TV")
            self.wp_meta_lbl.set_label(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  {bak_txt}")
        elif info.exists_on_stb:
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._set_wp_preview_state("loading", "Mengunduh Wallpaper Aktif...", f"0%  •  0 / {sz_txt}", 0.02)
            self.wp_meta_lbl.set_label(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  Mengunduh preview cepat (streaming)...")
        else:
            err_msg = info.error or "Preview wallpaper aktif belum tersedia (STB mungkin non-root)."
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._set_wp_preview_state("error", sub=err_msg)
            self.wp_meta_lbl.set_label(err_msg)

        self._render_wp_stb_list()
        return False

    def _render_wp_stb_list(self) -> None:
        while (child := self.wp_list_box.get_first_child()) is not None:
            self.wp_list_box.remove(child)

        q = self.wp_search_entry.get_text().strip().lower() if hasattr(self, "wp_search_entry") else ""
        filtered = [
            it for it in self._wp_items
            if not q or q in it.name.lower() or q in it.folder.lower() or q in it.remote_path.lower()
        ]
        self.wp_count_lbl.set_label(f"{len(filtered)} / {len(self._wp_items)} file" if q else f"{len(self._wp_items)} file")
        if not filtered:
            emp = Gtk.Label(
                label=(
                    "Tidak ada gambar yang cocok dengan pencarian."
                    if q
                    else "Belum ada file gambar (.jpg/.jpeg/.png/.webp) di internal storage /sdcard/ STB. Gunakan 'Upload Foto PC' atau pilih koleksi Studio HD di atas."
                ),
                xalign=0,
                wrap=True,
            )
            emp.add_css_class("hero-subtitle")
            self.wp_list_box.append(emp)
            return

        for it in filtered:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("app-row")
            ico = Gtk.Image.new_from_icon_name("image-x-generic-symbolic")
            ico.set_pixel_size(24)
            row.append(ico)

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.set_hexpand(True)
            nm = Gtk.Label(label=it.name, xalign=0)
            nm.add_css_class("app-row-title")
            nm.set_ellipsize(3)
            sz_s = f"{it.size_bytes / 1024:.0f} KB" if it.size_bytes < 1024 * 1024 else f"{it.size_bytes / (1024 * 1024):.2f} MB"
            sub = Gtk.Label(label=f"{it.folder}  •  {sz_s}  •  {it.remote_path}", xalign=0)
            sub.add_css_class("app-row-pkg")
            sub.set_ellipsize(3)
            col.append(nm)
            col.append(sub)
            row.append(col)

            b_p = Gtk.Button(label="Preview")
            b_p.add_css_class("btn-secondary")
            b_p.connect("clicked", lambda _, item=it: self._on_wp_preview_stb_item(item))
            b_a = Gtk.Button(label="Terapkan")
            b_a.add_css_class("btn-emerald")
            b_a.connect("clicked", lambda _, item=it: self._on_wp_apply_stb_item(item))
            row.append(b_p)
            row.append(b_a)
            if it.can_delete:
                b_d = Gtk.Button(icon_name="user-trash-symbolic")
                b_d.add_css_class("btn-danger")
                b_d.set_tooltip_text("Hapus dari koleksi RIF-Wallpapers di STB")
                b_d.connect("clicked", lambda _, item=it: self._on_wp_delete_stb_item(item))
                row.append(b_d)
            self.wp_list_box.append(row)

    def _wp_opts(self) -> tuple[str, str]:
        target = "both" if self.wp_target_dd.get_selected() == 1 else "home"
        fit_mode = "contain" if self.wp_fit_dd.get_selected() == 1 else "cover"
        return target, fit_mode

    def _on_wp_pick_local(self, *_) -> None:
        dlg = Gtk.FileDialog(title="Pilih Gambar Wallpaper (PNG / JPG / WebP)")
        flt = Gtk.FileFilter()
        flt.set_name("Gambar (PNG, JPG, WebP)")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp", "*.PNG", "*.JPG", "*.JPEG", "*.WEBP"):
            flt.add_pattern(pat)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(flt)
        dlg.set_filters(store)

        def on_open(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = d.open_finish(res)
                if f and f.get_path():
                    p = f.get_path()
                    self._wp_preview_gen += 1
                    self._wp_selected_local = p
                    self._wp_selected_remote = ""
                    self._wp_selected_preset = None
                    self._wp_selected_label = Path(p).name
                    self.wp_preview_pic.set_filename(p)
                    self._set_wp_preview_state("image")
                    self.wp_mode_pill.set_label("Preview Pilihan PC")
                    self.wp_selected_lbl.set_label(f"Siap diterapkan dari PC: {Path(p).name}")
                    self.wp_apply_btn.set_sensitive(True)
            except Exception:
                pass

        dlg.open(self, None, on_open)

    def _on_wp_select_preset(self, preset: PresetWallpaper, apply_now: bool = False) -> None:
        thumb = render_preset_wallpaper(preset, 640, 360)
        self._wp_preview_gen += 1
        self._wp_selected_preset = preset
        self._wp_selected_local = ""
        self._wp_selected_remote = ""
        self._wp_selected_label = f"Preset {preset.title}"
        self.wp_preview_pic.set_filename(str(thumb))
        self._set_wp_preview_state("image")
        self.wp_mode_pill.set_label(f"Preview Preset: {preset.title}")
        self.wp_selected_lbl.set_label(f"Preset HD terpilih: {preset.title} (1920×1080) — {preset.subtitle}")
        self.wp_apply_btn.set_sensitive(True)
        if apply_now:
            self._on_wp_apply_selected()

    def _on_wp_apply_selected(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        target, fit_mode = self._wp_opts()
        if self._wp_selected_preset is not None:
            preset = self._wp_selected_preset
            self.wp_loading.set_loading(True, f"Menerapkan Preset '{preset.title}'...", "Merender Full HD 1920×1080 & menerapkan aman ke STB")

            def task() -> tuple[bool, str]:
                hd = render_preset_wallpaper(preset, 1920, 1080)
                return apply_wallpaper_from_local(serial, str(hd), target=target, fit_mode="cover", save_name=f"preset_{preset.id}")

        elif self._wp_selected_local:
            local_p = self._wp_selected_local
            self.wp_loading.set_loading(True, f"Menerapkan '{Path(local_p).name}'...", "Normalisasi 1920×1080 & menerapkan aman ke STB")
            task = lambda: apply_wallpaper_from_local(serial, local_p, target=target, fit_mode=fit_mode)
        elif self._wp_selected_remote:
            rem_p = self._wp_selected_remote
            self.wp_loading.set_loading(True, f"Menerapkan '{Path(rem_p).name}'...", "Menyiapkan 1920×1080 & menerapkan aman ke STB")
            task = lambda: apply_wallpaper_from_stb(serial, rem_p, target=target, fit_mode=fit_mode)
        else:
            self._toast("Pilih foto dari PC, preset HD, atau gambar STB terlebih dahulu.")
            return

        def on_done(ok: bool, _msg: str) -> None:
            self.wp_loading.set_loading(False)
            if ok:
                self._wp_selected_local = ""
                self._wp_selected_remote = ""
                self._wp_selected_preset = None
                self.wp_apply_btn.set_sensitive(False)
                self._load_wallpaper_page_data()

        self._run_bg(task, "Menerapkan wallpaper ke layar TV STB...", on_done=on_done)

    def _on_wp_preview_stb_item(self, item: StbWallpaperItem) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._wp_preview_gen += 1
        my_gen = self._wp_preview_gen
        self._wp_active_fetches += 1
        self._set_wp_preview_state("loading", f"Menarik '{item.name}'...", "Menghubungkan ke STB...", 0.02)

        def worker() -> None:
            try:
                ok, path_or_err = pull_stb_wallpaper_preview(
                    serial,
                    item.remote_path,
                    expected_bytes=item.size_bytes,
                    on_progress=lambda r, t: self._on_wp_stream_progress(
                        r, t, f"Menarik '{item.name}'...", expected_gen=my_gen
                    ),
                )
            finally:
                self._wp_active_fetches = max(0, self._wp_active_fetches - 1)

            def finish() -> bool:
                if my_gen != self._wp_preview_gen:
                    return False
                if ok:
                    self._wp_selected_remote = item.remote_path
                    self._wp_selected_local = ""
                    self._wp_selected_preset = None
                    self._wp_selected_label = item.name
                    self.wp_preview_pic.set_filename(path_or_err)
                    self._set_wp_preview_state("image")
                    self.wp_mode_pill.set_label("Preview Memori STB")
                    self.wp_selected_lbl.set_label(f"Siap diterapkan dari STB: {item.name} ({item.folder})")
                    self.wp_apply_btn.set_sensitive(True)
                else:
                    self._set_wp_preview_state("error", sub=path_or_err)
                    self._toast(path_or_err)
                return False

            GLib.idle_add(finish)

        threading.Thread(target=worker, daemon=True).start()

    def _on_wp_apply_stb_item(self, item: StbWallpaperItem) -> None:
        self._wp_selected_remote = item.remote_path
        self._wp_selected_local = ""
        self._wp_selected_preset = None
        self._on_wp_apply_selected()

    def _on_wp_delete_stb_item(self, item: StbWallpaperItem) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dlg = Adw.AlertDialog(
            heading=f"Hapus Wallpaper '{item.name}'?",
            body=f"File {item.remote_path} akan dihapus dari koleksi RIF-Wallpapers di STB.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("del", "Hapus")
        dlg.set_response_appearance("del", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "del":
                self._run_bg(
                    lambda: delete_stb_wallpaper(serial, item.remote_path),
                    f"Menghapus {item.name}...",
                    on_done=lambda ok, _: self._load_wallpaper_page_data() if ok else None,
                )

        dlg.choose(self, None, on_resp)

    def _on_wp_download_active(self, *_) -> None:
        src = self._wp_info.preview_path
        if not src or not Path(src).exists():
            self._toast("Wallpaper aktif belum dimuat.")
            return
        dlg = Gtk.FileDialog(title="Simpan Wallpaper Aktif STB ke PC")
        dlg.set_initial_name("stb-wallpaper-aktif.png")

        def on_save(d: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = d.save_finish(res)
                if f and f.get_path():
                    import shutil

                    shutil.copy2(src, f.get_path())
                    self._toast(f"Wallpaper disimpan ke {Path(f.get_path()).name}")
            except Exception as exc:
                if "Dismissed" not in str(exc):
                    self._toast(f"Gagal menyimpan: {exc}")

        dlg.save(self, None, on_save)

    def _on_wp_restore_original(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dlg = Adw.AlertDialog(
            heading="Kembalikan Wallpaper Awal STB?",
            body="Wallpaper sistem STB akan dikembalikan ke cadangan asli sebelum pertama kali diganti.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", "Kembalikan")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "go":
                self._wp_selected_local = ""
                self._wp_selected_remote = ""
                self._wp_selected_preset = None
                self._run_bg(
                    lambda: restore_original_wallpaper(serial),
                    "Mengembalikan wallpaper awal STB...",
                    on_done=lambda ok, _: self._load_wallpaper_page_data() if ok else None,
                )

        dlg.choose(self, None, on_resp)

    # ------------------------------------------------------------------
    # PAGE 6B: CEK PEMBARUAN & 1-KLIK AUTO-UPDATER (MODERN v7.2 REDESIGN)
    # ------------------------------------------------------------------
    def _build_updates_page(self) -> Gtk.Widget:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_margin_top(14)
        root.set_margin_bottom(20)
        root.set_margin_start(18)
        root.set_margin_end(18)

        # 1. MODERN GRADIENT HERO CARD
        self.upd_hero_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        self.upd_hero_card.add_css_class("update-hero-latest")

        hero_top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self._upd_hero_top = hero_top
        ht_l = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        ht_l.set_hexpand(True)
        if ICON_PNG.exists():
            pic = Gtk.Image.new_from_file(str(ICON_PNG))
            pic.set_pixel_size(52)
            pic.set_valign(Gtk.Align.START)
            ht_l.append(pic)
        else:
            ht_l.append(self._make_icon_badge("software-update-available-symbolic", "ico-sky"))

        ht = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        ht.set_hexpand(True)
        h_l1 = self._make_wrap_box(8, 4)
        t1 = Gtk.Label(label=__app_name__, xalign=0)
        t1.add_css_class("page-title")
        h_l1.append(t1)
        self.upd_status_badge = Gtk.Label(label="Memeriksa...")
        self.upd_status_badge.add_css_class("badge-checking")
        self.upd_status_badge.set_valign(Gtk.Align.CENTER)
        h_l1.append(self.upd_status_badge)
        ht.append(h_l1)

        self.upd_sub_lbl = Gtk.Label(
            label="Pembaruan dicek otomatis secara realtime. Bila ada versi baru, kamu bisa memasangnya dalam 1 klik tanpa repot.",
            xalign=0,
            wrap=True,
        )
        self.upd_sub_lbl.add_css_class("page-subtitle")
        ht.append(self.upd_sub_lbl)
        ht_l.append(ht)
        hero_top.append(ht_l)

        hero_btns = self._make_wrap_box(6, 6)
        hero_btns.set_valign(Gtk.Align.CENTER)
        hero_btns.set_hexpand(False)
        self.upd_install_btn = self._make_btn("Pasang Update Otomatis", "emblem-ok-symbolic", emerald=True)
        self.upd_install_btn.set_visible(False)
        self.upd_install_btn.connect("clicked", self._on_install_app_update)
        hero_btns.append(self.upd_install_btn)

        self.upd_relaunch_btn = self._make_btn("Buka Ulang Sekarang", "system-reboot-symbolic", primary=True)
        self.upd_relaunch_btn.set_visible(False)
        self.upd_relaunch_btn.connect("clicked", self._on_relaunch_app)
        hero_btns.append(self.upd_relaunch_btn)

        self.upd_check_btn = self._make_btn("Cek Sekarang", "view-refresh-symbolic", primary=True)
        self.upd_check_btn.connect("clicked", lambda *_: self._check_for_updates(manual=True, force=True))
        hero_btns.append(self.upd_check_btn)
        hero_top.append(hero_btns)
        self.upd_hero_card.append(hero_top)

        # 3 Clean Meta Tiles inside Hero
        meta_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        meta_row.set_homogeneous(True)
        self._upd_meta_row = meta_row

        def _upd_meta(kicker: str, initial: str) -> Gtk.Label:
            b = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            b.add_css_class("sub-panel")
            kl = Gtk.Label(label=kicker, xalign=0)
            kl.add_css_class("kv-key")
            vl = Gtk.Label(label=initial, xalign=0)
            vl.add_css_class("card-title")
            b.append(kl)
            b.append(vl)
            meta_row.append(b)
            return vl

        self.upd_meta_cur = _upd_meta("VERSI TERPASANG", f"v{__version__}")
        self.upd_meta_lat = _upd_meta("VERSI TERBARU (GITHUB)", "Memeriksa...")
        self.upd_meta_date = _upd_meta("TANGGAL RILIS & KEAMANAN", "—")
        self.upd_hero_card.append(meta_row)

        # Download & Install Progress Panel
        self.upd_prog_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.upd_prog_box.add_css_class("sub-panel")
        self.upd_prog_box.set_visible(False)
        self.upd_prog_stage = Gtk.Label(label="Menyiapkan pembaruan...", xalign=0, wrap=True)
        self.upd_prog_stage.add_css_class("card-title")
        self.upd_prog_bar = Gtk.ProgressBar()
        self.upd_prog_bar.add_css_class("progress-clean")
        self.upd_prog_box.append(self.upd_prog_stage)
        self.upd_prog_box.append(self.upd_prog_bar)
        self.upd_hero_card.append(self.upd_prog_box)
        root.append(self.upd_hero_card)

        self.upd_loading = ModernLoadingBanner(
            "Memeriksa Pembaruan Realtime dari GitHub...",
            "Mengecek versi terbaru RIF STB Control...",
        )
        root.append(self.upd_loading)

        # 2. CLEAN VISUAL RELEASE HIGHLIGHTS CARD (NO RAW MARKDOWN!)
        notes_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        notes_card.add_css_class("surface-card")
        notes_card.set_vexpand(True)

        dh = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        dh.append(self._make_icon_badge("emblem-ok-symbolic", "ico-sky", small=True))
        self.upd_detail_title = Gtk.Label(label="APA YANG BARU DI VERSI INI", xalign=0)
        self.upd_detail_title.add_css_class("card-kicker")
        self.upd_detail_title.set_hexpand(True)
        dh.append(self.upd_detail_title)

        self.upd_browser_btn = self._make_btn("Buka Halaman Rilis GitHub", "web-browser-symbolic")
        self.upd_browser_btn.connect("clicked", lambda *_: webbrowser.open(self._latest_update_url or "https://github.com/mohnipaki27/rif-stb-control/releases/latest"))
        dh.append(self.upd_browser_btn)
        notes_card.append(dh)

        self.upd_highlights_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        ph_lbl = Gtk.Label(label="Memuat daftar pembaruan terbaru dari GitHub...", xalign=0)
        ph_lbl.add_css_class("card-muted")
        self.upd_highlights_box.append(ph_lbl)
        notes_card.append(self.upd_highlights_box)

        root.append(notes_card)
        scrolled.set_child(root)
        return scrolled

    def _render_update_highlights(self, items: list[tuple[str, str]], fallback_text: str) -> None:
        if not hasattr(self, "upd_highlights_box"):
            return
        ch = self.upd_highlights_box.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            self.upd_highlights_box.remove(ch)
            ch = nxt
        if not items:
            lbl = Gtk.Label(label=fallback_text, xalign=0, wrap=True)
            lbl.add_css_class("card-muted")
            self.upd_highlights_box.append(lbl)
            return
        for title, desc in items:
            card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
            card.add_css_class("release-item")
            dot = Gtk.Label(label="●")
            dot.add_css_class("release-bullet")
            dot.set_valign(Gtk.Align.START)
            dot.set_margin_top(1)
            card.append(dot)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
            col.set_hexpand(True)
            tl = Gtk.Label(label=title, xalign=0, wrap=True)
            tl.add_css_class("release-title")
            dl = Gtk.Label(label=desc, xalign=0, wrap=True)
            dl.add_css_class("release-desc")
            col.append(tl)
            col.append(dl)
            card.append(col)
            self.upd_highlights_box.append(card)

    def _on_install_app_update(self, *_) -> None:
        if self._updating_app or not self._latest_update_result or not self._latest_update_result.has_update:
            return
        res = self._latest_update_result
        self._updating_app = True
        self.upd_install_btn.set_sensitive(False)
        self.upd_check_btn.set_sensitive(False)
        self.upd_prog_box.set_visible(True)
        self.upd_prog_bar.set_fraction(0.05)
        self.upd_prog_stage.set_label(f"Memulai unduhan RIF STB Control v{res.latest_version}...")

        def worker() -> None:
            ok, msg, need_restart = download_and_install_update(
                res,
                on_progress=lambda frac, stage: GLib.idle_add(self._on_update_install_progress, frac, stage),
            )
            GLib.idle_add(self._on_update_install_done, ok, msg, need_restart)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_install_progress(self, frac: float, stage: str) -> None:
        self.upd_prog_bar.set_fraction(max(0.0, min(1.0, frac)))
        self.upd_prog_stage.set_label(stage)

    def _on_update_install_done(self, ok: bool, msg: str, need_restart: bool) -> None:
        self._updating_app = False
        self.upd_check_btn.set_sensitive(True)
        self.upd_prog_stage.set_label(msg)
        self._toast(msg)
        self._log(("OK: " if ok else "ERROR: ") + msg)
        if ok and need_restart:
            self.upd_prog_bar.set_fraction(1.0)
            self.upd_relaunch_btn.set_visible(True)
            self.upd_status_badge.set_label("Siap Buka Ulang")
        else:
            self.upd_install_btn.set_sensitive(bool(self._latest_update_result and self._latest_update_result.has_update))

    def _on_relaunch_app(self, *_) -> None:
        try:
            relaunch_linux_app()
            self.close()
        except Exception as exc:
            self._toast(f"Silakan tutup lalu buka ulang aplikasi secara manual ({exc}).")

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
            title="Remote Layar Scrcpy (Pintar Adaptif)",
            description="Otomatis mendeteksi jalur Relay/Tethering vs Direct/LAN dan chipset STB agar mulus, hemat CPU, dan anti force close.",
        )
        self.preset_keys = ["fast", "relay", "ultra", "balanced", "hd", "custom"]
        self.preset_row = Adw.ComboRow(title="Profil Performa Scrcpy")
        self.preset_row.set_model(
            Gtk.StringList.new(
                [
                    "Pintar Adaptif (Disarankan — otomatis bedakan Relay/Tethering vs Direct/LAN)",
                    "Khusus Relay / Tethering HP (512p / 500K / 12 FPS + Buffer 90ms)",
                    "Ultra Hemat (480p / 400K / 10 FPS — sinyal lemah)",
                    "Seimbang (768p / 1.2–1.5 Mbps / 20–24 FPS)",
                    "Tajam HD (1080p / 4 Mbps / 30 FPS — khusus LAN/Direct cepat)",
                    "Custom (Atur Manual di bawah)",
                ]
            )
        )
        self.preset_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.preset_row)

        self.codec_keys = ["auto", "h264_amlogic", "vp8", "h264_sw", "h264", "h265"]
        self.codec_row = Adw.ComboRow(title="Video Encoder")
        self.codec_row.set_model(
            Gtk.StringList.new(
                [
                    "Otomatis Pintar (Adaptif chipset dan jaringan)",
                    "H.264 — Hardware Amlogic (16x16 ringan CPU + auto-fallback VP8)",
                    "VP8 — Google Software (Paling kompatibel Amlogic S905X)",
                    "H.264 — Google Software (Alternatif cepat non-HW)",
                    "H.264 — Hardware Standar (STB Modern)",
                    "H.265 — HEVC (STB Modern)",
                ]
            )
        )
        self.codec_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.codec_row)

        self.res_keys = ["480", "512", "640", "768", "1080", "0"]
        self.res_row = Adw.ComboRow(title="Resolusi Maksimal (Mode Custom)")
        self.res_row.set_model(Gtk.StringList.new(["480p (Paling ringan)", "512p (16x16 Relay)", "640p (Ringan)", "768p (16x16 HD)", "1080p", "Asli (Original)"]))
        self.res_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.res_row)

        self.bitrate_keys = ["400K", "550K", "1M", "1500K", "2M", "4M", "8M"]
        self.bitrate_row = Adw.ComboRow(title="Bitrate Video (Mode Custom)")
        self.bitrate_row.set_model(Gtk.StringList.new(["400 Kbps (Ultra hemat)", "550 Kbps (Relay)", "1 Mbps", "1.5 Mbps", "2 Mbps", "4 Mbps", "8 Mbps"]))
        self.bitrate_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.bitrate_row)

        self.fps_keys = ["10", "12", "15", "20", "24", "30", "60"]
        self.fps_row = Adw.ComboRow(title="Maksimal FPS (Mode Custom)")
        self.fps_row.set_model(Gtk.StringList.new(["10 FPS (Ultra hemat)", "12 FPS (Relay)", "15 FPS", "20 FPS", "24 FPS", "30 FPS", "60 FPS"]))
        self.fps_row.connect("notify::selected", self._on_settings_changed)
        scrcpy_group.add(self.fps_row)

        self.audio_row = Adw.SwitchRow(
            title="Teruskan Audio TV (Khusus Android 11 ke atas)",
            subtitle="Otomatis dinonaktifkan jika STB terdeteksi Android 9 atau 10",
        )
        self.audio_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.audio_row)

        self.fs_row = Adw.SwitchRow(title="Akses Layar STB Fullscreen")
        self.fs_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.fs_row)

        self.awake_row = Adw.SwitchRow(title="Tetap Nyala (Stay Awake) saat Remote")
        self.awake_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.awake_row)

        self.auto_reconn_row = Adw.SwitchRow(
            title="Auto-Reconnect dan Auto-Fallback saat Putus",
            subtitle="Otomatis menyambung ulang hingga 3x jika sinyal kedip dan pindah ke VP8 aman jika encoder crash",
        )
        self.auto_reconn_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.auto_reconn_row)

        self.amlogic_osd_row = Adw.SwitchRow(
            title="Anti-Blank Live Video Amlogic saat Scrcpy (Sementara)",
            subtitle="Aktifkan mode OSD/ionvideo hanya saat jendela Scrcpy terbuka agar YouTube &amp; IPTV tampil live, lalu otomatis kembali ke Mode Adem (/dev/amvideo) saat ditutup (Root Magisk)",
        )
        self.amlogic_osd_row.connect("notify::active", self._on_settings_changed)
        scrcpy_group.add(self.amlogic_osd_row)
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

        # Billing & TV Banner Defaults
        bill_grp = Adw.PreferencesGroup(
            title="Identitas Tagihan dan Banner Jatuh Tempo TV",
            description="Ditampilkan otomatis di layar TV klien saat STB dikunci dengan mode Banner Jatuh Tempo.",
        )
        self.bill_admin_row = Adw.EntryRow(title="Nama Admin / Usaha")
        self.bill_admin_row.connect("changed", self._on_settings_changed)
        bill_grp.add(self.bill_admin_row)

        self.bill_contact_row = Adw.EntryRow(title="Kontak WA dan Info Pembayaran (Rekening / QRIS)")
        self.bill_contact_row.connect("changed", self._on_settings_changed)
        bill_grp.add(self.bill_contact_row)

        self.bill_title_row = Adw.EntryRow(title="Judul Banner Jatuh Tempo")
        self.bill_title_row.connect("changed", self._on_settings_changed)
        bill_grp.add(self.bill_title_row)

        self.bill_msg_row = Adw.EntryRow(title="Pesan Banner Jatuh Tempo")
        self.bill_msg_row.connect("changed", self._on_settings_changed)
        bill_grp.add(self.bill_msg_row)
        page.add(bill_grp)

        # App Updates
        upd_group = Adw.PreferencesGroup(
            title="Pembaruan RIF STB Control",
            description="Cek rilis terbaru secara ringan dari GitHub Releases (1x saat buka aplikasi).",
        )
        self.chk_upd_row = Adw.SwitchRow(
            title="Cek Update Otomatis Saat Aplikasi Dibuka",
            subtitle="Menampilkan banner pemberitahuan jika versi baru tersedia",
        )
        self.chk_upd_row.connect("notify::active", self._on_settings_changed)
        upd_group.add(self.chk_upd_row)

        upd_now_row = Adw.ActionRow(
            title=f"Versi Terpasang: v{__version__}",
            subtitle="Klik untuk memeriksa versi terbaru di GitHub sekarang",
        )
        b_chk_upd = self._make_btn("Cek Update", "software-update-available-symbolic", primary=True)
        b_chk_upd.set_valign(Gtk.Align.CENTER)
        b_chk_upd.connect("clicked", lambda *_: self._check_for_updates(manual=True))
        upd_now_row.add_suffix(b_chk_upd)
        upd_group.add(upd_now_row)
        page.add(upd_group)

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
        tl.set_ellipsize(3)
        sl = Gtk.Label(label=subtitle, xalign=0)
        sl.add_css_class("tile-sub")
        sl.set_ellipsize(3)
        btn.set_tooltip_text(f"{title} — {subtitle}")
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
            self.res_row.set_selected(self.res_keys.index(self.cfg.scrcpy_max_size) if self.cfg.scrcpy_max_size in self.res_keys else 1)
            self.bitrate_row.set_selected(self.bitrate_keys.index(self.cfg.scrcpy_bitrate) if self.cfg.scrcpy_bitrate in self.bitrate_keys else 1)
            self.fps_row.set_selected(self.fps_keys.index(self.cfg.scrcpy_max_fps) if self.cfg.scrcpy_max_fps in self.fps_keys else 1)
            self.audio_row.set_active(self.cfg.scrcpy_audio)
            self.fs_row.set_active(self.cfg.scrcpy_fullscreen)
            self.awake_row.set_active(self.cfg.scrcpy_stay_awake)
            self.auto_reconn_row.set_active(self.cfg.scrcpy_auto_reconnect)
            self.amlogic_osd_row.set_active(self.cfg.scrcpy_amlogic_osd_video)
            self.term_row.set_selected(self.term_keys.index(self.cfg.terminal_app) if self.cfg.terminal_app in self.term_keys else 0)
            self.root_row.set_active(self.cfg.terminal_root)
            self.bill_admin_row.set_text(self.cfg.billing_admin_name)
            self.bill_contact_row.set_text(self.cfg.billing_admin_contact)
            self.bill_title_row.set_text(self.cfg.billing_banner_title)
            self.bill_msg_row.set_text(self.cfg.billing_banner_message)
            self.chk_upd_row.set_active(self.cfg.check_updates_on_start)
            self._sync_scrcpy_custom_rows()
            self._update_mode_labels()
        finally:
            self._loading_cfg = False

    def _check_for_updates(self, manual: bool = False, force: bool = False) -> None:
        if self._checking_update:
            return
        self._checking_update = True
        if manual:
            self._toast("Memeriksa versi terbaru di GitHub...")
        if hasattr(self, "upd_loading") and (manual or self._current_page_key == "updates"):
            self.upd_loading.set_loading(True)

        def worker() -> None:
            try:
                res = check_app_update(__version__, force=(manual or force))
            except Exception as exc:
                res = UpdateCheckResult(current_version=__version__, error=str(exc))
            GLib.idle_add(self._on_update_checked, res, manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_checked(self, res: UpdateCheckResult, manual: bool) -> None:
        self._checking_update = False
        self._latest_update_result = res
        if hasattr(self, "upd_loading"):
            self.upd_loading.set_loading(False)
        if res.release_url:
            self._latest_update_url = res.release_url

        if hasattr(self, "upd_status_badge"):
            for cls in ("badge-online", "badge-offline", "badge-amber", "badge-checking", "badge-neutral"):
                self.upd_status_badge.remove_css_class(cls)
            for cls in ("update-hero-latest", "update-hero-avail"):
                self.upd_hero_card.remove_css_class(cls)

            if res.has_update:
                self.upd_hero_card.add_css_class("update-hero-avail")
                self.upd_status_badge.set_label(f"Versi Baru Tersedia • v{res.latest_version}")
                self.upd_status_badge.add_css_class("badge-amber")
                self.upd_sub_lbl.set_label(
                    f"RIF STB Control v{res.latest_version} sudah siap dipasang! Klik 'Pasang Update Otomatis' untuk memperbarui langsung."
                )
                self.upd_meta_lat.set_label(f"v{res.latest_version} (Baru!)")
                self.upd_meta_date.set_label(f"{res.published_at or 'Terbaru'} • SHA-256 Verified")
                self.upd_detail_title.set_label(f"APA YANG BARU DI v{res.latest_version}")
                self.upd_install_btn.set_visible(True)
                self.upd_install_btn.set_sensitive(True)
                self._render_update_highlights(parse_release_highlights(res.changelog), f"Rilis baru v{res.latest_version} tersedia.")
            elif res.checked:
                self.upd_hero_card.add_css_class("update-hero-latest")
                self.upd_status_badge.set_label("Sudah Versi Terbaru")
                self.upd_status_badge.add_css_class("badge-online")
                self.upd_sub_lbl.set_label(
                    f"Mantap! Aplikasi kamu sudah berada di versi paling baru (v{__version__}). Cek otomatis berjalan di latar belakang."
                )
                self.upd_meta_lat.set_label(f"v{res.latest_version or __version__} (Latest)")
                self.upd_meta_date.set_label(f"{res.published_at or 'Terbaru'} • SHA-256 Verified")
                self.upd_detail_title.set_label(f"FITUR & PERUBAHAN DI v{res.latest_version or __version__}")
                self.upd_install_btn.set_visible(False)
                self._render_update_highlights(parse_release_highlights(res.changelog), "Kamu sudah memakai versi terbaru RIF STB Control.")
            else:
                self.upd_hero_card.add_css_class("update-hero-latest")
                self.upd_status_badge.set_label("Offline / Gagal Cek")
                self.upd_status_badge.add_css_class("badge-offline")
                self.upd_sub_lbl.set_label(f"Tidak dapat menghubungi GitHub Releases ({res.error or 'periksa internet'}).")
                self.upd_meta_lat.set_label("Tidak terjangkau")
                self.upd_install_btn.set_visible(False)

        if hasattr(self, "sidebar_update_badge"):
            self.sidebar_update_badge.set_visible(bool(res.has_update))
        if hasattr(self, "header_update_btn"):
            if res.has_update:
                self.header_update_lbl.set_label(f"Versi Baru Tersedia (v{res.latest_version})")
                self.header_update_btn.set_visible(True)
            else:
                self.header_update_btn.set_visible(False)

        if res.has_update and manual:
            self._toast(f"Versi baru v{res.latest_version} tersedia! Klik 'Pasang Update Otomatis'.")
        elif manual:
            if res.checked:
                self._toast(f"RIF STB Control v{__version__} sudah versi terbaru (Latest)!")
            else:
                self._toast("Gagal mengecek update (cek koneksi internet).")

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
        prev_osd = self.cfg.scrcpy_amlogic_osd_video
        self.cfg.scrcpy_auto_reconnect = self.auto_reconn_row.get_active()
        self.cfg.scrcpy_amlogic_osd_video = self.amlogic_osd_row.get_active()
        self.cfg.terminal_app = self.term_keys[self.term_row.get_selected()]
        self.cfg.terminal_root = self.root_row.get_active()
        self.cfg.billing_admin_name = self.bill_admin_row.get_text().strip() or "Admin Layanan STB"
        self.cfg.billing_admin_contact = self.bill_contact_row.get_text().strip()
        self.cfg.billing_banner_title = self.bill_title_row.get_text().strip() or "LAYANAN STB DITANGGUHKAN"
        self.cfg.billing_banner_message = self.bill_msg_row.get_text().strip() or self.cfg.billing_banner_message
        self.cfg.check_updates_on_start = self.chk_upd_row.get_active()
        self.cfg.save()
        self._sync_scrcpy_custom_rows()
        self._update_mode_labels()
        if prev_auto != self.cfg.auto_refresh or prev_int != self.cfg.refresh_interval:
            self._schedule_auto_refresh()
        if prev_osd != self.cfg.scrcpy_amlogic_osd_video and self.status.connected and self.status.is_amlogic and self.status.is_rooted:
            serial = self._active_serial()
            want_osd = self.cfg.scrcpy_amlogic_osd_video
            # Only apply immediately when turning OFF (restore cool mode right away) or when Scrcpy is currently active
            if serial and (not want_osd or self._has_active_scrcpy()):
                self._run_bg(
                    lambda: set_amlogic_osd_video_mode(serial, want_osd),
                    "Mengembalikan Mode Adem Amlogic (/dev/amvideo)..." if not want_osd else "Mengaktifkan Mode Live Video Amlogic...",
                    on_done=lambda ok, _: self._schedule_deferred_refresh(700) if ok else None,
                )

    def _update_mode_labels(self) -> None:
        plan = resolve_scrcpy_plan(self.cfg, self.status)
        freq = f"{self.status.cpu_freq_mhz} MHz ({self.status.cpu_gov})" if self.status.cpu_freq_mhz else "—"
        audio_s = "Audio ON" if (self.cfg.scrcpy_audio and self.status.sdk_int >= 30) else "No Audio"
        self.cpu_freq_lbl.set_label(f"CPU: {freq}  •  Scrcpy: {plan.summary_short()} ({audio_s})")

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
        # Pause background probes while Scrcpy (main or per-app), recording, or Wallpaper streaming is active
        rec_active = bool(self._record_proc and self._record_proc.poll() is None)
        if self._has_active_scrcpy() or rec_active or self._scrcpy_launching or self._wp_active_fetches > 0:
            return True
        # Pause active STB polling when viewing non-monitoring pages (0% unnecessary STB wakeups)
        cur_page = self.page_stack.get_visible_child_name() if hasattr(self, "page_stack") else "dashboard"
        if cur_page in ("fleet", "billing", "provision", "updates", "settings"):
            return True
        # Extra power-saving backoff when STB is Asleep/Offline: probe every 3rd tick (~60s)
        if not self.status.connected or not self.status.screen_awake:
            ticks = getattr(self, "_sleep_skip_ticks", 0) + 1
            if ticks < 3:
                self._sleep_skip_ticks = ticks
                return True
            self._sleep_skip_ticks = 0
        else:
            self._sleep_skip_ticks = 0
        self.refresh_status(manual=False)
        return True

    def _schedule_deferred_refresh(self, delay_ms: int = 1200) -> None:
        """Debounced single-shot refresh helper (always returns False so GLib never loops)."""
        prev_id = getattr(self, "_deferred_refresh_id", None)
        if prev_id is not None:
            try:
                GLib.source_remove(prev_id)
            except Exception:
                pass
            self._deferred_refresh_id = None

        def _fire() -> bool:
            self._deferred_refresh_id = None
            self.refresh_status(manual=False)
            return False

        self._deferred_refresh_id = GLib.timeout_add(delay_ms, _fire)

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
        # Keep controls interactive during silent 20s refresh if already connected
        if manual or not self.status.connected:
            self._set_status_state("checking", "Memeriksa...")

        prev_st = self.status
        is_light = not manual and prev_st.connected and prev_st.device_id == dev.id

        def worker() -> None:
            try:
                st = probe_device(dev, prev_status=prev_st if is_light else None, lightweight=is_light)
            except Exception as exc:
                st = StbStatus(device_id=dev.id, connected=False, error=str(exc))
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
            meta_changed = (
                dev.last_model != st.model
                or dev.last_android != st.android_ver
                or dev.last_sdk != st.sdk_int
                or dev.last_abi != st.abi
                or dev.last_rooted != st.is_rooted
            )
            if meta_changed:
                dev.last_model = st.model
                dev.last_android = st.android_ver
                dev.last_sdk = st.sdk_int
                dev.last_abi = st.abi
                dev.last_rooted = st.is_rooted
                self.fleet.save()

            is_asleep = not st.screen_awake
            is_lockscr = st.screen_state == "LOCKSCREEN"
            if is_asleep:
                self._set_status_state("sleep", "Tersambung • Mode Sleep")
            elif is_lockscr:
                self._set_status_state("sleep", "Tersambung • Lockscreen")
            else:
                self._set_status_state("online", "Tersambung • Layar Nyala")
            root_tag = "Root Magisk" if st.is_rooted else "Non-Root"
            scr_tag = "Sleep / Standby" if is_asleep else ("Lockscreen" if is_lockscr else "Layar Nyala")
            self.hero_subtitle.set_label(f"{st.model} • {st.android_ver} (SDK {st.sdk_int}) • {st.abi} • {root_tag} • {scr_tag}")
            self.chip_ip.set_label(st.serial)
            self.chip_route.set_label(st.via_label)
            ping_str = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else "—"
            self.chip_ping.set_label(f"Ping {ping_str}")
            up_lbl = f"⏱ Uptime {st.uptime_str}"
            if st.boot_since_str:
                up_lbl += f"  •  {st.boot_since_str}"
            self.chip_uptime.set_label(up_lbl)
            self.chip_uptime.set_tooltip_text(
                f"STB telah aktif selama {st.uptime_str} ({st.boot_since_str or 'sejak boot terakhir'})"
            )
            self._sync_tailscale_relay_label()

            self.side_ip_lbl.set_label(f"{dev.name} • {st.active_ip}")
            self.side_meta_lbl.set_label(f"{scr_tag} • Ping {ping_str}")

            # Update Animated Active App Icon (real cached icon or monogram + lazy background fetch)
            fg_pkg = st.foreground_pkg or ""
            fg_name = st.foreground_name or "Home / Launcher"
            mono_fg, tone_fg = app_monogram_info(fg_name, is_system="launcher" in fg_pkg.lower())
            tone_hex = {
                "sky": "#0284c7", "emerald": "#059669", "amber": "#d97706",
                "coral": "#e11d48", "teal": "#0d9488", "blue": "#2563eb",
            }.get(tone_fg, "#2563eb")
            cached_fg = get_cached_app_icon(fg_pkg) if fg_pkg else None
            self.now_app_icon.set_app(mono_fg, tone_hex, str(cached_fg) if cached_fg else "")
            if is_asleep or is_lockscr:
                self.now_app_icon.set_mode("sleep")
            elif st.foreground_is_video:
                self.now_app_icon.set_mode("video")
            else:
                self.now_app_icon.set_mode("ui")
            if fg_pkg and not cached_fg:
                self._lazy_fetch_dashboard_icon(st.serial, fg_pkg, is_active=True)

            # Update Home / Wake button label dynamically
            hb_home = self.btn_home_now.get_child()
            if hb_home is not None:
                lbl_c = hb_home.get_last_child()
                if isinstance(lbl_c, Gtk.Label):
                    lbl_c.set_label("Bangunkan TV" if is_asleep else "Ke Home TV")

            for sc_cls in ("now-showcase-ui", "now-showcase-video", "now-showcase-offline"):
                self.now_showcase.remove_css_class(sc_cls)
            for c in ("ico-sky", "ico-emerald", "ico-amber", "ico-coral"):
                self.now_icon_badge.remove_css_class(c)
            for c in ("badge-online", "badge-amber", "badge-offline", "badge-neutral"):
                self.now_mode_badge.remove_css_class(c)

            self.now_fix_video_btn.set_visible(False)
            if is_asleep:
                self.now_app_lbl.set_label("Layar TV Sedang Sleep / Standby")
                self.now_pkg_lbl.set_label(f"Status Power: {st.wakefulness} • App terakhir: {st.foreground_name or 'Launcher'}")
                self.btn_stop_now.set_sensitive(False)
                self.live_bars.set_mode("idle")
                self.now_showcase.add_css_class("now-showcase-video")
                self.now_icon_badge.add_css_class("ico-amber")
                self.now_mode_badge.set_label("Sleep / Lampu Merah")
                self.now_mode_badge.add_css_class("badge-amber")
                self.now_hint_lbl.set_label(
                    "STB online (Tailscale aktif), tetapi layar TV sedang tidur/standby (lampu merah). Klik 'Bangunkan TV' jika ingin menyalakan layar."
                )
                self.now_hint_box.set_visible(True)
            elif is_lockscr:
                self.now_app_lbl.set_label("Layar TV di Lockscreen")
                self.now_pkg_lbl.set_label(f"Keyguard aktif • App latar: {st.foreground_name or 'Launcher'}")
                self.btn_stop_now.set_sensitive(False)
                self.live_bars.set_mode("idle")
                self.now_showcase.add_css_class("now-showcase-video")
                self.now_icon_badge.add_css_class("ico-amber")
                self.now_mode_badge.set_label("Lockscreen")
                self.now_mode_badge.add_css_class("badge-amber")
                self.now_hint_lbl.set_label("STB berada di layar kunci (Lockscreen). Klik 'Ke Home TV' atau tekan OK di Remote untuk membuka.")
                self.now_hint_box.set_visible(True)
            elif st.foreground_is_video or st.amlogic_video_inuse:
                self.now_app_lbl.set_label(st.foreground_name or "Home / Launcher")
                act = f" ({st.foreground_activity})" if st.foreground_activity else ""
                self.now_pkg_lbl.set_label(f"{st.foreground_pkg or '—'}{act}")
                self.btn_stop_now.set_sensitive(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())
                self.live_bars.set_mode("video")
                if st.is_amlogic and st.amlogic_osd_video_mode is True and not st.amlogic_video_inuse:
                    self.now_showcase.add_css_class("now-showcase-ui")
                    self.now_icon_badge.add_css_class("ico-emerald")
                    self.now_mode_badge.set_label("Live Video • OSD")
                    self.now_mode_badge.add_css_class("badge-online")
                    if st.is_rooted and not self._has_active_scrcpy():
                        self.now_hint_lbl.set_label(
                            "Mode OSD (ionvideo) aktif — menambah beban GPU/suhu STB saat tidak memakai Scrcpy. Klik 'Mode Adem' agar STB lebih dingin."
                        )
                        self.now_fix_video_btn.set_label("Mode Adem")
                        self.now_fix_video_btn.set_visible(True)
                        self.now_hint_box.set_visible(True)
                    else:
                        self.now_hint_box.set_visible(False)
                else:
                    if st.is_amlogic and st.is_rooted and st.amlogic_osd_video_mode is True:
                        self.now_showcase.add_css_class("now-showcase-video")
                        self.now_icon_badge.add_css_class("ico-amber")
                        self.now_mode_badge.set_label("Mode OSD • Hangat")
                        self.now_mode_badge.add_css_class("badge-amber")
                        self.now_hint_lbl.set_label(
                            "Mode OSD (ionvideo) masih aktif di STB. Klik 'Mode Adem' agar kembali ke jalur hardware dingin (/dev/amvideo)."
                        )
                        self.now_fix_video_btn.set_label("Mode Adem")
                        self.now_fix_video_btn.set_visible(True)
                        self.now_hint_box.set_visible(True)
                    else:
                        self.now_showcase.add_css_class("now-showcase-ui")
                        self.now_icon_badge.add_css_class("ico-emerald")
                        self.now_mode_badge.set_label("Video Hardware • Adem")
                        self.now_mode_badge.add_css_class("badge-online")
                        self.now_fix_video_btn.set_visible(False)
                        self.now_hint_box.set_visible(False)
            else:
                self.now_app_lbl.set_label(st.foreground_name or "Home / Launcher")
                act = f" ({st.foreground_activity})" if st.foreground_activity else ""
                self.now_pkg_lbl.set_label(f"{st.foreground_pkg or '—'}{act}")
                self.btn_stop_now.set_sensitive(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())
                self.live_bars.set_mode("ui")
                self.now_showcase.add_css_class("now-showcase-ui")
                self.now_icon_badge.add_css_class("ico-emerald")
                self.now_mode_badge.set_label("Layar Nyala • UI Aktif")
                self.now_mode_badge.add_css_class("badge-online")
                self.now_hint_box.set_visible(False)

            # Auto-restore cool Amlogic hardware plane (/dev/amvideo) if OSD mode was left ON while Scrcpy is closed
            osd_boot_key = f"cool:{st.serial}|{st.boot_since_str}"
            if (
                st.is_amlogic
                and st.is_rooted
                and not self.cfg.scrcpy_amlogic_osd_video
                and st.amlogic_osd_video_mode is True
                and not self._has_active_scrcpy()
                and st.serial
                and osd_boot_key not in self._amlogic_auto_osd_applied
            ):
                self._amlogic_auto_osd_applied.add(osd_boot_key)
                target_ser = st.serial

                def _auto_cool_osd() -> None:
                    ok_cool, _ = set_amlogic_osd_video_mode(target_ser, False)
                    if ok_cool:
                        GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", False)
                        GLib.idle_add(self._log, "Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis agar suhu STB stabil.")
                        GLib.idle_add(self._schedule_deferred_refresh, 600)

                threading.Thread(target=_auto_cool_osd, daemon=True).start()

            ch = self.recent_apps_flow.get_first_child()
            while ch is not None:
                nxt = ch.get_next_sibling()
                self.recent_apps_flow.remove(ch)
                ch = nxt
            if st.recent_apps:
                self._recent_icon_slots: dict[str, Gtk.Box] = {}
                for pkg in st.recent_apps:
                    fname, _ = friendly_app_info(pkg)
                    chip = Gtk.Button()
                    chip.add_css_class("recent-chip")
                    chip.set_hexpand(False)
                    chip.set_valign(Gtk.Align.CENTER)
                    chip.set_tooltip_text(f"Buka {fname} ({pkg})")
                    cbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
                    cbox.set_hexpand(False)
                    islot = self._make_mini_app_icon(pkg, fname)
                    self._recent_icon_slots[pkg] = islot
                    cbox.append(islot)
                    rlbl = Gtk.Label(label=fname)
                    rlbl.set_ellipsize(Pango.EllipsizeMode.END)
                    rlbl.set_max_width_chars(16)
                    cbox.append(rlbl)
                    chip.set_child(cbox)
                    chip.connect("clicked", lambda _, p=pkg: self._run_bg(lambda: launch_app(st.serial, p)))
                    self.recent_apps_flow.append(chip)
                    if not get_cached_app_icon(pkg):
                        self._lazy_fetch_dashboard_icon(st.serial, pkg, is_active=False)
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
            self._render_billing_page()

            sig = (dev.id, True, st.screen_state, st.foreground_pkg)
            if manual or getattr(self, "_last_logged_sig", None) != sig:
                self._last_logged_sig = sig
                scr_note = "Mode Sleep / Standby" if is_asleep else (f"Lockscreen ({st.foreground_name})" if is_lockscr else st.foreground_name)
                self._log(f"Tersambung ke {dev.name} ({st.serial}, {st.via_label}, {ping_str}) — Layar: {scr_note}")
            if manual:
                self._toast(f"{dev.name} tersambung ({ping_str})")
        else:
            self._set_status_state("offline", "Terputus")
            self.offline_banner_title.set_label(f"{dev.name} Sedang Mati / Offline")
            self.offline_banner_sub.set_label(
                f"{st.error or 'STB tidak merespons.'} Semua tombol kontrol di Dashboard dinonaktifkan sementara."
            )
            self.live_bars.set_mode("offline")
            if hasattr(self, "now_app_icon"):
                self.now_app_icon.set_mode("offline")
                self.now_app_icon.set_app("TV", "#475569", "")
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
            self._render_billing_page()
            sig_off = (dev.id, False, "OFFLINE", st.error)
            if manual or getattr(self, "_last_logged_sig", None) != sig_off:
                self._last_logged_sig = sig_off
                self._log(f"{dev.name} offline: {st.error}")
            if manual:
                self._toast(f"{dev.name} tidak tersambung")

    def _set_status_state(self, state: str, label: str) -> None:
        self.status_badge.set_label(label)
        self.side_status_txt.set_label(label)
        wave_state = "online" if state == "sleep" else state
        self.hero_wave.set_state(wave_state)
        for cls in ("badge-online", "badge-offline", "badge-checking", "badge-amber"):
            self.status_badge.remove_css_class(cls)
        self.status_badge.add_css_class("badge-amber" if state == "sleep" else f"badge-{state}")
        for cls in ("dot-online", "dot-offline", "dot-checking"):
            self.side_dot.remove_css_class(cls)
        self.side_dot.add_css_class("dot-checking" if state == "sleep" else f"dot-{state}")

        # Sidebar Control Section live pill (Siap / Sleep / Offline / Cek...) & per-item dots
        for cls in ("nav-pill-ready", "nav-pill-offline", "nav-pill-checking"):
            self.sidebar_ctrl_pill.remove_css_class(cls)
        if state == "online":
            self.sidebar_ctrl_pill.set_label("● Siap")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-ready")
        elif state == "sleep":
            self.sidebar_ctrl_pill.set_label("● Sleep")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-checking")
        elif state == "checking":
            self.sidebar_ctrl_pill.set_label("● Cek...")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-checking")
        else:
            self.sidebar_ctrl_pill.set_label("● Offline")
            self.sidebar_ctrl_pill.add_css_class("nav-pill-offline")

        dot_state = "checking" if state == "sleep" else state
        for k, dot in self._ctrl_nav_dots.items():
            for cls in ("nav-dot-online", "nav-dot-offline", "nav-dot-checking"):
                dot.remove_css_class(cls)
            dot.add_css_class(f"nav-dot-{dot_state}")
            btn = self._nav_buttons.get(k)
            if btn:
                if state == "offline":
                    btn.add_css_class("nav-btn-offline")
                else:
                    btn.remove_css_class("nav-btn-offline")

        # Hero offline highlight + Offline banner + Disable/Enable Dashboard control buttons
        is_online = state in ("online", "sleep")
        if hasattr(self, "hero_shell"):
            if state == "offline":
                self.hero_shell.add_css_class("hero-shell-offline")
            else:
                self.hero_shell.remove_css_class("hero-shell-offline")
        if hasattr(self, "offline_banner"):
            self.offline_banner.set_visible(state == "offline")
        for w in self._dash_ctrl_widgets:
            if w is self.scrcpy_btn:
                if self._scrcpy_launching:
                    w.set_sensitive(False)
                else:
                    w.set_sensitive(is_online or bool(self._scrcpy_proc and self._scrcpy_proc.poll() is None))
            else:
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
                self._inspect_and_queue_apks(serial, paths)

        dialog.open_multiple(self, None, on_sel)

    def _inspect_and_queue_apks(self, serial: str, paths: list[str]) -> None:
        self._switch_page("apk")
        self._apk_queue_paths = list(paths)

        def worker() -> None:
            apps = self._installed_apps or list_installed_apps(serial)
            if apps and not self._installed_apps:
                self._installed_apps = apps
            cmps = [compare_apk_with_installed(inspect_apk_file(p), apps) for p in paths]
            GLib.idle_add(self._render_apk_queue, cmps)

        self._toast(f"Menganalisis Package ID & versi {len(paths)} APK...")
        threading.Thread(target=worker, daemon=True).start()

    def _render_apk_queue(self, cmps: list[ApkComparison]) -> None:
        ch = self.apk_queue_list.get_first_child()
        while ch is not None:
            nxt = ch.get_next_sibling()
            self.apk_queue_list.remove(ch)
            ch = nxt
        for c in cmps:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("list-row-pad")
            badge = Gtk.Label(label=c.badge_text)
            b_cls = (
                "apk-cmp-update" if c.kind == "update"
                else ("apk-cmp-same" if c.kind == "same"
                else ("apk-cmp-new" if c.kind == "new" else "apk-cmp-warn"))
            )
            badge.add_css_class(b_cls)
            badge.set_valign(Gtk.Align.CENTER)
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.set_hexpand(True)
            t1 = Gtk.Label(label=f"{c.apk.filename}  ({c.apk.size_text})", xalign=0)
            t1.add_css_class("card-title")
            t1.set_ellipsize(3)
            t2 = Gtk.Label(label=c.detail_text, xalign=0, wrap=True)
            t2.add_css_class("card-muted")
            col.append(t1)
            col.append(t2)
            row.append(col)
            row.append(badge)
            self.apk_queue_list.append(row)
        self.apk_queue_card.set_visible(bool(cmps))
        self.apk_go_btn.set_label(f"Pasang {len(cmps)} APK Sekarang")

    def _clear_apk_queue(self, *_) -> None:
        self._apk_queue_paths = []
        self.apk_queue_card.set_visible(False)

    def _confirm_run_apk_queue(self, *_) -> None:
        serial = self._require_connected()
        if not serial or not self._apk_queue_paths:
            return
        paths = list(self._apk_queue_paths)
        self._apk_queue_paths = []
        self.apk_queue_card.set_visible(False)
        self._start_apk_batch(serial, paths)

    def _on_upload_apk_for_row(self, serial: str, app: InstalledApp) -> None:
        dialog = Gtk.FileDialog(title=f"Pilih File APK untuk Update {app.name} ({app.package})")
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
            meta = inspect_apk_file(apk_path)
            cmp = compare_apk_with_installed(meta, self._installed_apps, expected_pkg=app.package)
            heading = (
                f"PERINGATAN: Package ID Berbeda!"
                if cmp.kind == "mismatch"
                else f"Verifikasi APK — {app.name}"
            )
            body = (
                f"Status      : {cmp.badge_text}\n"
                f"File APK    : {meta.filename} ({meta.size_text})\n"
                f"Package APK : {meta.package_id or 'Tidak terbaca'}\n"
                f"Versi APK   : v{meta.version_name or '?'} (code {meta.version_code or '?'})\n"
                f"Terpasang   : {app.package} (v{app.version or '?'})\n\n"
                f"{cmp.detail_text}"
            )
            ad = Adw.AlertDialog(heading=heading, body=body)
            ad.add_response("cancel", "Batal")
            act_lbl = "Tetap Install (App Terpisah)" if cmp.kind == "mismatch" else "Install / Update Sekarang"
            ad.add_response("go", act_lbl)
            ad.set_response_appearance(
                "go", Adw.ResponseAppearance.DESTRUCTIVE if cmp.is_warning else Adw.ResponseAppearance.SUGGESTED
            )

            def on_c(d: Adw.AlertDialog, r: Gio.AsyncResult) -> None:
                if d.choose_finish(r) == "go":
                    self._start_apk_batch(serial, [apk_path])

            ad.choose(self, None, on_c)

        dialog.open(self, None, on_sel)

    def _sync_tailscale_relay_label(self) -> None:
        """Keeps sidebar Tailscale relay indicator 100% synced with active STB route & PC DERP."""
        info = self._ts_account_info
        if not info or not info.connected:
            return
        ver_s = f" • v{info.version}" if info.version else ""
        via = (self.status.via_label or "") if self.status.connected else ""
        m_rel = re.search(r"Relay\s*\(([^)]+)\)", via, re.I)
        if m_rel:
            stb_rel = m_rel.group(1).strip().upper()
            self.ts_relay_val.set_label(f"{stb_rel}{ver_s}")
            self.ts_relay_val.set_tooltip_text(
                f"Jalur aktif ke STB: Relay {stb_rel}\nServer wilayah PC ini: {info.relay or '-'}"
            )
        elif "direct" in via.lower():
            self.ts_relay_val.set_label(f"Direct{ver_s}")
            self.ts_relay_val.set_tooltip_text(
                f"Jalur aktif ke STB: Direct P2P ({via})\nServer wilayah PC ini: {info.relay or '-'}"
            )
        else:
            self.ts_relay_val.set_label(f"{info.relay or '-'}{ver_s}")
            self.ts_relay_val.set_tooltip_text(f"Server wilayah PC ini: {info.relay or '-'}")

    def _make_mini_app_icon(self, pkg: str, label: str) -> Gtk.Box:
        slot = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        slot.set_size_request(18, 18)
        slot.set_hexpand(False)
        slot.set_vexpand(False)
        slot.set_halign(Gtk.Align.START)
        slot.set_valign(Gtk.Align.CENTER)
        slot.set_overflow(Gtk.Overflow.HIDDEN)
        cached = get_cached_app_icon(pkg)
        if cached:
            try:
                img = Gtk.Image.new_from_file(str(cached))
                img.set_pixel_size(18)
                slot.append(img)
                return slot
            except Exception:
                pass
        mono, tone = app_monogram_info(label, is_system=False)
        slot.add_css_class("mini-app-badge")
        slot.add_css_class(f"ico-{tone}")
        ml = Gtk.Label(label=mono[:1])
        ml.set_size_request(18, 18)
        ml.set_halign(Gtk.Align.CENTER)
        ml.set_valign(Gtk.Align.CENTER)
        ml.set_hexpand(False)
        slot.append(ml)
        return slot

    def _lazy_fetch_dashboard_icon(self, serial: str, pkg: str, is_active: bool = False) -> None:
        if not serial or not pkg:
            return
        if not hasattr(self, "_dash_icon_fetching"):
            self._dash_icon_fetching: set[str] = set()
        if pkg in self._dash_icon_fetching:
            return
        self._dash_icon_fetching.add(pkg)

        def worker() -> None:
            try:
                p = fetch_app_icon(serial, pkg)
                if p:
                    GLib.idle_add(self._on_dashboard_icon_ready, pkg, str(p), is_active)
            finally:
                self._dash_icon_fetching.discard(pkg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dashboard_icon_ready(self, pkg: str, img_path: str, is_active: bool) -> None:
        if is_active and self.status.foreground_pkg == pkg and hasattr(self, "now_app_icon"):
            mono, tone = app_monogram_info(self.status.foreground_name or pkg, False)
            self.now_app_icon.set_app(mono, "#2563eb", img_path)
        slot = getattr(self, "_recent_icon_slots", {}).get(pkg)
        if slot is not None:
            try:
                ch = slot.get_first_child()
                while ch is not None:
                    nxt = ch.get_next_sibling()
                    slot.remove(ch)
                    ch = nxt
                for cls in ("mini-app-badge", "icon-badge-sm", "ico-sky", "ico-emerald", "ico-amber", "ico-coral", "ico-teal", "ico-blue"):
                    slot.remove_css_class(cls)
                img = Gtk.Image.new_from_file(img_path)
                img.set_pixel_size(18)
                slot.append(img)
            except Exception:
                pass

    def _on_pick_lock_image(self, *_) -> None:
        fd = Gtk.FileDialog(title="Pilih Gambar / Foto untuk Banner Kunci STB")
        flt = Gtk.FileFilter()
        flt.set_name("Gambar (*.png, *.jpg, *.jpeg, *.webp)")
        for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
            flt.add_pattern(pat)
        fl = Gio.ListStore.new(Gtk.FileFilter)
        fl.append(flt)
        fd.set_filters(fl)

        def on_f(d: Gtk.FileDialog, r: Gio.AsyncResult) -> None:
            try:
                f = d.open_finish(r)
            except Exception:
                return
            if f and f.get_path():
                self._lock_image_path = f.get_path()
                self.lock_img_lbl.set_label(f"Terpilih: {Path(self._lock_image_path).name}")
                self.lock_img_clr_btn.set_visible(True)

        fd.open(self, None, on_f)

    def _on_clear_lock_image(self, *_) -> None:
        self._lock_image_path = ""
        self.lock_img_lbl.set_label("Mengikuti foto QRIS template (atau tanpa gambar)")
        self.lock_img_clr_btn.set_visible(False)

    def _open_quick_message_dialog(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dev = self._active_device()
        dev_name = dev.name if dev else serial
        win = Adw.Window(
            transient_for=self,
            modal=True,
            title=f"Kirim Pesan ke Layar TV — {dev_name}",
            default_width=560,
            default_height=470,
        )
        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        b_cancel = Gtk.Button(label="Batal")
        b_cancel.connect("clicked", lambda *_: win.close())
        hb.pack_start(b_cancel)
        b_send = self._make_btn("Kirim ke TV", "mail-send-symbolic", emerald=True)
        hb.pack_end(b_send)
        tv.add_top_bar(hb)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(18)
        box.set_margin_end(18)

        k1 = Gtk.Label(label="PRESET CEPAT", xalign=0)
        k1.add_css_class("kv-key")
        box.append(k1)

        e_title = Gtk.Entry(text="PEMBERITAHUAN ADMIN STB")
        e_msg = Gtk.Entry(text="Maaf, izin kontrol STB-nya sebentar untuk pengecekan / pembaruan.")

        p_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        for lbl_p, t_p, m_p in [
            ("Izin Kontrol", "IZIN KONTROL STB", "Maaf, izin kontrol STB-nya sebentar untuk pengecekan / perawatan."),
            ("Update App", "PEMBARUAN APLIKASI", "Mohon tunggu sebentar, aplikasi sedang diperbarui otomatis oleh admin."),
            ("Info Tagihan", "PENGINGAT TAGIHAN", "Masa sewa STB akan segera berakhir. Mohon konfirmasi ke admin."),
        ]:
            pb = Gtk.Button(label=lbl_p)
            pb.add_css_class("recent-chip")
            pb.connect("clicked", lambda _, tp=t_p, mp=m_p: (e_title.set_text(tp), e_msg.set_text(mp)))
            p_row.append(pb)
        box.append(p_row)

        kt = Gtk.Label(label="Judul Pesan di TV:", xalign=0)
        kt.add_css_class("kv-key")
        box.append(kt)
        box.append(e_title)

        km = Gtk.Label(label="Isi Pesan di Layar TV:", xalign=0)
        km.add_css_class("kv-key")
        box.append(km)
        box.append(e_msg)

        kd = Gtk.Label(label="Durasi Tampil (otomatis hilang sendiri setelah waktu habis):", xalign=0)
        kd.add_css_class("kv-key")
        box.append(kd)

        dur_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        dur_spin = Gtk.SpinButton.new_with_range(0, 120, 5)
        dur_spin.set_value(30)
        unit_dd = Gtk.DropDown.new_from_strings(["Detik", "Menit", "Tetap (tutup manual)"])
        unit_dd.set_selected(0)
        dur_row.append(dur_spin)
        dur_row.append(unit_dd)
        for lbl_d, v_d, u_d in [("15 dtk", 15, 0), ("30 dtk", 30, 0), ("1 mnt", 1, 1), ("3 mnt", 3, 1)]:
            db = Gtk.Button(label=lbl_d)
            db.add_css_class("recent-chip")
            db.connect("clicked", lambda _, vd=v_d, ud=u_d: (dur_spin.set_value(vd), unit_dd.set_selected(ud)))
            dur_row.append(db)
        box.append(dur_row)

        img_state = {"path": ""}
        ki = Gtk.Label(label="Upload Foto / Gambar (Opsional — tampil besar di TV):", xalign=0)
        ki.add_css_class("kv-key")
        box.append(ki)
        i_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        i_lbl = Gtk.Label(label="Tanpa foto lampiran", xalign=0)
        i_lbl.add_css_class("card-muted")
        i_lbl.set_hexpand(True)
        i_lbl.set_ellipsize(3)
        b_pi = self._make_btn("Upload Foto", "insert-image-symbolic", primary=True)
        b_ci = Gtk.Button(label="Hapus")
        b_ci.add_css_class("btn-secondary")
        b_ci.set_visible(False)

        def pick_img(*_) -> None:
            fd = Gtk.FileDialog(title="Pilih Foto untuk Ditampilkan di Layar TV")
            flt = Gtk.FileFilter()
            flt.set_name("Gambar (*.png, *.jpg, *.jpeg, *.webp)")
            for pat in ("*.png", "*.jpg", "*.jpeg", "*.webp"):
                flt.add_pattern(pat)
            fl = Gio.ListStore.new(Gtk.FileFilter)
            fl.append(flt)
            fd.set_filters(fl)

            def on_f(d: Gtk.FileDialog, r: Gio.AsyncResult) -> None:
                try:
                    f = d.open_finish(r)
                except Exception:
                    return
                if f and f.get_path():
                    img_state["path"] = f.get_path()
                    i_lbl.set_label(Path(img_state["path"]).name)
                    b_ci.set_visible(True)

            fd.open(win, None, on_f)

        b_pi.connect("clicked", pick_img)
        b_ci.connect("clicked", lambda *_: (img_state.__setitem__("path", ""), i_lbl.set_label("Tanpa foto lampiran"), b_ci.set_visible(False)))
        i_row.append(i_lbl)
        i_row.append(b_pi)
        i_row.append(b_ci)
        box.append(i_row)

        def do_send(*_) -> None:
            t_txt = e_title.get_text().strip() or "PEMBERITAHUAN ADMIN"
            m_txt = e_msg.get_text().strip()
            if not m_txt:
                self._toast("Isi pesan terlebih dahulu.")
                return
            u_idx = unit_dd.get_selected()
            val = int(dur_spin.get_value())
            dur_sec = 0 if u_idx == 2 else (val * 60 if u_idx == 1 else val)
            img_p = img_state["path"]
            win.close()
            self._run_bg(
                lambda: show_tv_banner(
                    serial,
                    title=t_txt,
                    message=m_txt,
                    theme="announcement",
                    customer_name=dev_name,
                    admin_name=self.cfg.billing_admin_name,
                    admin_contact=self.cfg.billing_admin_contact,
                    image_path=img_p,
                    duration_seconds=dur_sec,
                ),
                f"Mengirim pesan ke layar TV {dev_name}...",
            )

        b_send.connect("clicked", do_send)
        tv.set_content(box)
        win.set_content(tv)
        win.present()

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
    def _has_active_scrcpy(self) -> bool:
        if self._scrcpy_proc and self._scrcpy_proc.poll() is None:
            return True
        self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
        return bool(self._scrcpy_app_procs)

    def _on_fix_amlogic_live_video(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if self.status.amlogic_osd_video_mode is True:
            # Restore cool /dev/amvideo hardware plane immediately
            self.cfg.scrcpy_amlogic_osd_video = False
            self.cfg.save()
            if hasattr(self, "amlogic_osd_row"):
                self._loading_cfg = True
                try:
                    self.amlogic_osd_row.set_active(False)
                finally:
                    self._loading_cfg = False
            self._run_bg(
                lambda: set_amlogic_osd_video_mode(serial, False),
                "Mengembalikan Mode Adem Amlogic (/dev/amvideo)...",
                on_done=lambda ok, _: self._schedule_deferred_refresh(900) if ok else None,
            )
            return
        pkg = self.status.foreground_pkg or ""
        fname = self.status.foreground_name or pkg or "Aplikasi Video"
        self._run_bg(
            lambda: reload_app_for_live_video(serial, pkg),
            f"Mengaktifkan Live Video sementara & memuat ulang {fname}...",
            on_done=lambda ok, _: self._schedule_deferred_refresh(1200) if ok else None,
        )

    def _show_scrcpy_launch_overlay(self, title: str, stage: str, plan_text: str, gen: Optional[int] = None) -> bool:
        if gen is not None and gen != self._scrcpy_launch_gen:
            return False
        self._scrcpy_launching = True
        self._scrcpy_launch_t0 = time.monotonic()
        self._scrcpy_ov_title.set_label(title)
        self._scrcpy_ov_stage.set_label(stage)
        self._scrcpy_ov_sub.set_label(
            "Mohon tunggu sebentar — loading otomatis hilang saat jendela Scrcpy muncul."
        )
        self._scrcpy_ov_plan.set_label(plan_text)
        self._scrcpy_ov_timer.set_label("00:00")
        self.scrcpy_launch_overlay.set_visible(True)
        self.scrcpy_btn.set_sensitive(False)
        self.scrcpy_btn_lbl.set_label("Menghubungkan...")

        if self._scrcpy_launch_timer_id is not None:
            try:
                GLib.source_remove(self._scrcpy_launch_timer_id)
            except Exception:
                pass

        def _tick() -> bool:
            if not self._scrcpy_launching:
                self._scrcpy_launch_timer_id = None
                return False
            sec = int(max(0.0, time.monotonic() - self._scrcpy_launch_t0))
            self._scrcpy_ov_timer.set_label(f"{sec // 60:02d}:{sec % 60:02d}")
            return True

        self._scrcpy_launch_timer_id = GLib.timeout_add(500, _tick)
        return False

    def _update_scrcpy_launch_stage(self, stage: str, sub: str = "", gen: Optional[int] = None) -> bool:
        if gen is not None and gen != self._scrcpy_launch_gen:
            return False
        if self._scrcpy_launching:
            self._scrcpy_ov_stage.set_label(stage)
            if sub:
                self._scrcpy_ov_sub.set_label(sub)
        return False

    def _hide_scrcpy_launch_overlay(self, gen: Optional[int] = None) -> bool:
        if gen is not None and gen != self._scrcpy_launch_gen:
            return False
        self._scrcpy_launching = False
        self._scrcpy_launching_proc = None
        if self._scrcpy_launch_timer_id is not None:
            try:
                GLib.source_remove(self._scrcpy_launch_timer_id)
            except Exception:
                pass
            self._scrcpy_launch_timer_id = None
        self.scrcpy_launch_overlay.set_visible(False)
        is_running = bool(self._scrcpy_proc and self._scrcpy_proc.poll() is None)
        self._set_scrcpy_running(is_running)
        self.scrcpy_btn.set_sensitive(self.status.connected or is_running)
        return False

    def _cancel_scrcpy_launch(self) -> None:
        self._scrcpy_launch_gen += 1
        if self._scrcpy_launching_is_dash:
            self._scrcpy_user_stopped = True
        if self._scrcpy_cancel_ev is not None:
            self._scrcpy_cancel_ev.set()
        proc = self._scrcpy_launching_proc
        if proc and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        self._hide_scrcpy_launch_overlay()
        self._log("Pembukaan Scrcpy dibatalkan oleh pengguna.")
        self._toast("Pembukaan Scrcpy dibatalkan.")

    def _launch_scrcpy_for_fleet_device(self, dev: StbDevice) -> None:
        """Directly launches Scrcpy for any STB listed in Daftar Armada STB."""
        if self._scrcpy_launching:
            return
        if dev.id == self.cfg.active_device_id and self.status.connected:
            self._on_scrcpy_clicked()
            return
        self._scrcpy_launch_gen += 1
        my_gen = self._scrcpy_launch_gen
        cancel_ev = threading.Event()
        self._scrcpy_cancel_ev = cancel_ev
        self._scrcpy_launching_proc = None
        self._scrcpy_launching_is_dash = False
        self._show_scrcpy_launch_overlay(
            f"Membuka Layar {dev.name}...",
            "Menghubungkan ADB ke STB...",
            dev.preferred_ip() or "Auto",
            gen=my_gen,
        )

        def runner() -> None:
            proc_ref: Optional[subprocess.Popen] = None
            osd_activated = False
            serial = ""
            try:
                cached = self._fleet_statuses.get(dev.id)
                st = cached if (cached and cached.connected and cached.serial) else probe_device(dev)
                if cancel_ev.is_set() or self._scrcpy_launch_gen != my_gen:
                    return
                if not st.connected or not st.serial:
                    GLib.idle_add(self._toast, f"{dev.name} sedang offline ({st.error or 'tidak terjangkau'}).")
                    return
                self._fleet_statuses[dev.id] = st
                serial = st.serial
                plan = resolve_scrcpy_plan(self.cfg, st)
                cmd = build_scrcpy_command(self.cfg, serial, dev.name, status=st)
                if not st.screen_awake:
                    GLib.idle_add(self._update_scrcpy_launch_stage, "Membangunkan layar TV STB...", "Mengirim KEYCODE_WAKEUP...", my_gen)
                    send_keyevent(serial, "KEYCODE_WAKEUP")
                    cancel_ev.wait(0.7)
                if cancel_ev.is_set() or self._scrcpy_launch_gen != my_gen:
                    return
                if st.is_amlogic and st.is_rooted and self.cfg.scrcpy_amlogic_osd_video and st.amlogic_osd_video_mode is not True:
                    GLib.idle_add(
                        self._update_scrcpy_launch_stage,
                        "Mengaktifkan Anti-Blank Live Video (Sementara)...",
                        "Mengalihkan decoder ke OSD/ionvideo selama Scrcpy aktif (otomatis adem saat ditutup)",
                        my_gen,
                    )
                    ok_osd, _ = set_amlogic_osd_video_mode(serial, True)
                    if ok_osd:
                        osd_activated = True
                        self._temp_osd_serial = serial
                if cancel_ev.is_set() or self._scrcpy_launch_gen != my_gen:
                    return
                GLib.idle_add(self._log, f"Scrcpy Langsung ke {dev.name} ({serial}): {plan.summary_short()}")
                GLib.idle_add(
                    self._update_scrcpy_launch_stage,
                    "Menjalankan Scrcpy & menyambung ke STB...",
                    f"{plan.summary_short()} — menunggu frame pertama tampil",
                    my_gen,
                )

                def _on_proc(p: subprocess.Popen) -> None:
                    nonlocal proc_ref
                    proc_ref = p
                    if self._scrcpy_launch_gen == my_gen:
                        self._scrcpy_launching_proc = p
                    self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                    self._scrcpy_app_procs.append(p)

                rc, out_txt = start_scrcpy_monitored(
                    cmd,
                    on_proc=_on_proc,
                    on_stage=lambda t, d: GLib.idle_add(self._update_scrcpy_launch_stage, t, d, my_gen),
                    on_window_ready=lambda: GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen),
                    cancel_event=cancel_ev,
                )
                if not cancel_ev.is_set() and rc not in (0, -15, 143):
                    kind, reason = diagnose_scrcpy_exit(rc, out_txt or "")
                    if kind != "user_closed":
                        GLib.idle_add(self._toast, f"Scrcpy ({dev.name}): {reason}")
            except Exception as exc:
                GLib.idle_add(self._toast, f"Gagal membuka Scrcpy {dev.name}: {exc}")
            finally:
                if proc_ref is not None and self._scrcpy_launching_proc is proc_ref:
                    self._scrcpy_launching_proc = None
                self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                if osd_activated and serial and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    set_amlogic_osd_video_mode(serial, False)
                GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)

        threading.Thread(target=runner, daemon=True).start()

    def _on_scrcpy_clicked(self, *_) -> None:
        if self._scrcpy_launching:
            return
        if self._scrcpy_proc and self._scrcpy_proc.poll() is None:
            self._scrcpy_user_stopped = True
            self._scrcpy_proc.terminate()
            self._log("Menghentikan Scrcpy...")
            return
        dev = self._active_device()
        serial = self._active_serial()
        if not dev or not serial:
            self._toast("Pilih STB terlebih dahulu.")
            return
        try:
            plan = resolve_scrcpy_plan(self.cfg, self.status)
            _ = build_scrcpy_command(self.cfg, serial, dev.name, status=self.status)
        except Exception as exc:
            self._toast(str(exc))
            return

        self._scrcpy_user_stopped = False
        self._scrcpy_launch_gen += 1
        my_gen = self._scrcpy_launch_gen
        self._scrcpy_dash_gen = my_gen
        cancel_ev = threading.Event()
        self._scrcpy_cancel_ev = cancel_ev
        self._scrcpy_launching_proc = None
        self._scrcpy_launching_is_dash = True
        need_wake = not self.status.screen_awake
        init_stage = "Membangunkan layar TV STB..." if need_wake else "Menghubungkan ke STB..."
        self._show_scrcpy_launch_overlay(f"Membuka Layar {dev.name}...", init_stage, plan.summary_short(), gen=my_gen)
        if need_wake:
            self._log(f"{dev.name} terdeteksi Sleep — mengirim KEYCODE_WAKEUP sebelum membuka Scrcpy...")
        self._log(f"Scrcpy Pintar ke {dev.name} ({serial}): {plan.summary_short()}")

        st_snapshot = self.status
        osd_key = f"{serial}|{st_snapshot.boot_since_str}"

        def run_scrcpy() -> None:
            osd_activated = False
            if need_wake:
                send_keyevent(serial, "KEYCODE_WAKEUP")
                cancel_ev.wait(0.7)
            if cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)
                return

            if (
                st_snapshot.is_amlogic
                and st_snapshot.is_rooted
                and self.cfg.scrcpy_amlogic_osd_video
                and st_snapshot.amlogic_osd_video_mode is not True
            ):
                GLib.idle_add(
                    self._update_scrcpy_launch_stage,
                    "Mengaktifkan Anti-Blank Live Video (Sementara)...",
                    "Mengalihkan decoder ke OSD/ionvideo selama Scrcpy aktif (otomatis adem saat ditutup)",
                    my_gen,
                )
                ok_osd, _ = set_amlogic_osd_video_mode(serial, True)
                if ok_osd:
                    osd_activated = True
                    self._temp_osd_serial = serial
                    GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", True)
                    GLib.idle_add(self._log, "Anti-Blank Live Video Amlogic aktif sementara selama sesi Scrcpy.")
                if cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                    if osd_activated and not self._has_active_scrcpy():
                        self._temp_osd_serial = ""
                        set_amlogic_osd_video_mode(serial, False)
                        GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", False)
                    GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)
                    return

            force_vp8 = False
            reconn_attempt = 0
            max_reconn = 3
            try:
                while not getattr(self, "_scrcpy_user_stopped", False) and not cancel_ev.is_set() and self._scrcpy_dash_gen == my_gen:
                    cur_plan = resolve_scrcpy_plan(self.cfg, st_snapshot, force_safe_vp8=force_vp8)
                    cur_cmd = build_scrcpy_command(
                        self.cfg, serial, dev.name, status=st_snapshot, force_safe_vp8=force_vp8
                    )
                    GLib.idle_add(
                        self._update_scrcpy_launch_stage,
                        "Menjalankan Scrcpy & menyambung ke STB...",
                        "Mengirim server Scrcpy lalu menunggu frame pertama tampil",
                        my_gen,
                    )

                    def _on_proc(p: subprocess.Popen) -> None:
                        if self._scrcpy_dash_gen == my_gen:
                            self._scrcpy_proc = p
                        if self._scrcpy_launch_gen == my_gen:
                            self._scrcpy_launching_proc = p

                    def _on_ready() -> None:
                        GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)
                        if self._scrcpy_dash_gen == my_gen:
                            GLib.idle_add(self._set_scrcpy_running, True)

                    try:
                        rc, err = start_scrcpy_monitored(
                            cur_cmd,
                            on_proc=_on_proc,
                            on_stage=lambda t, d: GLib.idle_add(self._update_scrcpy_launch_stage, t, d, my_gen),
                            on_window_ready=_on_ready,
                            cancel_event=cancel_ev,
                        )
                    except Exception as exc:
                        GLib.idle_add(self._toast, f"Gagal membuka Scrcpy: {exc}")
                        break
                    if self._scrcpy_dash_gen == my_gen:
                        self._scrcpy_proc = None

                    if getattr(self, "_scrcpy_user_stopped", False) or cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                        GLib.idle_add(self._log, "Sesi Scrcpy dihentikan oleh pengguna.")
                        break

                    kind, reason = diagnose_scrcpy_exit(rc, err or "")
                    if kind == "user_closed":
                        GLib.idle_add(self._log, "Sesi Scrcpy ditutup.")
                        break

                    if kind == "encoder_error" and not force_vp8:
                        force_vp8 = True
                        GLib.idle_add(
                            self._show_scrcpy_launch_overlay,
                            f"Beralih ke VP8 Aman ({dev.name})...",
                            "Encoder STB gagal — otomatis pindah ke VP8 Aman...",
                            "Fallback Aman VP8",
                            my_gen,
                        )
                        GLib.idle_add(
                            self._log,
                            f"{reason} — otomatis fallback ke VP8 Aman (512p 12fps)...",
                        )
                        cancel_ev.wait(0.8)
                        continue

                    if kind == "network_drop" and self.cfg.scrcpy_auto_reconnect and reconn_attempt < max_reconn:
                        reconn_attempt += 1
                        if reconn_attempt >= 2 and cur_plan.codec != "vp8":
                            force_vp8 = True
                        GLib.idle_add(
                            self._show_scrcpy_launch_overlay,
                            f"Menyambung Ulang {dev.name}...",
                            f"Sinyal/ADB kedip — Auto-Reconnect ({reconn_attempt}/{max_reconn})...",
                            cur_plan.summary_short(),
                            my_gen,
                        )
                        GLib.idle_add(
                            self._log,
                            f"{reason} — Auto-Reconnect Scrcpy ({reconn_attempt}/{max_reconn})...",
                        )
                        cancel_ev.wait(1.8)
                        if getattr(self, "_scrcpy_user_stopped", False) or cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                            break
                        reconnect_adb_serial(serial)
                        continue

                    GLib.idle_add(self._log, f"Scrcpy berhenti: {reason}")
                    GLib.idle_add(self._toast, f"Scrcpy berhenti: {reason}")
                    break
            finally:
                if self._scrcpy_dash_gen == my_gen:
                    self._scrcpy_proc = None
                    GLib.idle_add(self._set_scrcpy_running, False)
                if osd_activated and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    ok_cool, _ = set_amlogic_osd_video_mode(serial, False)
                    if ok_cool:
                        GLib.idle_add(setattr, self.status, "amlogic_osd_video_mode", False)
                        GLib.idle_add(self._log, "Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis setelah Scrcpy ditutup.")
                GLib.idle_add(self._hide_scrcpy_launch_overlay, my_gen)

        threading.Thread(target=run_scrcpy, daemon=True).start()

    def _set_scrcpy_running(self, running: bool) -> None:
        if running:
            self.scrcpy_btn_lbl.set_label("Tutup Layar STB")
            self.scrcpy_btn.remove_css_class("btn-primary")
            self.scrcpy_btn.add_css_class("btn-danger-solid")
            self.scrcpy_btn.set_sensitive(True)
        else:
            if not self._scrcpy_launching:
                self.scrcpy_btn_lbl.set_label("Akses Layar STB")
                self.scrcpy_btn.remove_css_class("btn-danger-solid")
                self.scrcpy_btn.add_css_class("btn-primary")
                self.scrcpy_btn.set_sensitive(self.status.connected)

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
            try:
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
                self._record_proc = proc
                GLib.idle_add(self._set_record_running, True)
                proc.communicate()
                GLib.idle_add(self._log, f"Rekaman tersimpan: {out_path}")
                GLib.idle_add(self._toast, "Rekaman tersimpan di ~/Videos/RIF-STB-Control/")
            except Exception as exc:
                GLib.idle_add(self._toast, f"Gagal merekam layar: {exc}")
            finally:
                self._record_proc = None
                GLib.idle_add(self._set_record_running, False)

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
                def _invoke_once() -> bool:
                    on_done(ok, msg)
                    return False

                GLib.idle_add(_invoke_once)

        threading.Thread(target=worker, daemon=True).start()

    def _require_connected(self) -> Optional[str]:
        if not self.status.connected or not self.status.serial:
            self._toast("STB aktif belum tersambung. Klik 'Refresh STB' atau pilih STB di Daftar STB.")
            return None
        return self.status.serial

    def _send_key(self, keycode: str) -> None:
        serial = self._require_connected()
        if not serial:
            return
        threading.Thread(target=lambda: send_keyevent(serial, keycode), daemon=True).start()
        self._log(f"Remote key: {keycode}")
        if keycode in ("KEYCODE_HOME", "KEYCODE_BACK"):
            self._schedule_deferred_refresh(1200)

    def _on_stop_foreground_app(self, *_) -> None:
        serial = self._require_connected()
        if not serial or not self.status.foreground_pkg:
            return
        pkg = self.status.foreground_pkg
        self._run_bg(
            lambda: force_stop_app(serial, pkg),
            f"Menghentikan {self.status.foreground_name}...",
            on_done=lambda ok, _: self._schedule_deferred_refresh(900) if ok else None,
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

    def _on_home_or_wake_now(self, *_) -> None:
        if self.status.connected and not self.status.screen_awake:
            self._run_bg(
                lambda: send_keyevent(self._active_serial(), "KEYCODE_WAKEUP"),
                "Membangunkan layar TV...",
                on_done=lambda ok, _: self._schedule_deferred_refresh(1200) if ok else None,
            )
        else:
            self._send_key("KEYCODE_HOME")

    def _on_toggle_sleep_wake(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if not self.status.screen_awake:
            self._run_bg(
                lambda: send_keyevent(serial, "KEYCODE_WAKEUP"),
                "Membangunkan layar TV...",
                on_done=lambda ok, _: self._schedule_deferred_refresh(1200) if ok else None,
            )
        else:
            self._run_bg(
                lambda: send_keyevent(serial, "KEYCODE_SLEEP"),
                "Menidurkan layar TV (Sleep)...",
                on_done=lambda ok, _: self._schedule_deferred_refresh(1200) if ok else None,
            )

    def _on_restart_tailscale(self, *_) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        dlg = Adw.AlertDialog(
            heading=f"Restart Tailscale di {dev.name}?",
            body=f"Target: {dev.name} ({serial})\n\nLayanan Tailscale di STB akan di-restart. Koneksi remote akan terputus sekitar 5–10 detik lalu tersambung lagi otomatis.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("go", "Restart Tailscale")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "go":
                self._run_bg(lambda: restart_tailscale_on_stb(serial), "Me-restart Tailscale di STB...")

        dlg.choose(self, None, on_resp)

    def _on_reboot_stb(self, *_) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        dlg = Adw.AlertDialog(
            heading=f"Reboot {dev.name}?",
            body=f"Target: {dev.name} ({serial})\n\nSTB akan di-restart ulang dan kembali online otomatis setelah booting selesai.",
        )
        dlg.add_response("cancel", "Batal")
        dlg.add_response("reboot", "Reboot Sekarang")
        dlg.set_response_appearance("reboot", Adw.ResponseAppearance.DESTRUCTIVE)

        def on_resp(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) == "reboot":
                self._run_bg(lambda: reboot_stb(serial, recovery=False), f"Mengirim reboot ke {dev.name}...")

        dlg.choose(self, None, on_resp)

    def _on_reboot_recovery(self, *_) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial:
            return
        nm = dev.name if dev else serial
        dlg = Adw.AlertDialog(
            heading=f"Reboot {nm} ke Mode Recovery?",
            body=f"Target: {nm} ({serial})\n\nSTB akan masuk ke mode Recovery (ADB remote tidak aktif saat di Recovery).",
        )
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
            try:
                items = list_remote_dir(serial, directory)
            except Exception:
                items = []
            GLib.idle_add(self._render_remote_dir, serial, items)

        threading.Thread(target=worker, daemon=True).start()

    def _render_remote_dir(self, serial: str, items: list[RemoteFileEntry]) -> None:
        self.files_loading.set_loading(False)
        self._dir_entries_cache = items
        self._dir_serial_cache = serial
        self._filter_remote_dir_ui()

    def _filter_remote_dir_ui(self) -> None:
        serial = getattr(self, "_dir_serial_cache", "") or self._active_serial()
        items = getattr(self, "_dir_entries_cache", [])
        q = self.files_search_entry.get_text().strip().lower() if hasattr(self, "files_search_entry") else ""
        filtered = [e for e in items if not q or q in e.name.lower()]

        child = self.files_listbox.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self.files_listbox.remove(child)
            child = nxt
        if not filtered:
            lbl = Gtk.Label(label="Folder kosong atau tidak ada berkas yang cocok.")
            lbl.add_css_class("card-muted")
            lbl.set_margin_top(20)
            lbl.set_margin_bottom(20)
            self.files_listbox.append(lbl)
            return
        ico_map = {
            "dir": "folder-symbolic",
            "apk": "package-x-generic-symbolic",
            "image": "image-x-generic-symbolic",
            "video": "video-x-generic-symbolic",
            "audio": "audio-x-generic-symbolic",
            "text": "text-x-generic-symbolic",
        }
        for entry in filtered:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            row.add_css_class("list-row-pad")
            row.append(Gtk.Image.new_from_icon_name(ico_map.get(entry.kind, "text-x-generic-symbolic")))
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
            col.set_hexpand(True)
            nl = Gtk.Label(label=entry.name, xalign=0)
            nl.set_ellipsize(3)
            col.append(nl)
            if entry.modified:
                ml = Gtk.Label(label=f"{entry.size}  •  {entry.modified}", xalign=0)
                ml.add_css_class("card-muted")
                col.append(ml)
            row.append(col)
            if not entry.modified:
                sl = Gtk.Label(label=entry.size)
                sl.add_css_class("card-muted")
                row.append(sl)
            if entry.is_dir:
                b = self._make_btn("Buka", "folder-open-symbolic")
                b.connect("clicked", lambda _, p=entry.full_path: self._load_remote_dir(p))
                row.append(b)
            else:
                b = self._make_btn("Download", "document-save-symbolic", primary=True)
                b.set_tooltip_text(f"Download {entry.name} dari STB ke komputer ini")
                b.connect("clicked", lambda _, e=entry: self._on_download_remote_file(serial, e))
                row.append(b)
                if entry.kind == "apk":
                    bi = self._make_btn("Install", "emblem-ok-symbolic", emerald=True)
                    bi.set_tooltip_text(f"Install {entry.name} langsung di STB")
                    bi.connect(
                        "clicked",
                        lambda _, p=entry.full_path, n=entry.name: self._run_bg(
                            lambda: install_remote_apk(serial, p),
                            f"Memasang {n} di STB...",
                        ),
                    )
                    row.append(bi)
            brn = Gtk.Button(icon_name="document-edit-symbolic")
            brn.add_css_class("flat")
            brn.set_tooltip_text("Ubah nama (Rename)")
            brn.connect("clicked", lambda _, e=entry: self._on_rename_remote_file(serial, e))
            row.append(brn)
            rm = Gtk.Button(icon_name="user-trash-symbolic")
            rm.add_css_class("flat")
            rm.set_tooltip_text("Hapus dari STB")
            rm.connect("clicked", lambda _, e=entry: self._confirm_delete_file(serial, e))
            row.append(rm)
            self.files_listbox.append(row)

    def _on_download_remote_file(self, serial: str, entry: RemoteFileEntry) -> None:
        dialog = Gtk.FileDialog(title=f"Simpan {entry.name} ke Komputer", initial_name=entry.name)

        def on_save(dlg: Gtk.FileDialog, res: Gio.AsyncResult) -> None:
            try:
                f = dlg.save_finish(res)
            except Exception:
                return
            if f and f.get_path():
                dest = f.get_path()
                self._run_bg(lambda: pull_file(serial, entry.full_path, local_dest=dest), f"Mengunduh {entry.name} ke PC...")

        dialog.save(self, None, on_save)

    def _on_mkdir_remote(self, *_) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dlg = Adw.AlertDialog(heading="Buat Folder Baru di STB", body=f"Lokasi: {self._current_remote_dir}")
        ent = Gtk.Entry()
        ent.set_placeholder_text("Nama folder baru...")
        dlg.set_extra_child(ent)
        dlg.add_response("cancel", "Batal")
        dlg.add_response("ok", "Buat Folder")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)

        def on_r(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "ok":
                return
            nm = ent.get_text().strip().replace("/", "")
            if not nm:
                return
            target = f"{self._current_remote_dir.rstrip('/')}/{nm}"
            self._run_bg(
                lambda: mkdir_remote(serial, target),
                f"Membuat folder {nm}...",
                on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None,
            )

        dlg.choose(self, None, on_r)

    def _on_rename_remote_file(self, serial: str, entry: RemoteFileEntry) -> None:
        dlg = Adw.AlertDialog(heading="Ubah Nama File / Folder", body=f"Path: {entry.full_path}")
        ent = Gtk.Entry(text=entry.name)
        dlg.set_extra_child(ent)
        dlg.add_response("cancel", "Batal")
        dlg.add_response("ok", "Simpan Nama")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)

        def on_r(d: Adw.AlertDialog, res: Gio.AsyncResult) -> None:
            if d.choose_finish(res) != "ok":
                return
            nm = ent.get_text().strip().replace("/", "")
            if not nm or nm == entry.name:
                return
            new_p = f"{str(Path(entry.full_path).parent).rstrip('/')}/{nm}"
            self._run_bg(
                lambda: rename_remote(serial, entry.full_path, new_p),
                f"Mengubah nama ke {nm}...",
                on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None,
            )

        dlg.choose(self, None, on_r)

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
