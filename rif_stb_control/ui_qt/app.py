from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QBoxLayout,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .. import __app_name__, __developer__, __version__
from ..core.adb_engine import (
    InstalledApp,
    RemoteFileEntry,
    StbDeviceDetails,
    StbStatus,
    app_base_dir,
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
    open_local_path,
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
    subprocess_hidden_kwargs,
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
    BatchOperationDialog,
    DeviceEditorDialog,
    LanScanDialog,
    TailscaleImportDialog,
    TextViewerDialog,
)
from .style import APP_QSS
from .widgets import (
    AnimatedAppIconWidget,
    FlowLayout,
    HeroWaveWidget,
    IconBadge,
    LiveActivityBarsWidget,
    ModernLoadingBannerWidget,
    ModernLoadingBarWidget,
    ModernLoadingSpinnerWidget,
    ScheduleTimelineBarWidget,
    StudioGaugeWidget,
    TileButton,
    make_status_dot_icon,
)


class _ResponsiveStack(QStackedWidget):
    """QStackedWidget whose minimumSizeHint never blocks shrinking across responsive breakpoints."""

    def minimumSizeHint(self) -> QSize:
        return QSize(360, 400)


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def _make_btn(text: str, kind: str = "secondary") -> QPushButton:
    b = QPushButton(text)
    b.setProperty("btn", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


def _compact_combo(cb: QComboBox, min_chars: int = 16) -> QComboBox:
    """Prevent long dropdown text from inflating page minimum width on small laptops."""
    cb.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
    cb.setMinimumContentsLength(min_chars)
    cb.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    cb.setMinimumWidth(0)
    return cb


def _make_scroll_page(host: QWidget) -> QScrollArea:
    """Standard responsive page scroll host that never forces window wider than laptop screen."""
    sc = QScrollArea()
    sc.setWidgetResizable(True)
    sc.setFrameShape(QFrame.Shape.NoFrame)
    sc.setMinimumWidth(0)
    sc.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
    sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
    host.setMinimumWidth(0)
    sc.setWidget(host)
    return sc


def _reflow_grid(grid: QGridLayout, widgets: list[QWidget], cols: int) -> None:
    cols = max(1, int(cols))
    while grid.count():
        grid.takeAt(0)
    for c in range(max(cols + 2, 6)):
        grid.setColumnStretch(c, 1 if c < cols else 0)
    for idx, w in enumerate(widgets):
        grid.addWidget(w, idx // cols, idx % cols)


def _clear_layout(lay) -> None:
    while lay.count():
        item = lay.takeAt(0)
        w = item.widget()
        if w is not None:
            w.deleteLater()
        elif item.layout() is not None:
            _clear_layout(item.layout())


class UiBridge(QObject):
    """Thread-safe signal bridge so worker threads NEVER touch QWidgets directly."""

    status_ready = Signal(object, object, bool)
    fleet_row_ready = Signal()
    fleet_probe_progress = Signal(int, int, str)
    fleet_probe_done = Signal(int, int)
    apps_loaded = Signal(object)
    app_icon_ready = Signal(str, str)
    dash_icon_ready = Signal(str, str, bool)
    apk_queue_ready = Signal(object)
    apk_progress = Signal(float, str)
    apk_file_label = Signal(str)
    apk_history = Signal(str, float, bool, str)
    apk_finished = Signal(int, int, str)
    prov_check_done = Signal(object)
    prov_progress = Signal(float, str)
    prov_auth_url = Signal(str)
    prov_finished = Signal(object, str, int, str, str)
    pc_ts_auth_url = Signal(str)
    pc_ts_login_done = Signal(bool, str)
    dir_loaded = Signal(str, object)
    details_loaded = Signal(object)
    lock_state_loaded = Signal(object)
    screenshot_done = Signal(bool, str, bool)
    scrcpy_running = Signal(bool)
    scrcpy_launch_show = Signal(str, str, str, int)
    scrcpy_launch_stage = Signal(str, str, int)
    scrcpy_launch_hide = Signal(int)
    record_running = Signal(bool)
    bg_finished = Signal(bool, str, object)
    ts_account_loaded = Signal(object, bool)
    update_checked = Signal(object, bool)
    update_install_prog = Signal(float, str)
    update_install_done = Signal(bool, str, bool)
    net_disp_loaded = Signal(object, object, str)
    wp_loaded = Signal(object, object)
    wp_active_preview_ready = Signal(object)
    wp_preview_ready = Signal(bool, str, object, int)
    wp_preview_progress = Signal(str, str, int, int, bool)
    deferred_refresh = Signal(int)
    osd_mode_updated = Signal(bool)
    billing_refresh = Signal()
    show_text = Signal(str, str)
    toast = Signal(str)
    log = Signal(str)


class RifStbControlWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__} — {__developer__}")
        self.resize(1180, 740)
        self.setMinimumSize(640, 500)
        self._sidebar_user_override: Optional[bool] = None
        self._resp_tier: str = ""
        self._apps_row_splits: list[QBoxLayout] = []
        self._fleet_row_splits: list[QBoxLayout] = []
        self._billing_row_splits: list[QBoxLayout] = []
        self._wp_preview_dims: tuple[int, int] = (368, 207)
        self._wp_last_preview_path: str = ""

        assets = app_base_dir() / "assets"
        self._icon_png = assets / "rif-stb-control-256.png"
        self._support_qris_path = assets / "support-qris.jpeg"
        self._support_popup_shown = False
        self._support_dlg: Optional[QDialog] = None
        self._wp_loading = False
        self._wp_info: WallpaperInfo = WallpaperInfo()
        self._wp_items: list[StbWallpaperItem] = []
        self._wp_selected_local = ""
        self._wp_selected_remote = ""
        self._wp_selected_preset: Optional[PresetWallpaper] = None
        self._wp_selected_label = ""
        ico_file = assets / "rif-stb-control.ico"
        if ico_file.exists():
            self.setWindowIcon(QIcon(str(ico_file)))
        elif self._icon_png.exists():
            self.setWindowIcon(QIcon(str(self._icon_png)))

        self.cfg = AppConfig.load()
        self.fleet = FleetStore.load()
        self._fleet_statuses: dict[str, StbStatus] = {}
        self._fleet_selected_ids: set[str] = set()
        self._fleet_group_filter: str = "Semua"
        self._updating_switcher = False
        self._updating_group_filter = False
        self._loading_cfg = False

        self.status = StbStatus()
        self._probing = False
        self._installing_apk = False
        self._provisioning = False
        self._scrcpy_proc: Optional[subprocess.Popen] = None
        self._scrcpy_launching: bool = False
        self._scrcpy_launch_gen: int = 0
        self._scrcpy_dash_gen: int = 0
        self._scrcpy_launching_proc: Optional[subprocess.Popen] = None
        self._scrcpy_launching_is_dash: bool = False
        self._scrcpy_app_procs: list[subprocess.Popen] = []
        self._scrcpy_cancel_ev: Optional[threading.Event] = None
        self._scrcpy_launch_t0: float = 0.0
        self._record_proc: Optional[subprocess.Popen] = None
        self._amlogic_auto_osd_applied: set[str] = set()
        self._wp_active_fetches: int = 0
        self._wp_active_fetch_key: str = ""
        self._wp_preview_gen: int = 0
        self._installed_apps: list[InstalledApp] = []
        self._app_icon_slots: dict[str, QLabel] = {}
        self._icon_load_gen: int = 0
        self._app_filter: str = "user"
        self._app_filter_btns: dict[str, QPushButton] = {}
        self._current_remote_dir: str = "/sdcard/Download"
        self._last_screenshot_path: Optional[str] = None
        self._nav_buttons: dict[str, QPushButton] = {}
        self._ctrl_nav_dots: dict[str, QLabel] = {}
        self._ctrl_nav_lbls: dict[str, QLabel] = {}
        self._dash_ctrl_widgets: list[QWidget] = []
        self._active_page_key: str = "dashboard"
        self._nav_state: str = "checking"
        self._page_index: dict[str, int] = {}
        self._billing_filter: str = "all"
        self._billing_filter_btns: dict[str, QPushButton] = {}
        self._lock_mode_selected: str = "banner"
        self._lock_state_cache: LockState = LockState()
        self._lock_selected_pkgs: set[str] = set()
        self._lock_use_selective: bool = False
        self._lock_image_path: str = ""
        self._ts_account_info: Optional[TailscaleAccountInfo] = None
        self._dir_entries_cache: list[RemoteFileEntry] = []
        self._dir_serial_cache: str = ""
        self._apk_queue_paths: list[str] = []
        self._recent_icon_btns: dict[str, QPushButton] = {}
        self._dash_icon_fetching: set[str] = set()
        self._prov_auth_mode: str = "browser"
        self._prov_last_auth_url: str = ""
        self._latest_update_url: str = ""
        self._latest_update_result: Optional[UpdateCheckResult] = None
        self._updating_app: bool = False
        self._checking_update: bool = False
        self._boot_app_pkg: str = ""

        if self.fleet.devices and not self.fleet.get(self.cfg.active_device_id):
            self.cfg.active_device_id = self.fleet.devices[0].id
            self.cfg.save()

        self.bridge = UiBridge(self)
        self._connect_bridge()

        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._auto_refresh_tick)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._scrcpy_launch_timer = QTimer(self)
        self._scrcpy_launch_timer.timeout.connect(self._tick_scrcpy_launch_timer)
        self._toast_timer.timeout.connect(lambda: self.toast_lbl.hide())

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

        self._update_poll_timer = QTimer(self)
        self._update_poll_timer.setInterval(90_000)
        self._update_poll_timer.timeout.connect(self._realtime_update_poll_tick)
        if self.cfg.check_updates_on_start and "--smoke-test" not in sys.argv:
            self._check_for_updates(manual=False)
            self._update_poll_timer.start()

        if "--smoke-test" not in sys.argv:
            QTimer.singleShot(450, self._show_support_qris_popup)

    def _show_support_qris_popup(self) -> None:
        if self._support_popup_shown or not self._support_qris_path.exists():
            return
        self._support_popup_shown = True

        dlg = QDialog(self)
        dlg.setObjectName("SupportDialog")
        dlg.setWindowTitle("Traktir Kopi — RIF STB Control")
        dlg.setModal(True)
        scr = self.screen()
        avail = scr.availableGeometry() if scr is not None else None
        avail_w = avail.width() if avail is not None else 1280
        avail_h = avail.height() if avail is not None else 720
        compact_dlg = avail_w < 740 or avail_h < 500
        dw = min(670, max(360, avail_w - 36))
        dh = min(405, max(340, avail_h - 48))
        dlg.setMaximumSize(dw, dh)
        dlg.resize(dw, dh)

        outer = QVBoxLayout(dlg)
        outer.setContentsMargins(12, 12, 12, 12)

        card = QFrame()
        card.setObjectName("SupportCard")
        cl = QBoxLayout(
            QBoxLayout.Direction.TopToBottom if compact_dlg else QBoxLayout.Direction.LeftToRight,
            card,
        )
        cl.setContentsMargins(16 if compact_dlg else 20, 14 if compact_dlg else 18, 16 if compact_dlg else 20, 14 if compact_dlg else 18)
        cl.setSpacing(14 if compact_dlg else 20)

        # Left column: badge, title, copy, buttons
        left = QVBoxLayout()
        left.setSpacing(10)

        pill_row = QHBoxLayout()
        pill = QLabel("100% GRATIS & OPEN-SOURCE")
        pill.setObjectName("SupportGratisPill")
        pill_row.addWidget(pill)
        pill_row.addStretch(1)
        left.addLayout(pill_row)

        ttl = QLabel("Traktir Kopi untuk Developer ☕")
        ttl.setObjectName("SupportTitle")
        ttl.setWordWrap(True)
        left.addWidget(ttl)

        body = QLabel(
            "RIF STB Control 100% Gratis selamanya — tanpa iklan, tanpa batasan jumlah STB, "
            "dan tanpa biaya langganan.\n\n"
            "Pop-up ini murni sukarela buat kamu yang merasa terbantu dan ingin mentraktir kopi "
            "agar pengembangan fitur baru serta perbaikan bug terus jalan. Tidak wajib sama sekali — "
            "langsung pakai sepuasnya!"
        )
        body.setObjectName("SupportBody")
        body.setWordWrap(True)
        left.addWidget(body)

        note = QLabel("Developed by Ruang Rifai • Terima kasih sudah ikut memakai & meramaikan komunitas STB!")
        note.setObjectName("SupportNote")
        note.setWordWrap(True)
        left.addWidget(note)

        left.addStretch(1)

        brow = QHBoxLayout()
        brow.setSpacing(10)
        b_later = _make_btn("Nanti Saja", "secondary")
        b_later.clicked.connect(dlg.close)
        b_ok = _make_btn("Oke, Siap!", "primary")
        b_ok.clicked.connect(dlg.close)
        brow.addWidget(b_later, 1)
        brow.addWidget(b_ok, 1)
        left.addLayout(brow)
        cl.addLayout(left, 1)

        # Right column: crisp white clickable QRIS card (click to zoom!)
        right = QVBoxLayout()
        right.setSpacing(6)
        right.setAlignment(Qt.AlignmentFlag.AlignCenter)

        qframe = QFrame()
        qframe.setObjectName("SupportQrisFrame")
        qframe.setCursor(Qt.CursorShape.PointingHandCursor)
        qframe.setToolTip("Klik gambar QRIS untuk memperbesar")
        qfl = QVBoxLayout(qframe)
        qfl.setContentsMargins(8, 8, 8, 8)
        qpic = QLabel()
        qpic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qpic.setCursor(Qt.CursorShape.PointingHandCursor)
        qpm = QPixmap(str(self._support_qris_path))
        if not qpm.isNull():
            qr_h = min(285, max(165, dh - 115))
            qr_w = int(qr_h * 0.71)
            qpic.setPixmap(qpm.scaled(qr_w, qr_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        qpic.mousePressEvent = lambda _ev: self._open_qris_zoom_dialog(dlg)
        qframe.mousePressEvent = lambda _ev: self._open_qris_zoom_dialog(dlg)
        qfl.addWidget(qpic)
        right.addWidget(qframe, 0, Qt.AlignmentFlag.AlignCenter)

        cap = QLabel("Klik gambar untuk memperbesar • Scan QRIS")
        cap.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cap.setStyleSheet("font-size: 11px; color: #93c5fd; font-weight: 600;")
        right.addWidget(cap)
        cl.addLayout(right)

        outer.addWidget(card)
        self._support_dlg = dlg
        dlg.open()

    def _open_qris_zoom_dialog(self, parent_dlg: QDialog) -> None:
        if not self._support_qris_path.exists():
            return
        zd = QDialog(parent_dlg)
        zd.setObjectName("SupportDialog")
        zd.setWindowTitle("QRIS Dukungan • Rifai Store")
        zd.setModal(True)
        # Fit comfortably even on 1366x768 screens
        scr = self.screen()
        avail_h = scr.availableGeometry().height() if scr is not None else 760
        img_h = min(560, max(380, avail_h - 170))
        img_w = int(img_h * 0.71)

        lay = QVBoxLayout(zd)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(10)

        qframe = QFrame()
        qframe.setObjectName("SupportQrisFrame")
        qframe.setCursor(Qt.CursorShape.PointingHandCursor)
        qframe.setToolTip("Klik untuk menutup perbesaran")
        qfl = QVBoxLayout(qframe)
        qfl.setContentsMargins(10, 10, 10, 10)
        zpic = QLabel()
        zpic.setAlignment(Qt.AlignmentFlag.AlignCenter)
        qpm = QPixmap(str(self._support_qris_path))
        if not qpm.isNull():
            zpic.setPixmap(qpm.scaled(img_w, img_h, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        zpic.mousePressEvent = lambda _ev: zd.close()
        qframe.mousePressEvent = lambda _ev: zd.close()
        qfl.addWidget(zpic)
        lay.addWidget(qframe, 0, Qt.AlignmentFlag.AlignCenter)

        hint = QLabel("Scan pakai GoPay, OVO, DANA, ShopeePay, SeaBank, BCA, BRI, Mandiri, dll.")
        hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        hint.setWordWrap(True)
        hint.setStyleSheet("font-size: 11.5px; color: #93c5fd; font-weight: 600;")
        lay.addWidget(hint)

        b_close = _make_btn("Tutup Perbesaran", "primary")
        b_close.clicked.connect(zd.close)
        lay.addWidget(b_close)
        zd.exec()

    def _realtime_update_poll_tick(self) -> None:
        if self.cfg.check_updates_on_start and not self._updating_app and not self._checking_update:
            self._check_for_updates(manual=False)

    def _connect_bridge(self) -> None:
        b = self.bridge
        b.status_ready.connect(self._on_status_updated)
        b.fleet_row_ready.connect(self._render_fleet_list)
        b.fleet_row_ready.connect(self._refresh_device_switcher)
        b.fleet_probe_progress.connect(
            lambda done, tot, nm: self.fleet_loading.set_loading(True, f"Memeriksa {tot} STB Secara Paralel...", f"{done} / {tot} selesai — terakhir: {nm}")
        )
        b.fleet_probe_done.connect(self._on_fleet_probe_done)
        b.apps_loaded.connect(self._on_installed_apps_loaded)
        b.app_icon_ready.connect(self._apply_app_icon_slot)
        b.dash_icon_ready.connect(self._on_dashboard_icon_ready)
        b.apk_queue_ready.connect(self._render_apk_queue)
        b.apk_progress.connect(self._update_apk_progress)
        b.apk_file_label.connect(lambda s: self.apk_file_lbl.setText(s))
        b.apk_history.connect(self._append_apk_history)
        b.apk_finished.connect(self._finish_apk_batch)
        b.prov_check_done.connect(self._on_prov_check_done)
        b.prov_progress.connect(self._update_prov_progress)
        b.prov_auth_url.connect(self._on_prov_auth_url)
        b.prov_finished.connect(self._on_prov_finished)
        b.pc_ts_auth_url.connect(self._open_web_url)
        b.pc_ts_login_done.connect(self._on_pc_ts_login_done)
        b.dir_loaded.connect(self._render_remote_dir)
        b.details_loaded.connect(self._render_device_details)
        b.lock_state_loaded.connect(self._render_lock_state)
        b.screenshot_done.connect(self._on_screenshot_done)
        b.scrcpy_running.connect(self._set_scrcpy_running)
        b.scrcpy_launch_show.connect(self._show_scrcpy_launch_overlay)
        b.scrcpy_launch_stage.connect(self._update_scrcpy_launch_stage)
        b.scrcpy_launch_hide.connect(self._hide_scrcpy_launch_overlay)
        b.record_running.connect(self._set_record_running)
        b.bg_finished.connect(self._on_bg_finished)
        b.ts_account_loaded.connect(self._on_tailscale_account_loaded)
        b.update_checked.connect(self._on_update_checked)
        b.update_install_prog.connect(self._on_update_install_progress)
        b.update_install_done.connect(self._on_update_install_done)
        b.net_disp_loaded.connect(self._render_network_and_display_info)
        b.wp_loaded.connect(self._render_wallpaper_page)
        b.wp_active_preview_ready.connect(self._render_wallpaper_preview_only)
        b.wp_preview_ready.connect(self._on_wp_preview_ready)
        b.wp_preview_progress.connect(self._on_wp_preview_progress_ui)
        b.deferred_refresh.connect(lambda ms: QTimer.singleShot(ms, lambda: self.refresh_status(manual=False)))
        b.osd_mode_updated.connect(lambda val: setattr(self.status, "amlogic_osd_video_mode", val))
        b.billing_refresh.connect(self._render_billing_page)
        b.billing_refresh.connect(self._render_fleet_list)
        b.show_text.connect(lambda t, c: TextViewerDialog(self, t, c).exec())
        b.toast.connect(self._toast)
        b.log.connect(self._log)

    def _active_device(self) -> Optional[StbDevice]:
        if self.cfg.active_device_id:
            d = self.fleet.get(self.cfg.active_device_id)
            if d:
                return d
        return self.fleet.devices[0] if self.fleet.devices else None

    def _active_serial(self) -> str:
        if self.status.connected and self.status.serial:
            return self.status.serial
        dev = self._active_device()
        if dev and dev.preferred_ip():
            return f"{dev.preferred_ip()}:{dev.adb_port}"
        return ""

    # ------------------------------------------------------------------
    # Shell Layout
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root_widget = QWidget()
        root_widget.setObjectName("RootCanvas")
        self.setCentralWidget(root_widget)

        outer = QVBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Top Bar (Modern & Compact: Sidebar Toggle + Title + Realtime Update Pill + Refresh STB)
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(42)
        tl = QHBoxLayout(top_bar)
        tl.setContentsMargins(12, 0, 12, 0)
        tl.setSpacing(8)

        self.sidebar_toggle_btn = _make_btn("☰", "sidebarToggle")
        self.sidebar_toggle_btn.setToolTip("Tampilkan / Sembunyikan Menu Sidebar (hemat ruang di layar laptop kecil)")
        self.sidebar_toggle_btn.clicked.connect(self._toggle_sidebar)
        tl.addWidget(self.sidebar_toggle_btn)

        self.header_title_lbl = QLabel(__app_name__)
        self.header_title_lbl.setObjectName("HeaderTitle")
        self.header_title_lbl.setMinimumWidth(0)
        tl.addWidget(self.header_title_lbl)
        tl.addStretch(1)

        self.header_update_btn = _make_btn("⬆  Versi Baru", "updatePill")
        self.header_update_btn.setToolTip("Klik untuk melihat catatan rilis dan pasang pembaruan otomatis")
        self.header_update_btn.hide()
        self.header_update_btn.clicked.connect(lambda: self._switch_page("updates"))
        tl.addWidget(self.header_update_btn)

        ref_btn = _make_btn("↻  Refresh STB", "headerRefresh")
        ref_btn.setToolTip("Tarik data terbaru dari STB aktif & Tailscale")
        ref_btn.clicked.connect(lambda: (self.refresh_status(manual=True), self._refresh_tailscale_account()))
        tl.addWidget(ref_btn)
        outer.addWidget(top_bar)

        # Body: Collapsible Sidebar + Stacked Pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        self._sidebar_scroll = self._build_sidebar()
        body.addWidget(self._sidebar_scroll)

        content_col = QVBoxLayout()
        content_col.setContentsMargins(0, 0, 0, 0)
        content_col.setSpacing(0)

        self.page_stack = _ResponsiveStack()
        self.page_stack.setMinimumWidth(0)
        self.page_stack.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        pages = [
            ("fleet", self._build_fleet_page()),
            ("billing", self._build_billing_page()),
            ("provision", self._build_provision_page()),
            ("dashboard", self._build_dashboard_page()),
            ("apps", self._build_apps_page()),
            ("apk", self._build_apk_page()),
            ("remote", self._build_remote_page()),
            ("lock", self._build_lock_page()),
            ("files", self._build_files_system_page()),
            ("wallpaper", self._build_wallpaper_page()),
            ("updates", self._build_updates_page()),
            ("settings", self._build_settings_page()),
        ]
        for key, widget in pages:
            self._page_index[key] = self.page_stack.addWidget(widget)
        content_col.addWidget(self.page_stack, 1)
        body.addLayout(content_col, 1)
        outer.addLayout(body, 1)

        # Debounced responsive layout updater for smooth 60 FPS resize across any laptop/desktop screen
        self._resp_timer = QTimer(self)
        self._resp_timer.setSingleShot(True)
        self._resp_timer.setInterval(35)
        self._resp_timer.timeout.connect(self._apply_responsive_layout)

        # Floating toast banner
        self.toast_lbl = QLabel(root_widget)
        self.toast_lbl.setObjectName("ToastBanner")
        self.toast_lbl.hide()

        # Modern full-window glass loading overlay while Scrcpy connects
        self._build_scrcpy_launch_overlay(root_widget)
        QTimer.singleShot(0, self._apply_responsive_layout)

    def _build_scrcpy_launch_overlay(self, parent: QWidget) -> None:
        self.scrcpy_launch_overlay = QFrame(parent)
        self.scrcpy_launch_overlay.setObjectName("ScrcpyLaunchBackdrop")
        self.scrcpy_launch_overlay.hide()

        bl = QVBoxLayout(self.scrcpy_launch_overlay)
        bl.setContentsMargins(24, 24, 24, 24)
        bl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        card = QFrame()
        card.setObjectName("ScrcpyLaunchCard")
        card.setMinimumWidth(280)
        card.setMaximumWidth(420)
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Fixed)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(24, 20, 24, 20)
        cl.setSpacing(12)

        top = QHBoxLayout()
        top.setSpacing(14)
        self._scrcpy_ov_spinner = ModernLoadingSpinnerWidget(size=42)
        top.addWidget(self._scrcpy_ov_spinner, 0, Qt.AlignmentFlag.AlignVCenter)

        tcol = QVBoxLayout()
        tcol.setSpacing(3)
        self._scrcpy_ov_title = QLabel("Membuka Layar STB...")
        self._scrcpy_ov_title.setObjectName("ScrcpyLaunchTitle")
        self._scrcpy_ov_stage = QLabel("Menghubungkan ke STB...")
        self._scrcpy_ov_stage.setObjectName("ScrcpyLaunchStage")
        self._scrcpy_ov_stage.setWordWrap(True)
        tcol.addWidget(self._scrcpy_ov_title)
        tcol.addWidget(self._scrcpy_ov_stage)
        top.addLayout(tcol, 1)
        cl.addLayout(top)

        self._scrcpy_ov_sub = QLabel(
            "Mohon tunggu sebentar — loading otomatis hilang saat jendela Scrcpy muncul."
        )
        self._scrcpy_ov_sub.setObjectName("ScrcpyLaunchSub")
        self._scrcpy_ov_sub.setWordWrap(True)
        cl.addWidget(self._scrcpy_ov_sub)

        self._scrcpy_ov_bar = ModernLoadingBarWidget()
        cl.addWidget(self._scrcpy_ov_bar)

        foot = QHBoxLayout()
        foot.setSpacing(8)
        self._scrcpy_ov_plan = QLabel("Scrcpy Pintar")
        self._scrcpy_ov_plan.setObjectName("ScrcpyLaunchPlan")
        self._scrcpy_ov_timer = QLabel("00:00")
        self._scrcpy_ov_timer.setObjectName("ScrcpyLaunchTimer")
        b_cancel = _make_btn("Batal", "secondary")
        b_cancel.clicked.connect(self._cancel_scrcpy_launch)
        foot.addWidget(self._scrcpy_ov_plan)
        foot.addStretch(1)
        foot.addWidget(self._scrcpy_ov_timer)
        foot.addWidget(b_cancel)
        cl.addLayout(foot)

        bl.addWidget(card, 0, Qt.AlignmentFlag.AlignCenter)

    def closeEvent(self, ev) -> None:
        try:
            self._auto_timer.stop()
            self._update_poll_timer.stop()
            self._scrcpy_launch_timer.stop()
        except Exception:
            pass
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
        super().closeEvent(ev)

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if hasattr(self, "scrcpy_launch_overlay") and self.centralWidget() is not None:
            self.scrcpy_launch_overlay.setGeometry(self.centralWidget().rect())
            if self.scrcpy_launch_overlay.isVisible():
                self.scrcpy_launch_overlay.raise_()
        if hasattr(self, "toast_lbl") and self.toast_lbl.isVisible():
            self._position_toast()
        if hasattr(self, "_resp_timer"):
            self._resp_timer.start()

    def _toggle_sidebar(self) -> None:
        if not hasattr(self, "_sidebar_scroll"):
            return
        want_show = not self._sidebar_scroll.isVisible()
        self._sidebar_user_override = want_show
        self._sidebar_scroll.setVisible(want_show)
        self._resp_tier = ""
        self._apply_responsive_layout()

    def _content_width(self) -> int:
        if hasattr(self, "page_stack") and self.page_stack.width() > 120:
            return self.page_stack.width()
        sb_w = self._sidebar_scroll.width() if (hasattr(self, "_sidebar_scroll") and self._sidebar_scroll.isVisible()) else 0
        return max(420, self.width() - sb_w)

    def _apply_responsive_layout(self) -> None:
        if not hasattr(self, "_sidebar_scroll"):
            return
        win_w = max(640, self.width())

        # Auto-collapse sidebar on very narrow screens unless user toggled it explicitly
        if self._sidebar_user_override is None:
            should_show_sb = win_w >= 920
        else:
            should_show_sb = self._sidebar_user_override
        if self._sidebar_scroll.isVisible() != should_show_sb:
            self._sidebar_scroll.setVisible(should_show_sb)

        sb_w = 218 if win_w < 1180 else 234
        if hasattr(self, "_sidebar_frame"):
            self._sidebar_frame.setFixedWidth(sb_w - 2)
        self._sidebar_scroll.setFixedWidth(sb_w)

        cw = max(420, win_w - (sb_w if should_show_sb else 0))

        # Quantize breakpoints so we never thrash layouts on 1px mouse drags
        dash_cols = 4 if cw >= 920 else (3 if cw >= 640 else 2)
        dash_mid_vert = cw < 840
        hero_vert = cw < 860
        gauge_sz = 108 if cw >= 1020 else (94 if cw >= 840 else 96)
        kpi_cols = 4 if cw >= 840 else 2
        fleet_tb_vert = cw < 760
        apps_tb_vert = cw < 760
        apps_row_vert = cw < 1080
        fleet_row_vert = cw < 900
        bill_row_vert = cw < 900
        prov_cols = 2 if cw >= 680 else 1
        remote_vert = cw < 800
        lock_vert = cw < 840
        lock_top_vert = cw < 860
        files_sys_cols = 4 if cw >= 820 else 2
        files_net_vert = cw < 920
        wp_studio_vert = cw < 860
        wp_cols = 3 if cw >= 820 else (2 if cw >= 540 else 1)
        wp_prev_dims = (368, 207) if cw >= 680 else (288, 162)
        upd_top_vert = cw < 800
        upd_meta_vert = cw < 700
        compact_pad = cw < 920

        tier = (
            f"{dash_cols}|{int(dash_mid_vert)}|{int(hero_vert)}|{gauge_sz}|{kpi_cols}|"
            f"{int(fleet_tb_vert)}|{int(apps_tb_vert)}|{int(apps_row_vert)}|"
            f"{int(fleet_row_vert)}|{int(bill_row_vert)}|{prov_cols}|{int(remote_vert)}|"
            f"{int(lock_vert)}|{int(lock_top_vert)}|{files_sys_cols}|{int(files_net_vert)}|"
            f"{int(wp_studio_vert)}|{wp_cols}|{wp_prev_dims[0]}|{int(upd_top_vert)}|"
            f"{int(upd_meta_vert)}|{int(compact_pad)}"
        )
        if tier == self._resp_tier:
            return
        self._resp_tier = tier

        # 1. Dashboard
        if hasattr(self, "_dash_root_lay"):
            m = (10, 8, 10, 10) if compact_pad else (16, 10, 16, 12)
            self._dash_root_lay.setContentsMargins(*m)
        if hasattr(self, "_hero_main_lay"):
            self._hero_main_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if hero_vert else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_offline_lay"):
            self._offline_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 680 else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_dash_mid_lay"):
            self._dash_mid_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if dash_mid_vert else QBoxLayout.Direction.LeftToRight
            )
        for g_attr in ("gauge_temp", "gauge_ram", "gauge_disk"):
            g = getattr(self, g_attr, None)
            if g is not None:
                g.set_gauge_size(gauge_sz)
        if hasattr(self, "_dash_tile_grid") and hasattr(self, "_dash_tile_widgets"):
            _reflow_grid(self._dash_tile_grid, self._dash_tile_widgets, dash_cols)

        # 2. Fleet
        if hasattr(self, "_fleet_tb_lay"):
            self._fleet_tb_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if fleet_tb_vert else QBoxLayout.Direction.LeftToRight
            )
        self._sync_row_splits(self._fleet_row_splits, fleet_row_vert)

        # 3. Billing
        if hasattr(self, "_billing_kpi_grid") and hasattr(self, "_billing_kpi_cards"):
            _reflow_grid(self._billing_kpi_grid, self._billing_kpi_cards, kpi_cols)
        self._sync_row_splits(self._billing_row_splits, bill_row_vert)

        # 4. Provision
        if hasattr(self, "_prov_grid") and hasattr(self, "_prov_field_widgets"):
            _reflow_grid(self._prov_grid, self._prov_field_widgets, prov_cols)

        # 5. Apps
        if hasattr(self, "_apps_hdr_lay"):
            self._apps_hdr_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 760 else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_apps_tb_lay"):
            self._apps_tb_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if apps_tb_vert else QBoxLayout.Direction.LeftToRight
            )
        self._sync_row_splits(self._apps_row_splits, apps_row_vert)

        # 6. APK
        if hasattr(self, "_apk_hdr_lay"):
            self._apk_hdr_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 720 else QBoxLayout.Direction.LeftToRight
            )

        # 7. Remote
        if hasattr(self, "_remote_outer_lay") and hasattr(self, "_remote_left_card"):
            self._remote_outer_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if remote_vert else QBoxLayout.Direction.LeftToRight
            )
            if remote_vert:
                self._remote_left_card.setMinimumWidth(0)
                self._remote_left_card.setMaximumWidth(16777215)
            else:
                self._remote_left_card.setFixedWidth(320)

        # 8. Lock & Schedule
        if hasattr(self, "_lock_top_lay"):
            self._lock_top_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if lock_top_vert else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_lock_reason_lay"):
            self._lock_reason_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 780 else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_lock_img_lay"):
            self._lock_img_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 760 else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_lock_cols_lay"):
            self._lock_cols_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if lock_vert else QBoxLayout.Direction.LeftToRight
            )

        # 9. Files, Network & System
        if hasattr(self, "_files_path_lay"):
            self._files_path_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if cw < 660 else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_sys_grid") and hasattr(self, "_sys_items"):
            _reflow_grid(self._sys_grid, self._sys_items, files_sys_cols)
        if hasattr(self, "_net_cols_lay"):
            self._net_cols_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if files_net_vert else QBoxLayout.Direction.LeftToRight
            )

        # 10. Wallpaper
        if hasattr(self, "_wp_top_lay"):
            self._wp_top_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if wp_studio_vert else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_wp_studio_lay"):
            self._wp_studio_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if wp_studio_vert else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "wp_preview_stack") and wp_prev_dims != self._wp_preview_dims:
            self._wp_preview_dims = wp_prev_dims
            pw, ph = wp_prev_dims
            self.wp_preview_stack.setFixedSize(pw, ph)
            self.wp_preview_lbl.setFixedSize(pw, ph)
            if self._wp_last_preview_path and Path(self._wp_last_preview_path).exists():
                self._set_wp_preview_image(self._wp_last_preview_path)
        if hasattr(self, "_wp_preset_grid") and hasattr(self, "_wp_preset_cards"):
            _reflow_grid(self._wp_preset_grid, self._wp_preset_cards, wp_cols)

        # 11. Updates
        if hasattr(self, "_upd_hero_top_lay"):
            self._upd_hero_top_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if upd_top_vert else QBoxLayout.Direction.LeftToRight
            )
        if hasattr(self, "_upd_meta_lay"):
            self._upd_meta_lay.setDirection(
                QBoxLayout.Direction.TopToBottom if upd_meta_vert else QBoxLayout.Direction.LeftToRight
            )

    def _sync_row_splits(self, splits: list[QBoxLayout], vertical: bool) -> None:
        alive: list[QBoxLayout] = []
        target = QBoxLayout.Direction.TopToBottom if vertical else QBoxLayout.Direction.LeftToRight
        for lay in splits:
            try:
                lay.setDirection(target)
                alive.append(lay)
            except RuntimeError:
                pass
        splits[:] = alive

    def _position_toast(self) -> None:
        self.toast_lbl.adjustSize()
        x = max(20, self.width() - self.toast_lbl.width() - 24)
        y = max(60, self.height() - self.toast_lbl.height() - 22)
        self.toast_lbl.move(x, y)
        self.toast_lbl.raise_()

    def _build_sidebar(self) -> QWidget:
        sb = QFrame()
        sb.setObjectName("Sidebar")
        sb.setFixedWidth(226)
        self._sidebar_frame = sb
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(2)

        # Brand
        brand = QHBoxLayout()
        brand.setSpacing(8)
        if self._icon_png.exists():
            pic = QLabel()
            pic.setPixmap(QPixmap(str(self._icon_png)).scaled(32, 32, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            brand.addWidget(pic)
        bt = QVBoxLayout()
        bt.setSpacing(0)
        t1 = QLabel(__app_name__)
        t1.setObjectName("BrandName")
        t2 = QLabel(__developer__)
        t2.setObjectName("BrandCredit")
        bt.addWidget(t1)
        bt.addWidget(t2)
        brand.addLayout(bt, 1)
        lay.addLayout(brand)
        lay.addSpacing(5)

        # Active STB Searchable Switcher + Quick Rename
        sw = QFrame()
        sw.setObjectName("SwitcherBox")
        swl = QVBoxLayout(sw)
        swl.setContentsMargins(8, 6, 8, 6)
        swl.setSpacing(4)
        sw_top = QHBoxLayout()
        swk = QLabel("STB AKTIF SAAT INI")
        swk.setProperty("role", "kicker")
        sw_top.addWidget(swk, 1)
        b_ren_sw = _make_btn("Rename", "secondary")
        b_ren_sw.setStyleSheet("padding: 2px 8px; font-size: 10.5px;")
        b_ren_sw.clicked.connect(lambda: self._open_quick_rename(self._active_device()))
        sw_top.addWidget(b_ren_sw)
        swl.addLayout(sw_top)

        self.device_switcher = _compact_combo(QComboBox(), 10)
        self.device_switcher.setEditable(True)
        self.device_switcher.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.device_switcher.lineEdit().setPlaceholderText("Cari atau pilih STB...")
        comp = QCompleter(self.device_switcher.model(), self.device_switcher)
        comp.setFilterMode(Qt.MatchFlag.MatchContains)
        comp.setCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        comp.setCompletionMode(QCompleter.CompletionMode.PopupCompletion)
        self.device_switcher.setCompleter(comp)
        self.device_switcher.activated.connect(self._on_switcher_changed)
        swl.addWidget(self.device_switcher)
        lay.addWidget(sw)

        def add_sec(title: str) -> None:
            lbl = QLabel(title)
            lbl.setObjectName("SectionLabel")
            lay.addWidget(lbl)

        def add_nav(key: str, label: str, is_ctrl: bool = False) -> None:
            if not is_ctrl:
                btn = QPushButton(label)
                btn.setProperty("navBtn", True)
                btn.setProperty("active", False)
                btn.setCursor(Qt.CursorShape.PointingHandCursor)
                btn.clicked.connect(lambda _=False, k=key: self._switch_page(k))
                self._nav_buttons[key] = btn
                lay.addWidget(btn)
                return

            btn = QPushButton()
            btn.setProperty("navBtn", True)
            btn.setProperty("active", False)
            btn.setProperty("offlineNav", False)
            btn.setMinimumHeight(30)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            bl = QHBoxLayout(btn)
            bl.setContentsMargins(10, 0, 8, 0)
            bl.setSpacing(5)
            nl = QLabel(label)
            nl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            nl.setStyleSheet("font-size: 12px; font-weight: 600; color: #94a3b8; background: transparent;")
            dot = QLabel("●")
            dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            dot.setStyleSheet("font-size: 8.5px; color: #fbbf24; background: transparent;")
            bl.addWidget(nl, 1)
            bl.addWidget(dot)
            btn.clicked.connect(lambda _=False, k=key: self._switch_page(k))
            self._nav_buttons[key] = btn
            self._ctrl_nav_lbls[key] = nl
            self._ctrl_nav_dots[key] = dot
            lay.addWidget(btn)

        add_sec("ARMADA & TAGIHAN")
        add_nav("fleet", "Daftar STB (Multi-STB)")

        bill_btn = QPushButton()
        bill_btn.setProperty("navBtn", True)
        bill_btn.setProperty("active", False)
        bill_btn.setMinimumHeight(30)
        bill_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        bbl_nav = QHBoxLayout(bill_btn)
        bbl_nav.setContentsMargins(10, 0, 8, 0)
        bbl_nav.setSpacing(5)
        bl_lbl = QLabel("Tagihan & Sewa STB")
        bl_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        bl_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #94a3b8; background: transparent;")
        self.sidebar_billing_badge = QLabel("0")
        self.sidebar_billing_badge.setProperty("navBadge", "danger")
        self.sidebar_billing_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.sidebar_billing_badge.hide()
        bbl_nav.addWidget(bl_lbl, 1)
        bbl_nav.addWidget(self.sidebar_billing_badge)
        bill_btn.clicked.connect(lambda: self._switch_page("billing"))
        self._nav_buttons["billing"] = bill_btn
        self._billing_nav_lbl = bl_lbl
        lay.addWidget(bill_btn)

        add_nav("provision", "Setup STB Baru (1-Klik)")

        ctrl_hdr = QHBoxLayout()
        ctrl_hdr.setContentsMargins(0, 8, 2, 2)
        ctrl_hdr.setSpacing(6)
        ctrl_sec_lbl = QLabel("KONTROL STB")
        ctrl_sec_lbl.setObjectName("SectionLabel")
        ctrl_sec_lbl.setStyleSheet("padding-top: 0px;")
        self.sidebar_ctrl_pill = QLabel("● Cek...")
        self.sidebar_ctrl_pill.setProperty("navPill", "checking")
        self.sidebar_ctrl_pill.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        ctrl_hdr.addWidget(ctrl_sec_lbl, 1)
        ctrl_hdr.addWidget(self.sidebar_ctrl_pill)
        lay.addLayout(ctrl_hdr)

        add_nav("dashboard", "Dashboard", is_ctrl=True)
        add_nav("apps", "Aplikasi Terinstall", is_ctrl=True)
        add_nav("apk", "Install / Update APK", is_ctrl=True)
        add_nav("remote", "Remote & Pesan TV", is_ctrl=True)
        add_nav("lock", "Kunci & Jadwal", is_ctrl=True)
        add_nav("files", "File, Jaringan & Sistem", is_ctrl=True)
        add_nav("wallpaper", "Wallpaper", is_ctrl=True)

        add_sec("APLIKASI")
        upd_btn = QPushButton()
        upd_btn.setProperty("navBtn", True)
        upd_btn.setProperty("active", False)
        upd_btn.setMinimumHeight(30)
        upd_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        ubl_nav = QHBoxLayout(upd_btn)
        ubl_nav.setContentsMargins(10, 0, 8, 0)
        ubl_nav.setSpacing(5)
        ul_lbl = QLabel("Cek Pembaruan")
        ul_lbl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        ul_lbl.setStyleSheet("font-size: 12px; font-weight: 600; color: #94a3b8; background: transparent;")
        self.sidebar_update_badge = QLabel("NEW")
        self.sidebar_update_badge.setProperty("navPill", "ready")
        self.sidebar_update_badge.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.sidebar_update_badge.hide()
        ubl_nav.addWidget(ul_lbl, 1)
        ubl_nav.addWidget(self.sidebar_update_badge)
        upd_btn.clicked.connect(lambda: self._switch_page("updates"))
        self._nav_buttons["updates"] = upd_btn
        self._updates_nav_lbl = ul_lbl
        lay.addWidget(upd_btn)

        add_nav("settings", "Pengaturan")

        lay.addStretch(1)

        # Tailscale Account Info Card
        self.ts_card = QFrame()
        self.ts_card.setObjectName("TailscaleCard")
        self.ts_card.setProperty("tsState", "ok")
        tsl = QVBoxLayout(self.ts_card)
        tsl.setContentsMargins(8, 7, 8, 7)
        tsl.setSpacing(3)

        ts_hdr = QHBoxLayout()
        ts_hdr.setSpacing(6)
        ts_k = QLabel("TAILSCALE VPN")
        ts_k.setProperty("role", "kicker")
        ts_hdr.addWidget(ts_k, 1)

        self.ts_status_pill = QLabel("● Cek...")
        self.ts_status_pill.setProperty("navPill", "checking")
        ts_hdr.addWidget(self.ts_status_pill)

        ts_ref = _make_btn("↻", "secondary")
        ts_ref.setStyleSheet("padding: 1px 6px; font-size: 11px;")
        ts_ref.setToolTip("Perbarui info akun Tailscale")
        ts_ref.clicked.connect(lambda: self._refresh_tailscale_account(manual=True))
        ts_hdr.addWidget(ts_ref)
        tsl.addLayout(ts_hdr)

        self.ts_name_lbl = QLabel("Memeriksa akun...")
        self.ts_name_lbl.setProperty("role", "tsName")
        tsl.addWidget(self.ts_name_lbl)

        self.ts_login_lbl = QLabel("—")
        self.ts_login_lbl.setProperty("role", "tsLogin")
        tsl.addWidget(self.ts_login_lbl)

        ts_grid_box = QFrame()
        ts_grid_box.setObjectName("TailscaleMetaGrid")
        tg = QGridLayout(ts_grid_box)
        tg.setContentsMargins(8, 6, 8, 6)
        tg.setHorizontalSpacing(8)
        tg.setVerticalSpacing(5)

        def _qt_ts_kv(r: int, c: int, ktxt: str) -> QLabel:
            b = QVBoxLayout()
            b.setSpacing(1)
            b.setContentsMargins(0, 0, 0, 0)
            kl = QLabel(ktxt)
            kl.setProperty("role", "tsKvK")
            vl = QLabel("—")
            vl.setProperty("role", "tsKvV")
            b.addWidget(kl)
            b.addWidget(vl)
            tg.addLayout(b, r, c)
            return vl

        self.ts_ip_val = _qt_ts_kv(0, 0, "IP PC INI")
        self.ts_host_val = _qt_ts_kv(0, 1, "PERANGKAT")
        self.ts_peers_val = _qt_ts_kv(1, 0, "PEER AKTIF")
        self.ts_relay_val = _qt_ts_kv(1, 1, "RELAY / VER")
        tsl.addWidget(ts_grid_box)

        self.ts_hint_lbl = QLabel("")
        self.ts_hint_lbl.setStyleSheet("font-size: 10.5px; color: #94a3b8;")
        self.ts_hint_lbl.setWordWrap(True)
        self.ts_hint_lbl.hide()
        tsl.addWidget(self.ts_hint_lbl)

        self.ts_install_btn = _make_btn("Pasang Tailscale", "emerald")
        self.ts_install_btn.hide()
        self.ts_install_btn.clicked.connect(self._on_install_tailscale_pc)
        tsl.addWidget(self.ts_install_btn)

        self.ts_login_btn = _make_btn("Login Tailscale PC (CLI)", "primary")
        self.ts_login_btn.hide()
        self.ts_login_btn.clicked.connect(self._on_login_tailscale_pc)
        tsl.addWidget(self.ts_login_btn)
        lay.addWidget(self.ts_card)

        # Connection Footer
        foot = QFrame()
        foot.setObjectName("SidebarFooter")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(9, 7, 9, 7)
        fl.setSpacing(1)
        self.side_status_lbl = QLabel("● Memeriksa...")
        self.side_status_lbl.setStyleSheet("font-size: 12px; font-weight: 700; color: #fbbf24;")
        self.side_ip_lbl = QLabel("—")
        self.side_ip_lbl.setProperty("role", "muted")
        self.side_meta_lbl = QLabel("Pilih atau tambah STB")
        self.side_meta_lbl.setStyleSheet("font-size: 10.5px; color: #64748b;")
        fl.addWidget(self.side_status_lbl)
        fl.addWidget(self.side_ip_lbl)
        fl.addWidget(self.side_meta_lbl)
        lay.addWidget(foot)

        ver = QLabel(f"{__developer__} • v{__version__}")
        ver.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ver.setStyleSheet("font-size: 10px; color: #64748b; padding-top: 2px;")
        lay.addWidget(ver)

        sb_scroll = QScrollArea()
        sb_scroll.setWidgetResizable(True)
        sb_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sb_scroll.setFixedWidth(228)
        sb_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sb_scroll.setWidget(sb)
        return sb_scroll

    def _refresh_tailscale_account(self, manual: bool = False) -> None:
        threading.Thread(
            target=lambda: self.bridge.ts_account_loaded.emit(get_tailscale_account_info(), manual),
            daemon=True,
        ).start()

    def _on_tailscale_account_loaded(self, info: TailscaleAccountInfo, manual: bool) -> None:
        self._ts_account_info = info
        def _cut(s: str, n: int) -> str:
            return (s[: n - 1] + "…") if len(s) > n else s

        if info.connected:
            self.ts_card.setProperty("tsState", "ok")
            self.ts_status_pill.setText("● Aktif")
            self.ts_status_pill.setProperty("navPill", "ready")
            name_full = info.display_name or info.login_name or "Tailscale Terhubung"
            sub_full = info.login_name or info.tailnet_name or "Tailnet Aktif"
            self.ts_name_lbl.setText(_cut(name_full, 26))
            self.ts_name_lbl.setToolTip(name_full)
            self.ts_login_lbl.setText(_cut(sub_full, 28))
            self.ts_login_lbl.setToolTip(
                f"Akun: {info.login_name or '-'}\nTailnet: {info.tailnet_name or '-'}\nMagicDNS: {'Aktif' if info.magic_dns else 'Nonaktif'}"
            )
            self.ts_ip_val.setText(info.self_ip or "—")
            self.ts_host_val.setText(_cut(info.hostname or "—", 13))
            self.ts_host_val.setToolTip(info.hostname or "")
            self.ts_peers_val.setText(f"{info.peers_online}/{info.peers_total} Online")
            self._sync_tailscale_relay_label()
            self.ts_hint_lbl.hide()
            self.ts_install_btn.hide()
            self.ts_login_btn.hide()
            if manual:
                self._toast(f"Tailscale aktif ({info.login_name or info.self_ip})")
        elif info.installed:
            self.ts_card.setProperty("tsState", "warn")
            self.ts_status_pill.setText("● Login" if info.backend_state == "NeedsLogin" else "● Nonaktif")
            self.ts_status_pill.setProperty("navPill", "checking")
            self.ts_name_lbl.setText(info.display_name or "Tailscale Belum Aktif")
            self.ts_login_lbl.setText(info.login_name or info.backend_state or "Offline")
            self.ts_ip_val.setText(info.self_ip or "—")
            self.ts_host_val.setText(info.hostname or "—")
            self.ts_peers_val.setText(f"{info.peers_online}/{info.peers_total}")
            self.ts_relay_val.setText(f"v{info.version}" if info.version else "—")
            self.ts_hint_lbl.setText(info.error or "Klik tombol di bawah untuk login Tailscale di PC.")
            self.ts_hint_lbl.show()
            self.ts_install_btn.hide()
            self.ts_login_btn.show()
            if manual:
                self._toast(info.error or "Tailscale belum aktif.")
        else:
            self.ts_card.setProperty("tsState", "off")
            self.ts_status_pill.setText("Belum Ada")
            self.ts_status_pill.setProperty("navPill", "offline")
            self.ts_name_lbl.setText("Tailscale Belum Terpasang")
            self.ts_login_lbl.setText("Mode Lokal (LAN / Wi-Fi)")
            self.ts_ip_val.setText("—")
            self.ts_host_val.setText("—")
            self.ts_peers_val.setText("—")
            self.ts_relay_val.setText("—")
            self.ts_hint_lbl.setText("Pasang Tailscale di PC jika ingin remote STB beda kota.")
            self.ts_hint_lbl.show()
            self.ts_install_btn.show()
            self.ts_login_btn.hide()
            if manual:
                self._toast("Tailscale belum terpasang di komputer ini.")
        _repolish(self.ts_card)
        _repolish(self.ts_status_pill)

    def _on_login_tailscale_pc(self) -> None:
        self._toast("Membuka login Tailscale PC via CLI...")

        def worker() -> None:
            ok, msg = login_pc_tailscale_cli(on_auth_url=lambda u: self.bridge.pc_ts_auth_url.emit(u))
            self.bridge.pc_ts_login_done.emit(ok, msg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_pc_ts_login_done(self, ok: bool, msg: str) -> None:
        self._toast(msg)
        self._log(msg)
        if ok:
            self._refresh_tailscale_account(manual=False)

    def _on_install_tailscale_pc(self) -> None:
        ok, msg = launch_tailscale_installer()
        self._toast(msg)
        self._log(("OK: " if ok else "ERROR: ") + msg)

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
        self._active_page_key = page_key
        self.page_stack.setCurrentIndex(self._page_index[page_key])
        self.header_title_lbl.setText(titles.get(page_key, __app_name__))
        for k, btn in self._nav_buttons.items():
            is_act = k == page_key
            btn.setProperty("active", is_act)
            _repolish(btn)
            lbl = self._ctrl_nav_lbls.get(k)
            if lbl is not None:
                c = "#ffffff" if is_act else ("#64748b" if self._nav_state == "offline" else "#94a3b8")
                lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {c}; background: transparent;")
        if hasattr(self, "_billing_nav_lbl"):
            bc = "#ffffff" if page_key == "billing" else "#94a3b8"
            self._billing_nav_lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {bc}; background: transparent;")
        if hasattr(self, "_updates_nav_lbl"):
            uc = "#ffffff" if page_key == "updates" else "#94a3b8"
            self._updates_nav_lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {uc}; background: transparent;")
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
        elif page_key == "updates" and "--smoke-test" not in sys.argv:
            self._check_for_updates(manual=False, force=True)

    def _device_dropdown_entry(self, dev: StbDevice) -> tuple[QIcon, str]:
        ip = dev.preferred_ip() or "-"
        st = self._fleet_statuses.get(dev.id)
        if st is not None:
            if st.connected:
                return make_status_dot_icon("#10b981"), f"{dev.name}  •  {ip}  (Online)"
            return make_status_dot_icon("#f43f5e"), f"{dev.name}  •  {ip}  (Offline)"
        return make_status_dot_icon("#64748b"), f"{dev.name}  •  {ip}"

    def _refresh_device_switcher(self) -> None:
        self._updating_switcher = True
        self.device_switcher.blockSignals(True)
        try:
            self.device_switcher.clear()
            if not self.fleet.devices:
                self.device_switcher.addItem("Belum ada STB")
                return
            active = self._active_device()
            active_idx = 0
            for i, d in enumerate(self.fleet.devices):
                ico, text = self._device_dropdown_entry(d)
                self.device_switcher.addItem(ico, text, d.id)
                if active and d.id == active.id:
                    active_idx = i
            self.device_switcher.setCurrentIndex(active_idx)
            le = self.device_switcher.lineEdit()
            if le is not None:
                le.setCursorPosition(0)
        finally:
            self.device_switcher.blockSignals(False)
            self._updating_switcher = False

    def _on_switcher_changed(self, idx: int) -> None:
        if self._updating_switcher or not self.fleet.devices or idx < 0:
            return
        dev_id = self.device_switcher.itemData(idx)
        if dev_id and dev_id != self.cfg.active_device_id:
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
    # PAGE 0: FLEET OVERVIEW (MULTI-STB)
    # ------------------------------------------------------------------
    def _build_fleet_page(self) -> QWidget:
        page = QWidget()
        page.setMinimumWidth(0)
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr_top = QHBoxLayout()
        hdr_top.setSpacing(12)
        hdr_top.addWidget(IconBadge("fleet", "sky"))
        ht = QVBoxLayout()
        ht.setSpacing(2)
        t1 = QLabel("Daftar Armada STB (Multi-STB)")
        t1.setProperty("role", "pageTitle")
        t1.setWordWrap(True)
        t2 = QLabel("Kelola 1 hingga 100+ STB lintas jaringan (Tailscale / Wi-Fi / LAN) serta jalankan aksi massal dalam sekali klik.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hdr_top.addLayout(ht, 1)
        root.addLayout(hdr_top)

        acts = FlowLayout(h_spacing=8, v_spacing=6)
        for text, kind, cb in [
            ("Import Tailscale", "emerald", self._on_import_tailscale),
            ("Scan LAN / Wi-Fi", "secondary", self._on_scan_lan_for_fleet),
            ("Tambah STB", "primary", lambda: self._open_device_editor(None)),
            ("Cek Semua STB", "secondary", self._on_probe_all_fleet),
        ]:
            b = _make_btn(text, kind)
            b.clicked.connect(cb)
            acts.addWidget(b)
        root.addLayout(acts)

        # Toolbar (starts vertical so initial minimumSizeHint stays ultra-compact; switches horizontal on wide)
        tb = QFrame()
        tb.setProperty("card", "surface")
        self._fleet_tb_lay = QBoxLayout(QBoxLayout.Direction.TopToBottom, tb)
        self._fleet_tb_lay.setContentsMargins(12, 9, 12, 9)
        self._fleet_tb_lay.setSpacing(8)

        self.fleet_search_edit = QLineEdit()
        self.fleet_search_edit.setPlaceholderText("Cari nama klien, IP, grup, atau model STB...")
        self.fleet_search_edit.setMinimumWidth(0)
        self.fleet_search_edit.textChanged.connect(lambda _: self._render_fleet_list())
        self._fleet_tb_lay.addWidget(self.fleet_search_edit, 1)

        tb_right = FlowLayout(h_spacing=6, v_spacing=6)
        self.fleet_group_combo = _compact_combo(QComboBox(), 10)
        self.fleet_group_combo.addItem("Semua Grup")
        self.fleet_group_combo.currentIndexChanged.connect(self._on_fleet_group_changed)
        tb_right.addWidget(self.fleet_group_combo)

        b_exp = _make_btn("Export JSON", "secondary")
        b_exp.setToolTip("Backup seluruh daftar STB ke file .json")
        b_exp.clicked.connect(self._on_export_fleet)
        b_imp = _make_btn("Import JSON", "secondary")
        b_imp.setToolTip("Restore daftar STB dari file backup .json")
        b_imp.clicked.connect(self._on_import_fleet_json)
        tb_right.addWidget(b_exp)
        tb_right.addWidget(b_imp)
        self._fleet_tb_lay.addLayout(tb_right)
        self._fleet_tb_lay.setAlignment(tb_right, Qt.AlignmentFlag.AlignVCenter)
        root.addWidget(tb)

        # Batch Bar (wraps cleanly so 7 batch buttons never overflow narrow laptops)
        self.batch_bar = QFrame()
        self.batch_bar.setProperty("card", "batch")
        self.batch_bar.hide()
        bbl = QVBoxLayout(self.batch_bar)
        bbl.setContentsMargins(12, 9, 12, 9)
        bbl.setSpacing(6)
        self.batch_sel_lbl = QLabel("0 STB dipilih")
        self.batch_sel_lbl.setProperty("role", "cardTitle")
        bbl.addWidget(self.batch_sel_lbl)

        bb_flow = FlowLayout(h_spacing=6, v_spacing=6)
        for lbl, kind, cb in [
            ("Batch APK (Multi)", "emerald", self._on_batch_apk),
            ("Batch Pesan TV", "primary", self._on_batch_tv_banner),
            ("Batch Kunci", "danger", self._on_batch_lock),
            ("Batch Buka Kunci", "secondary", lambda: self._run_batch_action("unlock", "Batch Buka Kunci STB")),
            ("Batch RAM", "secondary", lambda: self._run_batch_action("clear_ram", "Batch Bersihkan RAM")),
            ("Batch Reboot", "danger", self._on_batch_reboot),
            ("Batal", "secondary", self._clear_fleet_selection),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            bb_flow.addWidget(b)
        bbl.addLayout(bb_flow)
        root.addWidget(self.batch_bar)

        # List Card
        card = QFrame()
        card.setProperty("card", "surface")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 14)
        cl.setSpacing(10)

        sel_row = FlowLayout(h_spacing=8, v_spacing=4)
        self.fleet_select_all_chk = QCheckBox("Pilih semua STB untuk Aksi Massal")
        self.fleet_select_all_chk.toggled.connect(self._on_fleet_select_all_toggled)
        sel_row.addWidget(self.fleet_select_all_chk)
        self.fleet_count_badge = QLabel("0 STB")
        self.fleet_count_badge.setProperty("badge", "neutral")
        sel_row.addWidget(self.fleet_count_badge)
        cl.addLayout(sel_row)

        self.fleet_loading = ModernLoadingBannerWidget(
            "Memeriksa Status Seluruh Armada STB...",
            "Menghubungi STB secara paralel (tanpa membebani perangkat).",
        )
        cl.addWidget(self.fleet_loading)

        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.fleet_list_host = QWidget()
        self.fleet_list_lay = QVBoxLayout(self.fleet_list_host)
        self.fleet_list_lay.setContentsMargins(0, 0, 0, 0)
        self.fleet_list_lay.setSpacing(8)
        sc.setWidget(self.fleet_list_host)
        cl.addWidget(sc, 1)
        root.addWidget(card, 1)
        return page

    def _on_fleet_group_changed(self, _idx: int) -> None:
        if self._updating_group_filter:
            return
        val = self.fleet_group_combo.currentText()
        new_f = "Semua" if val == "Semua Grup" else val
        if new_f != self._fleet_group_filter:
            self._fleet_group_filter = new_f
            self._render_fleet_list()

    def _refresh_group_filter_model(self) -> None:
        groups = ["Semua Grup"] + self.fleet.groups()
        cur = self._fleet_group_filter
        self._updating_group_filter = True
        try:
            self.fleet_group_combo.clear()
            self.fleet_group_combo.addItems(groups)
            if cur in groups:
                self.fleet_group_combo.setCurrentIndex(groups.index(cur))
            else:
                self._fleet_group_filter = "Semua"
                self.fleet_group_combo.setCurrentIndex(0)
        finally:
            self._updating_group_filter = False

    def _filtered_fleet_devices(self) -> list[StbDevice]:
        q = self.fleet_search_edit.text().strip().lower()
        out: list[StbDevice] = []
        for d in self.fleet.devices:
            if self._fleet_group_filter != "Semua" and (d.group or "Umum") != self._fleet_group_filter:
                continue
            if q and not any(q in f.lower() for f in (d.name, d.group, d.tailscale_ip, d.lan_ip, d.last_model, d.notes)):
                continue
            out.append(d)
        return out

    def _render_fleet_list(self) -> None:
        self._refresh_group_filter_model()
        _clear_layout(self.fleet_list_lay)
        devs = self._filtered_fleet_devices()
        active_id = self.cfg.active_device_id
        online_cnt = sum(1 for d in self.fleet.devices if self._fleet_statuses.get(d.id, StbStatus()).connected)
        self.fleet_count_badge.setText(f"{len(devs)} STB • {online_cnt} Online")

        if not devs:
            empty = QLabel(
                "Belum ada STB terdaftar.\n"
                "PC baru di-install ulang / ganti laptop? Login akun Tailscale yang sama lalu klik 'Import Tailscale' — seluruh STB langsung kembali tanpa setup dari 0!\n"
                "(Atau gunakan 'Import JSON', 'Scan LAN / Wi-Fi', 'Tambah STB', maupun 'Setup STB Baru (1-Klik)'.)"
            )
            empty.setProperty("role", "muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(20, 44, 20, 44)
            self.fleet_list_lay.addWidget(empty)
            self.fleet_list_lay.addStretch(1)
            self._update_batch_bar()
            return

        self._fleet_row_splits = []
        fleet_vert = self._content_width() < 900
        for dev in devs:
            st = self._fleet_statuses.get(dev.id)
            row = QFrame()
            row.setProperty("rowItem", True)
            row.setProperty("activeRow", dev.id == active_id)
            rl = QBoxLayout(
                QBoxLayout.Direction.TopToBottom if fleet_vert else QBoxLayout.Direction.LeftToRight,
                row,
            )
            rl.setContentsMargins(12, 10, 12, 10)
            rl.setSpacing(10)
            self._fleet_row_splits.append(rl)

            info_top = QHBoxLayout()
            info_top.setSpacing(10)
            info_top.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            chk = QCheckBox()
            chk.setChecked(dev.id in self._fleet_selected_ids)
            chk.toggled.connect(lambda checked, did=dev.id: self._on_fleet_row_checked(did, checked))
            info_top.addWidget(chk, 0, Qt.AlignmentFlag.AlignVCenter)

            tone = "emerald" if (st and st.connected) else ("coral" if st else "sky")
            info_top.addWidget(IconBadge("tv", tone), 0, Qt.AlignmentFlag.AlignVCenter)

            col = QVBoxLayout()
            col.setSpacing(4)
            l1 = FlowLayout(h_spacing=6, v_spacing=4)
            nl = QLabel(dev.name)
            nl.setProperty("role", "cardTitle")
            l1.addWidget(nl)
            gb = QLabel(dev.group or "Umum")
            gb.setProperty("badge", "user")
            l1.addWidget(gb)
            if dev.last_model:
                mb = QLabel(f"{dev.last_model} • {dev.last_android or 'Android'}")
                mb.setProperty("role", "versionPill")
                l1.addWidget(mb)
            if dev.is_locked:
                lb = QLabel("TERKUNCI")
                lb.setProperty("badge", "offline")
                l1.addWidget(lb)
            if dev.rental_due_date:
                db = QLabel(f"Tempo: {dev.rental_due_date}")
                db.setProperty("badge", "checking")
                l1.addWidget(db)
            if st:
                if st.connected:
                    ps = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else ""
                    sb = QLabel(f"Online {ps}".strip())
                    sb.setProperty("badge", "online")
                else:
                    sb = QLabel("Offline")
                    sb.setProperty("badge", "offline")
                l1.addWidget(sb)
            col.addLayout(l1)

            meta = [dev.endpoint_summary()]
            if st and st.connected and st.foreground_name:
                meta.append(f"Layar: {st.foreground_name}")
            elif dev.notes:
                meta.append(dev.notes)
            l2 = QLabel("  •  ".join(meta))
            l2.setProperty("role", "muted")
            l2.setWordWrap(True)
            col.addWidget(l2)
            info_top.addLayout(col, 1)
            rl.addLayout(info_top, 1)

            acts = FlowLayout(h_spacing=6, v_spacing=5)
            b_sc = _make_btn("Scrcpy", "emerald")
            b_sc.setToolTip(f"Langsung buka layar Scrcpy untuk {dev.name}")
            b_sc.clicked.connect(lambda _=False, d=dev: self._launch_scrcpy_for_fleet_device(d))
            b_ctrl = _make_btn("Aktif" if dev.id == active_id else "Kontrol", "primary" if dev.id == active_id else "secondary")
            b_ctrl.clicked.connect(lambda _=False, did=dev.id: self._select_active_device(did, open_dashboard=True))
            b_ren = _make_btn("Rename", "secondary")
            b_ren.clicked.connect(lambda _=False, d=dev: self._open_quick_rename(d))
            b_edit = _make_btn("Edit", "secondary")
            b_edit.clicked.connect(lambda _=False, d=dev: self._open_device_editor(d))
            b_del = _make_btn("Hapus", "danger")
            b_del.clicked.connect(lambda _=False, d=dev: self._confirm_delete_device(d))
            for ab in (b_sc, b_ctrl, b_ren, b_edit, b_del):
                acts.addWidget(ab)
            rl.addLayout(acts)
            rl.setAlignment(acts, Qt.AlignmentFlag.AlignVCenter)
            self.fleet_list_lay.addWidget(row)

        self.fleet_list_lay.addStretch(1)
        self._update_batch_bar()

    def _on_fleet_row_checked(self, dev_id: str, checked: bool) -> None:
        if checked:
            self._fleet_selected_ids.add(dev_id)
        else:
            self._fleet_selected_ids.discard(dev_id)
        self._update_batch_bar()

    def _on_fleet_select_all_toggled(self, checked: bool) -> None:
        for d in self._filtered_fleet_devices():
            if checked:
                self._fleet_selected_ids.add(d.id)
            else:
                self._fleet_selected_ids.discard(d.id)
        self._render_fleet_list()

    def _clear_fleet_selection(self) -> None:
        self._fleet_selected_ids.clear()
        self.fleet_select_all_chk.setChecked(False)
        self._render_fleet_list()

    def _update_batch_bar(self) -> None:
        cnt = len(self._fleet_selected_ids)
        self.batch_bar.setVisible(cnt > 0)
        self.batch_sel_lbl.setText(f"{cnt} STB dipilih untuk Aksi Massal")

    def _selected_fleet_devices(self) -> list[StbDevice]:
        return [d for d in self.fleet.devices if d.id in self._fleet_selected_ids]

    def _existing_ips(self) -> set[str]:
        return {ip for d in self.fleet.devices for ip in (d.tailscale_ip, d.lan_ip) if ip}

    def _open_quick_rename(self, dev: Optional[StbDevice]) -> None:
        if not dev:
            self._toast("Belum ada STB yang dipilih.")
            return
        new_name, ok = QInputDialog.getText(
            self,
            "Rename STB",
            f"Masukkan nama baru untuk {dev.preferred_ip() or dev.name}:",
            text=dev.name,
        )
        if ok and new_name.strip():
            dev.name = new_name.strip()
            self.fleet.upsert(dev)
            self._refresh_device_switcher()
            self._render_fleet_list()
            if self._active_device() and self._active_device().id == dev.id:
                self.hero_title.setText(dev.name)
            self._toast(f"Nama STB diubah menjadi '{dev.name}'.")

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

        DeviceEditorDialog(self, dev, on_saved).exec()

    def _confirm_delete_device(self, dev: StbDevice) -> None:
        res = QMessageBox.question(
            self,
            f"Hapus {dev.name}?",
            "Hapus perangkat ini dari daftar aplikasi di komputer (tidak mengubah pengaturan STB)?",
        )
        if res == QMessageBox.StandardButton.Yes:
            self.fleet.remove(dev.id)
            self._fleet_selected_ids.discard(dev.id)
            if self.cfg.active_device_id == dev.id:
                self.cfg.active_device_id = self.fleet.devices[0].id if self.fleet.devices else ""
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"{dev.name} dihapus dari daftar.")

    def _on_import_tailscale(self) -> None:
        def on_imp(devs: list[StbDevice]) -> None:
            for d in devs:
                self.fleet.upsert(d)
            if devs and not self.cfg.active_device_id:
                self.cfg.active_device_id = devs[0].id
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"{len(devs)} STB diimpor dari Tailscale.")

        TailscaleImportDialog(self, self._existing_ips(), on_imp).exec()

    def _on_scan_lan_for_fleet(self) -> None:
        def on_imp(devs: list[StbDevice]) -> None:
            for d in devs:
                self.fleet.upsert(d)
            if devs and not self.cfg.active_device_id:
                self.cfg.active_device_id = devs[0].id
                self.cfg.save()
            self._refresh_device_switcher()
            self._render_fleet_list()
            self._toast(f"{len(devs)} STB lokal ditambahkan.")

        LanScanDialog(self, self._existing_ips(), on_import=on_imp).exec()

    def _on_probe_all_fleet(self) -> None:
        if not self.fleet.devices:
            self._toast("Belum ada STB untuk diperiksa.")
            return
        total = len(self.fleet.devices)
        self.fleet_loading.set_loading(True, f"Memeriksa {total} STB Secara Paralel...", f"0 / {total} perangkat selesai diperiksa...")
        self._toast(f"Memeriksa {total} STB secara paralel...")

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
                self.bridge.fleet_probe_progress.emit(done_cnt[0], total, dev.name)
                self.bridge.fleet_row_ready.emit()

            results = probe_fleet_parallel(list(self.fleet.devices), max_workers=8, on_each=on_each)
            self.fleet.save()
            online = sum(1 for s in results.values() if s.connected)
            self.bridge.fleet_probe_done.emit(online, len(results))

        threading.Thread(target=worker, daemon=True).start()

    def _on_fleet_probe_done(self, online: int, total: int) -> None:
        self.fleet_loading.set_loading(False)
        self._toast(f"Pemeriksaan selesai: {online}/{total} STB online.")

    def _on_batch_apk(self) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, f"Pilih 1 atau Banyak APK untuk {len(devs)} STB", "", "Android Package (*.apk)")
        if not paths:
            return
        title_s = (
            f"Batch Install APK ({Path(paths[0]).name})"
            if len(paths) == 1
            else f"Batch Install Bundel ({len(paths)} APK → {len(devs)} STB)"
        )
        dlg = BatchOperationDialog(self, title_s, devs)
        dlg.show()

        def worker() -> None:
            if len(paths) == 1:
                ok_c, fail_c = batch_install_apk(
                    devs,
                    paths[0],
                    lambda d, stage, ok, msg: dlg.device_updated.emit(d.id, msg or stage, ok),
                )
            else:
                ok_c, fail_c = batch_install_apk_bundle(
                    devs,
                    paths,
                    lambda d, stage, ok, msg: dlg.device_updated.emit(d.id, msg or stage, ok),
                )
            dlg.finished_all.emit(ok_c, fail_c)
            self.bridge.log.emit(f"{title_s}: {ok_c} berhasil, {fail_c} gagal.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_tv_banner(self) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        names_preview = ", ".join(d.name for d in devs[:5]) + (f" (+{len(devs) - 5} lagi)" if len(devs) > 5 else "")
        msg_txt, ok = QInputDialog.getText(
            self,
            f"Kirim Pengumuman ke {len(devs)} TV",
            f"Target: {names_preview}\n\nIsi pesan yang akan ditampilkan sebagai banner di layar TV:",
        )
        if not ok or not msg_txt.strip():
            return
        dlg = BatchOperationDialog(self, f"Batch Pesan TV ({len(devs)} STB)", devs)
        dlg.show()

        def worker() -> None:
            ok_c, fail_c = batch_send_tv_banner(
                devs,
                "Pemberitahuan Admin STB",
                msg_txt.strip(),
                self.cfg,
                lambda d, ok_r, msg: dlg.device_updated.emit(d.id, msg, ok_r),
            )
            dlg.finished_all.emit(ok_c, fail_c)
            self.bridge.log.emit(f"Batch Pesan TV: {ok_c} berhasil, {fail_c} gagal.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_batch_push_file(self) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        fp, _ = QFileDialog.getOpenFileName(self, f"Pilih File untuk Dikirim ke {len(devs)} STB")
        if fp:
            self._run_batch_action("push_file", f"Batch Kirim File ({Path(fp).name})", file_path=fp)

    def _on_batch_reboot(self) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        if QMessageBox.question(self, f"Reboot {len(devs)} STB?", "Seluruh STB yang dicentang akan di-restart sekarang.") == QMessageBox.StandardButton.Yes:
            self._run_batch_action("reboot", f"Batch Reboot ({len(devs)} STB)")

    def _on_batch_lock(self) -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        listed = "\n".join(f"• {d.name} ({d.preferred_ip() or '-'})" for d in devs[:8])
        if len(devs) > 8:
            listed += f"\n... dan {len(devs) - 8} STB lainnya"
        box = QMessageBox(self)
        box.setWindowTitle(f"Konfirmasi Kunci {len(devs)} STB")
        box.setText(
            f"Pastikan daftar STB berikut BENAR agar tidak salah kunci:\n\n{listed}\n\n"
            "Pilih mode kunci (Tailscale & akses admin tetap aktif 100%):"
        )
        b_banner = box.addButton("Kunci + Banner Tagihan (TV Nyala)", QMessageBox.ButtonRole.DestructiveRole)
        b_sleep = box.addButton("Kunci + Sleep", QMessageBox.ButtonRole.AcceptRole)
        box.addButton("Batal", QMessageBox.ButtonRole.RejectRole)
        box.exec()
        clicked = box.clickedButton()
        if clicked == b_sleep:
            self._run_batch_action("lock", f"Batch Kunci + Sleep ({len(devs)} STB)")
        elif clicked == b_banner:
            dlg = BatchOperationDialog(self, f"Batch Kunci Banner Tagihan ({len(devs)} STB)", devs)
            dlg.show()

            def worker() -> None:
                def on_upd(dev: StbDevice, ok: bool, msg: str) -> None:
                    if ok:
                        dev.is_locked = True
                        dev.lock_mode = "banner"
                    dlg.device_updated.emit(dev.id, msg, ok)

                ok_c, fail_c = batch_billing_lock(devs, self.cfg, on_upd)
                self.fleet.save()
                dlg.finished_all.emit(ok_c, fail_c)
                self.bridge.billing_refresh.emit()
                self.bridge.log.emit(f"Batch Kunci Banner Tagihan: {ok_c} berhasil, {fail_c} gagal.")

            threading.Thread(target=worker, daemon=True).start()

    def _run_batch_action(self, action: str, title: str, file_path: str = "") -> None:
        devs = self._selected_fleet_devices()
        if not devs:
            return
        dlg = BatchOperationDialog(self, title, devs)
        dlg.show()

        def worker() -> None:
            ok_c, fail_c = batch_run_action(
                devs,
                action,
                lambda d, ok, msg: dlg.device_updated.emit(d.id, msg, ok),
                file_path=file_path,
            )
            dlg.finished_all.emit(ok_c, fail_c)
            self.bridge.log.emit(f"{title}: {ok_c} berhasil, {fail_c} gagal.")

        threading.Thread(target=worker, daemon=True).start()

    def _on_export_fleet(self) -> None:
        path, _ = QFileDialog.getSaveFileName(self, "Simpan Backup Daftar STB", "rif-stb-fleet-backup.json", "JSON (*.json)")
        if path:
            self.fleet.export_json(Path(path))
            self._toast("Daftar STB berhasil diekspor.")

    def _on_import_fleet_json(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Import Backup Daftar STB", "", "JSON (*.json)")
        if path:
            try:
                added, skipped = self.fleet.import_json(Path(path))
                self._refresh_device_switcher()
                self._render_fleet_list()
                self._render_billing_page()
                self._toast(f"Import selesai: {added} ditambah, {skipped} duplikat dilewati.")
            except Exception as exc:
                self._toast(f"Gagal membaca JSON: {exc}")

    # ------------------------------------------------------------------
    # PAGE 0B: TAGIHAN & SEWA STB (BILLING DASHBOARD FOR TECHNICIANS)
    # ------------------------------------------------------------------
    def _build_billing_page(self) -> QWidget:
        page = QWidget()
        page.setMinimumWidth(0)
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hdr.addWidget(IconBadge("key", "amber"))
        ht = QVBoxLayout()
        ht.setSpacing(2)
        t1 = QLabel("Tagihan & Monitoring Sewa STB")
        t1.setProperty("role", "pageTitle")
        t1.setWordWrap(True)
        t2 = QLabel("Pantau siapa yang telat bayar, hampir jatuh tempo, atau sudah lunas. Kunci Banner Tagihan menampilkan layar info pembayaran di TV (layar tetap hidup) dengan verifikasi ketat per STB agar tidak pernah salah kunci.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hdr.addLayout(ht, 1)
        root.addLayout(hdr)

        acts = FlowLayout(h_spacing=8, v_spacing=6)
        for lbl, kind, cb in [
            ("Kunci Semua Telat (Banner TV)", "danger", self._on_billing_lock_all_overdue),
            ("Kirim Pengingat H-3 ke TV", "primary", self._on_billing_remind_due_soon),
            ("Template Banner & Kontak Admin", "secondary", self._open_billing_template_dialog),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            acts.addWidget(b)
        root.addLayout(acts)

        # 4 KPI Cards (reflows 4x1 on wide -> 2x2 on laptop/compact!)
        self._billing_kpi_grid = QGridLayout()
        self._billing_kpi_grid.setSpacing(10)
        self._billing_kpi_cards: list[QWidget] = []

        def _make_kpi(tone: str, kicker: str) -> tuple[QLabel, QLabel]:
            card = QFrame()
            card.setProperty("kpi", tone)
            card.setMinimumWidth(0)
            cl = QVBoxLayout(card)
            cl.setContentsMargins(12, 10, 12, 10)
            cl.setSpacing(3)
            k = QLabel(kicker)
            k.setProperty("role", "kicker")
            k.setWordWrap(True)
            num = QLabel("0 STB")
            num.setProperty("role", "kpiNum")
            sub = QLabel("—")
            sub.setProperty("role", "kpiSub")
            sub.setWordWrap(True)
            cl.addWidget(k)
            cl.addWidget(num)
            cl.addWidget(sub)
            self._billing_kpi_cards.append(card)
            return num, sub

        self.kpi_overdue_num, self.kpi_overdue_sub = _make_kpi("danger", "TELAT BAYAR")
        self.kpi_soon_num, self.kpi_soon_sub = _make_kpi("amber", "SEGERA JATUH TEMPO (H-3)")
        self.kpi_active_num, self.kpi_active_sub = _make_kpi("emerald", "AKTIF / LUNAS")
        self.kpi_locked_num, self.kpi_locked_sub = _make_kpi("sky", "DIKUNCI BANNER / SLEEP")
        _reflow_grid(self._billing_kpi_grid, self._billing_kpi_cards, 4)
        root.addLayout(self._billing_kpi_grid)

        # Filter + Search Bar (wrapping pills + full-width search so it NEVER overflows!)
        fbar = QFrame()
        fbar.setProperty("card", "surface")
        fl = QVBoxLayout(fbar)
        fl.setContentsMargins(12, 9, 12, 9)
        fl.setSpacing(8)
        f_pills = FlowLayout(h_spacing=5, v_spacing=5)
        for key, lbl in [
            ("all", "Semua Sewa"),
            ("overdue", "Telat"),
            ("due_soon", "H-3"),
            ("active", "Lunas"),
            ("locked", "Terkunci"),
            ("unconfigured", "Belum Diatur"),
            ("private", "STB Pribadi"),
        ]:
            b = QPushButton(lbl)
            b.setProperty("seg", True)
            b.setProperty("active", key == "all")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._set_billing_filter(k))
            f_pills.addWidget(b)
            self._billing_filter_btns[key] = b
        fl.addLayout(f_pills)
        self.billing_search_edit = QLineEdit()
        self.billing_search_edit.setPlaceholderText("Cari nama klien, grup, no WA, atau IP...")
        self.billing_search_edit.textChanged.connect(lambda _: self._render_billing_page())
        fl.addWidget(self.billing_search_edit)
        root.addWidget(fbar)

        # List Card
        lcard = QFrame()
        lcard.setProperty("card", "surface")
        ll = QVBoxLayout(lcard)
        ll.setContentsMargins(14, 12, 14, 12)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.billing_list_host = QWidget()
        self.billing_list_lay = QVBoxLayout(self.billing_list_host)
        self.billing_list_lay.setContentsMargins(0, 0, 0, 0)
        self.billing_list_lay.setSpacing(6)
        sc.setWidget(self.billing_list_host)
        ll.addWidget(sc, 1)
        root.addWidget(lcard, 1)
        return page

    def _set_billing_filter(self, key: str) -> None:
        self._billing_filter = key
        for k, b in self._billing_filter_btns.items():
            b.setProperty("active", k == key)
            _repolish(b)
        self._render_billing_page()

    def _update_sidebar_billing_badge(self) -> None:
        if not hasattr(self, "sidebar_billing_badge"):
            return
        summary = summarize_fleet_billing(self.fleet.devices)
        if summary.overdue_count > 0:
            self.sidebar_billing_badge.setText(str(summary.overdue_count))
            self.sidebar_billing_badge.show()
        else:
            self.sidebar_billing_badge.hide()

    def _render_billing_page(self) -> None:
        self._update_sidebar_billing_badge()
        if not hasattr(self, "billing_list_lay"):
            return
        summary = summarize_fleet_billing(self.fleet.devices)
        self.kpi_overdue_num.setText(f"{summary.overdue_count} STB")
        self.kpi_overdue_sub.setText(
            f"Tertunggak: {format_rupiah(summary.overdue_amount)}" if summary.overdue_amount else "Semua lancar / tanpa tunggakan"
        )
        self.kpi_soon_num.setText(f"{summary.due_soon_count} STB")
        self.kpi_soon_sub.setText("Perlu pengingat pembayaran segera")
        self.kpi_active_num.setText(f"{summary.active_count} STB")
        self.kpi_active_sub.setText(
            f"Estimasi aktif: {format_rupiah(summary.active_revenue)}/bln" if summary.active_revenue else "Tarif belum diisi"
        )
        self.kpi_locked_num.setText(f"{summary.locked_total_count} STB")
        self.kpi_locked_sub.setText(f"{summary.locked_banner_count} mode Banner TV aktif")

        rental_devs = [d for d in self.fleet.devices if not getattr(d, "exclude_from_billing", False)]
        self._billing_filter_btns["all"].setText(f"Semua Sewa ({len(rental_devs)})")
        self._billing_filter_btns["overdue"].setText(f"Telat ({summary.overdue_count})")
        self._billing_filter_btns["due_soon"].setText(f"H-3 ({summary.due_soon_count})")
        self._billing_filter_btns["active"].setText(f"Lunas ({summary.active_count})")
        self._billing_filter_btns["locked"].setText(f"Terkunci ({summary.locked_total_count})")
        self._billing_filter_btns["unconfigured"].setText(f"Belum Diatur ({summary.unconfigured_count})")
        self._billing_filter_btns["private"].setText(f"STB Pribadi ({summary.private_count})")

        _clear_layout(self.billing_list_lay)
        q = self.billing_search_edit.text().strip().lower()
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

        if not rows_data:
            ph = QLabel("Belum ada STB sesuai filter. Tambahkan STB & atur tanggal jatuh tempo sewa di menu Daftar STB atau klik 'Edit'.")
            ph.setProperty("role", "muted")
            ph.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ph.setWordWrap(True)
            ph.setContentsMargins(20, 32, 20, 32)
            self.billing_list_lay.addWidget(ph)
            self.billing_list_lay.addStretch(1)
            return

        self._billing_row_splits = []
        bill_vert = self._content_width() < 900
        for _, _, dev, ev in rows_data:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QBoxLayout(
                QBoxLayout.Direction.TopToBottom if bill_vert else QBoxLayout.Direction.LeftToRight,
                row,
            )
            rl.setContentsMargins(12, 9, 12, 9)
            rl.setSpacing(8)
            self._billing_row_splits.append(rl)

            info_top = QHBoxLayout()
            info_top.setSpacing(10)
            info_top.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            tone = "coral" if ev.is_overdue else ("amber" if ev.is_due_soon else ("emerald" if ev.status == "active" else "sky"))
            info_top.addWidget(IconBadge("key", tone, small=True), 0, Qt.AlignmentFlag.AlignVCenter)

            col = QVBoxLayout()
            col.setSpacing(3)
            l1 = FlowLayout(h_spacing=6, v_spacing=4)
            nm = QLabel(dev.name)
            nm.setProperty("role", "cardTitle")
            grp = QLabel(dev.group or "Umum")
            grp.setProperty("badge", "user")
            b_ev = QLabel(ev.badge_text)
            b_ev.setProperty("badge", "offline" if ev.is_overdue else ("amber" if ev.is_due_soon else ("online" if ev.status == "active" else "neutral")))
            l1.addWidget(nm)
            l1.addWidget(grp)
            l1.addWidget(b_ev)
            if dev.is_locked:
                lb = QLabel("Terkunci Banner TV" if dev.lock_mode == "banner" else "Terkunci Sleep")
                lb.setProperty("badge", "offline")
                l1.addWidget(lb)
            col.addLayout(l1)

            meta_parts = [ev.detail_text]
            if dev.rental_price:
                meta_parts.append(f"Tarif: {format_rupiah(dev.rental_price)}/{dev.rental_cycle_days or 30}h")
            if dev.customer_phone:
                meta_parts.append(f"WA: {dev.customer_phone}")
            if dev.last_paid_date:
                meta_parts.append(f"Bayar terakhir: {format_date_id(parse_iso_date(dev.last_paid_date))}")
            meta_parts.append(dev.preferred_ip() or "Belum ada IP")
            sub = QLabel("  •  ".join(meta_parts))
            sub.setProperty("role", "muted")
            sub.setWordWrap(True)
            col.addWidget(sub)
            info_top.addLayout(col, 1)
            rl.addLayout(info_top, 1)

            acts = FlowLayout(h_spacing=6, v_spacing=5)
            b_paid = _make_btn(f"Lunas (+{dev.rental_cycle_days or 30}h)", "emerald")
            b_paid.clicked.connect(lambda _=False, d=dev: self._on_billing_mark_paid(d))
            acts.addWidget(b_paid)

            if dev.is_locked:
                b_lk = _make_btn("Buka Kunci", "primary")
                b_lk.clicked.connect(lambda _=False, d=dev: self._on_billing_toggle_lock(d, unlock=True))
            else:
                b_lk = _make_btn("Kunci Banner", "danger")
                b_lk.clicked.connect(lambda _=False, d=dev: self._on_billing_toggle_lock(d, unlock=False))
            acts.addWidget(b_lk)

            b_rem = _make_btn("Ingatkan", "secondary")
            b_rem.setToolTip("Kirim banner pengingat sopan ke layar TV (tanpa mengunci app)")
            b_rem.clicked.connect(lambda _=False, d=dev: self._on_billing_send_reminder(d))
            acts.addWidget(b_rem)

            b_ed = _make_btn("Edit", "secondary")
            b_ed.clicked.connect(lambda _=False, d=dev: self._open_device_editor(d))
            acts.addWidget(b_ed)

            is_priv_dev = bool(getattr(dev, "exclude_from_billing", False))
            b_priv = _make_btn("Masuk Sewa" if is_priv_dev else "Pribadi", "secondary")
            b_priv.setToolTip(
                "Masukkan kembali STB ini ke daftar sewa"
                if is_priv_dev
                else "Tandai sebagai STB Pribadi (keluarkan dari daftar sewa)"
            )
            b_priv.clicked.connect(lambda _=False, d=dev: self._toggle_device_billing_exclude(d))
            acts.addWidget(b_priv)
            rl.addLayout(acts)
            rl.setAlignment(acts, Qt.AlignmentFlag.AlignVCenter)

            self.billing_list_lay.addWidget(row)
        self.billing_list_lay.addStretch(1)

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
        extra = "\n\nSTB sedang TERKUNCI — aplikasi juga akan otomatis dibuka kuncinya & banner ditutup!" if dev.is_locked else ""
        if QMessageBox.question(
            self,
            f"Tandai Lunas — {dev.name}?",
            f"Perangkat: {dev.name} ({dev.preferred_ip() or '-'})\nTarif: {format_rupiah(dev.rental_price)}\nPerpanjang +{cycle} hari.{extra}",
        ) != QMessageBox.StandardButton.Yes:
            return
        was_locked = dev.is_locked
        new_due = mark_device_paid(dev, extra_days=cycle)
        self.fleet.save()
        self._render_fleet_list()
        self._render_billing_page()
        self._toast(f"{dev.name} ditandai LUNAS s/d {format_date_id(parse_iso_date(new_due))}!")
        if was_locked:
            self._on_billing_toggle_lock(dev, unlock=True, skip_confirm=True)

    def _on_billing_toggle_lock(self, dev: StbDevice, unlock: bool, skip_confirm: bool = False) -> None:
        ev = evaluate_billing(dev)
        if not skip_confirm:
            body = (
                f"Perangkat : {dev.name}\nGrup      : {dev.group or 'Umum'}\n"
                f"Alamat IP : {dev.preferred_ip() or '-'}\nStatus    : {ev.detail_text}\n\n"
                + (
                    "Semua aplikasi hiburan akan dipulihkan & banner TV ditutup."
                    if unlock
                    else "Aplikasi hiburan pada STB INI SAJA akan dibekukan & layar TV tetap menyala menampilkan Banner Jatuh Tempo. STB lain tidak akan terpengaruh."
                )
            )
            if QMessageBox.question(self, f"{'Buka Kunci' if unlock else 'Kunci Banner Jatuh Tempo'} — {dev.name}?", body) != QMessageBox.StandardButton.Yes:
                return

        def worker() -> None:
            st = probe_device(dev)
            if not st.connected:
                self.bridge.toast.emit(f"{dev.name} sedang offline ({st.error or 'tidak terjangkau'}).")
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
            self.bridge.billing_refresh.emit()
            self.bridge.toast.emit(f"[{dev.name}] {msg}")
            self.bridge.log.emit(f"[{'OK' if ok else 'ERR'}] {dev.name}: {msg}")

        self._toast(f"{'Membuka kunci' if unlock else 'Mengunci dengan Banner TV'} {dev.name}...")
        threading.Thread(target=worker, daemon=True).start()

    def _on_billing_send_reminder(self, dev: StbDevice) -> None:
        ev = evaluate_billing(dev)

        def worker() -> None:
            st = probe_device(dev)
            if not st.connected:
                self.bridge.toast.emit(f"{dev.name} sedang offline.")
                return
            ok, msg = show_tv_banner(
                st.serial,
                title="PENGINGAT PERPANJANGAN SEWA STB",
                message=f"Pengingat ramah: masa sewa STB {dev.name} jatuh tempo pada {ev.due_date_str}. Mohon konfirmasi pembayaran ke admin.",
                theme="announcement",
                customer_name=dev.name,
                due_date_text=ev.due_date_str,
                amount_text=format_rupiah(dev.rental_price),
                admin_name=self.cfg.billing_admin_name,
                admin_contact=self.cfg.billing_admin_contact,
                image_path=self.cfg.billing_banner_image,
            )
            self.bridge.toast.emit(f"[{dev.name}] {msg}")

        self._toast(f"Mengirim pengingat ke layar TV {dev.name}...")
        threading.Thread(target=worker, daemon=True).start()

    def _on_billing_lock_all_overdue(self) -> None:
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
        if QMessageBox.question(
            self,
            f"Kunci Banner {len(targets)} STB Telat Bayar?",
            f"Hanya daftar STB TELAT BAYAR berikut yang akan dikunci dengan Banner Jatuh Tempo:\n\n{listed}\n\nSTB lain yang Lunas tidak disentuh.",
        ) != QMessageBox.StandardButton.Yes:
            return
        dlg = BatchOperationDialog(self, f"Kunci Banner Telat Bayar ({len(targets)} STB)", targets)
        dlg.show()

        def worker() -> None:
            def on_upd(dev: StbDevice, ok: bool, msg: str) -> None:
                if ok:
                    dev.is_locked = True
                    dev.lock_mode = "banner"
                dlg.device_updated.emit(dev.id, msg, ok)

            ok_c, fail_c = batch_billing_lock(targets, self.cfg, on_upd)
            self.fleet.save()
            dlg.finished_all.emit(ok_c, fail_c)
            self.bridge.billing_refresh.emit()

        threading.Thread(target=worker, daemon=True).start()

    def _on_billing_remind_due_soon(self) -> None:
        targets = [
            d for d in self.fleet.devices
            if not getattr(d, "exclude_from_billing", False) and evaluate_billing(d).is_due_soon
        ]
        if not targets:
            self._toast("Tidak ada STB yang jatuh tempo dalam 3 hari ke depan (H-3).")
            return
        dlg = BatchOperationDialog(self, f"Kirim Pengingat H-3 ({len(targets)} STB)", targets)
        dlg.show()

        def worker() -> None:
            ok_c, fail_c = batch_send_tv_banner(
                targets,
                "PENGINGAT JATUH TEMPO SEWA STB",
                "Masa sewa STB Anda akan segera berakhir. Mohon lakukan perpanjangan sebelum jatuh tempo agar layanan tetap lancar.",
                self.cfg,
                lambda d, ok, msg: dlg.device_updated.emit(d.id, msg, ok),
                image_path=self.cfg.billing_banner_image,
            )
            dlg.finished_all.emit(ok_c, fail_c)

        threading.Thread(target=worker, daemon=True).start()

    def _open_billing_template_dialog(self) -> None:
        d = QDialog(self)
        d.setWindowTitle("Template Banner Jatuh Tempo & Foto QRIS")
        d.resize(540, 380)
        lay = QVBoxLayout(d)
        form = QFormLayout()
        e_admin = QLineEdit(self.cfg.billing_admin_name)
        e_contact = QLineEdit(self.cfg.billing_admin_contact)
        e_contact.setPlaceholderText("No. WA / Info Rekening / QRIS")
        e_title = QLineEdit(self.cfg.billing_banner_title)
        e_msg = QLineEdit(self.cfg.billing_banner_message)
        form.addRow("Nama Admin:", e_admin)
        form.addRow("Kontak WA / Bayar:", e_contact)
        form.addRow("Judul Banner TV:", e_title)
        form.addRow("Pesan Tagihan TV:", e_msg)

        img_state = {"path": self.cfg.billing_banner_image or ""}
        img_row = QHBoxLayout()
        img_lbl = QLabel(
            Path(img_state["path"]).name if (img_state["path"] and Path(img_state["path"]).exists()) else "Belum ada foto QRIS"
        )
        img_lbl.setProperty("role", "muted")
        b_pick = _make_btn("Upload Foto QRIS", "primary")
        b_clr = _make_btn("Hapus", "secondary")
        b_clr.setVisible(bool(img_state["path"]))

        def pick_qris() -> None:
            p, _ = QFileDialog.getOpenFileName(d, "Pilih Foto QRIS / Rekening", "", "Gambar (*.png *.jpg *.jpeg *.webp)")
            if p:
                img_state["path"] = p
                img_lbl.setText(Path(p).name)
                b_clr.show()

        def clr_qris() -> None:
            img_state["path"] = ""
            img_lbl.setText("Belum ada foto QRIS")
            b_clr.hide()

        b_pick.clicked.connect(pick_qris)
        b_clr.clicked.connect(clr_qris)
        img_row.addWidget(img_lbl, 1)
        img_row.addWidget(b_pick)
        img_row.addWidget(b_clr)
        form.addRow("Foto QRIS (TV):", img_row)

        lay.addLayout(form)
        lay.addStretch(1)
        br = QHBoxLayout()
        br.addStretch(1)
        bc = _make_btn("Batal", "secondary")
        bc.clicked.connect(d.reject)
        bs = _make_btn("Simpan Template", "primary")

        def do_save() -> None:
            self.cfg.billing_admin_name = e_admin.text().strip() or "Admin Layanan STB"
            self.cfg.billing_admin_contact = e_contact.text().strip()
            self.cfg.billing_banner_title = e_title.text().strip() or "LAYANAN STB DITANGGUHKAN"
            self.cfg.billing_banner_message = e_msg.text().strip() or self.cfg.billing_banner_message
            self.cfg.billing_banner_image = img_state["path"]
            self.cfg.save()
            self._apply_config_to_widgets()
            self._toast("Template Banner Tagihan & Foto QRIS tersimpan.")
            d.accept()

        bs.clicked.connect(do_save)
        br.addWidget(bc)
        br.addWidget(bs)
        lay.addLayout(br)
        d.exec()

    # ------------------------------------------------------------------
    # PAGE 1: 1-CLICK TAILSCALE & MAGISK PROVISIONING WIZARD
    # ------------------------------------------------------------------
    def _build_provision_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        hdr = QFrame()
        hdr.setProperty("card", "surface")
        hl = QHBoxLayout(hdr)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(14)
        hl.addWidget(IconBadge("vpn", "emerald"))
        ht = QVBoxLayout()
        ht.setSpacing(3)
        t1 = QLabel("Setup STB Baru — Remote Tailscale 1-Klik")
        t1.setProperty("role", "pageTitle")
        t2 = QLabel("Pasang Tailscale daemon + auto-start Magisk secara otomatis di STB klien (0 sentuh /system, anti-bootloop). Binary di-cache lokal agar setup 20+ STB cukup unduh sekali.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hl.addLayout(ht, 1)
        b_guide = _make_btn("Panduan Lengkap", "primary")
        b_guide.clicked.connect(self._on_show_tailscale_guide)
        hl.addWidget(b_guide)
        root.addWidget(hdr)

        # Step 0: 1-Click Tailscale Web Admin Shortcuts (Desktop App vs Web Console)
        s0 = QFrame()
        s0.setProperty("card", "surface")
        s0l = QVBoxLayout(s0)
        s0l.setContentsMargins(16, 14, 16, 14)
        s0l.setSpacing(9)
        s0h = QHBoxLayout()
        s0h.addWidget(IconBadge("vpn", "teal", small=True))
        k0 = QLabel("LANGKAH 0 — BUAT TAG & AUTH KEY DI WEB TAILSCALE (BUKAN DI APLIKASI WINDOWS)")
        k0.setProperty("role", "kicker")
        s0h.addWidget(k0, 1)
        s0l.addLayout(s0h)

        s0_desc = QLabel(
            "Aplikasi Tailscale di Windows cuma untuk menyambungkan PC. Pembuatan tag:stb (Access controls → JSON editor) "
            "dan Reusable Auth Key (Settings → Keys) dilakukan di Web Admin Console — klik tombol cepat di bawah:"
        )
        s0_desc.setProperty("role", "muted")
        s0_desc.setWordWrap(True)
        s0l.addWidget(s0_desc)

        s0_row = QHBoxLayout()
        s0_row.setSpacing(8)
        b_ts_pc = _make_btn("Pasang Tailscale PC", "secondary")
        b_ts_pc.clicked.connect(self._on_install_tailscale_pc)
        b_ts_login = _make_btn("Login Tailscale PC (CLI)", "emerald")
        b_ts_login.clicked.connect(self._on_login_tailscale_pc)
        b_mach = _make_btn("Buka Daftar Mesin Tailscale", "secondary")
        b_mach.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/machines"))
        s0_row.addWidget(b_ts_pc)
        s0_row.addWidget(b_ts_login)
        s0_row.addWidget(b_mach)
        s0_row.addStretch(1)
        s0l.addLayout(s0_row)

        s0_note = QLabel(
            "Alur Super Simpel (Mode Pemula): 1) Pasang & login Tailscale di PC • 2) Scan/pilih STB di Wi-Fi/LAN yang sama • 3) Klik 'Pasang Tailscale (Login Browser 1-Klik)' → klik 'Connect' di browser → SELESAI! Tanpa bikin Auth Key & tanpa edit JSON."
        )
        s0_note.setStyleSheet("font-size: 11px; color: #94a3b8;")
        s0_note.setWordWrap(True)
        s0l.addWidget(s0_note)
        root.addWidget(s0)

        # Step 1
        s1 = QFrame()
        s1.setProperty("card", "surface")
        s1l = QVBoxLayout(s1)
        s1l.setContentsMargins(16, 14, 16, 14)
        s1l.setSpacing(10)
        s1h = QHBoxLayout()
        s1h.addWidget(IconBadge("fleet", "sky", small=True))
        k1 = QLabel("LANGKAH 1 — PILIH STB DI WI-FI / HOTSPOT / LAN YANG SAMA")
        k1.setProperty("role", "kicker")
        s1h.addWidget(k1, 1)
        s1l.addLayout(s1h)

        ip_row = QHBoxLayout()
        ip_row.setSpacing(8)
        self.prov_ip_edit = QLineEdit()
        self.prov_ip_edit.setPlaceholderText("IP Lokal STB (mis. 192.168.1.10)")
        self.prov_port_edit = QLineEdit("5555")
        self.prov_port_edit.setFixedWidth(72)
        b_scan = _make_btn("Scan LAN / Wi-Fi", "secondary")
        b_scan.clicked.connect(self._on_prov_scan_lan)
        b_chk = _make_btn("Cek Kesiapan STB", "primary")
        b_chk.clicked.connect(self._on_prov_check)
        ip_row.addWidget(self.prov_ip_edit, 1)
        ip_row.addWidget(self.prov_port_edit)
        ip_row.addWidget(b_scan)
        ip_row.addWidget(b_chk)
        s1l.addLayout(ip_row)

        self.prov_check_lbl = QLabel("Sambungkan laptop & STB ke Wi-Fi / Hotspot HP / LAN yang sama, lalu klik Scan atau Cek Kesiapan.")
        self.prov_check_lbl.setProperty("role", "muted")
        self.prov_check_lbl.setWordWrap(True)
        s1l.addWidget(self.prov_check_lbl)

        self.prov_check_loading = ModernLoadingBannerWidget(
            "Memeriksa Kesiapan STB...",
            "Mengecek ADB, arsitektur CPU, status root Magisk, dan Tailscale...",
        )
        s1l.addWidget(self.prov_check_loading)
        root.addWidget(s1)

        # Step 2 (Pemula Login Browser 1-Klik vs Teknisi Massal Auth Key)
        s2 = QFrame()
        s2.setProperty("card", "surface")
        s2l = QVBoxLayout(s2)
        s2l.setContentsMargins(16, 14, 16, 14)
        s2l.setSpacing(10)
        s2h = QHBoxLayout()
        s2h.addWidget(IconBadge("vpn", "emerald", small=True))
        k2 = QLabel("LANGKAH 2 — IDENTITAS STB & METODE LOGIN TAILSCALE")
        k2.setProperty("role", "kicker")
        s2h.addWidget(k2, 1)
        s2l.addLayout(s2h)

        msw = FlowLayout(h_spacing=8, v_spacing=6)
        self.prov_mode_browser_btn = QPushButton("Mode Pemula — Login Browser 1-Klik (0 Auth Key)")
        self.prov_mode_browser_btn.setProperty("modePill", True)
        self.prov_mode_browser_btn.setProperty("active", True)
        self.prov_mode_browser_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prov_mode_browser_btn.clicked.connect(lambda: self._set_prov_auth_mode("browser"))

        self.prov_mode_key_btn = QPushButton("Mode Teknisi Massal — Pakai Auth Key (10–100+ STB)")
        self.prov_mode_key_btn.setProperty("modePill", True)
        self.prov_mode_key_btn.setProperty("active", False)
        self.prov_mode_key_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.prov_mode_key_btn.clicked.connect(lambda: self._set_prov_auth_mode("authkey"))
        msw.addWidget(self.prov_mode_browser_btn)
        msw.addWidget(self.prov_mode_key_btn)
        s2l.addLayout(msw)

        self.prov_mode_hint = QLabel(
            "Disarankan untuk semua pengguna: tidak perlu buat Auth Key atau edit JSON! Cukup klik Pasang di bawah, browser otomatis terbuka, lalu klik 'Connect'."
        )
        self.prov_mode_hint.setProperty("role", "muted")
        self.prov_mode_hint.setWordWrap(True)
        s2l.addWidget(self.prov_mode_hint)

        self._prov_grid = QGridLayout()
        self._prov_grid.setSpacing(10)
        self._prov_field_widgets: list[QWidget] = []
        self.prov_name_edit = QLineEdit()
        self.prov_name_edit.setPlaceholderText("Nama Klien (mis. STB Ruang Tamu / Pak Budi)")
        self.prov_group_edit = QLineEdit("Klien")
        self.prov_host_edit = QLineEdit()
        self.prov_host_edit.setPlaceholderText("Hostname Tailscale (mis. stb-pak-budi)")
        self.prov_tags_edit = QLineEdit()
        self.prov_tags_edit.setPlaceholderText("Opsional Tag (mis. tag:stb — bebas expiry!)")

        for lbl, w in [
            ("Nama di Daftar Aplikasi", self.prov_name_edit),
            ("Grup / Lokasi", self.prov_group_edit),
            ("Hostname Tailscale", self.prov_host_edit),
        ]:
            wrap = QWidget()
            box = QVBoxLayout(wrap)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(4)
            kl = QLabel(lbl)
            kl.setProperty("role", "kvKey")
            box.addWidget(kl)
            box.addWidget(w)
            self._prov_field_widgets.append(wrap)
        _reflow_grid(self._prov_grid, self._prov_field_widgets, 2)
        s2l.addLayout(self._prov_grid)

        self.prov_authkey_wrap = QFrame()
        self.prov_authkey_wrap.setProperty("card", "subPanel")
        self.prov_authkey_wrap.hide()
        akl = QVBoxLayout(self.prov_authkey_wrap)
        akl.setContentsMargins(12, 10, 12, 10)
        akl.setSpacing(8)
        ak_btns = FlowLayout(h_spacing=6, v_spacing=6)
        b_acl = _make_btn("1. Buka Web JSON Editor", "secondary")
        b_acl.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/acls/file"))
        b_copy = _make_btn("2. Salin JSON tag:stb", "primary")
        b_copy.clicked.connect(self._on_copy_tag_json)
        b_keys = _make_btn("3. Buat Auth Key di Web", "emerald")
        b_keys.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/settings/keys"))
        ak_btns.addWidget(b_acl)
        ak_btns.addWidget(b_copy)
        ak_btns.addWidget(b_keys)
        akl.addLayout(ak_btns)
        kl_tag = QLabel("Tailscale Tag (Opsional — kosongkan jika Auth Key sudah dibekali tag:stb di Web Admin):")
        kl_tag.setProperty("role", "kvKey")
        akl.addWidget(kl_tag)
        akl.addWidget(self.prov_tags_edit)
        kl_key = QLabel("Tailscale Reusable Auth Key (rahasia — hanya di RAM sesi ini, tidak pernah disimpan ke disk):")
        kl_key.setProperty("role", "kvKey")
        akl.addWidget(kl_key)
        key_row = QHBoxLayout()
        key_row.setSpacing(6)
        self.prov_key_edit = QLineEdit()
        self.prov_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.prov_key_edit.setPlaceholderText("tskey-auth-...")
        self.prov_key_toggle = _make_btn("Lihat", "secondary")
        self.prov_key_toggle.setCheckable(True)
        self.prov_key_toggle.toggled.connect(
            lambda checked: (
                self.prov_key_edit.setEchoMode(QLineEdit.EchoMode.Normal if checked else QLineEdit.EchoMode.Password),
                self.prov_key_toggle.setText("Tutup" if checked else "Lihat"),
            )
        )
        b_clr_key = _make_btn("Bersihkan", "secondary")
        b_clr_key.clicked.connect(lambda: self.prov_key_edit.clear())
        key_row.addWidget(self.prov_key_edit, 1)
        key_row.addWidget(self.prov_key_toggle)
        key_row.addWidget(b_clr_key)
        akl.addLayout(key_row)
        s2l.addWidget(self.prov_authkey_wrap)

        ar = FlowLayout(h_spacing=8, v_spacing=6)
        self.prov_run_btn = _make_btn("Pasang Tailscale (Login Browser 1-Klik)", "emerald")
        self.prov_run_btn.clicked.connect(self._on_prov_run)
        b_rm = _make_btn("Hapus Tailscale dari STB", "danger")
        b_rm.clicked.connect(self._on_prov_remove_ts)
        ar.addWidget(self.prov_run_btn)
        ar.addWidget(b_rm)
        s2l.addLayout(ar)
        root.addWidget(s2)

        # Progress Card + Interactive Browser Login Card
        self.prov_prog_card = QFrame()
        self.prov_prog_card.setProperty("card", "surface")
        self.prov_prog_card.hide()
        pl = QVBoxLayout(self.prov_prog_card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(8)
        pt = QHBoxLayout()
        self.prov_stage_lbl = QLabel("Menyiapkan...")
        self.prov_stage_lbl.setProperty("role", "cardTitle")
        self.prov_stage_lbl.setWordWrap(True)
        self.prov_pct_lbl = QLabel("0%")
        self.prov_pct_lbl.setProperty("role", "monoChip")
        pt.addWidget(self.prov_stage_lbl, 1)
        pt.addWidget(self.prov_pct_lbl)
        pl.addLayout(pt)
        self.prov_bar = QProgressBar()
        self.prov_bar.setRange(0, 100)
        pl.addWidget(self.prov_bar)

        self.prov_auth_box = QFrame()
        self.prov_auth_box.setProperty("card", "updateHeroAvail")
        self.prov_auth_box.hide()
        pal = QVBoxLayout(self.prov_auth_box)
        pal.setContentsMargins(12, 10, 12, 10)
        pal.setSpacing(6)
        pa_t = QLabel("Klik tombol 'Connect' pada halaman Tailscale yang baru terbuka di browser Anda!")
        pa_t.setProperty("role", "cardTitle")
        pa_t.setWordWrap(True)
        self.prov_auth_url_lbl = QLabel("")
        self.prov_auth_url_lbl.setProperty("role", "monoChip")
        self.prov_auth_url_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        pa_r = QHBoxLayout()
        b_oa = _make_btn("Buka Link di Browser", "primary")
        b_oa.clicked.connect(lambda: self._prov_last_auth_url and self._open_web_url(self._prov_last_auth_url))
        b_ca = _make_btn("Salin Link (untuk HP)", "secondary")
        b_ca.clicked.connect(self._on_copy_prov_auth_url)
        pa_r.addWidget(b_oa)
        pa_r.addWidget(b_ca)
        pa_r.addStretch(1)
        pal.addWidget(pa_t)
        pal.addWidget(self.prov_auth_url_lbl)
        pal.addLayout(pa_r)
        pl.addWidget(self.prov_auth_box)

        self.prov_result_lbl = QLabel("")
        self.prov_result_lbl.setWordWrap(True)
        self.prov_result_lbl.hide()
        pl.addWidget(self.prov_result_lbl)

        self.prov_expiry_btn = _make_btn("Jadikan Permanen (Buka Web Tailscale → klik ⋯ → Disable key expiry)", "primary")
        self.prov_expiry_btn.hide()
        self.prov_expiry_btn.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/machines"))
        pl.addWidget(self.prov_expiry_btn)
        root.addWidget(self.prov_prog_card)

        root.addStretch(1)
        return _make_scroll_page(host)

    def _open_web_url(self, url: str) -> None:
        try:
            webbrowser.open(url)
            self._toast("Membuka halaman Tailscale Web Admin Console di browser...")
        except Exception as exc:
            self._toast(f"Gagal membuka browser: {exc}")

    def _on_copy_tag_json(self) -> None:
        snippet = '"tagOwners": {\n  "tag:stb": ["autogroup:admin"]\n},'
        QApplication.clipboard().setText(snippet)
        self._toast("JSON tag:stb disalin! Tempel di Access controls → JSON editor lalu klik Save.")

    def _on_show_tailscale_guide(self) -> None:
        guide = (
            "PANDUAN CEPAT SETUP TAILSCALE (WEB ADMIN CONSOLE TERBARU)\n"
            "══════════════════════════════════════════════════════════════\n\n"
            "PENTING — BEDA APLIKASI TAILSCALE WINDOWS VS WEB ADMIN CONSOLE:\n"
            "• Aplikasi Tailscale Desktop di Windows hanya menampilkan Devices &\n"
            "  Settings (fungsinya cuma menyambungkan PC ke akun Tailscale kamu).\n"
            "• Pembuatan tag:stb dan Auth Key dilakukan lewat BROWSER di\n"
            "  Web Admin Console (https://login.tailscale.com/admin).\n\n"
            "1. PASANG & LOGIN TAILSCALE DI WINDOWS (CUKUP SEKALI)\n"
            "   • Daftar gratis di https://tailscale.com (bisa login Google/GitHub).\n"
            "   • Install Tailscale for Windows (https://tailscale.com/download/windows)\n"
            "     lalu login akun kamu di ikon tray pojok kanan bawah.\n\n"
            "2. BUAT TAG PERMANEN (Access controls -> JSON editor)\n"
            "   • Klik tombol '1. Buka Web JSON Editor' (atau buka\n"
            "     https://login.tailscale.com/admin/acls/file).\n"
            "   • Di menu kiri Web Admin Console terbaru: Access controls -> JSON editor.\n"
            "   • Klik '2. Salin JSON tag:stb', tempel di dalam blok { ... } lalu Save:\n"
            '       "tagOwners": {\n'
            '         "tag:stb": ["autogroup:admin"]\n'
            "       },\n"
            "   • Catatan ACL bawaan: Selama aturan default Tailscale belum dihapus,\n"
            "     PC Windows langsung bisa mengakses STB ber-tag:stb tanpa aturan baru.\n\n"
            "3. BUAT REUSABLE AUTH KEY (Settings -> Keys)\n"
            "   • Klik tombol '3. Buka Web Buat Auth Key' (atau buka\n"
            "     https://login.tailscale.com/admin/settings/keys).\n"
            "   • Klik 'Generate auth key...':\n"
            "     - Centang Reusable (1 kunci untuk banyak STB)\n"
            "     - Centang Tags -> pilih tag:stb\n"
            "     - Salin kunci (tskey-auth-...)\n"
            "   • Catatan masa berlaku 90 hari: Yang expired cuma kunci untuk\n"
            "     mendaftarkan STB BARU. STB yang sudah terdaftar dengan tag:stb\n"
            "     tetap aktif PERMANEN (Key expiry: Never) dan tidak perlu daftar ulang!\n\n"
            "4. PASANG DI STB (1 KLIK — WI-FI / HOTSPOT / LAN)\n"
            "   • Sambungkan PC & STB ke Wi-Fi / Hotspot HP / LAN yang sama.\n"
            "   • Klik 'Scan LAN / Wi-Fi' -> pilih STB -> klik 'Cek Kesiapan STB'.\n"
            "   • Isi Nama Klien, Grup, Hostname, Tag (tag:stb), dan tempel Auth Key.\n"
            "   • Klik 'Pasang Tailscale di STB (1-Klik)'.\n"
            "   • Catatan STB Non-Root: Fitur 1-Klik daemon auto-start butuh Magisk.\n"
            "     Untuk STB non-root, cukup pasang aplikasi Tailscale Android biasa\n"
            "     di STB lalu tambahkan IP 100.x.x.x-nya di Daftar STB.\n"
        )
        TextViewerDialog(self, "Panduan Setup Tailscale — RIF STB Control", guide).exec()

    def _on_prov_scan_lan(self) -> None:
        def on_pick(ip: str, model: str) -> None:
            self.prov_ip_edit.setText(ip)
            if not self.prov_name_edit.text().strip():
                self.prov_name_edit.setText(f"{model} ({ip.split('.')[-1]})")
            if not self.prov_host_edit.text().strip():
                slug = model.lower().replace(" ", "-")[:18]
                self.prov_host_edit.setText(f"stb-{slug}-{ip.split('.')[-1]}")
            self._on_prov_check()

        LanScanDialog(self, set(), on_pick_ip=on_pick).exec()

    def _safe_prov_port(self) -> int:
        try:
            p = int(self.prov_port_edit.text().strip() or "5555")
            return max(1, min(65535, p))
        except ValueError:
            return 5555

    def _on_prov_check(self) -> None:
        ip = self.prov_ip_edit.text().strip()
        port = self._safe_prov_port()
        if not ip:
            self._toast("Isi IP lokal STB terlebih dahulu.")
            return
        self.prov_check_lbl.setText(f"Memeriksa {ip}:{port}...")
        self.prov_check_loading.set_loading(True, f"Memeriksa {ip}:{port}...", "Mengecek ADB, chipset, Magisk, & Tailscale...")
        threading.Thread(target=lambda: self.bridge.prov_check_done.emit(inspect_stb_for_provisioning(ip, port)), daemon=True).start()

    def _on_prov_check_done(self, chk: ProvisionCheck) -> None:
        self.prov_check_loading.set_loading(False)
        if not chk.reachable:
            self.prov_check_lbl.setText(f"Gagal: {chk.error}")
            return
        root_s = f"Root OK ({chk.magisk_ver})" if chk.is_rooted else "BELUM ROOT (Perlu Magisk untuk Tailscale daemon)"
        ts_s = f"Tailscale aktif ({chk.tailscale_ip})" if chk.tailscale_running else ("Terpasang (idle)" if chk.tailscale_installed else "Belum terpasang")
        self.prov_check_lbl.setText(
            f"Siap: {chk.model} • {chk.android_ver} (SDK {chk.sdk_int}) • Arch: {chk.abi} ({chk.ts_arch}) • {root_s} • {ts_s}"
        )

    def _set_prov_auth_mode(self, mode: str) -> None:
        self._prov_auth_mode = "authkey" if mode == "authkey" else "browser"
        is_key = self._prov_auth_mode == "authkey"
        self.prov_authkey_wrap.setVisible(is_key)
        self.prov_mode_browser_btn.setProperty("active", not is_key)
        self.prov_mode_key_btn.setProperty("active", is_key)
        _repolish(self.prov_mode_browser_btn)
        _repolish(self.prov_mode_key_btn)
        if is_key:
            self.prov_mode_hint.setText(
                "Mode Teknisi Massal: pakai Reusable Auth Key (+ opsional tag:stb) agar bisa pasang 10–100+ STB tanpa klik browser berulang kali."
            )
            self.prov_run_btn.setText("Pasang Tailscale (Auth Key 1-Klik)")
        else:
            self.prov_mode_hint.setText(
                "Disarankan untuk semua pengguna: tidak perlu buat Auth Key atau edit JSON! Cukup klik Pasang di bawah, browser otomatis terbuka, lalu klik 'Connect'."
            )
            self.prov_run_btn.setText("Pasang Tailscale (Login Browser 1-Klik)")

    def _on_copy_prov_auth_url(self) -> None:
        if not self._prov_last_auth_url:
            return
        QApplication.clipboard().setText(self._prov_last_auth_url)
        self._toast("Link login Tailscale disalin! Tempel di browser HP/PC lalu klik Connect.")

    def _on_prov_auth_url(self, url: str) -> None:
        self._prov_last_auth_url = url
        self.prov_auth_url_lbl.setText(url)
        self.prov_auth_box.show()
        self._log(f"Link login Tailscale STB siap: {url}")
        self._open_web_url(url)

    def _on_prov_run(self) -> None:
        if self._provisioning:
            return
        ip = self.prov_ip_edit.text().strip()
        port = self._safe_prov_port()
        name = self.prov_name_edit.text().strip() or f"STB {ip}"
        group = self.prov_group_edit.text().strip() or "Klien"
        hostname = self.prov_host_edit.text().strip() or name
        mode = self._prov_auth_mode
        tags = self.prov_tags_edit.text().strip() if mode == "authkey" else ""
        auth_key = self.prov_key_edit.text().strip() if mode == "authkey" else ""
        if not ip:
            self._toast("Isi IP lokal STB terlebih dahulu.")
            return
        if mode == "authkey" and not auth_key.startswith("tskey-"):
            self._toast("Masukkan Tailscale Auth Key yang valid (tskey-auth-...), atau pindah ke Mode Pemula tanpa Auth Key!")
            return
        self._provisioning = True
        self._prov_last_auth_url = ""
        self.prov_run_btn.setEnabled(False)
        self.prov_prog_card.show()
        self.prov_auth_box.hide()
        self.prov_result_lbl.hide()
        self.prov_expiry_btn.hide()

        def worker() -> None:
            res = provision_tailscale_on_stb(
                ip,
                port,
                hostname,
                auth_key,
                tags=tags,
                on_progress=lambda f, s: self.bridge.prov_progress.emit(f, s),
                auth_mode=mode,
                on_auth_url=lambda u: self.bridge.prov_auth_url.emit(u),
            )
            self.bridge.prov_finished.emit(res, ip, port, name, group)

        threading.Thread(target=worker, daemon=True).start()

    def _update_prov_progress(self, frac: float, stage: str) -> None:
        pct = int(max(0.0, min(1.0, frac)) * 100)
        self.prov_bar.setValue(pct)
        self.prov_pct_lbl.setText(f"{pct}%")
        self.prov_stage_lbl.setText(stage)

    def _on_prov_finished(self, res: ProvisionResult, lan_ip: str, port: int, name: str, group: str) -> None:
        self._provisioning = False
        self.prov_run_btn.setEnabled(True)
        self.prov_auth_box.hide()
        self.prov_result_lbl.show()
        if res.ok:
            self.prov_result_lbl.setStyleSheet(
                "background: rgba(16,185,129,0.14); border: 1px solid rgba(16,185,129,0.40); border-radius: 10px; padding: 10px; color: #34d399; font-weight: 600;"
            )
            exp_note = (
                "\nTips agar permanen seumur hidup (bebas batas 6 bulan): klik tombol di bawah lalu pilih '⋯ → Disable key expiry' pada STB ini."
                if res.auth_mode == "browser"
                else ""
            )
            self.prov_result_lbl.setText(
                f"{res.message}\nSTB otomatis disimpan ke Daftar STB (Tailscale: {res.tailscale_ip}, LAN: {lan_ip}).{exp_note}"
            )
            self.prov_expiry_btn.setVisible(res.auth_mode == "browser")
            if res.auth_mode != "authkey":
                self.prov_key_edit.clear()
            dev = self.fleet.find_by_ip(res.tailscale_ip) or self.fleet.find_by_ip(lan_ip) or StbDevice()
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
            self._toast(f"Berhasil! {name} terdaftar di Tailscale ({res.tailscale_ip}).")
        else:
            self.prov_result_lbl.setStyleSheet(
                "background: rgba(244,63,94,0.14); border: 1px solid rgba(244,63,94,0.40); border-radius: 10px; padding: 10px; color: #fb7185; font-weight: 600;"
            )
            self.prov_result_lbl.setText(res.message)
            self._toast("Setup Tailscale gagal — lihat detail pesan.")

    def _on_prov_remove_ts(self) -> None:
        ip = self.prov_ip_edit.text().strip()
        port = self._safe_prov_port()
        if not ip:
            self._toast("Isi IP STB terlebih dahulu.")
            return
        if QMessageBox.question(self, "Hapus Tailscale?", f"Hapus daemon & script boot Tailscale dari {ip}:{port}?") == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: remove_tailscale_from_stb(f"{ip}:{port}"), "Menghapus Tailscale dari STB...")

    # ------------------------------------------------------------------
    # PAGE 2: DASHBOARD (HERO + LIVE TV + 3 GAUGES + 12 TILES + LOG)
    # ------------------------------------------------------------------
    def _build_dashboard_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(14, 10, 14, 12)
        root.setSpacing(10)
        self._dash_root_lay = root

        # Hero Banner with live animated HeroWaveWidget underneath
        self.hero_frame = QFrame()
        self.hero_frame.setProperty("card", "hero")
        self.hero_frame.setMinimumWidth(0)
        hero_grid = QGridLayout(self.hero_frame)
        hero_grid.setContentsMargins(0, 0, 0, 0)

        self.hero_wave = HeroWaveWidget()
        hero_grid.addWidget(self.hero_wave, 0, 0)

        hero_fg = QWidget()
        hero_fg.setStyleSheet("background: transparent;")
        hero_fg.setMinimumWidth(0)
        hl = QBoxLayout(QBoxLayout.Direction.LeftToRight, hero_fg)
        hl.setContentsMargins(14, 11, 14, 11)
        hl.setSpacing(10)
        self._hero_main_lay = hl

        h_left = QHBoxLayout()
        h_left.setSpacing(12)
        if self._icon_png.exists():
            hi = QLabel()
            hi.setPixmap(QPixmap(str(self._icon_png)).scaled(44, 44, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            h_left.addWidget(hi, 0, Qt.AlignmentFlag.AlignTop)

        hinfo = QVBoxLayout()
        hinfo.setSpacing(4)
        trow = FlowLayout(h_spacing=8, v_spacing=4)
        self.hero_title = QLabel(__app_name__)
        self.hero_title.setProperty("role", "pageTitle")
        b_ren_hero = _make_btn("Rename", "secondary")
        b_ren_hero.setStyleSheet("padding: 2px 8px; font-size: 10.5px;")
        b_ren_hero.clicked.connect(lambda: self._open_quick_rename(self._active_device()))
        self.status_badge = QLabel("Menunggu")
        self.status_badge.setProperty("badge", "checking")
        trow.addWidget(self.hero_title)
        trow.addWidget(b_ren_hero)
        trow.addWidget(self.status_badge)
        hinfo.addLayout(trow)

        self.hero_subtitle = QLabel("Pilih perangkat STB dari Daftar STB untuk mulai mengontrol.")
        self.hero_subtitle.setProperty("role", "pageSub")
        self.hero_subtitle.setWordWrap(True)
        hinfo.addWidget(self.hero_subtitle)

        chips = FlowLayout(h_spacing=6, v_spacing=5)
        self.chip_ip = QLabel("IP: —")
        self.chip_route = QLabel("Jalur: —")
        self.chip_ping = QLabel("Ping: —")
        self.chip_uptime = QLabel("Uptime: —")
        for c in (self.chip_ip, self.chip_route, self.chip_ping):
            c.setProperty("role", "monoChip")
            chips.addWidget(c)
        self.chip_uptime.setProperty("chip", "uptime")
        chips.addWidget(self.chip_uptime)
        hinfo.addLayout(chips)
        h_left.addLayout(hinfo, 1)
        hl.addLayout(h_left, 1)

        hero_acts = QHBoxLayout()
        hero_acts.setSpacing(8)
        self.scrcpy_btn = _make_btn("Akses Layar STB", "primary")
        self.scrcpy_btn.clicked.connect(self._on_scrcpy_clicked)
        self.term_btn = _make_btn("Terminal STB", "emerald")
        self.term_btn.clicked.connect(self._on_terminal_clicked)
        hero_acts.addWidget(self.scrcpy_btn)
        hero_acts.addWidget(self.term_btn)
        hl.addLayout(hero_acts)
        self._dash_ctrl_widgets.extend([self.scrcpy_btn, self.term_btn])

        hero_grid.addWidget(hero_fg, 0, 0)
        root.addWidget(self.hero_frame)

        self.dash_loading_bar = ModernLoadingBarWidget()
        self.dash_loading_bar.hide()
        root.addWidget(self.dash_loading_bar)

        # Offline Highlight Warning Banner (shown automatically when active STB is offline)
        self.offline_banner = QFrame()
        self.offline_banner.setProperty("card", "offlineBanner")
        self.offline_banner.hide()
        obl = QBoxLayout(QBoxLayout.Direction.LeftToRight, self.offline_banner)
        obl.setContentsMargins(14, 11, 14, 11)
        obl.setSpacing(10)
        self._offline_lay = obl
        ob_top = QHBoxLayout()
        ob_top.setSpacing(10)
        ob_top.addWidget(IconBadge("warn", "coral"))
        ob_txt = QVBoxLayout()
        ob_txt.setSpacing(2)
        self.offline_banner_title = QLabel("STB Sedang Mati / Offline")
        self.offline_banner_title.setProperty("role", "offlineTitle")
        self.offline_banner_sub = QLabel(
            "Tombol kontrol di Dashboard dinonaktifkan otomatis agar tidak error. Nyalakan STB atau periksa Wi-Fi/LAN/Tailscale."
        )
        self.offline_banner_sub.setProperty("role", "offlineSub")
        self.offline_banner_sub.setWordWrap(True)
        ob_txt.addWidget(self.offline_banner_title)
        ob_txt.addWidget(self.offline_banner_sub)
        ob_top.addLayout(ob_txt, 1)
        obl.addLayout(ob_top, 1)
        b_retry = _make_btn("Coba Sambungkan Ulang", "danger")
        b_retry.clicked.connect(lambda: self.refresh_status(manual=True))
        obl.addWidget(b_retry)
        root.addWidget(self.offline_banner)

        # Row 2: Active TV App + Hardware Gauges (auto-stacks vertically on narrow laptop screens!)
        mid = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        mid.setSpacing(10)
        self._dash_mid_lay = mid

        now_card = QFrame()
        now_card.setProperty("card", "surface")
        now_card.setMinimumWidth(0)
        nl = QVBoxLayout(now_card)
        nl.setContentsMargins(13, 10, 13, 10)
        nl.setSpacing(8)

        nh = QHBoxLayout()
        self.now_icon_badge = IconBadge("tv", "sky", small=True)
        nh.addWidget(self.now_icon_badge)
        nk = QLabel("AKTIF DI LAYAR TV")
        nk.setProperty("role", "kicker")
        nh.addWidget(nk, 1)
        self.now_mode_badge = QLabel("Menunggu")
        self.now_mode_badge.setProperty("badge", "neutral")
        nh.addWidget(self.now_mode_badge)
        nl.addLayout(nh)

        # Modern Inner Showcase Box with Colored Left Accent
        self.now_showcase = QFrame()
        self.now_showcase.setProperty("card", "nowShowcase")
        nsl = QVBoxLayout(self.now_showcase)
        nsl.setContentsMargins(11, 8, 11, 8)
        nsl.setSpacing(6)

        nt = QHBoxLayout()
        nt.setSpacing(10)
        self.now_app_icon = AnimatedAppIconWidget(size=44)
        nt.addWidget(self.now_app_icon)

        ncol = QVBoxLayout()
        ncol.setSpacing(3)
        nt_top = QHBoxLayout()
        nt_top.setContentsMargins(0, 0, 0, 0)
        self.now_app_lbl = QLabel("—")
        self.now_app_lbl.setProperty("role", "nowApp")
        self.now_app_lbl.setWordWrap(True)
        nt_top.addWidget(self.now_app_lbl, 1)
        self.live_bars = LiveActivityBarsWidget()
        nt_top.addWidget(self.live_bars)
        ncol.addLayout(nt_top)

        pkg_row = QHBoxLayout()
        pkg_row.setContentsMargins(0, 0, 0, 0)
        self.now_pkg_lbl = QLabel("—")
        self.now_pkg_lbl.setProperty("role", "nowPkgChip")
        self.now_pkg_lbl.setWordWrap(True)
        pkg_row.addWidget(self.now_pkg_lbl, 1)
        ncol.addLayout(pkg_row)
        nt.addLayout(ncol, 1)
        nsl.addLayout(nt)

        self.now_hint_box = QFrame()
        self.now_hint_box.setProperty("card", "nowNotice")
        self.now_hint_box.hide()
        nhl = QHBoxLayout(self.now_hint_box)
        nhl.setContentsMargins(10, 6, 10, 6)
        self.now_hint_lbl = QLabel("")
        self.now_hint_lbl.setProperty("role", "nowNoticeTxt")
        self.now_hint_lbl.setWordWrap(True)
        nhl.addWidget(self.now_hint_lbl, 1)
        self.now_fix_video_btn = _make_btn("Fix Live Video", "amberFix")
        self.now_fix_video_btn.setToolTip(
            "Aktifkan mode OSD/ionvideo Amlogic & muat ulang app agar YouTube/IPTV tampil live di Scrcpy"
        )
        self.now_fix_video_btn.hide()
        self.now_fix_video_btn.clicked.connect(self._on_fix_amlogic_live_video)
        nhl.addWidget(self.now_fix_video_btn, 0, Qt.AlignmentFlag.AlignVCenter)
        nsl.addWidget(self.now_hint_box)
        nl.addWidget(self.now_showcase)

        # Uniform 3-Column Modern Action Dock
        nb = QHBoxLayout()
        nb.setSpacing(8)
        self.btn_home_now = QPushButton("Ke Home TV")
        self.btn_home_now.setProperty("dock", "home")
        self.btn_home_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_now.clicked.connect(self._on_home_or_wake_now)
        self.btn_stop_now = QPushButton("Hentikan App")
        self.btn_stop_now.setProperty("dock", "stop")
        self.btn_stop_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_now.clicked.connect(self._on_stop_foreground_app)
        self.record_btn = QPushButton("Rekam Layar")
        self.record_btn.setProperty("dock", "rec")
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_btn.clicked.connect(self._on_record_clicked)
        self.btn_home_now.setMinimumWidth(0)
        self.btn_stop_now.setMinimumWidth(0)
        self.record_btn.setMinimumWidth(0)
        nb.addWidget(self.btn_home_now, 1)
        nb.addWidget(self.btn_stop_now, 1)
        nb.addWidget(self.record_btn, 1)
        self._dash_ctrl_widgets.extend([self.btn_home_now, self.btn_stop_now, self.record_btn])
        nl.addLayout(nb)

        # Clean Wrapping Recent Apps Shelf (never stretches card wider than viewport!)
        self.recent_apps_wrap = QFrame()
        self.recent_apps_wrap.setObjectName("NowRecentSep")
        self.recent_apps_wrap.hide()
        rwl = QVBoxLayout(self.recent_apps_wrap)
        rwl.setContentsMargins(0, 8, 0, 0)
        rwl.setSpacing(5)
        rk = QLabel("TERAKHIR DIBUKA")
        rk.setProperty("role", "kicker")
        rwl.addWidget(rk)
        self.recent_apps_lay = FlowLayout(h_spacing=6, v_spacing=5)
        rwl.addLayout(self.recent_apps_lay)
        nl.addWidget(self.recent_apps_wrap)
        nl.addStretch(1)
        mid.addWidget(now_card, 1)

        # Hardware Gauges Card
        hw_card = QFrame()
        hw_card.setProperty("card", "surface")
        hw_card.setMinimumWidth(0)
        hwl = QVBoxLayout(hw_card)
        hwl.setContentsMargins(13, 10, 13, 10)
        hwl.setSpacing(6)

        hwh = QHBoxLayout()
        hwh.addWidget(IconBadge("monitor", "teal", small=True))
        hk = QLabel("KONDISI HARDWARE STB")
        hk.setProperty("role", "kicker")
        hwh.addWidget(hk, 1)
        self.hw_sub_lbl = QLabel("Snapshot: —")
        self.hw_sub_lbl.setProperty("role", "muted")
        hwh.addWidget(self.hw_sub_lbl)
        hwl.addLayout(hwh)

        grow = QHBoxLayout()
        grow.setSpacing(4)
        self.gauge_temp = StudioGaugeWidget("SUHU CPU", (16, 199, 143), (56, 189, 248), size=106)
        self.gauge_ram = StudioGaugeWidget("MEMORI RAM", (38, 100, 235), (56, 189, 248), size=106)
        self.gauge_disk = StudioGaugeWidget("STORAGE", (13, 148, 136), (52, 211, 153), size=106)
        grow.addWidget(self.gauge_temp, 1)
        grow.addWidget(self.gauge_ram, 1)
        grow.addWidget(self.gauge_disk, 1)
        hwl.addLayout(grow)

        self.cpu_freq_lbl = QLabel("CPU: —  •  Scrcpy: AUTO")
        self.cpu_freq_lbl.setProperty("role", "muted")
        self.cpu_freq_lbl.setWordWrap(True)
        hwl.addWidget(self.cpu_freq_lbl)
        mid.addWidget(hw_card, 1)
        root.addLayout(mid)

        # Row 3: 16 Tactile Control Center Tiles
        ctrl = QFrame()
        ctrl.setProperty("card", "surface")
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(13, 10, 13, 10)
        cl.setSpacing(8)

        ct = QHBoxLayout()
        ct.addWidget(IconBadge("gear", "blue", small=True))
        ck = QLabel("KONTROL CEPAT")
        ck.setProperty("role", "kicker")
        ct.addWidget(ck, 1)
        self.open_ss_btn = _make_btn("Buka Screenshot Terakhir", "secondary")
        self.open_ss_btn.hide()
        self.open_ss_btn.clicked.connect(self._on_open_last_screenshot)
        ct.addWidget(self.open_ss_btn)
        cl.addLayout(ct)

        tgrid = QGridLayout()
        tgrid.setSpacing(7)
        self._dash_tile_grid = tgrid
        self._dash_tile_widgets: list[QWidget] = []
        tiles = [
            ("Vol -", "Turunkan suara", "vol_down", "sky", lambda: self._send_key("KEYCODE_VOLUME_DOWN"), False),
            ("Mute", "Bisukan audio TV", "vol_mute", "amber", lambda: self._send_key("KEYCODE_VOLUME_MUTE"), False),
            ("Vol +", "Naikkan suara", "vol_up", "sky", lambda: self._send_key("KEYCODE_VOLUME_UP"), False),
            ("Screenshot", "Tangkap layar TV", "camera", "teal", self._on_screenshot, False),
            ("Install APK", "Silent install / update", "apk", "emerald", lambda: (self._switch_page("apk"), self._on_install_apk()), False),
            ("Aplikasi", "Kelola & hapus app", "apps", "blue", lambda: self._switch_page("apps"), False),
            ("Bersihkan RAM", "Kosongkan cache", "broom", "teal", self._on_clear_ram, False),
            ("Kirim File", "Upload ke STB", "upload", "sky", lambda: self._on_push_file(), False),
            ("Settings TV", "Setelan Android", "gear", "blue", self._on_open_tv_settings, False),
            ("Restart Tailscale", "Segarkan VPN STB", "vpn", "amber", self._on_restart_tailscale, False),
            ("Sleep / Wake", "Tidurkan / bangunkan TV", "moon", "amber", self._on_toggle_sleep_wake, False),
            ("Reboot STB", "Restart perangkat", "reboot", "coral", self._on_reboot_stb, True),
            ("Matikan STB", "Power Off total", "reboot", "coral", self._on_shutdown_stb, True),
            ("Kunci STB", "Banner tagihan / sleep", "key", "coral", lambda: self._switch_page("lock"), False),
            ("Kirim Pesan", "Pesan, timer & foto TV", "tv", "emerald", self._open_quick_message_dialog, False),
            ("Cek Pembaruan", "Update otomatis 1-klik", "vpn", "sky", lambda: (self._switch_page("updates"), self._check_for_updates(manual=True)), False),
        ]
        for title, sub, glyph, tone, cb, danger in tiles:
            tb = TileButton(title, sub, glyph, tone, danger=danger)
            tb.clicked.connect(cb)
            self._dash_ctrl_widgets.append(tb)
            self._dash_tile_widgets.append(tb)
        _reflow_grid(tgrid, self._dash_tile_widgets, 4)
        cl.addLayout(tgrid)
        root.addWidget(ctrl)

        # Row 4: Log
        log_card = QFrame()
        log_card.setProperty("card", "surface")
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(13, 9, 13, 10)
        ll.setSpacing(6)
        lt = QHBoxLayout()
        lk = QLabel("LOG AKTIVITAS")
        lk.setProperty("role", "kicker")
        lt.addWidget(lk, 1)
        b_clr = _make_btn("Bersihkan", "secondary")
        b_clr.clicked.connect(lambda: self.log_view.clear())
        lt.addWidget(b_clr)
        ll.addLayout(lt)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setFixedHeight(84)
        ll.addWidget(self.log_view)
        root.addWidget(log_card)

        return _make_scroll_page(host)

    # ------------------------------------------------------------------
    # PAGE 3: APLIKASI TERINSTALL
    # ------------------------------------------------------------------
    def _build_apps_page(self) -> QWidget:
        page = QWidget()
        page.setMinimumWidth(0)
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 14, 16, 14)
        root.setSpacing(10)

        self._apps_hdr_lay = QBoxLayout(QBoxLayout.Direction.TopToBottom)
        self._apps_hdr_lay.setSpacing(10)
        hdr_l = QHBoxLayout()
        hdr_l.setSpacing(12)
        hdr_l.addWidget(IconBadge("apps", "blue"))
        ht = QVBoxLayout()
        ht.setSpacing(2)
        t1 = QLabel("Aplikasi Terinstall di STB")
        t1.setProperty("role", "pageTitle")
        t1.setWordWrap(True)
        t2 = QLabel("Lihat versi aplikasi, buka, bersihkan cache, atau hapus aplikasi pihak ketiga (aplikasi sistem dilindungi).")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hdr_l.addLayout(ht, 1)
        self._apps_hdr_lay.addLayout(hdr_l, 1)

        hdr_btns = FlowLayout(h_spacing=6, v_spacing=6)
        b_inst = _make_btn("Install / Update APK", "emerald")
        b_inst.clicked.connect(lambda: (self._switch_page("apk"), self._on_install_apk()))
        b_ref = _make_btn("Muat Ulang", "secondary")
        b_ref.clicked.connect(self._load_installed_apps)
        hdr_btns.addWidget(b_inst)
        hdr_btns.addWidget(b_ref)
        self._apps_hdr_lay.addLayout(hdr_btns)
        root.addLayout(self._apps_hdr_lay)

        tb = QFrame()
        tb.setProperty("card", "surface")
        self._apps_tb_lay = QBoxLayout(QBoxLayout.Direction.TopToBottom, tb)
        self._apps_tb_lay.setContentsMargins(12, 9, 12, 9)
        self._apps_tb_lay.setSpacing(8)
        seg_flow = FlowLayout(h_spacing=5, v_spacing=5)
        for fkey, flbl in [("user", "Aplikasi Biasa"), ("system", "Aplikasi Sistem"), ("all", "Semua")]:
            b = QPushButton(flbl)
            b.setProperty("seg", True)
            b.setProperty("active", fkey == self._app_filter)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=fkey: self._set_app_filter(k))
            self._app_filter_btns[fkey] = b
            seg_flow.addWidget(b)
        self._apps_tb_lay.addLayout(seg_flow)

        srow = QHBoxLayout()
        srow.setSpacing(8)
        self.app_search_edit = QLineEdit()
        self.app_search_edit.setPlaceholderText("Cari nama aplikasi, paket, atau versi...")
        self.app_search_edit.setMinimumWidth(0)
        self.app_search_edit.textChanged.connect(lambda _: self._render_installed_apps())
        srow.addWidget(self.app_search_edit, 1)
        self.apps_count_badge = QLabel("0 aplikasi")
        self.apps_count_badge.setProperty("badge", "neutral")
        srow.addWidget(self.apps_count_badge)
        self._apps_tb_lay.addLayout(srow, 1)
        root.addWidget(tb)

        card = QFrame()
        card.setProperty("card", "surface")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 12, 12, 12)
        cl.setSpacing(10)
        self.apps_loading = ModernLoadingBannerWidget(
            "Memuat Daftar Aplikasi & Versi dari STB...",
            "Mengambil paket aplikasi biasa dan aplikasi sistem lewat ADB...",
        )
        cl.addWidget(self.apps_loading)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        self.apps_list_host = QWidget()
        self.apps_list_lay = QVBoxLayout(self.apps_list_host)
        self.apps_list_lay.setContentsMargins(0, 0, 0, 0)
        self.apps_list_lay.setSpacing(7)
        sc.setWidget(self.apps_list_host)
        cl.addWidget(sc, 1)
        root.addWidget(card, 1)
        return page

    def _set_app_filter(self, fkey: str) -> None:
        self._app_filter = fkey
        for k, b in self._app_filter_btns.items():
            b.setProperty("active", k == fkey)
            _repolish(b)
        self._render_installed_apps()

    def _load_installed_apps(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.apps_loading.set_loading(True, "Memuat Daftar Aplikasi & Versi dari STB...", f"Menghubungi {serial} — harap tunggu sebentar...")
        def _load_apps_bg() -> None:
            try:
                apps = list_installed_apps(serial)
            except Exception:
                apps = []
            self.bridge.apps_loaded.emit(apps)

        threading.Thread(target=_load_apps_bg, daemon=True).start()

    def _on_installed_apps_loaded(self, apps: list[InstalledApp]) -> None:
        self.apps_loading.set_loading(False)
        self._installed_apps = apps
        u = sum(1 for a in apps if not a.is_system)
        s = sum(1 for a in apps if a.is_system)
        self._app_filter_btns["user"].setText(f"Aplikasi Biasa ({u})")
        self._app_filter_btns["system"].setText(f"Aplikasi Sistem ({s})")
        self._app_filter_btns["all"].setText(f"Semua ({len(apps)})")
        self._render_installed_apps()
        self._start_app_icon_loader(apps)
        self._log(f"Memuat {len(apps)} aplikasi ({u} biasa, {s} sistem).")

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
                    self.bridge.app_icon_ready.emit(app.package, str(p))

        threading.Thread(target=worker, daemon=True).start()

    def _apply_app_icon_slot(self, pkg: str, img_path: str) -> None:
        lbl = self._app_icon_slots.get(pkg)
        if lbl is None:
            return
        pm = QPixmap(img_path)
        if not pm.isNull():
            lbl.setText("")
            lbl.setStyleSheet("background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(148, 163, 184, 0.22); border-radius: 9px;")
            lbl.setPixmap(pm.scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))

    def _make_app_icon_slot(self, app: InstalledApp) -> QLabel:
        lbl = QLabel()
        lbl.setFixedSize(38, 38)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)

        cached = get_cached_app_icon(app.package)
        if cached:
            pm = QPixmap(str(cached))
            if not pm.isNull():
                lbl.setStyleSheet("background: rgba(15, 23, 42, 0.85); border: 1px solid rgba(148, 163, 184, 0.22); border-radius: 9px;")
                lbl.setPixmap(pm.scaled(34, 34, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
                self._app_icon_slots[app.package] = lbl
                return lbl

        mono, tone = app_monogram_info(app.name, app.is_system)
        palette = {
            "sky": ("rgba(56, 189, 248, 0.16)", "rgba(56, 189, 248, 0.38)", "#38bdf8"),
            "emerald": ("rgba(16, 185, 129, 0.16)", "rgba(16, 185, 129, 0.38)", "#34d399"),
            "amber": ("rgba(245, 158, 11, 0.16)", "rgba(245, 158, 11, 0.38)", "#fbbf24"),
            "coral": ("rgba(244, 63, 94, 0.16)", "rgba(244, 63, 94, 0.38)", "#fb7185"),
            "teal": ("rgba(20, 184, 166, 0.16)", "rgba(20, 184, 166, 0.38)", "#2dd4bf"),
            "blue": ("rgba(59, 130, 246, 0.16)", "rgba(59, 130, 246, 0.38)", "#60a5fa"),
        }
        bg, bd, fg = palette.get(tone, palette["sky"])
        lbl.setText(mono)
        lbl.setStyleSheet(f"background: {bg}; border: 1px solid {bd}; color: {fg}; border-radius: 10px; font-size: 12.5px; font-weight: 800;")
        self._app_icon_slots[app.package] = lbl
        return lbl

    def _launch_scrcpy_for_app(self, serial: str, app: InstalledApp) -> None:
        if self.status.sdk_int >= 29:
            self._spawn_scrcpy_app(serial, app, virtual_display=True)
            return

        res = QMessageBox.question(
            self,
            "Virtual Display Mandiri Butuh Android 10+",
            (
                f"STB ini menjalankan {self.status.android_ver or 'Android 9'} (SDK {self.status.sdk_int or 28}), "
                "sehingga sistem Android belum mendukung layar virtual terpisah (--new-display) tanpa mengganggu TV.\n\n"
                f"Mau tetap buka '{app.name}' di TV lalu langsung tampilkan Scrcpy?"
            ),
        )
        if res == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: launch_app(serial, app.package), f"Membuka {app.name} di TV...")
            QTimer.singleShot(700, lambda: self._spawn_scrcpy_app(serial, app, virtual_display=False))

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
                    self.bridge.scrcpy_launch_stage.emit(
                        "Mengaktifkan Anti-Blank Live Video (Sementara)...",
                        "Mengalihkan decoder ke OSD/ionvideo selama Scrcpy aktif (otomatis adem saat ditutup)",
                        my_gen,
                    )
                    ok_osd, _ = set_amlogic_osd_video_mode(serial, True)
                    if ok_osd:
                        osd_activated = True
                        self._temp_osd_serial = serial
                        self.bridge.osd_mode_updated.emit(True)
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
                    on_stage=lambda t, d: self.bridge.scrcpy_launch_stage.emit(t, d, my_gen),
                    on_window_ready=lambda: self.bridge.scrcpy_launch_hide.emit(my_gen),
                    cancel_event=cancel_ev,
                )
                if not cancel_ev.is_set() and rc not in (0, -15, 143):
                    last = (out_txt or "").strip().splitlines()[-1:] or [f"Exit {rc}"]
                    self.bridge.toast.emit(f"Scrcpy ({app.name}): {last[0]}")
            except Exception as exc:
                self.bridge.toast.emit(f"Gagal membuka Scrcpy: {exc}")
            finally:
                if app_proc is not None and self._scrcpy_launching_proc is app_proc:
                    self._scrcpy_launching_proc = None
                self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                if osd_activated and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    ok_cool, _ = set_amlogic_osd_video_mode(serial, False)
                    if ok_cool:
                        self.bridge.osd_mode_updated.emit(False)
                        self.bridge.log.emit("Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis setelah Scrcpy ditutup.")
                self.bridge.scrcpy_launch_hide.emit(my_gen)

        threading.Thread(target=runner, daemon=True).start()

    def _render_installed_apps(self) -> None:
        self._app_icon_slots.clear()
        _clear_layout(self.apps_list_lay)
        q = self.app_search_edit.text().strip().lower()
        serial = self._active_serial()
        filtered = [
            a for a in self._installed_apps
            if not (self._app_filter == "user" and a.is_system)
            and not (self._app_filter == "system" and not a.is_system)
            and (not q or q in a.name.lower() or q in a.package.lower() or q in a.version.lower())
        ]
        self.apps_count_badge.setText(f"{len(filtered)} aplikasi")
        if not filtered:
            ph = QLabel("Klik 'Muat Ulang' untuk menampilkan seluruh aplikasi beserta versinya.")
            ph.setProperty("role", "muted")
            ph.setAlignment(Qt.AlignmentFlag.AlignCenter)
            ph.setContentsMargins(20, 36, 20, 36)
            self.apps_list_lay.addWidget(ph)
            self.apps_list_lay.addStretch(1)
            return

        self._apps_row_splits = []
        apps_vert = self._content_width() < 1080
        for app in filtered:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QBoxLayout(
                QBoxLayout.Direction.TopToBottom if apps_vert else QBoxLayout.Direction.LeftToRight,
                row,
            )
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(8)
            self._apps_row_splits.append(rl)

            info_top = QHBoxLayout()
            info_top.setSpacing(10)
            info_top.setAlignment(Qt.AlignmentFlag.AlignVCenter)
            info_top.addWidget(self._make_app_icon_slot(app), 0, Qt.AlignmentFlag.AlignVCenter)

            col = QVBoxLayout()
            col.setSpacing(2)
            l1 = FlowLayout(h_spacing=6, v_spacing=3)
            nl = QLabel(app.name)
            nl.setProperty("role", "cardTitle")
            tb = QLabel("Sistem" if app.is_system else "Biasa")
            tb.setProperty("badge", "system" if app.is_system else "user")
            vl = QLabel(f"v{app.version}" if app.version and app.version != "-" else "v-")
            vl.setProperty("role", "versionPill")
            l1.addWidget(nl)
            l1.addWidget(tb)
            l1.addWidget(vl)
            col.addLayout(l1)
            pl = QLabel(app.package)
            pl.setProperty("role", "muted")
            pl.setWordWrap(True)
            col.addWidget(pl)
            info_top.addLayout(col, 1)
            rl.addLayout(info_top, 1)

            acts = FlowLayout(h_spacing=5, v_spacing=5)
            b_tv = _make_btn("Buka di TV", "secondary")
            b_tv.setToolTip(f"Buka {app.name} langsung di layar TV")
            b_tv.clicked.connect(lambda _=False, p=app.package: self._run_bg(lambda: launch_app(serial, p)))
            b_sc = _make_btn("Scrcpy", "primary")
            b_sc.setToolTip(f"Buka {app.name} mandiri di jendela Scrcpy (Virtual Display Android 10+ tanpa mengganggu TV)")
            b_sc.clicked.connect(lambda _=False, a=app: self._launch_scrcpy_for_app(serial, a))
            b_stop = _make_btn("Stop", "secondary")
            b_stop.clicked.connect(lambda _=False, p=app.package: self._run_bg(lambda: force_stop_app(serial, p)))
            b_cache = _make_btn("Cache", "secondary")
            b_cache.clicked.connect(lambda _=False, p=app.package: self._run_bg(lambda: clear_app_cache(serial, p)))
            for ab in (b_tv, b_sc, b_stop, b_cache):
                acts.addWidget(ab)

            if not app.is_system:
                b_uapk = _make_btn("Update APK", "emerald")
                b_uapk.setToolTip(f"Upload file .apk untuk mencocokkan Package ID ({app.package}) dan versi sebelum update")
                b_uapk.clicked.connect(lambda _=False, a=app: self._on_upload_apk_for_row(serial, a))
                b_boot = _make_btn("Boot", "secondary")
                b_boot.setToolTip(f"Otomatis buka {app.name} saat STB menyala (Auto-Start Boot)")
                b_boot.clicked.connect(lambda _=False, a=app: self._on_set_boot_app_pkg(serial, a.package, a.name))
                b_bk = _make_btn("Backup", "secondary")
                b_bk.setToolTip(f"Backup data/setting {app.name} (.tar.gz)")
                b_bk.clicked.connect(lambda _=False, a=app: self._on_backup_app_data(serial, a))
                b_rs = _make_btn("Restore", "secondary")
                b_rs.setToolTip(f"Restore data/setting {app.name} dari .tar.gz")
                b_rs.clicked.connect(lambda _=False, a=app: self._on_restore_app_data(serial, a))
                b_del = _make_btn("Hapus", "danger")
                b_del.clicked.connect(lambda _=False, a=app: self._confirm_uninstall_app(serial, a))
                for ab in (b_uapk, b_boot, b_bk, b_rs, b_del):
                    acts.addWidget(ab)
            else:
                lk = QLabel("Dilindungi")
                lk.setProperty("badge", "system")
                acts.addWidget(lk)
            rl.addLayout(acts)
            rl.setAlignment(acts, Qt.AlignmentFlag.AlignVCenter)
            self.apps_list_lay.addWidget(row)
        self.apps_list_lay.addStretch(1)

    def _on_set_boot_app_pkg(self, serial: str, pkg: str, label: str) -> None:
        self._run_bg(
            lambda: set_boot_app(serial, pkg),
            f"Mengatur Auto-Start Boot untuk {label}..." if pkg else "Menonaktifkan Auto-Start Boot App...",
            on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
        )

    def _on_backup_app_data(self, serial: str, app: InstalledApp) -> None:
        path, _ = QFileDialog.getSaveFileName(self, f"Simpan Backup Data {app.name}", f"{app.package}-backup.tar.gz", "Archive (*.tar.gz)")
        if path:
            self._run_bg(lambda: backup_app_data(serial, app.package, path), f"Mengarsipkan data {app.name}...")

    def _on_restore_app_data(self, serial: str, app: InstalledApp) -> None:
        path, _ = QFileDialog.getOpenFileName(self, f"Pilih File Backup (.tar.gz) untuk {app.name}", "", "Archive (*.tar.gz)")
        if path:
            self._run_bg(lambda: restore_app_data(serial, app.package, path), f"Memulihkan data {app.name}...")

    def _confirm_uninstall_app(self, serial: str, app: InstalledApp) -> None:
        if QMessageBox.question(
            self,
            f"Hapus {app.name}?",
            f"Aplikasi pihak ketiga berikut akan dihapus permanen:\n\nNama: {app.name}\nPaket: {app.package}\nVersi: v{app.version}",
        ) == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: uninstall_app(serial, app.package), f"Menghapus {app.name}...", on_done=lambda ok, _: self._load_installed_apps() if ok else None)

    # ------------------------------------------------------------------
    # PAGE 4: INSTALL / UPDATE APK
    # ------------------------------------------------------------------
    def _build_apk_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        card = QFrame()
        card.setProperty("card", "surface")
        self._apk_hdr_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight, card)
        self._apk_hdr_lay.setContentsMargins(16, 14, 16, 14)
        self._apk_hdr_lay.setSpacing(12)
        h_in = QHBoxLayout()
        h_in.setSpacing(12)
        h_in.addWidget(IconBadge("apk", "emerald"))
        t = QVBoxLayout()
        t1 = QLabel("Install & Update APK Otomatis")
        t1.setProperty("role", "pageTitle")
        t1.setWordWrap(True)
        t2 = QLabel("Pilih 1 atau beberapa file .apk untuk STB aktif (otomatis silent via Root pm install, atau fallback ADB untuk STB non-root). Untuk 10+ STB sekaligus, gunakan Batch Install APK di Daftar STB.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        t.addWidget(t1)
        t.addWidget(t2)
        h_in.addLayout(t, 1)
        self._apk_hdr_lay.addLayout(h_in, 1)
        self.apk_pick_btn = _make_btn("Pilih File APK", "emerald")
        self.apk_pick_btn.clicked.connect(self._on_install_apk)
        self._apk_hdr_lay.addWidget(self.apk_pick_btn)
        root.addWidget(card)

        # Smart APK Inspector Queue Card
        self.apk_queue_card = QFrame()
        self.apk_queue_card.setProperty("card", "surface")
        self.apk_queue_card.hide()
        ql = QVBoxLayout(self.apk_queue_card)
        ql.setContentsMargins(16, 14, 16, 14)
        ql.setSpacing(10)
        qtop = QHBoxLayout()
        qtop.addWidget(IconBadge("apk", "sky", small=True))
        qk = QLabel("HASIL PEMERIKSAAN APK (COCOKKAN ID & VERSI)")
        qk.setProperty("role", "kicker")
        qtop.addWidget(qk, 1)
        b_qclr = _make_btn("Batal", "secondary")
        b_qclr.clicked.connect(self._clear_apk_queue)
        self.apk_go_btn = _make_btn("Pasang Semua APK Sekarang", "emerald")
        self.apk_go_btn.clicked.connect(self._confirm_run_apk_queue)
        qtop.addWidget(b_qclr)
        qtop.addWidget(self.apk_go_btn)
        ql.addLayout(qtop)
        self.apk_queue_lay = QVBoxLayout()
        self.apk_queue_lay.setSpacing(6)
        ql.addLayout(self.apk_queue_lay)
        root.addWidget(self.apk_queue_card)

        self.apk_prog_card = QFrame()
        self.apk_prog_card.setProperty("card", "surface")
        self.apk_prog_card.hide()
        pl = QVBoxLayout(self.apk_prog_card)
        pl.setContentsMargins(16, 14, 16, 14)
        pl.setSpacing(8)
        pt = QHBoxLayout()
        self.apk_file_lbl = QLabel("Menyiapkan...")
        self.apk_file_lbl.setProperty("role", "cardTitle")
        self.apk_pct_lbl = QLabel("0%")
        self.apk_pct_lbl.setProperty("role", "monoChip")
        pt.addWidget(self.apk_file_lbl, 1)
        pt.addWidget(self.apk_pct_lbl)
        pl.addLayout(pt)
        self.apk_bar = QProgressBar()
        self.apk_bar.setRange(0, 100)
        pl.addWidget(self.apk_bar)
        self.apk_stage_lbl = QLabel("")
        self.apk_stage_lbl.setProperty("role", "muted")
        pl.addWidget(self.apk_stage_lbl)
        self.apk_result_lbl = QLabel("")
        self.apk_result_lbl.setWordWrap(True)
        self.apk_result_lbl.hide()
        pl.addWidget(self.apk_result_lbl)
        root.addWidget(self.apk_prog_card)

        hc = QFrame()
        hc.setProperty("card", "surface")
        hl = QVBoxLayout(hc)
        hl.setContentsMargins(16, 14, 16, 14)
        hl.setSpacing(8)
        hk = QLabel("RIWAYAT INSTALL SESI INI")
        hk.setProperty("role", "kicker")
        hl.addWidget(hk)
        self.apk_hist_lay = QVBoxLayout()
        self.apk_hist_lay.setSpacing(6)
        hl.addLayout(self.apk_hist_lay)
        root.addWidget(hc)
        root.addStretch(1)
        return _make_scroll_page(host)

    # ------------------------------------------------------------------
    # PAGE 5: REMOTE TV
    # ------------------------------------------------------------------
    def _build_remote_page(self) -> QWidget:
        host = QWidget()
        outer = QBoxLayout(QBoxLayout.Direction.LeftToRight, host)
        outer.setContentsMargins(16, 14, 16, 18)
        outer.setSpacing(14)
        self._remote_outer_lay = outer

        left = QFrame()
        left.setProperty("card", "surface")
        left.setFixedWidth(320)
        self._remote_left_card = left
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 16, 16, 16)
        ll.setSpacing(12)

        lh = QHBoxLayout()
        lh.addWidget(IconBadge("remote", "sky", small=True))
        lk = QLabel("NAVIGASI ANDROID TV")
        lk.setProperty("role", "kicker")
        lh.addWidget(lk, 1)
        kb_b = QLabel("Keyboard PC Aktif")
        kb_b.setProperty("badge", "online")
        kb_b.setToolTip("Panah ↑↓←→, Enter (OK), Backspace/Esc (Kembali), +/- (Volume) langsung aktif dari keyboard PC")
        lh.addWidget(kb_b)
        ll.addLayout(lh)

        dpad = QGridLayout()
        dpad.setSpacing(10)
        for text, key, r, c, ok in [
            ("▲", "KEYCODE_DPAD_UP", 0, 1, False),
            ("◀", "KEYCODE_DPAD_LEFT", 1, 0, False),
            ("OK", "KEYCODE_DPAD_CENTER", 1, 1, True),
            ("▶", "KEYCODE_DPAD_RIGHT", 1, 2, False),
            ("▼", "KEYCODE_DPAD_DOWN", 2, 1, False),
        ]:
            b = QPushButton(text)
            b.setProperty("dpad", "ok" if ok else "dir")
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=key: self._send_key(k))
            dpad.addWidget(b, r, c)
        ll.addLayout(dpad)

        for row_items in [
            [("Kembali", "KEYCODE_BACK", "secondary"), ("Home", "KEYCODE_HOME", "secondary"), ("Menu", "KEYCODE_MENU", "secondary"), ("Power", "KEYCODE_POWER", "danger")],
            [("Vol -", "KEYCODE_VOLUME_DOWN", "secondary"), ("Mute", "KEYCODE_VOLUME_MUTE", "secondary"), ("Vol +", "KEYCODE_VOLUME_UP", "secondary")],
            [("Prev", "KEYCODE_MEDIA_PREVIOUS", "secondary"), ("Play/Pause", "KEYCODE_MEDIA_PLAY_PAUSE", "secondary"), ("Next", "KEYCODE_MEDIA_NEXT", "secondary")],
        ]:
            rl = QHBoxLayout()
            rl.setSpacing(8)
            for lbl, key, kind in row_items:
                b = _make_btn(lbl, kind)
                b.clicked.connect(lambda _=False, k=key: self._send_key(k))
                rl.addWidget(b, 1)
            ll.addLayout(rl)

        ex = QHBoxLayout()
        ex.setSpacing(8)
        for lbl, cb in [
            ("Settings", self._on_open_tv_settings),
            ("Recents", lambda: self._send_key("KEYCODE_APP_SWITCH")),
            ("Wake", lambda: self._send_key("KEYCODE_WAKEUP")),
        ]:
            b = _make_btn(lbl, "secondary")
            b.clicked.connect(cb)
            ex.addWidget(b, 1)
        ll.addLayout(ex)
        ll.addStretch(1)
        outer.addWidget(left)

        right = QVBoxLayout()
        right.setSpacing(14)

        tc = QFrame()
        tc.setProperty("card", "surface")
        tcl = QVBoxLayout(tc)
        tcl.setContentsMargins(16, 14, 16, 14)
        tcl.setSpacing(10)
        th = QHBoxLayout()
        th.addWidget(IconBadge("keyboard", "teal", small=True))
        tk = QLabel("KETIK TEKS KE LAYAR TV")
        tk.setProperty("role", "kicker")
        th.addWidget(tk, 1)
        tcl.addLayout(th)
        self.tv_text_edit = QLineEdit()
        self.tv_text_edit.setPlaceholderText("Ketik teks lalu tekan Enter...")
        self.tv_text_edit.returnPressed.connect(lambda: self._on_send_text(True))
        tcl.addWidget(self.tv_text_edit)
        tb = FlowLayout(h_spacing=8, v_spacing=6)
        for lbl, kind, cb in [
            ("Kirim Teks", "secondary", lambda: self._on_send_text(False)),
            ("Kirim + Enter", "primary", lambda: self._on_send_text(True)),
            ("Backspace", "secondary", lambda: self._send_key("KEYCODE_DEL")),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            tb.addWidget(b)
        tcl.addLayout(tb)
        right.addWidget(tc)

        uc = QFrame()
        uc.setProperty("card", "surface")
        ucl = QVBoxLayout(uc)
        ucl.setContentsMargins(16, 14, 16, 14)
        ucl.setSpacing(10)
        uh = QHBoxLayout()
        uh.addWidget(IconBadge("vpn", "amber", small=True))
        uk = QLabel("BUKA LINK / VIDEO LANGSUNG DI TV")
        uk.setProperty("role", "kicker")
        uh.addWidget(uk, 1)
        ucl.addLayout(uh)
        ur = QHBoxLayout()
        self.tv_url_edit = QLineEdit()
        self.tv_url_edit.setPlaceholderText("https://youtu.be/... atau alamat web")
        self.tv_url_edit.returnPressed.connect(self._on_open_url)
        b_u = _make_btn("Buka di TV", "primary")
        b_u.clicked.connect(self._on_open_url)
        ur.addWidget(self.tv_url_edit, 1)
        ur.addWidget(b_u)
        ucl.addLayout(ur)
        right.addWidget(uc)

        # TV Message / Announcement Banner Card
        mc = QFrame()
        mc.setProperty("card", "surface")
        mcl = QVBoxLayout(mc)
        mcl.setContentsMargins(16, 14, 16, 14)
        mcl.setSpacing(10)
        mh = QHBoxLayout()
        mh.addWidget(IconBadge("tv", "emerald", small=True))
        mk = QLabel("KIRIM PESAN / PENGUMUMAN KE LAYAR TV")
        mk.setProperty("role", "kicker")
        mh.addWidget(mk, 1)
        mcl.addLayout(mh)
        ms = QLabel("Tampilkan pengumuman besar & jelas langsung di layar TV klien (mis. info update, pengingat sewa, atau jadwal restart).")
        ms.setProperty("role", "muted")
        ms.setWordWrap(True)
        mcl.addWidget(ms)
        self.tv_notice_title = QLineEdit("Pemberitahuan Admin STB")
        self.tv_notice_title.setPlaceholderText("Judul pesan di layar TV")
        self.tv_notice_body = QLineEdit()
        self.tv_notice_body.setPlaceholderText("Isi pesan yang tampil di layar TV...")
        self.tv_notice_body.returnPressed.connect(self._on_send_tv_notice)
        mcl.addWidget(self.tv_notice_title)
        mcl.addWidget(self.tv_notice_body)
        mb = FlowLayout(h_spacing=8, v_spacing=6)
        b_sn = _make_btn("Tampilkan Banner di TV", "emerald")
        b_sn.clicked.connect(self._on_send_tv_notice)
        b_cn = _make_btn("Tutup Banner TV", "secondary")
        b_cn.clicked.connect(self._on_dismiss_tv_notice)
        mb.addWidget(b_sn)
        mb.addWidget(b_cn)
        mcl.addLayout(mb)
        right.addWidget(mc)

        right.addStretch(1)
        outer.addLayout(right, 1)
        return _make_scroll_page(host)

    def keyPressEvent(self, ev) -> None:
        if self._active_page_key == "remote":
            fw = QApplication.focusWidget()
            if not isinstance(fw, (QLineEdit, QPlainTextEdit, QSpinBox, QComboBox)):
                kmap = {
                    Qt.Key.Key_Up: "KEYCODE_DPAD_UP",
                    Qt.Key.Key_Down: "KEYCODE_DPAD_DOWN",
                    Qt.Key.Key_Left: "KEYCODE_DPAD_LEFT",
                    Qt.Key.Key_Right: "KEYCODE_DPAD_RIGHT",
                    Qt.Key.Key_Return: "KEYCODE_DPAD_CENTER",
                    Qt.Key.Key_Enter: "KEYCODE_DPAD_CENTER",
                    Qt.Key.Key_Backspace: "KEYCODE_BACK",
                    Qt.Key.Key_Escape: "KEYCODE_BACK",
                    Qt.Key.Key_Plus: "KEYCODE_VOLUME_UP",
                    Qt.Key.Key_Equal: "KEYCODE_VOLUME_UP",
                    Qt.Key.Key_Minus: "KEYCODE_VOLUME_DOWN",
                    Qt.Key.Key_Home: "KEYCODE_HOME",
                }
                kc = kmap.get(ev.key())
                if kc:
                    self._send_key(kc)
                    ev.accept()
                    return
        super().keyPressEvent(ev)

    def _on_send_tv_notice(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        title = self.tv_notice_title.text().strip() or "Pemberitahuan Admin STB"
        body = self.tv_notice_body.text().strip()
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

    def _on_dismiss_tv_notice(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: dismiss_tv_banner(serial), "Menutup banner TV...")

    # ------------------------------------------------------------------
    # PAGE 5B: KUNCI STB, TIMER TIDUR & JADWAL JAM MALAM (MODERN v7.0 REDESIGN)
    # ------------------------------------------------------------------
    def _build_lock_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        # 1. MODERN LOCK STATUS HERO CARD
        self.lock_hero_card = QFrame()
        self.lock_hero_card.setProperty("card", "lockHeroOpen")
        ll = QVBoxLayout(self.lock_hero_card)
        ll.setContentsMargins(16, 14, 16, 14)
        ll.setSpacing(10)

        top = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        top.setSpacing(12)
        self._lock_top_lay = top
        top_l = QHBoxLayout()
        top_l.setSpacing(12)
        top_l.addWidget(IconBadge("key", "emerald"))
        htxt = QVBoxLayout()
        htxt.setSpacing(3)
        hline = FlowLayout(h_spacing=8, v_spacing=4)
        self.lock_hero_title = QLabel("STB Normal — Semua Aplikasi Aktif")
        self.lock_hero_title.setProperty("role", "pageTitle")
        self.lock_hero_title.setWordWrap(True)
        self.lock_status_badge = QLabel("Normal / Terbuka")
        self.lock_status_badge.setProperty("badge", "online")
        hline.addWidget(self.lock_hero_title)
        hline.addWidget(self.lock_status_badge)
        htxt.addLayout(hline)

        self.lock_detail_lbl = QLabel("Tailscale, ADB, & akses admin tetap aktif 100% walaupun STB dikunci. Klik 'Cek Status' untuk membaca status dari STB.")
        self.lock_detail_lbl.setProperty("role", "pageSub")
        self.lock_detail_lbl.setWordWrap(True)
        htxt.addWidget(self.lock_detail_lbl)

        self.lock_due_meta_lbl = QLabel("")
        self.lock_due_meta_lbl.setProperty("role", "muted")
        self.lock_due_meta_lbl.setWordWrap(True)
        htxt.addWidget(self.lock_due_meta_lbl)
        top_l.addLayout(htxt, 1)
        top.addLayout(top_l, 1)

        top_btns = FlowLayout(h_spacing=6, v_spacing=6)
        b_chk = _make_btn("Cek Status", "secondary")
        b_chk.clicked.connect(self._load_lock_state)
        self.lock_primary_btn = _make_btn("Kunci STB Sekarang", "danger")
        self.lock_primary_btn.clicked.connect(self._on_lock_primary_clicked)
        self.lock_unlock_btn = _make_btn("Buka Kunci STB", "emerald")
        self.lock_unlock_btn.clicked.connect(self._on_unlock_stb)
        top_btns.addWidget(b_chk)
        top_btns.addWidget(self.lock_primary_btn)
        top_btns.addWidget(self.lock_unlock_btn)
        top.addLayout(top_btns)
        ll.addLayout(top)

        self.lock_loading = ModernLoadingBannerWidget(
            "Membaca Status Kunci & Jadwal STB...",
            "Mengecek aplikasi dibekukan, banner jatuh tempo, timer, dan jadwal jam malam...",
        )
        ll.addWidget(self.lock_loading)

        cfg_p = QFrame()
        cfg_p.setProperty("card", "subPanel")
        cpl = QVBoxLayout(cfg_p)
        cpl.setContentsMargins(12, 10, 12, 10)
        cpl.setSpacing(9)

        mrow = FlowLayout(h_spacing=8, v_spacing=6)
        mk = QLabel("MODE KUNCI:")
        mk.setProperty("role", "kicker")
        mrow.addWidget(mk)

        self.lock_mode_banner_btn = QPushButton("Banner Jatuh Tempo (TV Tetap Hidup)")
        self.lock_mode_banner_btn.setProperty("modePill", True)
        self.lock_mode_banner_btn.setProperty("active", True)
        self.lock_mode_banner_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock_mode_banner_btn.clicked.connect(lambda: self._set_lock_mode_ui("banner"))

        self.lock_mode_sleep_btn = QPushButton("Kunci + Tidurkan Layar (Sleep)")
        self.lock_mode_sleep_btn.setProperty("modePill", True)
        self.lock_mode_sleep_btn.setProperty("active", False)
        self.lock_mode_sleep_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.lock_mode_sleep_btn.clicked.connect(lambda: self._set_lock_mode_ui("sleep"))

        b_sd = _make_btn("Matikan STB", "danger")
        b_sd.clicked.connect(self._on_shutdown_stb)
        mrow.addWidget(self.lock_mode_banner_btn)
        mrow.addWidget(self.lock_mode_sleep_btn)
        mrow.addWidget(b_sd)
        cpl.addLayout(mrow)

        self._lock_reason_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._lock_reason_lay.setSpacing(8)
        self.lock_reason_edit = QLineEdit()
        self.lock_reason_edit.setPlaceholderText("Alasan kunci / catatan di banner TV (mis. Sewa jatuh tempo)")
        self._lock_reason_lay.addWidget(self.lock_reason_edit, 1)
        r_presets = FlowLayout(h_spacing=6, v_spacing=5)
        for pr in ("Sewa Jatuh Tempo", "Waktunya Tidur", "STB Dalam Perbaikan"):
            rb = _make_btn(pr, "secondary")
            rb.clicked.connect(lambda _=False, t=pr: self.lock_reason_edit.setText(t))
            r_presets.addWidget(rb)
        self._lock_reason_lay.addLayout(r_presets)
        cpl.addLayout(self._lock_reason_lay)

        self._lock_img_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._lock_img_lay.setSpacing(8)
        i_txt = QHBoxLayout()
        i_txt.setSpacing(8)
        ik = QLabel("GAMBAR BANNER TV (OPSIONAL):")
        ik.setProperty("role", "kicker")
        i_txt.addWidget(ik)
        self.lock_img_lbl = QLabel("Mengikuti foto QRIS template (atau tanpa gambar)")
        self.lock_img_lbl.setProperty("role", "muted")
        self.lock_img_lbl.setWordWrap(True)
        i_txt.addWidget(self.lock_img_lbl, 1)
        self._lock_img_lay.addLayout(i_txt, 1)
        i_btns = QHBoxLayout()
        i_btns.setSpacing(6)
        b_limg = _make_btn("Pilih Gambar / Foto", "primary")
        b_limg.clicked.connect(self._on_pick_lock_image)
        self.lock_img_clr_btn = _make_btn("Hapus", "secondary")
        self.lock_img_clr_btn.hide()
        self.lock_img_clr_btn.clicked.connect(self._on_clear_lock_image)
        i_btns.addWidget(b_limg)
        i_btns.addWidget(self.lock_img_clr_btn)
        self._lock_img_lay.addLayout(i_btns)
        cpl.addLayout(self._lock_img_lay)
        ll.addWidget(cfg_p)
        root.addWidget(self.lock_hero_card)

        # 2. TWO BALANCED CARDS: TIMER + 24H NIGHT SCHEDULE (stacks cleanly on narrow screens)
        cols = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        cols.setSpacing(12)
        self._lock_cols_lay = cols

        # Left: Timer
        tc = QFrame()
        tc.setProperty("card", "surface")
        tcl = QVBoxLayout(tc)
        tcl.setContentsMargins(16, 14, 16, 14)
        tcl.setSpacing(10)
        th = QHBoxLayout()
        th.addWidget(IconBadge("moon", "amber", small=True))
        tk = QLabel("TIMER HITUNG MUNDUR (MANDIRI DI STB)")
        tk.setProperty("role", "kicker")
        th.addWidget(tk, 1)
        self.timer_pill = QLabel("Standby")
        self.timer_pill.setProperty("badge", "neutral")
        th.addWidget(self.timer_pill)
        tcl.addLayout(th)

        tdisp = QHBoxLayout()
        self.timer_big_lbl = QLabel("30 MENIT")
        self.timer_big_lbl.setProperty("role", "timerBig")
        self.timer_big_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        tdisp.addWidget(self.timer_big_lbl, 1)
        self.timer_min_spin = QSpinBox()
        self.timer_min_spin.setRange(1, 720)
        self.timer_min_spin.setValue(30)
        self.timer_min_spin.setSuffix(" mnt")
        self.timer_min_spin.valueChanged.connect(self._on_timer_spin_changed)
        tdisp.addWidget(self.timer_min_spin)
        tcl.addLayout(tdisp)

        tchips = QHBoxLayout()
        tchips.setSpacing(6)
        for m, lm in [(15, "15m"), (30, "30m"), (60, "1 jam"), (120, "2 jam"), (180, "3 jam")]:
            qb = _make_btn(lm, "secondary")
            qb.clicked.connect(lambda _=False, mins=m: self.timer_min_spin.setValue(mins))
            tchips.addWidget(qb, 1)
        tcl.addLayout(tchips)

        self.timer_action_keys = ["lock_sleep", "sleep", "shutdown"]
        self.timer_action_combo = _compact_combo(QComboBox(), 16)
        self.timer_action_combo.addItems([
            "Kunci Semua App + Tidurkan Layar",
            "Hanya Tidurkan Layar (Sleep)",
            "Matikan STB Total (Shutdown)",
        ])
        tcl.addWidget(self.timer_action_combo)

        self.timer_state_lbl = QLabel("Tidak ada timer aktif. Timer tetap berjalan di STB walau PC dimatikan.")
        self.timer_state_lbl.setProperty("role", "muted")
        self.timer_state_lbl.setWordWrap(True)
        tcl.addWidget(self.timer_state_lbl)

        tr2 = QHBoxLayout()
        b_st = _make_btn("Mulai Timer", "primary")
        b_st.clicked.connect(self._on_start_timer)
        b_ct = _make_btn("Batalkan Timer", "secondary")
        b_ct.clicked.connect(self._on_cancel_timer)
        tr2.addWidget(b_st, 1)
        tr2.addWidget(b_ct, 1)
        tcl.addLayout(tr2)
        cols.addWidget(tc, 1)

        # Right: 24H Night Schedule
        sc_card = QFrame()
        sc_card.setProperty("card", "surface")
        scl = QVBoxLayout(sc_card)
        scl.setContentsMargins(16, 14, 16, 14)
        scl.setSpacing(10)
        sh = QHBoxLayout()
        sh.addWidget(IconBadge("moon", "sky", small=True))
        sk = QLabel("JADWAL JAM MALAM OTOMATIS (PARENTAL)")
        sk.setProperty("role", "kicker")
        sh.addWidget(sk, 1)
        self.sched_pill = QLabel("Nonaktif")
        self.sched_pill.setProperty("badge", "neutral")
        sh.addWidget(self.sched_pill)
        scl.addLayout(sh)

        self.sched_timeline = ScheduleTimelineBarWidget("22:00", "06:00", enabled=False)
        scl.addWidget(self.sched_timeline)

        spres = QHBoxLayout()
        spres.setSpacing(6)
        for lbl_p, lt_p, ut_p in [
            ("Anak 21:00–06:00", "21:00", "06:00"),
            ("Malam 22:00–06:00", "22:00", "06:00"),
            ("Dewasa 23:30–06:00", "23:30", "06:00"),
        ]:
            pb = _make_btn(lbl_p, "secondary")
            pb.clicked.connect(lambda _=False, a=lt_p, b=ut_p: self._apply_sched_preset(a, b))
            spres.addWidget(pb, 1)
        scl.addLayout(spres)

        sr_box = QFrame()
        sr_box.setProperty("card", "subPanel")
        sr1 = QHBoxLayout(sr_box)
        sr1.setContentsMargins(10, 8, 10, 8)
        sr1.setSpacing(10)
        self.sched_lock_edit = QLineEdit("22:00")
        self.sched_lock_edit.setFixedWidth(78)
        self.sched_lock_edit.textChanged.connect(lambda _: self._refresh_sched_timeline())
        self.sched_unlock_edit = QLineEdit("06:00")
        self.sched_unlock_edit.setFixedWidth(78)
        self.sched_unlock_edit.textChanged.connect(lambda _: self._refresh_sched_timeline())
        sr1.addWidget(QLabel("Jam Kunci:"))
        sr1.addWidget(self.sched_lock_edit)
        sr1.addSpacing(12)
        sr1.addWidget(QLabel("Jam Buka:"))
        sr1.addWidget(self.sched_unlock_edit)
        sr1.addStretch(1)
        scl.addWidget(sr_box)

        self.sched_state_lbl = QLabel("Otomatis kunci app & tidurkan TV setiap malam dan buka kembali pagi hari (tahan reboot).")
        self.sched_state_lbl.setProperty("role", "muted")
        self.sched_state_lbl.setWordWrap(True)
        scl.addWidget(self.sched_state_lbl)

        sr2 = QHBoxLayout()
        b_son = _make_btn("Aktifkan Jadwal", "emerald")
        b_son.clicked.connect(lambda: self._on_set_schedule(True))
        b_soff = _make_btn("Matikan Jadwal", "secondary")
        b_soff.clicked.connect(lambda: self._on_set_schedule(False))
        sr2.addWidget(b_son, 1)
        sr2.addWidget(b_soff, 1)
        scl.addLayout(sr2)
        cols.addWidget(sc_card, 1)

        root.addLayout(cols)

        # 3. SELECTIVE APP LOCK / WHITELIST CARD
        selc = QFrame()
        selc.setProperty("card", "surface")
        sell = QVBoxLayout(selc)
        sell.setContentsMargins(16, 13, 16, 13)
        sell.setSpacing(8)
        selh = QHBoxLayout()
        selh.addWidget(IconBadge("apps", "teal", small=True))
        sk2 = QLabel("CAKUPAN APLIKASI YANG DIKUNCI (SELECTIVE LOCK & WHITELIST)")
        sk2.setProperty("role", "kicker")
        selh.addWidget(sk2, 1)
        b_pk = _make_btn("Pilih Aplikasi / Whitelist", "secondary")
        b_pk.clicked.connect(self._open_selective_lock_dialog)
        selh.addWidget(b_pk)
        sell.addLayout(selh)
        self.lock_scope_lbl = QLabel("Mode saat ini: Kunci semua aplikasi hiburan pihak ketiga (Magisk, Tailscale, Launcher, & Viewer Banner selalu dilindungi).")
        self.lock_scope_lbl.setProperty("role", "muted")
        self.lock_scope_lbl.setWordWrap(True)
        sell.addWidget(self.lock_scope_lbl)
        root.addWidget(selc)

        root.addStretch(1)
        return _make_scroll_page(host)

    def _set_lock_mode_ui(self, mode: str) -> None:
        self._lock_mode_selected = mode
        self.lock_mode_banner_btn.setProperty("active", mode == "banner")
        self.lock_mode_sleep_btn.setProperty("active", mode == "sleep")
        _repolish(self.lock_mode_banner_btn)
        _repolish(self.lock_mode_sleep_btn)

    def _on_timer_spin_changed(self, mins: int) -> None:
        if mins >= 60 and mins % 60 == 0:
            self.timer_big_lbl.setText(f"{mins // 60} JAM ({mins}m)")
        else:
            self.timer_big_lbl.setText(f"{mins} MENIT")

    def _apply_sched_preset(self, lt: str, ut: str) -> None:
        self.sched_lock_edit.setText(lt)
        self.sched_unlock_edit.setText(ut)
        self._refresh_sched_timeline()

    def _refresh_sched_timeline(self) -> None:
        if hasattr(self, "sched_timeline"):
            self.sched_timeline.set_schedule(
                self.sched_lock_edit.text().strip(),
                self.sched_unlock_edit.text().strip(),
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
        self.lock_due_meta_lbl.setText("  •  ".join(parts))
        if self._lock_use_selective and self._lock_selected_pkgs:
            self.lock_scope_lbl.setText(f"Mode Selektif: Hanya {len(self._lock_selected_pkgs)} aplikasi terpilih yang akan dikunci.")
        elif dev.lock_excluded_pkgs:
            self.lock_scope_lbl.setText(f"Mode Semua Hiburan dengan Whitelist: {len(dev.lock_excluded_pkgs)} aplikasi dikecualikan agar tetap bisa dibuka.")
        else:
            self.lock_scope_lbl.setText("Mode saat ini: Kunci semua aplikasi hiburan pihak ketiga (Magisk, Tailscale, Launcher, & Viewer Banner selalu dilindungi).")

    def _open_selective_lock_dialog(self) -> None:
        if not self._require_connected():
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
        d = QDialog(self)
        d.setWindowTitle("Pilih Aplikasi untuk Dikunci / Whitelist")
        d.resize(500, 480)
        lay = QVBoxLayout(d)
        inf = QLabel("Centang aplikasi yang BOLEH DIKUNCI. Aplikasi yang tidak dicentang otomatis masuk Whitelist (tetap bisa dibuka saat STB terkunci).")
        inf.setWordWrap(True)
        inf.setProperty("role", "muted")
        lay.addWidget(inf)
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        inner = QWidget()
        il = QVBoxLayout(inner)
        excluded_set = set(dev.lock_excluded_pkgs if dev else [])
        checks: list[tuple[QCheckBox, InstalledApp]] = []
        for a in user_apps:
            chk = QCheckBox(f"{a.name}  ({a.package})")
            chk.setChecked(a.package not in excluded_set)
            il.addWidget(chk)
            checks.append((chk, a))
        il.addStretch(1)
        sc.setWidget(inner)
        lay.addWidget(sc, 1)
        br = QHBoxLayout()
        br.addStretch(1)
        bc = _make_btn("Batal", "secondary")
        bc.clicked.connect(d.reject)
        bo = _make_btn("Terapkan", "primary")

        def on_apply() -> None:
            checked = [a.package for c, a in checks if c.isChecked()]
            unchecked = [a.package for c, a in checks if not c.isChecked()]
            if dev:
                dev.lock_excluded_pkgs = unchecked
                self.fleet.save()
            self._lock_selected_pkgs = set(checked)
            self._lock_use_selective = len(unchecked) > 0
            self._sync_lock_hero_meta()
            self._toast(f"Cakupan kunci disimpan: {len(checked)} dikunci, {len(unchecked)} di-whitelist.")
            d.accept()

        bo.clicked.connect(on_apply)
        br.addWidget(bc)
        br.addWidget(bo)
        lay.addLayout(br)
        d.exec()

    def _on_lock_primary_clicked(self) -> None:
        use_banner = self._lock_mode_selected == "banner"
        self._on_lock_stb(sleep_screen=(not use_banner), shutdown_after=False, billing_banner=use_banner)

    def _load_lock_state(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._sync_lock_hero_meta()
        self.lock_loading.set_loading(True)
        threading.Thread(target=lambda: self.bridge.lock_state_loaded.emit(get_lock_state(serial)), daemon=True).start()

    def _render_lock_state(self, st: LockState) -> None:
        self._lock_state_cache = st
        self.lock_loading.set_loading(False)
        dev = self._active_device()
        if dev and (dev.is_locked != st.is_locked or dev.lock_mode != st.lock_mode):
            dev.is_locked = st.is_locked
            dev.lock_mode = st.lock_mode
            self.fleet.save()
            self._render_fleet_list()
            self._render_billing_page()

        if st.is_locked:
            self.lock_hero_card.setProperty("card", "lockHeroLocked")
            mode_txt = "BANNER JATUH TEMPO" if st.lock_mode == "banner" else "MODE SLEEP"
            self.lock_hero_title.setText(f"STB TERKUNCI — {mode_txt}")
            self.lock_status_badge.setText(f"TERKUNCI ({st.disabled_count} app)")
            self.lock_status_badge.setProperty("badge", "offline")
            self.lock_detail_lbl.setText(f"{st.disabled_count} aplikasi hiburan dibekukan • Alasan: {st.reason or '-'}")
        else:
            self.lock_hero_card.setProperty("card", "lockHeroOpen")
            self.lock_hero_title.setText("STB Normal — Semua Aplikasi Aktif")
            self.lock_status_badge.setText("Normal / Terbuka")
            self.lock_status_badge.setProperty("badge", "online")
            self.lock_detail_lbl.setText("STB dalam kondisi normal (semua aplikasi hiburan dapat dibuka).")
        _repolish(self.lock_hero_card)
        _repolish(self.lock_status_badge)
        self._sync_lock_hero_meta()

        self.timer_pill.setText("Aktif" if st.timer_active else "Standby")
        self.timer_pill.setProperty("badge", "amber" if st.timer_active else "neutral")
        _repolish(self.timer_pill)
        self.timer_state_lbl.setText(f"Timer aktif: {st.timer_desc}" if st.timer_active else "Tidak ada timer aktif.")

        self.sched_lock_edit.setText(st.schedule_lock_time)
        self.sched_unlock_edit.setText(st.schedule_unlock_time)
        self.sched_pill.setText("Aktif" if st.schedule_enabled else "Nonaktif")
        self.sched_pill.setProperty("badge", "online" if st.schedule_enabled else "neutral")
        _repolish(self.sched_pill)
        if st.schedule_enabled:
            self.sched_state_lbl.setText(f"Jadwal AKTIF di STB: kunci tiap jam {st.schedule_lock_time}, buka tiap jam {st.schedule_unlock_time}.")
        else:
            self.sched_state_lbl.setText("Jadwal jam malam belum aktif. Pilih preset atau atur jam lalu klik 'Aktifkan Jadwal'.")
        self.sched_timeline.set_schedule(st.schedule_lock_time, st.schedule_unlock_time, st.schedule_enabled)

    def _on_lock_stb(self, sleep_screen: bool = True, shutdown_after: bool = False, billing_banner: bool = False) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dev = self._active_device()
        dev_name = dev.name if dev else serial
        ev = evaluate_billing(dev) if dev else None
        reason = self.lock_reason_edit.text().strip() or (
            f"Jatuh tempo ({ev.due_date_str})" if (billing_banner and ev and ev.due_date_str != "—") else "Dikunci oleh admin"
        )
        mode_desc = (
            "Layar TV tetap MENYALA menampilkan Banner Jatuh Tempo + kontak admin"
            if billing_banner
            else "Layar TV akan ditidurkan (Sleep)"
        )
        if QMessageBox.question(
            self,
            f"Konfirmasi Kunci — {dev_name}?",
            f"Target STB : {dev_name} ({serial})\nMode Kunci : {mode_desc}\nAlasan     : {reason}\n\nPastikan nama STB benar. Tailscale & akses admin tetap aktif 100%.",
        ) != QMessageBox.StandardButton.Yes:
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

    def _on_unlock_stb(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: unlock_stb(serial, wake_screen=True), "Membuka kunci STB...", on_done=lambda ok, _: self._load_lock_state() if ok else None)

    def _on_shutdown_stb(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        nm = dev.name if dev else serial
        if serial and QMessageBox.question(
            self,
            f"Matikan Total (Power Off) {nm}?",
            f"Target STB: {nm} ({serial})\n\nSTB akan dimatikan TOTAL (Power Off — bukan Sleep). STB tidak dapat diakses lewat jaringan sampai tombol power / adaptor listrik dinyalakan kembali di lokasi.",
        ) == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: shutdown_stb(serial), f"Mematikan total {nm}...")

    def _on_start_timer(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        mins = int(self.timer_min_spin.value())
        action = self.timer_action_keys[self.timer_action_combo.currentIndex()]
        self._run_bg(lambda: start_countdown_timer(serial, mins, action), f"Mengaktifkan timer {mins} menit...", on_done=lambda ok, _: self._load_lock_state() if ok else None)

    def _on_cancel_timer(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: cancel_countdown_timer(serial), "Membatalkan timer...", on_done=lambda ok, _: self._load_lock_state() if ok else None)

    def _on_set_schedule(self, enabled: bool) -> None:
        serial = self._require_connected()
        if not serial:
            return
        lt = self.sched_lock_edit.text().strip()
        ut = self.sched_unlock_edit.text().strip()
        self._run_bg(
            lambda: set_night_schedule(serial, enabled, lt, ut),
            "Menyimpan jadwal jam malam..." if enabled else "Mematikan jadwal...",
            on_done=lambda ok, _: self._load_lock_state() if ok else None,
        )

    # ------------------------------------------------------------------
    # PAGE 6: FILE EXPLORER & SYSTEM INFO
    # ------------------------------------------------------------------
    def _build_files_system_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        fc = QFrame()
        fc.setProperty("card", "surface")
        fl = QVBoxLayout(fc)
        fl.setContentsMargins(14, 12, 14, 12)
        fl.setSpacing(9)

        ft = QHBoxLayout()
        ft.setSpacing(8)
        ft.addWidget(IconBadge("folder", "sky", small=True))
        fk = QLabel("FILE EXPLORER STB")
        fk.setProperty("role", "kicker")
        ft.addWidget(fk, 1)
        b_mkdir = _make_btn("Folder Baru", "secondary")
        b_mkdir.clicked.connect(self._on_mkdir_remote)
        ft.addWidget(b_mkdir)
        b_up = _make_btn("Upload", "primary")
        b_up.clicked.connect(lambda: self._on_push_file(target_dir=self._current_remote_dir))
        ft.addWidget(b_up)
        fl.addLayout(ft)

        qdirs = FlowLayout(h_spacing=6, v_spacing=5)
        for lbl, d in [
            ("Download", "/sdcard/Download"),
            ("Internal", "/sdcard"),
            ("DCIM", "/sdcard/DCIM"),
            ("Tmp", "/data/local/tmp"),
            ("Tailscale", "/data/adb/tailscale"),
        ]:
            b = _make_btn(lbl, "secondary")
            b.clicked.connect(lambda _=False, t=d: self._load_remote_dir(t))
            qdirs.addWidget(b)
        fl.addLayout(qdirs)

        self.files_loading = ModernLoadingBannerWidget(
            "Membaca Isi Folder STB...",
            "Mengambil daftar berkas dari penyimpanan STB...",
        )
        fl.addWidget(self.files_loading)

        self._files_path_lay = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self._files_path_lay.setSpacing(8)
        p_left = QHBoxLayout()
        p_left.setSpacing(6)
        b_parent = _make_btn("Naik", "secondary")
        b_parent.clicked.connect(self._on_file_go_up)
        self.path_lbl = QLabel(self._current_remote_dir)
        self.path_lbl.setProperty("role", "monoChip")
        self.path_lbl.setMinimumWidth(0)
        p_left.addWidget(b_parent)
        p_left.addWidget(self.path_lbl, 1)
        self._files_path_lay.addLayout(p_left, 1)

        p_right = QHBoxLayout()
        p_right.setSpacing(6)
        self.files_search_edit = QLineEdit()
        self.files_search_edit.setPlaceholderText("Cari file/folder...")
        self.files_search_edit.setMinimumWidth(110)
        self.files_search_edit.setMaximumWidth(220)
        self.files_search_edit.textChanged.connect(lambda _: self._filter_remote_dir_ui())
        b_ref = _make_btn("Refresh", "secondary")
        b_ref.clicked.connect(lambda: self._load_remote_dir(self._current_remote_dir))
        p_right.addWidget(self.files_search_edit, 1)
        p_right.addWidget(b_ref)
        self._files_path_lay.addLayout(p_right)
        fl.addLayout(self._files_path_lay)

        fsc = QScrollArea()
        fsc.setWidgetResizable(True)
        fsc.setFixedHeight(280)
        self.files_host = QWidget()
        self.files_lay = QVBoxLayout(self.files_host)
        self.files_lay.setContentsMargins(0, 0, 0, 0)
        self.files_lay.setSpacing(6)
        fsc.setWidget(self.files_host)
        fl.addWidget(fsc)
        root.addWidget(fc)

        # System info
        sysc = QFrame()
        sysc.setProperty("card", "surface")
        sl = QVBoxLayout(sysc)
        sl.setContentsMargins(16, 14, 16, 14)
        sl.setSpacing(12)
        st = QHBoxLayout()
        st.addWidget(IconBadge("monitor", "emerald", small=True))
        sk = QLabel("INFORMASI & PERAWATAN SISTEM STB")
        sk.setProperty("role", "kicker")
        st.addWidget(sk, 1)
        b_det = _make_btn("Muat Detail", "primary")
        b_det.clicked.connect(self._load_device_details)
        st.addWidget(b_det)
        sl.addLayout(st)

        self.sys_loading = ModernLoadingBannerWidget(
            "Mengambil Informasi Sistem & Hardware STB...",
            "Membaca chipset, kernel, resolusi HDMI, Magisk, dan Tailscale...",
        )
        sl.addWidget(self.sys_loading)

        self._sys_grid = QGridLayout()
        self._sys_grid.setSpacing(10)
        self._sys_items: list[QWidget] = []
        self._sys_vals: dict[str, QLabel] = {}
        fields = [
            ("model", "Model"), ("board", "Chipset / Board"), ("android", "OS / SDK"), ("abi", "Arsitektur"),
            ("kernel", "Kernel"), ("cpu", "CPU Freq"), ("res", "Resolusi HDMI"), ("lan_ip", "IP LAN"),
            ("ts_ip", "IP Tailscale"), ("root", "Root / Magisk"), ("tailscaled", "Daemon Tailscale"),
        ]
        for key, title in fields:
            cell = QWidget()
            cell.setMinimumWidth(0)
            box = QVBoxLayout(cell)
            box.setContentsMargins(0, 0, 0, 0)
            box.setSpacing(2)
            kl = QLabel(title)
            kl.setProperty("role", "kvKey")
            vl = QLabel("—")
            vl.setProperty("role", "kvVal")
            vl.setWordWrap(True)
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(kl)
            box.addWidget(vl)
            self._sys_items.append(cell)
            self._sys_vals[key] = vl
        _reflow_grid(self._sys_grid, self._sys_items, 4)
        sl.addLayout(self._sys_grid)

        mr = FlowLayout(h_spacing=6, v_spacing=6)
        for lbl, kind, cb in [
            ("Log Tailscale", "secondary", self._on_view_tailscale_log),
            ("Log Magisk", "secondary", self._on_view_magisk_log),
            ("Logcat Error", "secondary", self._on_view_logcat_error),
            ("Pangkas Cache Semua App", "secondary", self._on_trim_caches),
            ("Reboot Recovery", "danger", self._on_reboot_recovery),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            mr.addWidget(b)
        sl.addLayout(mr)
        root.addWidget(sysc)

        # Network, Private DNS AdGuard, HDMI Display/DPI & Boot App Card
        netc = QFrame()
        netc.setProperty("card", "surface")
        nl = QVBoxLayout(netc)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(10)
        nh = QHBoxLayout()
        nh.addWidget(IconBadge("vpn", "teal", small=True))
        nk = QLabel("JARINGAN, PRIVATE DNS (BLOKIR IKLAN), LAYAR HDMI & BOOT APP")
        nk.setProperty("role", "kicker")
        nk.setWordWrap(True)
        nh.addWidget(nk, 1)
        b_rn = _make_btn("Muat Info", "secondary")
        b_rn.clicked.connect(self._load_network_and_display_info)
        nh.addWidget(b_rn)
        nl.addLayout(nh)

        ncols = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        ncols.setSpacing(10)
        self._net_cols_lay = ncols

        # Panel 1: Wi-Fi / DNS / Ping
        pw = QFrame()
        pw.setProperty("card", "subPanel")
        pwl = QVBoxLayout(pw)
        pwl.setContentsMargins(12, 10, 12, 10)
        pwl.setSpacing(8)
        wk = QLabel("WI-FI, PRIVATE DNS & PING")
        wk.setProperty("role", "kvKey")
        self.net_wifi_lbl = QLabel("Wi-Fi: — • DNS: —")
        self.net_wifi_lbl.setProperty("role", "kvVal")
        self.net_wifi_lbl.setWordWrap(True)
        pwl.addWidget(wk)
        pwl.addWidget(self.net_wifi_lbl)
        drow = FlowLayout(h_spacing=5, v_spacing=5)
        for ld, md, hd in [
            ("AdGuard DNS", "hostname", "dns.adguard-dns.com"),
            ("Cloudflare", "hostname", "1dot1dot1dot1.cloudflare-dns.com"),
            ("DNS Off", "off", ""),
        ]:
            bd = _make_btn(ld, "secondary")
            bd.clicked.connect(lambda _=False, m=md, h=hd: self._on_set_private_dns(m, h))
            drow.addWidget(bd)
        pwl.addLayout(drow)
        b_pg = _make_btn("Tes Ping Internet STB (1.1.1.1)", "primary")
        b_pg.clicked.connect(self._on_run_ping_test)
        pwl.addWidget(b_pg)
        ncols.addWidget(pw, 1)

        # Panel 2: HDMI & DPI
        pd = QFrame()
        pd.setProperty("card", "subPanel")
        pdl = QVBoxLayout(pd)
        pdl.setContentsMargins(12, 10, 12, 10)
        pdl.setSpacing(8)
        dk = QLabel("LAYAR HDMI & SKALA DPI")
        dk.setProperty("role", "kvKey")
        self.net_disp_lbl = QLabel("Resolusi: — • DPI: —")
        self.net_disp_lbl.setProperty("role", "kvVal")
        self.net_disp_lbl.setWordWrap(True)
        pdl.addWidget(dk)
        pdl.addWidget(self.net_disp_lbl)
        rrow = FlowLayout(h_spacing=5, v_spacing=5)
        for lr, sz in [("1080p", "1920x1080"), ("720p", "1280x720"), ("Reset Res", "reset")]:
            br = _make_btn(lr, "secondary")
            br.clicked.connect(lambda _=False, s=sz: self._on_set_display_size(s))
            rrow.addWidget(br)
        pdl.addLayout(rrow)
        dprow = FlowLayout(h_spacing=5, v_spacing=5)
        for ldp, dv in [("DPI 240", "240"), ("DPI 320", "320"), ("Reset DPI", "reset")]:
            bdp = _make_btn(ldp, "secondary")
            bdp.clicked.connect(lambda _=False, v=dv: self._on_set_display_dpi(v))
            dprow.addWidget(bdp)
        pdl.addLayout(dprow)
        ncols.addWidget(pd, 1)

        # Panel 3: Boot App
        pb = QFrame()
        pb.setProperty("card", "subPanel")
        pbl = QVBoxLayout(pb)
        pbl.setContentsMargins(12, 10, 12, 10)
        pbl.setSpacing(8)
        bk = QLabel("AUTO-START APP SAAT BOOT")
        bk.setProperty("role", "kvKey")
        self.net_boot_lbl = QLabel("Belum diatur (masuk Launcher biasa)")
        self.net_boot_lbl.setProperty("role", "kvVal")
        self.net_boot_lbl.setWordWrap(True)
        pbl.addWidget(bk)
        pbl.addWidget(self.net_boot_lbl)
        brow = FlowLayout(h_spacing=6, v_spacing=5)
        b_ga = _make_btn("Pilih dari App", "emerald")
        b_ga.clicked.connect(lambda: self._switch_page("apps"))
        b_cb = _make_btn("Matikan", "secondary")
        b_cb.clicked.connect(self._on_clear_boot_app)
        brow.addWidget(b_ga)
        brow.addWidget(b_cb)
        pbl.addLayout(brow)
        ncols.addWidget(pb, 1)

        nl.addLayout(ncols)
        root.addWidget(netc)

        root.addStretch(1)
        return _make_scroll_page(host)

    def _load_network_and_display_info(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        threading.Thread(
            target=lambda: self.bridge.net_disp_loaded.emit(
                get_stb_network_info(serial), get_display_info(serial), get_boot_app(serial)
            ),
            daemon=True,
        ).start()

    def _render_network_and_display_info(self, ni: StbNetworkInfo, di: StbDisplayInfo, boot_pkg: str) -> None:
        self._boot_app_pkg = boot_pkg
        if not hasattr(self, "net_wifi_lbl"):
            return
        dns_txt = ni.private_dns_host if ni.private_dns_mode == "hostname" else (ni.private_dns_mode or "off")
        spd = f" ({ni.wifi_speed_mbps} Mbps)" if ni.wifi_speed_mbps else ""
        self.net_wifi_lbl.setText(f"{ni.wifi_ssid} • {ni.wifi_quality}{spd}\nPrivate DNS: {dns_txt}")
        sz = di.override_size or di.physical_size
        dp = di.override_density or di.physical_density
        self.net_disp_lbl.setText(f"Resolusi: {sz}\nSkala DPI: {dp}")
        self.net_boot_lbl.setText(f"Aktif: {boot_pkg}" if boot_pkg else "Belum diatur (masuk Launcher biasa)")

    def _on_set_private_dns(self, mode: str, host: str) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(
                lambda: set_stb_private_dns(serial, mode, host),
                "Mengatur Private DNS STB...",
                on_done=lambda ok, _: self._load_network_and_display_info() if ok else None,
            )

    def _on_run_ping_test(self) -> None:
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

    def _on_view_logcat_error(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._toast("Mengambil log error terbaru (Logcat) dari STB...")
        threading.Thread(
            target=lambda: self.bridge.show_text.emit("Diagnostic Logcat Error (STB)", get_recent_logcat(serial, 150, "E")),
            daemon=True,
        ).start()

    # ------------------------------------------------------------------
    # PAGE 6A-2: WALLPAPER STB STUDIO (PREVIEW, PRESET HD & GALERI STB)
    # ------------------------------------------------------------------
    def _build_wallpaper_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        # Header & Quick Actions
        top = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        top.setSpacing(10)
        self._wp_top_lay = top
        tbox = QVBoxLayout()
        tbox.setSpacing(2)
        h1 = QLabel("Wallpaper Layar TV STB")
        h1.setProperty("role", "heroTitle")
        h1.setWordWrap(True)
        sub = QLabel(
            "Lihat wallpaper aktif, pilih koleksi HD siap pakai, atau unggah gambar sendiri dari PC (aman anti-bootloop, Android 7–14)."
        )
        sub.setProperty("role", "heroSub")
        sub.setWordWrap(True)
        tbox.addWidget(h1)
        tbox.addWidget(sub)
        top.addLayout(tbox, 1)

        wp_acts = FlowLayout(h_spacing=6, v_spacing=6)
        b_pick = _make_btn("Upload Foto PC", "primary")
        b_pick.clicked.connect(self._on_wp_pick_local)
        b_ref = _make_btn("Refresh", "secondary")
        b_ref.clicked.connect(self._load_wallpaper_page_data)
        self.wp_save_btn = _make_btn("Unduh Aktif", "secondary")
        self.wp_save_btn.setEnabled(False)
        self.wp_save_btn.clicked.connect(self._on_wp_download_active)
        self.wp_restore_btn = _make_btn("Kembalikan Awal", "secondary")
        self.wp_restore_btn.setEnabled(False)
        self.wp_restore_btn.clicked.connect(self._on_wp_restore_original)
        for b in (b_pick, b_ref, self.wp_save_btn, self.wp_restore_btn):
            wp_acts.addWidget(b)
        top.addLayout(wp_acts)
        root.addLayout(top)

        self.wp_loading = ModernLoadingBannerWidget()
        self.wp_loading.hide()
        root.addWidget(self.wp_loading)

        # Studio Top Row: Active Preview + Apply Controls (auto-stacks cleanly on narrow screens)
        studio = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        studio.setSpacing(12)
        self._wp_studio_lay = studio

        prev_card = QFrame()
        prev_card.setProperty("card", "surface")
        pl = QVBoxLayout(prev_card)
        pl.setContentsMargins(14, 12, 14, 12)
        pl.setSpacing(8)

        ph = QHBoxLayout()
        pk = QLabel("PREVIEW WALLPAPER TV")
        pk.setProperty("role", "kicker")
        self.wp_mode_pill = QLabel("Wallpaper Aktif")
        self.wp_mode_pill.setProperty("apkCmp", "same")
        ph.addWidget(pk, 1)
        ph.addWidget(self.wp_mode_pill)
        pl.addLayout(ph)

        bezel = QFrame()
        bezel.setObjectName("WpBezel")
        bl = QVBoxLayout(bezel)
        bl.setContentsMargins(5, 5, 5, 5)
        self.wp_preview_stack = QStackedWidget()
        self.wp_preview_stack.setFixedSize(368, 207)

        # Page 0: Crisp preview image
        self.wp_preview_lbl = QLabel("Belum ada preview")
        self.wp_preview_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_lbl.setFixedSize(368, 207)
        self.wp_preview_lbl.setStyleSheet("color: #64748b; font-size: 12px; background: #060a12; border-radius: 9px;")
        self.wp_preview_stack.addWidget(self.wp_preview_lbl)

        # Page 1: In-bezel modern loading overlay with live percentage + progress bar
        ldr_page = QFrame()
        ldr_page.setStyleSheet("background: #060a12; border-radius: 9px;")
        ll = QVBoxLayout(ldr_page)
        ll.setContentsMargins(20, 16, 20, 16)
        ll.setSpacing(8)
        ll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._wp_ov_spinner = ModernLoadingSpinnerWidget(size=30)
        self.wp_preview_ldr_title = QLabel("Mengunduh Wallpaper Aktif...")
        self.wp_preview_ldr_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_ldr_title.setStyleSheet("color: #f1f5f9; font-size: 12.5px; font-weight: 700;")
        self.wp_preview_ldr_sub = QLabel("Menghubungkan ke STB...")
        self.wp_preview_ldr_sub.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_ldr_sub.setStyleSheet("color: #93c5fd; font-size: 11px;")
        self.wp_preview_progress = QProgressBar()
        self.wp_preview_progress.setRange(0, 100)
        self.wp_preview_progress.setValue(0)
        self.wp_preview_progress.setTextVisible(False)
        self.wp_preview_progress.setFixedSize(230, 7)
        ll.addWidget(self._wp_ov_spinner, 0, Qt.AlignmentFlag.AlignCenter)
        ll.addWidget(self.wp_preview_ldr_title)
        ll.addWidget(self.wp_preview_ldr_sub)
        ll.addWidget(self.wp_preview_progress, 0, Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_stack.addWidget(ldr_page)

        # Page 2: Clean retry state (never leave an unexplained black rectangle)
        err_page = QFrame()
        err_page.setStyleSheet("background: #060a12; border-radius: 9px;")
        el = QVBoxLayout(err_page)
        el.setContentsMargins(18, 16, 18, 16)
        el.setSpacing(8)
        el.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_err_lbl = QLabel("Preview wallpaper aktif belum dimuat.")
        self.wp_preview_err_lbl.setProperty("role", "muted")
        self.wp_preview_err_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_err_lbl.setWordWrap(True)
        b_retry_prev = _make_btn("↻  Muat Ulang Preview", "secondary")
        b_retry_prev.clicked.connect(self._retry_wp_active_preview)
        el.addWidget(self.wp_preview_err_lbl)
        el.addWidget(b_retry_prev, 0, Qt.AlignmentFlag.AlignCenter)
        self.wp_preview_stack.addWidget(err_page)

        bl.addWidget(self.wp_preview_stack, 0, Qt.AlignmentFlag.AlignCenter)
        pl.addWidget(bezel, 0, Qt.AlignmentFlag.AlignCenter)

        self.wp_meta_lbl = QLabel("Klik Refresh untuk memuat wallpaper aktif dari STB.")
        self.wp_meta_lbl.setProperty("role", "muted")
        self.wp_meta_lbl.setWordWrap(True)
        pl.addWidget(self.wp_meta_lbl)
        studio.addWidget(prev_card, 1)

        ctrl_card = QFrame()
        ctrl_card.setProperty("card", "surface")
        cl = QVBoxLayout(ctrl_card)
        cl.setContentsMargins(14, 12, 14, 12)
        cl.setSpacing(8)

        ck = QLabel("PENGATURAN & TERAPKAN WALLPAPER")
        ck.setProperty("role", "kicker")
        cl.addWidget(ck)

        self.wp_selected_lbl = QLabel("Belum ada gambar baru dipilih. Pilih foto PC, preset HD, atau koleksi STB di bawah.")
        self.wp_selected_lbl.setProperty("role", "muted")
        self.wp_selected_lbl.setWordWrap(True)
        cl.addWidget(self.wp_selected_lbl)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        form.setSpacing(8)
        self.wp_target_combo = _compact_combo(QComboBox(), 14)
        self.wp_target_combo.addItems(["Layar Utama (Home TV)", "Layar Utama + Lockscreen"])
        self.wp_fit_combo = _compact_combo(QComboBox(), 14)
        self.wp_fit_combo.addItems(["Isi Layar Penuh 16:9 (Cover — Disarankan)", "Muat Utuh Tanpa Potong (Fit)"])
        form.addRow("Target Layar:", self.wp_target_combo)
        form.addRow("Mode 16:9:", self.wp_fit_combo)
        cl.addLayout(form)

        arow = QHBoxLayout()
        arow.setSpacing(8)
        self.wp_apply_btn = _make_btn("Terapkan Wallpaper ke TV", "emerald")
        self.wp_apply_btn.setEnabled(False)
        self.wp_apply_btn.clicked.connect(self._on_wp_apply_selected)
        b_pick2 = _make_btn("Pilih File PC...", "secondary")
        b_pick2.clicked.connect(self._on_wp_pick_local)
        arow.addWidget(self.wp_apply_btn, 1)
        arow.addWidget(b_pick2)
        cl.addLayout(arow)

        safe = QLabel(
            "Aman 100% Anti-Bootloop • Otomatis dinormalisasi ke 1920×1080 JPEG, backup wallpaper awal otomatis, izin & konteks SELinux Android 7–14 terjaga, tanpa sentuh partisi /system."
        )
        safe.setObjectName("WpSafeNote")
        safe.setWordWrap(True)
        cl.addWidget(safe)
        cl.addStretch(1)
        studio.addWidget(ctrl_card, 1)
        root.addLayout(studio)

        # Section 2: Studio HD Presets Grid
        pcard = QFrame()
        pcard.setProperty("card", "surface")
        pcl = QVBoxLayout(pcard)
        pcl.setContentsMargins(14, 12, 14, 12)
        pcl.setSpacing(10)
        pk2 = QLabel("KOLEKSI WALLPAPER STUDIO SIAP PAKAI (FULL HD 1920×1080)")
        pk2.setProperty("role", "kicker")
        pcl.addWidget(pk2)

        pgrid = QGridLayout()
        pgrid.setSpacing(10)
        self._wp_preset_grid = pgrid
        self._wp_preset_cards: list[QWidget] = []
        for idx, preset in enumerate(PRESET_WALLPAPERS):
            thumb_p = render_preset_wallpaper(preset, 260, 146)
            item_card = QFrame()
            item_card.setProperty("card", "wpPreset")
            item_card.setMinimumWidth(0)
            il = QVBoxLayout(item_card)
            il.setContentsMargins(9, 9, 9, 9)
            il.setSpacing(6)

            tlbl = QLabel()
            tlbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
            tlbl.setFixedHeight(102)
            tpm = QPixmap(str(thumb_p))
            if not tpm.isNull():
                tlbl.setPixmap(tpm.scaled(220, 102, Qt.AspectRatioMode.KeepAspectRatioByExpanding, Qt.TransformationMode.SmoothTransformation))
            tlbl.setStyleSheet("border-radius: 8px; background: #060a12;")
            il.addWidget(tlbl)

            pt = QLabel(preset.title)
            pt.setStyleSheet("font-size: 13px; font-weight: 700; color: #f8fafc;")
            ps = QLabel(preset.subtitle)
            ps.setProperty("role", "muted")
            ps.setWordWrap(True)
            il.addWidget(pt)
            il.addWidget(ps)

            pb = QHBoxLayout()
            pb.setSpacing(6)
            b_prv = _make_btn("Preview", "secondary")
            b_prv.clicked.connect(lambda _=False, pr=preset: self._on_wp_select_preset(pr, apply_now=False))
            b_use = _make_btn("Terapkan", "primary")
            b_use.clicked.connect(lambda _=False, pr=preset: self._on_wp_select_preset(pr, apply_now=True))
            pb.addWidget(b_prv, 1)
            pb.addWidget(b_use, 1)
            il.addLayout(pb)
            self._wp_preset_cards.append(item_card)
        _reflow_grid(pgrid, self._wp_preset_cards, 3)
        pcl.addLayout(pgrid)
        root.addWidget(pcard)

        # Section 3: Wallpapers stored on the STB internal storage (/sdcard/)
        scard = QFrame()
        scard.setProperty("card", "surface")
        scl = QVBoxLayout(scard)
        scl.setContentsMargins(14, 12, 14, 12)
        scl.setSpacing(8)
        sh = QHBoxLayout()
        sk = QLabel("DAFTAR GAMBAR DI INTERNAL STORAGE STB (/sdcard/ — JPG, JPEG, PNG, WebP)")
        sk.setProperty("role", "kicker")
        sk.setWordWrap(True)
        self.wp_count_lbl = QLabel("0 file")
        self.wp_count_lbl.setProperty("role", "muted")
        sh.addWidget(sk, 1)
        sh.addWidget(self.wp_count_lbl)
        scl.addLayout(sh)

        self.wp_search_edit = QLineEdit()
        self.wp_search_edit.setPlaceholderText("Cari nama file gambar atau folder di internal storage STB...")
        self.wp_search_edit.textChanged.connect(lambda _: self._render_wp_stb_list())
        scl.addWidget(self.wp_search_edit)

        self.wp_list_lay = QVBoxLayout()
        self.wp_list_lay.setSpacing(6)
        scl.addLayout(self.wp_list_lay)
        root.addWidget(scard)
        root.addStretch(1)

        return _make_scroll_page(host)

    def _set_wp_preview_image(self, img_path: str) -> None:
        self._wp_last_preview_path = img_path
        pw, ph = self._wp_preview_dims
        pm = QPixmap(img_path)
        if not pm.isNull():
            self.wp_preview_lbl.setPixmap(
                pm.scaled(pw, ph, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            )
            self.wp_preview_lbl.setText("")
            self.wp_preview_stack.setCurrentIndex(0)
        else:
            self.wp_preview_err_lbl.setText("Format gambar preview tidak dapat dirender.")
            self.wp_preview_stack.setCurrentIndex(2)

    def _on_wp_preview_progress_ui(
        self,
        title: str,
        sub: str,
        pct: int,
        expected_gen: int = -1,
        active_only: bool = False,
    ) -> None:
        if expected_gen >= 0 and expected_gen != self._wp_preview_gen:
            return
        if active_only and (self._wp_selected_local or self._wp_selected_preset or self._wp_selected_remote):
            return
        if title:
            self.wp_preview_ldr_title.setText(title)
        if sub:
            self.wp_preview_ldr_sub.setText(sub)
        if pct < 0:
            self.wp_preview_progress.setRange(0, 0)
        else:
            self.wp_preview_progress.setRange(0, 100)
            self.wp_preview_progress.setValue(max(0, min(100, pct)))
        self.wp_preview_stack.setCurrentIndex(1)

    def _emit_wp_stream_progress(
        self,
        received: int,
        total: int,
        label: str = "Mengunduh Wallpaper Aktif...",
        *,
        expected_gen: int = -1,
        active_only: bool = False,
    ) -> None:
        if total > 0:
            pct = int(min(100, (received / total) * 100))
            rec_s = f"{received / (1024 * 1024):.2f}" if total >= 1024 * 1024 else f"{received / 1024:.0f}"
            tot_s = f"{total / (1024 * 1024):.2f} MB" if total >= 1024 * 1024 else f"{total / 1024:.0f} KB"
            sub = f"{pct}%  •  {rec_s} / {tot_s}"
        else:
            pct = -1
            sub = f"{received / 1024:.0f} KB diterima..."
        self.bridge.wp_preview_progress.emit(label, sub, pct, expected_gen, active_only)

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
        self._on_wp_preview_progress_ui("Mengunduh Wallpaper Aktif...", "Menghubungkan ke STB...", 2)

        def worker() -> None:
            try:
                info2 = fetch_current_wallpaper_preview(
                    serial,
                    info,
                    on_progress=lambda r, t: self._emit_wp_stream_progress(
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
            self.bridge.wp_active_preview_ready.emit(info2)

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
            self._on_wp_preview_progress_ui("Memindai Wallpaper STB...", "Membaca info wallpaper aktif...", -1)

        def worker() -> None:
            try:
                # Phase 1 (<1s): fast metadata + full internal storage scan
                info = get_wallpaper_metadata(serial)
                items = list_stb_wallpapers(serial)
            except Exception as exc:
                info = WallpaperInfo(error=str(exc))
                items = []
            self.bridge.wp_loaded.emit(info, items)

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
                        on_progress=lambda r, t: self._emit_wp_stream_progress(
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
                self.bridge.wp_active_preview_ready.emit(info2)

        threading.Thread(target=worker, daemon=True).start()

    def _render_wallpaper_preview_only(self, info: WallpaperInfo) -> None:
        self._wp_info = info
        self.wp_save_btn.setEnabled(bool(info.has_wallpaper and info.preview_path))
        if info.has_wallpaper and info.preview_path and Path(info.preview_path).exists():
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._set_wp_preview_image(info.preview_path)
                self.wp_mode_pill.setText("Wallpaper Aktif TV")
            sz_txt = f"{info.size_bytes / 1024:.0f} KB" if info.size_bytes < 1024 * 1024 else f"{info.size_bytes / (1024 * 1024):.2f} MB"
            dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else "Resolusi otomatis"
            bak_txt = "Backup Awal Siap" if info.has_backup else "Backup otomatis saat ganti pertama"
            self.wp_meta_lbl.setText(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  {bak_txt}")
        else:
            err_msg = info.error or "Preview wallpaper aktif belum tersedia."
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self.wp_preview_err_lbl.setText(err_msg)
                self.wp_preview_stack.setCurrentIndex(2)
            sz_txt = f"{info.size_bytes / (1024 * 1024):.2f} MB" if info.size_bytes >= 1024 * 1024 else f"{info.size_bytes / 1024:.0f} KB"
            dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else ""
            prefix = f"{info.launcher_note} ({dim_txt}, {sz_txt}) — " if dim_txt else ""
            self.wp_meta_lbl.setText(prefix + err_msg)

    def _render_wallpaper_page(self, info: WallpaperInfo, items: list[StbWallpaperItem]) -> None:
        self._wp_loading = False
        self.wp_loading.set_loading(False)
        self._wp_info = info
        self._wp_items = items

        self.wp_restore_btn.setEnabled(bool(info.has_backup))
        self.wp_save_btn.setEnabled(bool(info.has_wallpaper and info.preview_path))

        sz_txt = f"{info.size_bytes / 1024:.0f} KB" if info.size_bytes < 1024 * 1024 else f"{info.size_bytes / (1024 * 1024):.2f} MB"
        dim_txt = f"{info.width}×{info.height}" if (info.width and info.height) else "Resolusi otomatis"
        bak_txt = "Backup Awal Siap" if info.has_backup else "Backup otomatis saat ganti pertama"

        if info.has_wallpaper and info.preview_path and Path(info.preview_path).exists():
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._set_wp_preview_image(info.preview_path)
                self.wp_mode_pill.setText("Wallpaper Aktif TV")
            self.wp_meta_lbl.setText(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  {bak_txt}")
        elif info.exists_on_stb:
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self._on_wp_preview_progress_ui("Mengunduh Wallpaper Aktif...", f"0%  •  0 / {sz_txt}", 2)
            self.wp_meta_lbl.setText(f"{info.launcher_note}  •  {dim_txt}  •  {sz_txt}  •  Mengunduh preview cepat (streaming)...")
        else:
            err_msg = info.error or "Preview wallpaper aktif belum tersedia (STB mungkin non-root)."
            if not self._wp_selected_local and not self._wp_selected_preset and not self._wp_selected_remote:
                self.wp_preview_err_lbl.setText(err_msg)
                self.wp_preview_stack.setCurrentIndex(2)
            self.wp_meta_lbl.setText(err_msg)

        self._render_wp_stb_list()

    def _render_wp_stb_list(self) -> None:
        _clear_layout(self.wp_list_lay)
        q = self.wp_search_edit.text().strip().lower() if hasattr(self, "wp_search_edit") else ""
        filtered = [
            it for it in self._wp_items
            if not q or q in it.name.lower() or q in it.folder.lower() or q in it.remote_path.lower()
        ]
        self.wp_count_lbl.setText(f"{len(filtered)} / {len(self._wp_items)} file" if q else f"{len(self._wp_items)} file")
        if not filtered:
            emp = QLabel(
                "Tidak ada gambar yang cocok dengan pencarian."
                if q
                else "Belum ada file gambar (.jpg/.jpeg/.png/.webp) di internal storage /sdcard/ STB. Gunakan 'Upload Foto PC' atau pilih koleksi Studio HD di atas."
            )
            emp.setProperty("role", "muted")
            emp.setWordWrap(True)
            self.wp_list_lay.addWidget(emp)
            return

        for it in filtered:
            row = QFrame()
            row.setProperty("card", "row")
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 7, 10, 7)
            rl.setSpacing(10)

            col = QVBoxLayout()
            col.setSpacing(1)
            nm = QLabel(it.name)
            nm.setStyleSheet("font-size: 13px; font-weight: 700; color: #f8fafc;")
            sz_s = f"{it.size_bytes / 1024:.0f} KB" if it.size_bytes < 1024 * 1024 else f"{it.size_bytes / (1024 * 1024):.2f} MB"
            sub = QLabel(f"{it.folder}  •  {sz_s}  •  {it.remote_path}")
            sub.setProperty("role", "muted")
            col.addWidget(nm)
            col.addWidget(sub)
            rl.addLayout(col, 1)

            b_p = _make_btn("Preview", "secondary")
            b_p.clicked.connect(lambda _=False, item=it: self._on_wp_preview_stb_item(item))
            b_a = _make_btn("Terapkan", "emerald")
            b_a.clicked.connect(lambda _=False, item=it: self._on_wp_apply_stb_item(item))
            rl.addWidget(b_p)
            rl.addWidget(b_a)
            if it.can_delete:
                b_d = _make_btn("Hapus", "danger")
                b_d.clicked.connect(lambda _=False, item=it: self._on_wp_delete_stb_item(item))
                rl.addWidget(b_d)
            self.wp_list_lay.addWidget(row)

    def _wp_opts(self) -> tuple[str, str]:
        target = "both" if self.wp_target_combo.currentIndex() == 1 else "home"
        fit_mode = "contain" if self.wp_fit_combo.currentIndex() == 1 else "cover"
        return target, fit_mode

    def _on_wp_pick_local(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Pilih Gambar Wallpaper", "", "Gambar (*.png *.jpg *.jpeg *.webp)")
        if not p:
            return
        self._wp_preview_gen += 1
        self._wp_selected_local = p
        self._wp_selected_remote = ""
        self._wp_selected_preset = None
        self._wp_selected_label = Path(p).name
        self._set_wp_preview_image(p)
        self.wp_mode_pill.setText("Preview Pilihan PC")
        self.wp_selected_lbl.setText(f"Siap diterapkan dari PC: {Path(p).name}")
        self.wp_apply_btn.setEnabled(True)

    def _on_wp_select_preset(self, preset: PresetWallpaper, apply_now: bool = False) -> None:
        thumb = render_preset_wallpaper(preset, 640, 360)
        self._wp_preview_gen += 1
        self._wp_selected_preset = preset
        self._wp_selected_local = ""
        self._wp_selected_remote = ""
        self._wp_selected_label = f"Preset {preset.title}"
        self._set_wp_preview_image(str(thumb))
        self.wp_mode_pill.setText(f"Preview Preset: {preset.title}")
        self.wp_selected_lbl.setText(f"Preset HD terpilih: {preset.title} (1920×1080) — {preset.subtitle}")
        self.wp_apply_btn.setEnabled(True)
        if apply_now:
            self._on_wp_apply_selected()

    def _on_wp_apply_selected(self) -> None:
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
                self.wp_apply_btn.setEnabled(False)
                self._load_wallpaper_page_data()

        self._run_bg(task, "Menerapkan wallpaper ke layar TV STB...", on_done=on_done)

    def _on_wp_preview_stb_item(self, item: StbWallpaperItem) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._wp_preview_gen += 1
        my_gen = self._wp_preview_gen
        self._wp_active_fetches += 1
        self._on_wp_preview_progress_ui(f"Menarik '{item.name}'...", "Menghubungkan ke STB...", 2)

        def worker() -> None:
            try:
                ok, path_or_err = pull_stb_wallpaper_preview(
                    serial,
                    item.remote_path,
                    expected_bytes=item.size_bytes,
                    on_progress=lambda r, t: self._emit_wp_stream_progress(
                        r, t, f"Menarik '{item.name}'...", expected_gen=my_gen
                    ),
                )
            finally:
                self._wp_active_fetches = max(0, self._wp_active_fetches - 1)
            self.bridge.wp_preview_ready.emit(ok, path_or_err, item, my_gen)

        threading.Thread(target=worker, daemon=True).start()

    def _on_wp_preview_ready(self, ok: bool, path_or_err: str, item: StbWallpaperItem, gen: int = -1) -> None:
        if gen >= 0 and gen != self._wp_preview_gen:
            return
        if ok:
            self._wp_selected_remote = item.remote_path
            self._wp_selected_local = ""
            self._wp_selected_preset = None
            self._wp_selected_label = item.name
            self._set_wp_preview_image(path_or_err)
            self.wp_mode_pill.setText("Preview Memori STB")
            self.wp_selected_lbl.setText(f"Siap diterapkan dari STB: {item.name} ({item.folder})")
            self.wp_apply_btn.setEnabled(True)
        else:
            self.wp_preview_err_lbl.setText(path_or_err)
            self.wp_preview_stack.setCurrentIndex(2)
            self._toast(path_or_err)

    def _on_wp_apply_stb_item(self, item: StbWallpaperItem) -> None:
        self._wp_selected_remote = item.remote_path
        self._wp_selected_local = ""
        self._wp_selected_preset = None
        self._on_wp_apply_selected()

    def _on_wp_delete_stb_item(self, item: StbWallpaperItem) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if QMessageBox.question(
            self,
            f"Hapus Wallpaper '{item.name}'?",
            f"File {item.remote_path} akan dihapus dari koleksi RIF-Wallpapers di STB.",
        ) != QMessageBox.StandardButton.Yes:
            return
        self._run_bg(
            lambda: delete_stb_wallpaper(serial, item.remote_path),
            f"Menghapus {item.name}...",
            on_done=lambda ok, _: self._load_wallpaper_page_data() if ok else None,
        )

    def _on_wp_download_active(self) -> None:
        src = self._wp_info.preview_path
        if not src or not Path(src).exists():
            self._toast("Wallpaper aktif belum dimuat.")
            return
        dest, _ = QFileDialog.getSaveFileName(self, "Simpan Wallpaper Aktif STB", "stb-wallpaper-aktif.png", "Gambar (*.png *.jpg)")
        if dest:
            try:
                import shutil

                shutil.copy2(src, dest)
                self._toast(f"Wallpaper disimpan ke {Path(dest).name}")
            except Exception as exc:
                self._toast(f"Gagal menyimpan: {exc}")

    def _on_wp_restore_original(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if QMessageBox.question(
            self,
            "Kembalikan Wallpaper Awal STB?",
            "Wallpaper sistem STB akan dikembalikan ke cadangan asli sebelum pertama kali diganti.",
        ) != QMessageBox.StandardButton.Yes:
            return
        self._wp_selected_local = ""
        self._wp_selected_remote = ""
        self._wp_selected_preset = None
        self._run_bg(
            lambda: restore_original_wallpaper(serial),
            "Mengembalikan wallpaper awal STB...",
            on_done=lambda ok, _: self._load_wallpaper_page_data() if ok else None,
        )

    # ------------------------------------------------------------------
    # PAGE 6B: CEK PEMBARUAN & 1-KLIK AUTO-UPDATER (MODERN v7.2 REDESIGN)
    # ------------------------------------------------------------------
    def _build_updates_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        # 1. MODERN GRADIENT HERO CARD
        self.upd_hero_card = QFrame()
        self.upd_hero_card.setProperty("card", "updateHeroLatest")
        hl_outer = QVBoxLayout(self.upd_hero_card)
        hl_outer.setContentsMargins(16, 14, 16, 14)
        hl_outer.setSpacing(12)

        hl = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        hl.setSpacing(12)
        self._upd_hero_top_lay = hl

        hl_l = QHBoxLayout()
        hl_l.setSpacing(14)
        if self._icon_png.exists():
            pic = QLabel()
            pic.setPixmap(QPixmap(str(self._icon_png)).scaled(52, 52, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            hl_l.addWidget(pic, 0, Qt.AlignmentFlag.AlignTop)
        else:
            hl_l.addWidget(IconBadge("vpn", "sky"))

        ht = QVBoxLayout()
        ht.setSpacing(4)
        hl1 = FlowLayout(h_spacing=8, v_spacing=4)
        t1 = QLabel(__app_name__)
        t1.setProperty("role", "pageTitle")
        self.upd_status_badge = QLabel("Memeriksa...")
        self.upd_status_badge.setProperty("badge", "checking")
        hl1.addWidget(t1)
        hl1.addWidget(self.upd_status_badge)
        ht.addLayout(hl1)
        self.upd_sub_lbl = QLabel("Pembaruan dicek otomatis secara realtime. Bila ada versi baru, kamu bisa memasangnya dalam 1 klik tanpa repot.")
        self.upd_sub_lbl.setProperty("role", "pageSub")
        self.upd_sub_lbl.setWordWrap(True)
        ht.addWidget(self.upd_sub_lbl)
        hl_l.addLayout(ht, 1)
        hl.addLayout(hl_l, 1)

        upd_btns = FlowLayout(h_spacing=6, v_spacing=6)
        self.upd_install_btn = _make_btn("Pasang Update Otomatis", "emerald")
        self.upd_install_btn.hide()
        self.upd_install_btn.clicked.connect(self._on_install_app_update)
        upd_btns.addWidget(self.upd_install_btn)

        self.upd_check_btn = _make_btn("Cek Sekarang", "primary")
        self.upd_check_btn.clicked.connect(lambda: self._check_for_updates(manual=True, force=True))
        upd_btns.addWidget(self.upd_check_btn)
        hl.addLayout(upd_btns)
        hl_outer.addLayout(hl)

        # 3 Clean Meta Tiles inside Hero (stacks cleanly on compact screens)
        meta_row = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        meta_row.setSpacing(10)
        self._upd_meta_lay = meta_row

        def _upd_meta(kicker: str, initial: str) -> QLabel:
            b = QFrame()
            b.setProperty("card", "subPanel")
            bl = QVBoxLayout(b)
            bl.setContentsMargins(12, 9, 12, 9)
            bl.setSpacing(2)
            kl = QLabel(kicker)
            kl.setProperty("role", "kvKey")
            vl = QLabel(initial)
            vl.setProperty("role", "cardTitle")
            bl.addWidget(kl)
            bl.addWidget(vl)
            meta_row.addWidget(b, 1)
            return vl

        self.upd_meta_cur = _upd_meta("VERSI TERPASANG", f"v{__version__}")
        self.upd_meta_lat = _upd_meta("VERSI TERBARU (GITHUB)", "Memeriksa...")
        self.upd_meta_date = _upd_meta("TANGGAL RILIS & KEAMANAN", "—")
        hl_outer.addLayout(meta_row)

        self.upd_prog_box = QFrame()
        self.upd_prog_box.setProperty("card", "subPanel")
        self.upd_prog_box.hide()
        pl = QVBoxLayout(self.upd_prog_box)
        pl.setContentsMargins(12, 10, 12, 10)
        pl.setSpacing(6)
        self.upd_prog_stage = QLabel("Menyiapkan pembaruan...")
        self.upd_prog_stage.setProperty("role", "cardTitle")
        self.upd_prog_stage.setWordWrap(True)
        self.upd_prog_bar = QProgressBar()
        self.upd_prog_bar.setRange(0, 100)
        pl.addWidget(self.upd_prog_stage)
        pl.addWidget(self.upd_prog_bar)
        hl_outer.addWidget(self.upd_prog_box)
        root.addWidget(self.upd_hero_card)

        self.upd_loading = ModernLoadingBannerWidget(
            "Memeriksa Pembaruan Realtime dari GitHub...",
            "Mengecek versi terbaru RIF STB Control...",
        )
        root.addWidget(self.upd_loading)

        # 2. CLEAN VISUAL RELEASE HIGHLIGHTS CARD (NO RAW MARKDOWN!)
        dc = QFrame()
        dc.setProperty("card", "surface")
        dl = QVBoxLayout(dc)
        dl.setContentsMargins(18, 16, 18, 16)
        dl.setSpacing(12)

        dh = QHBoxLayout()
        dh.addWidget(IconBadge("apk", "sky", small=True))
        self.upd_detail_title = QLabel("APA YANG BARU DI VERSI INI")
        self.upd_detail_title.setProperty("role", "kicker")
        dh.addWidget(self.upd_detail_title, 1)
        self.upd_browser_btn = _make_btn("Buka Halaman Rilis GitHub", "secondary")
        self.upd_browser_btn.clicked.connect(lambda: webbrowser.open(self._latest_update_url or "https://github.com/mohnipaki27/rif-stb-control/releases/latest"))
        dh.addWidget(self.upd_browser_btn)
        dl.addLayout(dh)

        self.upd_highlights_lay = QVBoxLayout()
        self.upd_highlights_lay.setSpacing(8)
        ph = QLabel("Memuat daftar pembaruan terbaru dari GitHub...")
        ph.setProperty("role", "muted")
        self.upd_highlights_lay.addWidget(ph)
        dl.addLayout(self.upd_highlights_lay)
        dl.addStretch(1)

        root.addWidget(dc, 1)
        return _make_scroll_page(host)

    def _render_update_highlights(self, items: list[tuple[str, str]], fallback_text: str) -> None:
        if not hasattr(self, "upd_highlights_lay"):
            return
        _clear_layout(self.upd_highlights_lay)
        if not items:
            lbl = QLabel(fallback_text)
            lbl.setProperty("role", "muted")
            lbl.setWordWrap(True)
            self.upd_highlights_lay.addWidget(lbl)
            return
        for title, desc in items:
            card = QFrame()
            card.setProperty("card", "releaseItem")
            cl = QHBoxLayout(card)
            cl.setContentsMargins(14, 11, 14, 11)
            cl.setSpacing(12)
            dot = QLabel("●")
            dot.setStyleSheet("color: #38bdf8; font-size: 12px; font-weight: 900; background: transparent;")
            dot.setAlignment(Qt.AlignmentFlag.AlignTop)
            cl.addWidget(dot)
            col = QVBoxLayout()
            col.setSpacing(3)
            tl = QLabel(title)
            tl.setProperty("role", "releaseTitle")
            tl.setWordWrap(True)
            dl = QLabel(desc)
            dl.setProperty("role", "releaseDesc")
            dl.setWordWrap(True)
            col.addWidget(tl)
            col.addWidget(dl)
            cl.addLayout(col, 1)
            self.upd_highlights_lay.addWidget(card)

    def _on_install_app_update(self) -> None:
        if self._updating_app or not self._latest_update_result or not self._latest_update_result.has_update:
            return
        res = self._latest_update_result
        self._updating_app = True
        self.upd_install_btn.setEnabled(False)
        self.upd_check_btn.setEnabled(False)
        self.upd_prog_box.show()
        self.upd_prog_bar.setValue(5)
        self.upd_prog_stage.setText(f"Memulai unduhan RIF STB Control v{res.latest_version}...")

        def worker() -> None:
            ok, msg, need_exit = download_and_install_update(
                res,
                on_progress=lambda frac, stage: self.bridge.update_install_prog.emit(frac, stage),
            )
            self.bridge.update_install_done.emit(ok, msg, need_exit)

        threading.Thread(target=worker, daemon=True).start()

    def _on_update_install_progress(self, frac: float, stage: str) -> None:
        self.upd_prog_bar.setValue(int(max(0.0, min(1.0, frac)) * 100))
        self.upd_prog_stage.setText(stage)

    def _on_update_install_done(self, ok: bool, msg: str, need_exit: bool) -> None:
        self._updating_app = False
        self.upd_check_btn.setEnabled(True)
        self.upd_prog_stage.setText(msg)
        self._toast(msg)
        self._log(("OK: " if ok else "ERROR: ") + msg)
        if ok and need_exit:
            self.upd_prog_bar.setValue(100)
            # On Windows, Inno Setup /SILENT is already running and will replace files + relaunch!
            if sys.platform == "win32":
                QTimer.singleShot(1400, lambda: QApplication.quit())
        else:
            self.upd_install_btn.setEnabled(bool(self._latest_update_result and self._latest_update_result.has_update))

    # ------------------------------------------------------------------
    # PAGE 7: SETTINGS
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> QWidget:
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(16, 14, 16, 18)
        root.setSpacing(12)

        # Power & Polling
        c1 = QFrame()
        c1.setProperty("card", "surface")
        f1 = QFormLayout(c1)
        f1.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        f1.setContentsMargins(14, 12, 14, 12)
        f1.setSpacing(10)
        k1 = QLabel("KEBIJAKAN HEMAT DAYA STB (DEFAULT 0% LOOP)")
        k1.setProperty("role", "kicker")
        f1.addRow(k1)
        self.auto_ref_chk = QCheckBox("Aktifkan Auto-Refresh Berkala (biarkan mati untuk 0% loop)")
        self.auto_ref_chk.toggled.connect(self._on_settings_changed)
        self.pause_unfocus_chk = QCheckBox("Jeda Auto-Refresh saat jendela tidak aktif")
        self.pause_unfocus_chk.toggled.connect(self._on_settings_changed)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(10, 180)
        self.interval_spin.setSingleStep(5)
        self.interval_spin.valueChanged.connect(self._on_settings_changed)
        self.hw_accel_chk = QCheckBox("Akselerasi GPU Direct3D 11 (berlaku setelah buka ulang)")
        self.hw_accel_chk.toggled.connect(self._on_settings_changed)
        f1.addRow(self.auto_ref_chk)
        f1.addRow(self.pause_unfocus_chk)
        f1.addRow("Interval (detik):", self.interval_spin)
        f1.addRow(self.hw_accel_chk)
        root.addWidget(c1)

        # Scrcpy
        c2 = QFrame()
        c2.setProperty("card", "surface")
        f2 = QFormLayout(c2)
        f2.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        f2.setContentsMargins(14, 12, 14, 12)
        f2.setSpacing(10)
        k2 = QLabel("REMOTE LAYAR SCRCPY (PINTAR ADAPTIF & ANTI-FORCE CLOSE)")
        k2.setProperty("role", "kicker")
        f2.addRow(k2)
        self.preset_keys = ["fast", "relay", "ultra", "balanced", "hd", "custom"]
        self.preset_combo = _compact_combo(QComboBox(), 18)
        self.preset_combo.addItems([
            "Pintar Adaptif (Disarankan — otomatis bedakan Relay/Tethering vs Direct/LAN)",
            "Khusus Relay / Tethering HP (512p / 500K / 12 FPS + Buffer 90ms)",
            "Ultra Hemat (480p / 400K / 10 FPS — sinyal lemah)",
            "Seimbang (768p / 1.2–1.5 Mbps / 20–24 FPS)",
            "Tajam HD (1080p / 4 Mbps / 30 FPS — khusus LAN/Direct cepat)",
            "Custom (Atur Manual di bawah)",
        ])
        self.preset_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.codec_keys = ["auto", "h264_amlogic", "vp8", "h264_sw", "h264", "h265"]
        self.codec_combo = _compact_combo(QComboBox(), 18)
        self.codec_combo.addItems([
            "Otomatis Pintar (Adaptif chipset dan jaringan)",
            "H.264 — Hardware Amlogic (16x16 ringan CPU + auto-fallback VP8)",
            "VP8 — Google Software (Paling kompatibel Amlogic)",
            "H.264 — Google Software (Alternatif cepat)",
            "H.264 — Hardware Standar (STB Modern)",
            "H.265 — HEVC (STB Modern)",
        ])
        self.codec_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.res_keys = ["480", "512", "640", "768", "1080", "0"]
        self.res_combo = _compact_combo(QComboBox(), 16)
        self.res_combo.addItems(["480p (Paling ringan)", "512p (16x16 Relay)", "640p (Ringan)", "768p (16x16 HD)", "1080p", "Asli (Original)"])
        self.res_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.bitrate_keys = ["400K", "550K", "1M", "1500K", "2M", "4M", "8M"]
        self.bitrate_combo = _compact_combo(QComboBox(), 16)
        self.bitrate_combo.addItems(["400 Kbps (Ultra hemat)", "550 Kbps (Relay)", "1 Mbps", "1.5 Mbps", "2 Mbps", "4 Mbps", "8 Mbps"])
        self.bitrate_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.fps_keys = ["10", "12", "15", "20", "24", "30", "60"]
        self.fps_combo = _compact_combo(QComboBox(), 16)
        self.fps_combo.addItems(["10 FPS (Ultra hemat)", "12 FPS (Relay)", "15 FPS", "20 FPS", "24 FPS", "30 FPS", "60 FPS"])
        self.fps_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.audio_chk = QCheckBox("Teruskan Audio TV (otomatis untuk Android 11+)")
        self.audio_chk.toggled.connect(self._on_settings_changed)
        self.fs_chk = QCheckBox("Akses Layar STB Fullscreen")
        self.fs_chk.toggled.connect(self._on_settings_changed)
        self.awake_chk = QCheckBox("Tetap Nyala (Stay Awake) saat Remote")
        self.awake_chk.toggled.connect(self._on_settings_changed)
        self.auto_reconn_chk = QCheckBox("Auto-Reconnect (3x) & Auto-Fallback VP8 jika Scrcpy putus")
        self.auto_reconn_chk.toggled.connect(self._on_settings_changed)
        self.amlogic_osd_chk = QCheckBox(
            "Anti-Blank Live Video Amlogic saat Scrcpy (sementara — otomatis kembali Mode Adem saat ditutup)"
        )
        self.amlogic_osd_chk.toggled.connect(self._on_settings_changed)
        self.root_chk = QCheckBox("Terminal STB otomatis masuk Root (Magisk su) jika tersedia")
        self.root_chk.toggled.connect(self._on_settings_changed)

        f2.addRow("Profil Performa:", self.preset_combo)
        f2.addRow("Video Encoder:", self.codec_combo)
        f2.addRow("Resolusi (Custom):", self.res_combo)
        f2.addRow("Bitrate (Custom):", self.bitrate_combo)
        f2.addRow("FPS (Custom):", self.fps_combo)
        f2.addRow(self.audio_chk)
        f2.addRow(self.fs_chk)
        f2.addRow(self.awake_chk)
        f2.addRow(self.auto_reconn_chk)
        f2.addRow(self.amlogic_osd_chk)
        f2.addRow(self.root_chk)
        root.addWidget(c2)

        # Billing & TV Banner Defaults Card
        c_bill = QFrame()
        c_bill.setProperty("card", "surface")
        fb = QFormLayout(c_bill)
        fb.setRowWrapPolicy(QFormLayout.RowWrapPolicy.WrapLongRows)
        fb.setContentsMargins(14, 12, 14, 12)
        fb.setSpacing(10)
        kb = QLabel("IDENTITAS TAGIHAN & TEMPLATE BANNER JATUH TEMPO TV")
        kb.setProperty("role", "kicker")
        fb.addRow(kb)
        self.bill_admin_edit = QLineEdit()
        self.bill_admin_edit.textChanged.connect(self._on_settings_changed)
        self.bill_contact_edit = QLineEdit()
        self.bill_contact_edit.setPlaceholderText("No. WA / Info Rekening / QRIS")
        self.bill_contact_edit.textChanged.connect(self._on_settings_changed)
        self.bill_title_edit = QLineEdit()
        self.bill_title_edit.textChanged.connect(self._on_settings_changed)
        self.bill_msg_edit = QLineEdit()
        self.bill_msg_edit.textChanged.connect(self._on_settings_changed)
        fb.addRow("Nama Admin / Usaha:", self.bill_admin_edit)
        fb.addRow("Kontak WA & Pembayaran:", self.bill_contact_edit)
        fb.addRow("Judul Banner TV:", self.bill_title_edit)
        fb.addRow("Pesan Tagihan TV:", self.bill_msg_edit)
        root.addWidget(c_bill)

        # App Updates Card
        c_upd = QFrame()
        c_upd.setProperty("card", "surface")
        lu = QVBoxLayout(c_upd)
        lu.setContentsMargins(16, 14, 16, 14)
        lu.setSpacing(8)
        ku = QLabel("PEMBARUAN RIF STB CONTROL")
        ku.setProperty("role", "kicker")
        lu.addWidget(ku)
        self.chk_upd_chk = QCheckBox("Cek versi baru otomatis saat aplikasi dibuka (1x ringan ke GitHub Releases)")
        self.chk_upd_chk.toggled.connect(self._on_settings_changed)
        lu.addWidget(self.chk_upd_chk)
        urow = QHBoxLayout()
        b_cu = _make_btn(f"Cek Update Sekarang (Terpasang v{__version__})", "primary")
        b_cu.clicked.connect(lambda: self._check_for_updates(manual=True))
        urow.addWidget(b_cu)
        urow.addStretch(1)
        lu.addLayout(urow)
        root.addWidget(c_upd)

        # Backup & Restore JSON Card
        c_bk = QFrame()
        c_bk.setProperty("card", "surface")
        lbk = QVBoxLayout(c_bk)
        lbk.setContentsMargins(16, 14, 16, 14)
        lbk.setSpacing(8)
        kbk = QLabel("BACKUP & RESTORE DAFTAR STB (JSON)")
        kbk.setProperty("role", "kicker")
        lbk.addWidget(kbk)
        bk_desc = QLabel("Export seluruh daftar STB ke file .json sebelum install ulang Windows atau pindah PC, lalu Import kembali dalam 1 klik (tanpa kunci rahasia).")
        bk_desc.setProperty("role", "muted")
        bk_desc.setWordWrap(True)
        lbk.addWidget(bk_desc)
        bk_row = QHBoxLayout()
        b_se = _make_btn("Export JSON (Backup)", "primary")
        b_se.clicked.connect(self._on_export_fleet)
        b_si = _make_btn("Import JSON (Restore)", "emerald")
        b_si.clicked.connect(self._on_import_fleet_json)
        bk_row.addWidget(b_se)
        bk_row.addWidget(b_si)
        bk_row.addStretch(1)
        lbk.addLayout(bk_row)
        root.addWidget(c_bk)

        # Dependencies & About
        c3 = QFrame()
        c3.setProperty("card", "surface")
        l3 = QVBoxLayout(c3)
        l3.setContentsMargins(16, 14, 16, 14)
        l3.setSpacing(8)
        k3 = QLabel("STATUS DEPENDENSI & TENTANG APLIKASI")
        k3.setProperty("role", "kicker")
        l3.addWidget(k3)
        for dep in check_system_dependencies():
            r = QHBoxLayout()
            t = QLabel(f"{dep.name}  ({dep.path})")
            t.setProperty("role", "muted")
            b = QLabel("Terpasang" if dep.installed else "Belum Ada")
            b.setProperty("badge", "online" if dep.installed else "offline")
            r.addWidget(t, 1)
            r.addWidget(b)
            l3.addLayout(r)
        ab = QLabel(f"{__app_name__} v{__version__}  •  {__developer__}  •  MIT License")
        ab.setProperty("role", "cardTitle")
        ab.setWordWrap(True)
        ab.setContentsMargins(0, 8, 0, 0)
        l3.addWidget(ab)
        root.addWidget(c3)

        root.addStretch(1)
        return _make_scroll_page(host)

    # ------------------------------------------------------------------
    # Config & Probing
    # ------------------------------------------------------------------
    def _apply_config_to_widgets(self) -> None:
        self._loading_cfg = True
        try:
            self.auto_ref_chk.setChecked(self.cfg.auto_refresh)
            self.pause_unfocus_chk.setChecked(self.cfg.pause_when_unfocused)
            self.interval_spin.setValue(self.cfg.refresh_interval)
            self.hw_accel_chk.setChecked(self.cfg.hardware_accel)
            self.preset_combo.setCurrentIndex(self.preset_keys.index(self.cfg.scrcpy_preset) if self.cfg.scrcpy_preset in self.preset_keys else 0)
            self.codec_combo.setCurrentIndex(self.codec_keys.index(self.cfg.scrcpy_codec) if self.cfg.scrcpy_codec in self.codec_keys else 0)
            self.res_combo.setCurrentIndex(self.res_keys.index(self.cfg.scrcpy_max_size) if self.cfg.scrcpy_max_size in self.res_keys else 1)
            self.bitrate_combo.setCurrentIndex(self.bitrate_keys.index(self.cfg.scrcpy_bitrate) if self.cfg.scrcpy_bitrate in self.bitrate_keys else 1)
            self.fps_combo.setCurrentIndex(self.fps_keys.index(self.cfg.scrcpy_max_fps) if self.cfg.scrcpy_max_fps in self.fps_keys else 1)
            self.audio_chk.setChecked(self.cfg.scrcpy_audio)
            self.fs_chk.setChecked(self.cfg.scrcpy_fullscreen)
            self.awake_chk.setChecked(self.cfg.scrcpy_stay_awake)
            self.auto_reconn_chk.setChecked(self.cfg.scrcpy_auto_reconnect)
            self.amlogic_osd_chk.setChecked(self.cfg.scrcpy_amlogic_osd_video)
            self.root_chk.setChecked(self.cfg.terminal_root)
            self.bill_admin_edit.setText(self.cfg.billing_admin_name)
            self.bill_contact_edit.setText(self.cfg.billing_admin_contact)
            self.bill_title_edit.setText(self.cfg.billing_banner_title)
            self.bill_msg_edit.setText(self.cfg.billing_banner_message)
            self.chk_upd_chk.setChecked(self.cfg.check_updates_on_start)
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
        if hasattr(self, "upd_loading") and (manual or self._active_page_key == "updates"):
            self.upd_loading.set_loading(True)
        def _chk_upd_bg() -> None:
            try:
                res = check_app_update(__version__, force=(manual or force))
            except Exception as exc:
                res = UpdateCheckResult(current_version=__version__, error=str(exc))
            self.bridge.update_checked.emit(res, manual)

        threading.Thread(target=_chk_upd_bg, daemon=True).start()

    def _on_update_checked(self, res: UpdateCheckResult, manual: bool) -> None:
        self._checking_update = False
        self._latest_update_result = res
        if hasattr(self, "upd_loading"):
            self.upd_loading.set_loading(False)
        if res.release_url:
            self._latest_update_url = res.release_url

        if hasattr(self, "upd_status_badge"):
            sz_s = f" • {res.win_installer_size / 1_048_576:.1f} MB" if res.win_installer_size else ""
            if res.has_update:
                self.upd_hero_card.setProperty("card", "updateHeroAvail")
                self.upd_status_badge.setText(f"Versi Baru Tersedia • v{res.latest_version}")
                self.upd_status_badge.setProperty("badge", "amber")
                self.upd_sub_lbl.setText(
                    f"RIF STB Control v{res.latest_version} sudah siap dipasang! Klik 'Pasang Update Otomatis' untuk memperbarui langsung."
                )
                self.upd_meta_lat.setText(f"v{res.latest_version} (Baru!)")
                self.upd_meta_date.setText(f"{res.published_at or 'Terbaru'}{sz_s} • SHA-256")
                self.upd_detail_title.setText(f"APA YANG BARU DI v{res.latest_version}")
                self.upd_install_btn.show()
                self.upd_install_btn.setEnabled(True)
                self._render_update_highlights(parse_release_highlights(res.changelog), f"Rilis baru v{res.latest_version} tersedia.")
            elif res.checked:
                self.upd_hero_card.setProperty("card", "updateHeroLatest")
                self.upd_status_badge.setText("Sudah Versi Terbaru")
                self.upd_status_badge.setProperty("badge", "online")
                self.upd_sub_lbl.setText(
                    f"Mantap! Aplikasi kamu sudah berada di versi paling baru (v{__version__}). Cek otomatis berjalan di latar belakang."
                )
                self.upd_meta_lat.setText(f"v{res.latest_version or __version__} (Latest)")
                self.upd_meta_date.setText(f"{res.published_at or 'Terbaru'}{sz_s} • SHA-256")
                self.upd_detail_title.setText(f"FITUR & PERUBAHAN DI v{res.latest_version or __version__}")
                self.upd_install_btn.hide()
                self._render_update_highlights(parse_release_highlights(res.changelog), "Kamu sudah memakai versi terbaru RIF STB Control.")
            else:
                self.upd_hero_card.setProperty("card", "updateHeroLatest")
                self.upd_status_badge.setText("Offline / Gagal Cek")
                self.upd_status_badge.setProperty("badge", "offline")
                self.upd_sub_lbl.setText(f"Tidak dapat menghubungi GitHub Releases ({res.error or 'periksa internet'}).")
                self.upd_meta_lat.setText("Tidak terjangkau")
                self.upd_install_btn.hide()
            _repolish(self.upd_hero_card)
            _repolish(self.upd_status_badge)

        if hasattr(self, "sidebar_update_badge"):
            self.sidebar_update_badge.setVisible(bool(res.has_update))
        if hasattr(self, "header_update_btn"):
            if res.has_update:
                self.header_update_btn.setText(f"⬆  Versi Baru Tersedia (v{res.latest_version})")
                self.header_update_btn.show()
            else:
                self.header_update_btn.hide()

        if res.has_update and manual:
            self._toast(f"Versi baru v{res.latest_version} tersedia! Klik 'Pasang Update Otomatis'.")
        elif manual:
            if res.checked:
                self._toast(f"RIF STB Control v{__version__} sudah versi terbaru (Latest)!")
            else:
                self._toast("Gagal mengecek update (cek koneksi internet).")

    def _sync_scrcpy_custom_rows(self) -> None:
        is_custom = self.cfg.scrcpy_preset == "custom"
        self.res_combo.setEnabled(is_custom)
        self.bitrate_combo.setEnabled(is_custom)
        self.fps_combo.setEnabled(is_custom)

    def _on_settings_changed(self, *_) -> None:
        if self._loading_cfg:
            return
        self.cfg.auto_refresh = self.auto_ref_chk.isChecked()
        self.cfg.pause_when_unfocused = self.pause_unfocus_chk.isChecked()
        self.cfg.refresh_interval = int(self.interval_spin.value())
        self.cfg.hardware_accel = self.hw_accel_chk.isChecked()
        self.cfg.scrcpy_preset = self.preset_keys[self.preset_combo.currentIndex()]
        self.cfg.scrcpy_codec = self.codec_keys[self.codec_combo.currentIndex()]
        self.cfg.scrcpy_max_size = self.res_keys[self.res_combo.currentIndex()]
        self.cfg.scrcpy_bitrate = self.bitrate_keys[self.bitrate_combo.currentIndex()]
        self.cfg.scrcpy_max_fps = self.fps_keys[self.fps_combo.currentIndex()]
        self.cfg.scrcpy_audio = self.audio_chk.isChecked()
        self.cfg.scrcpy_fullscreen = self.fs_chk.isChecked()
        self.cfg.scrcpy_stay_awake = self.awake_chk.isChecked()
        prev_osd = self.cfg.scrcpy_amlogic_osd_video
        self.cfg.scrcpy_auto_reconnect = self.auto_reconn_chk.isChecked()
        self.cfg.scrcpy_amlogic_osd_video = self.amlogic_osd_chk.isChecked()
        self.cfg.terminal_root = self.root_chk.isChecked()
        self.cfg.billing_admin_name = self.bill_admin_edit.text().strip() or "Admin Layanan STB"
        self.cfg.billing_admin_contact = self.bill_contact_edit.text().strip()
        self.cfg.billing_banner_title = self.bill_title_edit.text().strip() or "LAYANAN STB DITANGGUHKAN"
        self.cfg.billing_banner_message = self.bill_msg_edit.text().strip() or self.cfg.billing_banner_message
        self.cfg.check_updates_on_start = self.chk_upd_chk.isChecked()
        self.cfg.save()
        self._sync_scrcpy_custom_rows()
        self._update_mode_labels()
        self._schedule_auto_refresh()
        if prev_osd != self.cfg.scrcpy_amlogic_osd_video and self.status.connected and self.status.is_amlogic and self.status.is_rooted:
            serial = self._active_serial()
            want_osd = self.cfg.scrcpy_amlogic_osd_video
            if serial and (not want_osd or self._has_active_scrcpy()):
                self._run_bg(
                    lambda: set_amlogic_osd_video_mode(serial, want_osd),
                    "Mengembalikan Mode Adem Amlogic (/dev/amvideo)..." if not want_osd else "Mengaktifkan Mode Live Video Amlogic...",
                    on_done=lambda ok, _: QTimer.singleShot(700, lambda: self.refresh_status(manual=False)) if ok else None,
                )

    def _update_mode_labels(self) -> None:
        plan = resolve_scrcpy_plan(self.cfg, self.status)
        freq = f"{self.status.cpu_freq_mhz} MHz ({self.status.cpu_gov})" if self.status.cpu_freq_mhz else "—"
        audio_s = "Audio ON" if (self.cfg.scrcpy_audio and self.status.sdk_int >= 30) else "No Audio"
        self.cpu_freq_lbl.setText(f"CPU: {freq}  •  Scrcpy: {plan.summary_short()} ({audio_s})")

    def _schedule_auto_refresh(self) -> None:
        self._auto_timer.stop()
        if self.cfg.auto_refresh:
            self._auto_timer.start(max(10, self.cfg.refresh_interval) * 1000)

    def _auto_refresh_tick(self) -> None:
        if not self.cfg.auto_refresh:
            return
        if self.cfg.pause_when_unfocused and not self.isActiveWindow():
            return
        # Pause background probes while Scrcpy (main or per-app), recording, or Wallpaper streaming is active
        rec_active = bool(self._record_proc and self._record_proc.poll() is None)
        if self._has_active_scrcpy() or rec_active or self._scrcpy_launching or self._wp_active_fetches > 0:
            return
        # Pause active STB polling when viewing non-monitoring pages (0% unnecessary STB wakeups)
        cur_page = getattr(self, "_current_page", "dashboard")
        if cur_page in ("fleet", "billing", "provision", "updates", "settings"):
            return
        # Extra power-saving backoff when STB is Asleep/Offline: probe every 3rd tick (~60s)
        if not self.status.connected or not self.status.screen_awake:
            ticks = getattr(self, "_sleep_skip_ticks", 0) + 1
            if ticks < 3:
                self._sleep_skip_ticks = ticks
                return
            self._sleep_skip_ticks = 0
        else:
            self._sleep_skip_ticks = 0
        self.refresh_status(manual=False)

    def refresh_status(self, manual: bool = False) -> None:
        dev = self._active_device()
        if not dev:
            if manual:
                self._toast("Tambahkan STB terlebih dahulu di menu Daftar STB.")
            return
        if self._probing:
            return
        self._probing = True
        if hasattr(self, "dash_loading_bar"):
            self.dash_loading_bar.show()
        if manual or not self.status.connected:
            self._set_status_state("checking", "Memeriksa...")

        prev_st = self.status
        is_light = not manual and prev_st.connected and prev_st.device_id == dev.id

        def worker() -> None:
            try:
                st = probe_device(dev, prev_status=prev_st if is_light else None, lightweight=is_light)
            except Exception as exc:
                st = StbStatus(device_id=dev.id, connected=False, error=str(exc))
            self.bridge.status_ready.emit(dev, st, manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_status_updated(self, dev: StbDevice, st: StbStatus, manual: bool) -> None:
        self.status = st
        self._fleet_statuses[dev.id] = st
        self._probing = False
        if hasattr(self, "dash_loading_bar"):
            self.dash_loading_bar.hide()
        self.hw_sub_lbl.setText(f"Snapshot {st.checked_at}")
        self.hero_title.setText(dev.name)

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
            self.hero_subtitle.setText(f"{st.model} • {st.android_ver} (SDK {st.sdk_int}) • {st.abi} • {root_tag} • {scr_tag}")
            self.chip_ip.setText(st.serial)
            self.chip_route.setText(st.via_label)
            ps = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else "—"
            self.chip_ping.setText(f"Ping {ps}")
            up_lbl = f"⏱ Uptime {st.uptime_str}"
            if st.boot_since_str:
                up_lbl += f"  •  {st.boot_since_str}"
            self.chip_uptime.setText(up_lbl)
            self.chip_uptime.setToolTip(
                f"STB telah aktif selama {st.uptime_str} ({st.boot_since_str or 'sejak boot terakhir'})"
            )
            self._sync_tailscale_relay_label()
            self.side_ip_lbl.setText(f"{dev.name} • {st.active_ip}")
            self.side_meta_lbl.setText(f"{scr_tag} • Ping {ps}")
            self.btn_home_now.setText("Bangunkan TV" if is_asleep else "Ke Home TV")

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

            self.now_fix_video_btn.hide()
            if is_asleep:
                self.now_app_lbl.setText("Layar TV Sedang Sleep / Standby")
                self.now_pkg_lbl.setText(f"Status Power: {st.wakefulness} • App terakhir: {st.foreground_name or 'Launcher'}")
                self.btn_stop_now.setEnabled(False)
                self.live_bars.set_mode("offline")
                self.now_showcase.setProperty("card", "nowShowcaseVideo")
                self.now_icon_badge.set_tone("amber")
                self.now_mode_badge.setText("Sleep / Lampu Merah")
                self.now_mode_badge.setProperty("badge", "amber")
                self.now_hint_lbl.setText("STB online (Tailscale aktif), tetapi layar TV sedang tidur/standby (lampu merah). Klik 'Bangunkan TV' jika ingin menyalakan layar.")
                self.now_hint_box.show()
            elif is_lockscr:
                self.now_app_lbl.setText("Layar TV di Lockscreen")
                self.now_pkg_lbl.setText(f"Keyguard aktif • App latar: {st.foreground_name or 'Launcher'}")
                self.btn_stop_now.setEnabled(False)
                self.live_bars.set_mode("offline")
                self.now_showcase.setProperty("card", "nowShowcaseVideo")
                self.now_icon_badge.set_tone("amber")
                self.now_mode_badge.setText("Lockscreen")
                self.now_mode_badge.setProperty("badge", "amber")
                self.now_hint_lbl.setText("STB berada di layar kunci (Lockscreen). Klik 'Ke Home TV' atau tekan OK di Remote untuk membuka.")
                self.now_hint_box.show()
            elif st.foreground_is_video or st.amlogic_video_inuse:
                self.now_app_lbl.setText(st.foreground_name or "Home / Launcher")
                act = f" ({st.foreground_activity})" if st.foreground_activity else ""
                self.now_pkg_lbl.setText(f"{st.foreground_pkg or '—'}{act}")
                self.btn_stop_now.setEnabled(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())
                self.live_bars.set_mode("video")
                if st.is_amlogic and st.amlogic_osd_video_mode is True and not st.amlogic_video_inuse:
                    self.now_showcase.setProperty("card", "nowShowcaseUi")
                    self.now_icon_badge.set_tone("emerald")
                    self.now_mode_badge.setText("Live Video • OSD")
                    self.now_mode_badge.setProperty("badge", "online")
                    if st.is_rooted and not self._has_active_scrcpy():
                        self.now_hint_lbl.setText(
                            "Mode OSD (ionvideo) aktif — menambah beban GPU/suhu STB saat tidak memakai Scrcpy. Klik 'Mode Adem' agar STB lebih dingin."
                        )
                        self.now_fix_video_btn.setText("Mode Adem")
                        self.now_fix_video_btn.show()
                        self.now_hint_box.show()
                    else:
                        self.now_hint_box.hide()
                else:
                    if st.is_amlogic and st.is_rooted and st.amlogic_osd_video_mode is True:
                        self.now_showcase.setProperty("card", "nowShowcaseVideo")
                        self.now_icon_badge.set_tone("amber")
                        self.now_mode_badge.setText("Mode OSD • Hangat")
                        self.now_mode_badge.setProperty("badge", "amber")
                        self.now_hint_lbl.setText(
                            "Mode OSD (ionvideo) masih aktif di STB. Klik 'Mode Adem' agar kembali ke jalur hardware dingin (/dev/amvideo)."
                        )
                        self.now_fix_video_btn.setText("Mode Adem")
                        self.now_fix_video_btn.show()
                        self.now_hint_box.show()
                    else:
                        self.now_showcase.setProperty("card", "nowShowcaseUi")
                        self.now_icon_badge.set_tone("emerald")
                        self.now_mode_badge.setText("Video Hardware • Adem")
                        self.now_mode_badge.setProperty("badge", "online")
                        self.now_fix_video_btn.hide()
                        self.now_hint_box.hide()
            else:
                self.now_app_lbl.setText(st.foreground_name or "Home / Launcher")
                act = f" ({st.foreground_activity})" if st.foreground_activity else ""
                self.now_pkg_lbl.setText(f"{st.foreground_pkg or '—'}{act}")
                self.btn_stop_now.setEnabled(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())
                self.live_bars.set_mode("ui")
                self.now_showcase.setProperty("card", "nowShowcaseUi")
                self.now_icon_badge.set_tone("emerald")
                self.now_mode_badge.setText("Layar Nyala • UI Aktif")
                self.now_mode_badge.setProperty("badge", "online")
                self.now_hint_box.hide()
            _repolish(self.now_showcase)
            _repolish(self.now_mode_badge)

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
                        self.bridge.osd_mode_updated.emit(False)
                        self.bridge.log.emit("Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis agar suhu STB stabil.")
                        self.bridge.deferred_refresh.emit(600)

                threading.Thread(target=_auto_cool_osd, daemon=True).start()

            _clear_layout(self.recent_apps_lay)
            self._recent_icon_btns = {}
            if st.recent_apps:
                for pkg in st.recent_apps:
                    fname, _ = friendly_app_info(pkg)
                    short_name = fname if len(fname) <= 18 else (fname[:16] + "…")
                    chip = _make_btn(short_name, "secondary")
                    chip.setStyleSheet("padding: 4px 9px; font-size: 11px;")
                    chip.setIconSize(QSize(16, 16))
                    chip.setMaximumWidth(168)
                    chip.setToolTip(f"Buka {fname} ({pkg})")
                    cached_r = get_cached_app_icon(pkg)
                    if cached_r:
                        chip.setIcon(QIcon(str(cached_r)))
                    else:
                        self._lazy_fetch_dashboard_icon(st.serial, pkg, is_active=False)
                    self._recent_icon_btns[pkg] = chip
                    chip.clicked.connect(lambda _=False, p=pkg: self._run_bg(lambda: launch_app(st.serial, p)))
                    self.recent_apps_lay.addWidget(chip)
                self.recent_apps_wrap.show()
            else:
                self.recent_apps_wrap.hide()

            if st.cpu_temp_c is not None:
                if st.cpu_temp_c >= 78:
                    self.gauge_temp.set_colors((245, 90, 115), (225, 29, 72))
                    tsub = "Panas"
                elif st.cpu_temp_c >= 65:
                    self.gauge_temp.set_colors((245, 158, 11), (249, 115, 22))
                    tsub = "Hangat"
                else:
                    self.gauge_temp.set_colors((16, 199, 143), (56, 189, 248))
                    tsub = "Normal"
                self.gauge_temp.set_value(st.cpu_temp_c / 95.0, f"{st.cpu_temp_c:.1f}°C", tsub)
            else:
                self.gauge_temp.set_value(0.0, "N/A", "Sensor N/A")

            if st.ram_total_mb > 0:
                self.gauge_ram.set_value(st.ram_percent, f"{int(st.ram_percent * 100)}%", f"{st.ram_used_mb}/{st.ram_total_mb} MB")
            self.gauge_disk.set_value(st.storage_percent, f"{int(st.storage_percent * 100)}%", f"{st.storage_used}/{st.storage_total}")
            self._update_mode_labels()
            self._refresh_device_switcher()
            self._render_fleet_list()
            sig = (dev.id, True, st.screen_state, st.foreground_pkg)
            if manual or getattr(self, "_last_logged_sig", None) != sig:
                self._last_logged_sig = sig
                scr_note = "Mode Sleep / Standby" if is_asleep else (f"Lockscreen ({st.foreground_name})" if is_lockscr else st.foreground_name)
                self._log(f"Tersambung ke {dev.name} ({st.serial}, {st.via_label}, {ps}) — Layar: {scr_note}")
            if manual:
                self._toast(f"{dev.name} tersambung ({ps})")
        else:
            self._set_status_state("offline", "Terputus")
            self.offline_banner_title.setText(f"{dev.name} Sedang Mati / Offline")
            self.offline_banner_sub.setText(
                f"{st.error or 'STB tidak merespons.'} Semua tombol kontrol di Dashboard dinonaktifkan sementara."
            )
            self.live_bars.set_mode("offline")
            if hasattr(self, "now_app_icon"):
                self.now_app_icon.set_mode("offline")
                self.now_app_icon.set_app("TV", "#475569", "")
            self.now_showcase.setProperty("card", "nowShowcaseOffline")
            _repolish(self.now_showcase)
            self.now_icon_badge.set_tone("sky")
            self.now_mode_badge.setText("Offline")
            self.now_mode_badge.setProperty("badge", "offline")
            _repolish(self.now_mode_badge)
            self.hero_subtitle.setText(dev.endpoint_summary())
            self.chip_ip.setText(dev.preferred_ip() or "—")
            self.chip_route.setText("Offline")
            self.chip_ping.setText("Ping: —")
            self.chip_uptime.setText("Uptime: —")
            self.side_ip_lbl.setText(dev.name)
            self.side_meta_lbl.setText("Tidak tersambung")
            self.now_app_lbl.setText("STB Tidak Tersambung")
            self.now_pkg_lbl.setText(st.error or "Pastikan STB menyala dan koneksi aktif.")
            self.now_hint_box.hide()
            self.recent_apps_wrap.hide()
            _clear_layout(self.recent_apps_lay)
            self.gauge_temp.set_value(0.0, "—", "Offline")
            self.gauge_ram.set_value(0.0, "—", "Offline")
            self.gauge_disk.set_value(0.0, "—", "Offline")
            self._refresh_device_switcher()
            self._render_fleet_list()
            sig_off = (dev.id, False, "OFFLINE", st.error)
            if manual or getattr(self, "_last_logged_sig", None) != sig_off:
                self._last_logged_sig = sig_off
                self._log(f"{dev.name} offline: {st.error}")
            if manual:
                self._toast(f"{dev.name} tidak tersambung")

    def _set_status_state(self, state: str, label: str) -> None:
        self._nav_state = state
        self.status_badge.setText(label)
        self.status_badge.setProperty("badge", "amber" if state == "sleep" else state)
        _repolish(self.status_badge)
        self.hero_wave.set_state("online" if state == "sleep" else state)
        col = "#34d399" if state == "online" else ("#fbbf24" if state in ("checking", "sleep") else "#fb7185")
        self.side_status_lbl.setText(f"● {label}")
        self.side_status_lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 700; color: {col};")

        # Sidebar Control Section live pill (Siap / Sleep / Offline / Cek...) & per-item dots
        if state == "online":
            self.sidebar_ctrl_pill.setText("● Siap")
            self.sidebar_ctrl_pill.setProperty("navPill", "ready")
        elif state == "sleep":
            self.sidebar_ctrl_pill.setText("● Sleep")
            self.sidebar_ctrl_pill.setProperty("navPill", "checking")
        elif state == "checking":
            self.sidebar_ctrl_pill.setText("● Cek...")
            self.sidebar_ctrl_pill.setProperty("navPill", "checking")
        else:
            self.sidebar_ctrl_pill.setText("● Offline")
            self.sidebar_ctrl_pill.setProperty("navPill", "offline")
        _repolish(self.sidebar_ctrl_pill)

        for k, dot in self._ctrl_nav_dots.items():
            dot.setStyleSheet(f"font-size: 9px; color: {col}; background: transparent;")
            btn = self._nav_buttons.get(k)
            if btn is not None:
                btn.setProperty("offlineNav", state == "offline")
                _repolish(btn)
            lbl = self._ctrl_nav_lbls.get(k)
            if lbl is not None:
                is_act = k == self._active_page_key
                tc = "#ffffff" if is_act else ("#64748b" if state == "offline" else "#94a3b8")
                lbl.setStyleSheet(f"font-size: 13px; font-weight: 600; color: {tc}; background: transparent;")

        # Hero offline highlight + Offline banner + Disable/Enable Dashboard control buttons
        is_online = state in ("online", "sleep")
        if hasattr(self, "hero_frame"):
            self.hero_frame.setProperty("card", "heroOffline" if state == "offline" else "hero")
            _repolish(self.hero_frame)
        if hasattr(self, "offline_banner"):
            self.offline_banner.setVisible(state == "offline")
        for w in self._dash_ctrl_widgets:
            if w is self.scrcpy_btn:
                if self._scrcpy_launching:
                    w.setEnabled(False)
                else:
                    w.setEnabled(is_online or bool(self._scrcpy_proc and self._scrcpy_proc.poll() is None))
            else:
                w.setEnabled(is_online)

    # ------------------------------------------------------------------
    # APK, Scrcpy, Terminal & Actions
    # ------------------------------------------------------------------
    def _on_install_apk(self) -> None:
        if self._installing_apk:
            self._toast("Proses install APK masih berlangsung...")
            return
        serial = self._require_connected()
        if not serial:
            return
        paths, _ = QFileDialog.getOpenFileNames(self, "Pilih 1 atau Beberapa File APK", "", "Android Package (*.apk)")
        if not paths:
            return
        self._inspect_and_queue_apks(serial, paths)

    def _inspect_and_queue_apks(self, serial: str, paths: list[str]) -> None:
        self._switch_page("apk")
        self._apk_queue_paths = list(paths)

        def worker() -> None:
            apps = self._installed_apps or list_installed_apps(serial)
            if apps and not self._installed_apps:
                self._installed_apps = apps
            cmps = [compare_apk_with_installed(inspect_apk_file(p), apps) for p in paths]
            self.bridge.apk_queue_ready.emit(cmps)

        self._toast(f"Menganalisis Package ID & versi {len(paths)} APK...")
        threading.Thread(target=worker, daemon=True).start()

    def _render_apk_queue(self, cmps: list[ApkComparison]) -> None:
        _clear_layout(self.apk_queue_lay)
        for c in cmps:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 7, 10, 7)
            col = QVBoxLayout()
            col.setSpacing(2)
            t1 = QLabel(f"{c.apk.filename}  ({c.apk.size_text})")
            t1.setProperty("role", "cardTitle")
            t2 = QLabel(c.detail_text)
            t2.setProperty("role", "muted")
            t2.setWordWrap(True)
            col.addWidget(t1)
            col.addWidget(t2)
            rl.addLayout(col, 1)
            bdg = QLabel(c.badge_text)
            bdg.setProperty(
                "apkCmp",
                "update" if c.kind == "update" else ("same" if c.kind == "same" else ("new" if c.kind == "new" else "warn")),
            )
            rl.addWidget(bdg)
            self.apk_queue_lay.addWidget(row)
        self.apk_queue_card.setVisible(bool(cmps))
        self.apk_go_btn.setText(f"Pasang {len(cmps)} APK Sekarang")

    def _clear_apk_queue(self) -> None:
        self._apk_queue_paths = []
        self.apk_queue_card.hide()

    def _confirm_run_apk_queue(self) -> None:
        serial = self._require_connected()
        if not serial or not self._apk_queue_paths:
            return
        paths = list(self._apk_queue_paths)
        self._apk_queue_paths = []
        self.apk_queue_card.hide()
        self._start_apk_batch(serial, paths)

    def _on_upload_apk_for_row(self, serial: str, app: InstalledApp) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, f"Pilih File APK untuk Update {app.name} ({app.package})", "", "Android Package (*.apk)"
        )
        if not path:
            return
        meta = inspect_apk_file(path)
        cmp = compare_apk_with_installed(meta, self._installed_apps, expected_pkg=app.package)
        heading = "PERINGATAN: Package ID Berbeda!" if cmp.kind == "mismatch" else f"Verifikasi APK — {app.name}"
        body = (
            f"Status      : {cmp.badge_text}\n"
            f"File APK    : {meta.filename} ({meta.size_text})\n"
            f"Package APK : {meta.package_id or 'Tidak terbaca'}\n"
            f"Versi APK   : v{meta.version_name or '?'} (code {meta.version_code or '?'})\n"
            f"Terpasang   : {app.package} (v{app.version or '?'})\n\n"
            f"{cmp.detail_text}\n\n"
            f"{'Tetap install sebagai aplikasi terpisah?' if cmp.kind == 'mismatch' else 'Lanjut install / update sekarang?'}"
        )
        if QMessageBox.question(self, heading, body) == QMessageBox.StandardButton.Yes:
            self._start_apk_batch(serial, [path])

    def _start_apk_batch(self, serial: str, paths: list[str]) -> None:
        self._installing_apk = True
        self._switch_page("apk")
        self.apk_pick_btn.setEnabled(False)
        self.apk_prog_card.show()
        self.apk_result_lbl.hide()
        rooted = self.status.is_rooted

        def worker() -> None:
            total = len(paths)
            ok_c = 0
            last_msg = ""
            for idx, apk_path in enumerate(paths, start=1):
                p = Path(apk_path)
                mb = p.stat().st_size / (1024 * 1024)
                pref = f"[{idx}/{total}] " if total > 1 else ""
                self.bridge.apk_file_label.emit(f"{pref}{p.name} ({mb:.1f} MB)")
                ok, msg = install_apk_silent_streaming(
                    serial, apk_path, is_rooted=rooted, on_progress=lambda f, s, pr=pref: self.bridge.apk_progress.emit(f, pr + s)
                )
                if ok:
                    ok_c += 1
                last_msg = msg
                self.bridge.apk_history.emit(p.name, mb, ok, msg)
            self.bridge.apk_finished.emit(total, ok_c, last_msg)

        threading.Thread(target=worker, daemon=True).start()

    def _sync_tailscale_relay_label(self) -> None:
        info = self._ts_account_info
        if not info or not info.connected:
            return
        def _cut(s: str, n: int) -> str:
            return (s[: n - 1] + "…") if len(s) > n else s
        ver_s = f" • v{info.version}" if info.version else ""
        via = (self.status.via_label or "") if self.status.connected else ""
        m_rel = re.search(r"Relay\s*\(([^)]+)\)", via, re.I)
        if m_rel:
            stb_rel = m_rel.group(1).strip().upper()
            rv = f"{stb_rel}{ver_s}"
            self.ts_relay_val.setText(_cut(rv, 16))
            self.ts_relay_val.setToolTip(f"Jalur aktif ke STB: Relay {stb_rel}\nServer wilayah PC ini: {info.relay or '-'}")
        elif "direct" in via.lower():
            rv = f"Direct{ver_s}"
            self.ts_relay_val.setText(_cut(rv, 16))
            self.ts_relay_val.setToolTip(f"Jalur aktif ke STB: Direct P2P ({via})\nServer wilayah PC ini: {info.relay or '-'}")
        else:
            rv = f"{info.relay or '-'}{ver_s}"
            self.ts_relay_val.setText(_cut(rv, 16))
            self.ts_relay_val.setToolTip(f"Server wilayah PC ini: {info.relay or '-'}")

    def _lazy_fetch_dashboard_icon(self, serial: str, pkg: str, is_active: bool = False) -> None:
        if not serial or not pkg or pkg in self._dash_icon_fetching:
            return
        self._dash_icon_fetching.add(pkg)

        def worker() -> None:
            try:
                p = fetch_app_icon(serial, pkg)
                if p:
                    self.bridge.dash_icon_ready.emit(pkg, str(p), is_active)
            finally:
                self._dash_icon_fetching.discard(pkg)

        threading.Thread(target=worker, daemon=True).start()

    def _on_dashboard_icon_ready(self, pkg: str, img_path: str, is_active: bool) -> None:
        if is_active and self.status.foreground_pkg == pkg and hasattr(self, "now_app_icon"):
            mono, _ = app_monogram_info(self.status.foreground_name or pkg, False)
            self.now_app_icon.set_app(mono, "#2563eb", img_path)
        btn = self._recent_icon_btns.get(pkg)
        if btn is not None:
            try:
                btn.setIcon(QIcon(img_path))
            except Exception:
                pass

    def _on_pick_lock_image(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Pilih Gambar / Foto Banner Kunci STB", "", "Gambar (*.png *.jpg *.jpeg *.webp)")
        if p:
            self._lock_image_path = p
            self.lock_img_lbl.setText(f"Terpilih: {Path(p).name}")
            self.lock_img_clr_btn.show()

    def _on_clear_lock_image(self) -> None:
        self._lock_image_path = ""
        self.lock_img_lbl.setText("Mengikuti foto QRIS template (atau tanpa gambar)")
        self.lock_img_clr_btn.hide()

    def _open_quick_message_dialog(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        dev = self._active_device()
        dev_name = dev.name if dev else serial
        d = QDialog(self)
        d.setWindowTitle(f"Kirim Pesan ke Layar TV — {dev_name}")
        d.resize(540, 420)
        lay = QVBoxLayout(d)
        lay.setSpacing(10)

        e_title = QLineEdit("PEMBERITAHUAN ADMIN STB")
        e_msg = QLineEdit("Maaf, izin kontrol STB-nya sebentar untuk pengecekan / pembaruan.")

        prow = QHBoxLayout()
        for lp, tp, mp in [
            ("Izin Kontrol", "IZIN KONTROL STB", "Maaf, izin kontrol STB-nya sebentar untuk pengecekan / perawatan."),
            ("Update App", "PEMBARUAN APLIKASI", "Mohon tunggu sebentar, aplikasi sedang diperbarui otomatis oleh admin."),
            ("Info Tagihan", "PENGINGAT TAGIHAN", "Masa sewa STB akan segera berakhir. Mohon konfirmasi ke admin."),
        ]:
            pb = _make_btn(lp, "secondary")
            pb.clicked.connect(lambda _=False, t=tp, m=mp: (e_title.setText(t), e_msg.setText(m)))
            prow.addWidget(pb)
        prow.addStretch(1)
        lay.addLayout(prow)

        form = QFormLayout()
        form.addRow("Judul di TV:", e_title)
        form.addRow("Isi Pesan TV:", e_msg)

        drow = QHBoxLayout()
        dur_spin = QSpinBox()
        dur_spin.setRange(0, 120)
        dur_spin.setValue(30)
        unit_cb = QComboBox()
        unit_cb.addItems(["Detik", "Menit", "Tetap (tutup manual)"])
        drow.addWidget(dur_spin)
        drow.addWidget(unit_cb)
        for ld, vd, ud in [("15 dtk", 15, 0), ("30 dtk", 30, 0), ("1 mnt", 1, 1), ("3 mnt", 3, 1)]:
            db = _make_btn(ld, "secondary")
            db.clicked.connect(lambda _=False, v=vd, u=ud: (dur_spin.setValue(v), unit_cb.setCurrentIndex(u)))
            drow.addWidget(db)
        form.addRow("Durasi Tampil:", drow)

        img_state = {"path": ""}
        irow = QHBoxLayout()
        ilbl = QLabel("Tanpa foto lampiran")
        ilbl.setProperty("role", "muted")
        b_pi = _make_btn("Upload Foto", "primary")
        b_ci = _make_btn("Hapus", "secondary")
        b_ci.hide()

        def pick_i() -> None:
            p, _ = QFileDialog.getOpenFileName(d, "Pilih Foto untuk Ditampilkan di TV", "", "Gambar (*.png *.jpg *.jpeg *.webp)")
            if p:
                img_state["path"] = p
                ilbl.setText(Path(p).name)
                b_ci.show()

        b_pi.clicked.connect(pick_i)
        b_ci.clicked.connect(lambda: (img_state.__setitem__("path", ""), ilbl.setText("Tanpa foto lampiran"), b_ci.hide()))
        irow.addWidget(ilbl, 1)
        irow.addWidget(b_pi)
        irow.addWidget(b_ci)
        form.addRow("Foto (Opsional):", irow)
        lay.addLayout(form)
        lay.addStretch(1)

        br = QHBoxLayout()
        br.addStretch(1)
        bc = _make_btn("Batal", "secondary")
        bc.clicked.connect(d.reject)
        bs = _make_btn("Kirim ke Layar TV", "emerald")

        def do_send() -> None:
            t_txt = e_title.text().strip() or "PEMBERITAHUAN ADMIN"
            m_txt = e_msg.text().strip()
            if not m_txt:
                self._toast("Isi pesan terlebih dahulu.")
                return
            u_idx = unit_cb.currentIndex()
            val = int(dur_spin.value())
            dur_sec = 0 if u_idx == 2 else (val * 60 if u_idx == 1 else val)
            img_p = img_state["path"]
            d.accept()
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

        bs.clicked.connect(do_send)
        br.addWidget(bc)
        br.addWidget(bs)
        lay.addLayout(br)
        d.exec()

    def _update_apk_progress(self, frac: float, stage: str) -> None:
        pct = int(max(0.0, min(1.0, frac)) * 100)
        self.apk_bar.setValue(pct)
        self.apk_pct_lbl.setText(f"{pct}%")
        self.apk_stage_lbl.setText(stage)

    def _append_apk_history(self, fname: str, mb: float, ok: bool, msg: str) -> None:
        row = QFrame()
        row.setProperty("rowItem", True)
        rl = QHBoxLayout(row)
        rl.setContentsMargins(10, 7, 10, 7)
        b = QLabel("Berhasil" if ok else "Gagal")
        b.setProperty("badge", "online" if ok else "offline")
        n = QLabel(f"{fname} ({mb:.1f} MB)")
        ts = QLabel(datetime.now().strftime("%H:%M:%S"))
        ts.setProperty("role", "muted")
        rl.addWidget(b)
        rl.addWidget(n, 1)
        rl.addWidget(ts)
        self.apk_hist_lay.insertWidget(0, row)
        self._log(("OK: " if ok else "ERROR: ") + msg)

    def _finish_apk_batch(self, total: int, ok_c: int, last_msg: str) -> None:
        self._installing_apk = False
        self.apk_pick_btn.setEnabled(True)
        all_ok = ok_c == total
        self.apk_result_lbl.show()
        if all_ok:
            self.apk_result_lbl.setStyleSheet("background: rgba(16,185,129,0.14); border: 1px solid rgba(16,185,129,0.40); border-radius: 10px; padding: 10px; color: #34d399; font-weight: 600;")
            self.apk_result_lbl.setText(last_msg if total == 1 else f"Semua {total} APK berhasil diinstall/diperbarui.")
        else:
            self.apk_result_lbl.setStyleSheet("background: rgba(244,63,94,0.14); border: 1px solid rgba(244,63,94,0.40); border-radius: 10px; padding: 10px; color: #fb7185; font-weight: 600;")
            self.apk_result_lbl.setText(last_msg if total == 1 else f"{ok_c}/{total} berhasil. Terakhir: {last_msg}")
        self._toast("Install APK selesai" if all_ok else "Install APK ada yang gagal")
        self._installed_apps = []

    def _has_active_scrcpy(self) -> bool:
        if self._scrcpy_proc and self._scrcpy_proc.poll() is None:
            return True
        self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
        return bool(self._scrcpy_app_procs)

    def _on_fix_amlogic_live_video(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if self.status.amlogic_osd_video_mode is True:
            self.cfg.scrcpy_amlogic_osd_video = False
            self.cfg.save()
            if hasattr(self, "amlogic_osd_chk"):
                self._loading_cfg = True
                try:
                    self.amlogic_osd_chk.setChecked(False)
                finally:
                    self._loading_cfg = False
            self._run_bg(
                lambda: set_amlogic_osd_video_mode(serial, False),
                "Mengembalikan Mode Adem Amlogic (/dev/amvideo)...",
                on_done=lambda ok, _: QTimer.singleShot(900, lambda: self.refresh_status(manual=False)) if ok else None,
            )
            return
        pkg = self.status.foreground_pkg or ""
        fname = self.status.foreground_name or pkg or "Aplikasi Video"
        self._run_bg(
            lambda: reload_app_for_live_video(serial, pkg),
            f"Mengaktifkan Live Video sementara & memuat ulang {fname}...",
            on_done=lambda ok, _: QTimer.singleShot(1200, lambda: self.refresh_status(manual=False)) if ok else None,
        )

    def _tick_scrcpy_launch_timer(self) -> None:
        if not self._scrcpy_launching:
            self._scrcpy_launch_timer.stop()
            return
        sec = int(max(0.0, time.monotonic() - self._scrcpy_launch_t0))
        self._scrcpy_ov_timer.setText(f"{sec // 60:02d}:{sec % 60:02d}")

    def _show_scrcpy_launch_overlay(self, title: str, stage: str, plan_text: str, gen: int = -1) -> None:
        if gen >= 0 and gen != self._scrcpy_launch_gen:
            return
        self._scrcpy_launching = True
        self._scrcpy_launch_t0 = time.monotonic()
        self._scrcpy_ov_title.setText(title)
        self._scrcpy_ov_stage.setText(stage)
        self._scrcpy_ov_sub.setText(
            "Mohon tunggu sebentar — loading otomatis hilang saat jendela Scrcpy muncul."
        )
        self._scrcpy_ov_plan.setText(plan_text)
        self._scrcpy_ov_timer.setText("00:00")
        if self.centralWidget() is not None:
            self.scrcpy_launch_overlay.setGeometry(self.centralWidget().rect())
        self.scrcpy_launch_overlay.show()
        self.scrcpy_launch_overlay.raise_()
        self.scrcpy_btn.setEnabled(False)
        self.scrcpy_btn.setText("Menghubungkan...")
        self._scrcpy_launch_timer.start(500)

    def _update_scrcpy_launch_stage(self, stage: str, sub: str = "", gen: int = -1) -> None:
        if gen >= 0 and gen != self._scrcpy_launch_gen:
            return
        if self._scrcpy_launching:
            self._scrcpy_ov_stage.setText(stage)
            if sub:
                self._scrcpy_ov_sub.setText(sub)

    def _hide_scrcpy_launch_overlay(self, gen: int = -1) -> None:
        if gen >= 0 and gen != self._scrcpy_launch_gen:
            return
        self._scrcpy_launching = False
        self._scrcpy_launching_proc = None
        self._scrcpy_launch_timer.stop()
        self.scrcpy_launch_overlay.hide()
        is_running = bool(self._scrcpy_proc and self._scrcpy_proc.poll() is None)
        self._set_scrcpy_running(is_running)
        self.scrcpy_btn.setEnabled(self.status.connected or is_running)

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
                    self.bridge.toast.emit(f"{dev.name} sedang offline ({st.error or 'tidak terjangkau'}).")
                    return
                self._fleet_statuses[dev.id] = st
                serial = st.serial
                plan = resolve_scrcpy_plan(self.cfg, st)
                cmd = build_scrcpy_command(self.cfg, serial, dev.name, status=st)
                if not st.screen_awake:
                    self.bridge.scrcpy_launch_stage.emit("Membangunkan layar TV STB...", "Mengirim KEYCODE_WAKEUP...", my_gen)
                    send_keyevent(serial, "KEYCODE_WAKEUP")
                    cancel_ev.wait(0.7)
                if cancel_ev.is_set() or self._scrcpy_launch_gen != my_gen:
                    return
                if st.is_amlogic and st.is_rooted and self.cfg.scrcpy_amlogic_osd_video and st.amlogic_osd_video_mode is not True:
                    self.bridge.scrcpy_launch_stage.emit(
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
                self.bridge.log.emit(f"Scrcpy Langsung ke {dev.name} ({serial}): {plan.summary_short()}")
                self.bridge.scrcpy_launch_stage.emit(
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
                    on_stage=lambda t, d: self.bridge.scrcpy_launch_stage.emit(t, d, my_gen),
                    on_window_ready=lambda: self.bridge.scrcpy_launch_hide.emit(my_gen),
                    cancel_event=cancel_ev,
                )
                if not cancel_ev.is_set() and rc not in (0, -15, 143):
                    kind, reason = diagnose_scrcpy_exit(rc, out_txt or "")
                    if kind != "user_closed":
                        self.bridge.toast.emit(f"Scrcpy ({dev.name}): {reason}")
            except Exception as exc:
                self.bridge.toast.emit(f"Gagal membuka Scrcpy {dev.name}: {exc}")
            finally:
                if proc_ref is not None and self._scrcpy_launching_proc is proc_ref:
                    self._scrcpy_launching_proc = None
                self._scrcpy_app_procs = [x for x in self._scrcpy_app_procs if x.poll() is None]
                if osd_activated and serial and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    set_amlogic_osd_video_mode(serial, False)
                self.bridge.scrcpy_launch_hide.emit(my_gen)

        threading.Thread(target=runner, daemon=True).start()

    def _on_scrcpy_clicked(self) -> None:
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

        def run_sc() -> None:
            osd_activated = False
            if need_wake:
                send_keyevent(serial, "KEYCODE_WAKEUP")
                cancel_ev.wait(0.7)
            if cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                self.bridge.scrcpy_launch_hide.emit(my_gen)
                return

            if (
                st_snapshot.is_amlogic
                and st_snapshot.is_rooted
                and self.cfg.scrcpy_amlogic_osd_video
                and st_snapshot.amlogic_osd_video_mode is not True
            ):
                self.bridge.scrcpy_launch_stage.emit(
                    "Mengaktifkan Anti-Blank Live Video (Sementara)...",
                    "Mengalihkan decoder ke OSD/ionvideo selama Scrcpy aktif (otomatis adem saat ditutup)",
                    my_gen,
                )
                ok_osd, _ = set_amlogic_osd_video_mode(serial, True)
                if ok_osd:
                    osd_activated = True
                    self._temp_osd_serial = serial
                    self.bridge.osd_mode_updated.emit(True)
                    self.bridge.log.emit("Anti-Blank Live Video Amlogic aktif sementara selama sesi Scrcpy.")
                if cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                    if osd_activated and not self._has_active_scrcpy():
                        self._temp_osd_serial = ""
                        set_amlogic_osd_video_mode(serial, False)
                        self.bridge.osd_mode_updated.emit(False)
                    self.bridge.scrcpy_launch_hide.emit(my_gen)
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
                    self.bridge.scrcpy_launch_stage.emit(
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
                        self.bridge.scrcpy_launch_hide.emit(my_gen)
                        if self._scrcpy_dash_gen == my_gen:
                            self.bridge.scrcpy_running.emit(True)

                    try:
                        rc, err = start_scrcpy_monitored(
                            cur_cmd,
                            on_proc=_on_proc,
                            on_stage=lambda t, d: self.bridge.scrcpy_launch_stage.emit(t, d, my_gen),
                            on_window_ready=_on_ready,
                            cancel_event=cancel_ev,
                        )
                    except Exception as exc:
                        self.bridge.toast.emit(f"Gagal membuka Scrcpy: {exc}")
                        break
                    if self._scrcpy_dash_gen == my_gen:
                        self._scrcpy_proc = None

                    if getattr(self, "_scrcpy_user_stopped", False) or cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                        self.bridge.log.emit("Sesi Scrcpy dihentikan oleh pengguna.")
                        break

                    kind, reason = diagnose_scrcpy_exit(rc, err or "")
                    if kind == "user_closed":
                        self.bridge.log.emit("Sesi Scrcpy ditutup.")
                        break

                    if kind == "encoder_error" and not force_vp8:
                        force_vp8 = True
                        self.bridge.scrcpy_launch_show.emit(
                            f"Beralih ke VP8 Aman ({dev.name})...",
                            "Encoder STB gagal — otomatis pindah ke VP8 Aman...",
                            "Fallback Aman VP8",
                            my_gen,
                        )
                        self.bridge.log.emit(f"{reason} — otomatis fallback ke VP8 Aman (512p 12fps)...")
                        cancel_ev.wait(0.8)
                        continue

                    if kind == "network_drop" and self.cfg.scrcpy_auto_reconnect and reconn_attempt < max_reconn:
                        reconn_attempt += 1
                        if reconn_attempt >= 2 and cur_plan.codec != "vp8":
                            force_vp8 = True
                        self.bridge.scrcpy_launch_show.emit(
                            f"Menyambung Ulang {dev.name}...",
                            f"Sinyal/ADB kedip — Auto-Reconnect ({reconn_attempt}/{max_reconn})...",
                            cur_plan.summary_short(),
                            my_gen,
                        )
                        self.bridge.log.emit(f"{reason} — Auto-Reconnect Scrcpy ({reconn_attempt}/{max_reconn})...")
                        cancel_ev.wait(1.8)
                        if getattr(self, "_scrcpy_user_stopped", False) or cancel_ev.is_set() or self._scrcpy_dash_gen != my_gen:
                            break
                        reconnect_adb_serial(serial)
                        continue

                    self.bridge.log.emit(f"Scrcpy berhenti: {reason}")
                    self.bridge.toast.emit(f"Scrcpy berhenti: {reason}")
                    break
            finally:
                if self._scrcpy_dash_gen == my_gen:
                    self._scrcpy_proc = None
                    self.bridge.scrcpy_running.emit(False)
                if osd_activated and not self._has_active_scrcpy():
                    self._temp_osd_serial = ""
                    ok_cool, _ = set_amlogic_osd_video_mode(serial, False)
                    if ok_cool:
                        self.bridge.osd_mode_updated.emit(False)
                        self.bridge.log.emit("Mode Adem Amlogic (/dev/amvideo) dipulihkan otomatis setelah Scrcpy ditutup.")
                self.bridge.scrcpy_launch_hide.emit(my_gen)

        threading.Thread(target=run_sc, daemon=True).start()

    def _set_scrcpy_running(self, running: bool) -> None:
        if running:
            self.scrcpy_btn.setText("Tutup Layar STB")
            self.scrcpy_btn.setProperty("btn", "dangerSolid")
            self.scrcpy_btn.setEnabled(True)
            _repolish(self.scrcpy_btn)
        else:
            if not self._scrcpy_launching:
                self.scrcpy_btn.setText("Akses Layar STB")
                self.scrcpy_btn.setProperty("btn", "primary")
                self.scrcpy_btn.setEnabled(self.status.connected)
                _repolish(self.scrcpy_btn)

    def _on_record_clicked(self) -> None:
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
                proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **subprocess_hidden_kwargs())
                self._record_proc = proc
                self.bridge.record_running.emit(True)
                proc.communicate()
                self.bridge.toast.emit(f"Rekaman tersimpan: {Path(out_path).name}")
            except Exception as exc:
                self.bridge.toast.emit(f"Gagal merekam layar: {exc}")
            finally:
                self._record_proc = None
                self.bridge.record_running.emit(False)

        threading.Thread(target=run_rec, daemon=True).start()

    def _set_record_running(self, running: bool) -> None:
        self.record_btn.setText("Stop Rekam" if running else "Rekam Layar")
        self.record_btn.setProperty("dock", "recActive" if running else "rec")
        _repolish(self.record_btn)

    def _on_terminal_clicked(self) -> None:
        dev = self._active_device()
        serial = self._active_serial()
        if not dev or not serial:
            self._toast("Pilih STB terlebih dahulu.")
            return
        ok, msg = launch_terminal_shell(self.cfg, serial, dev.name)
        self._log(msg)
        self._toast(msg)

    def _run_bg(self, fn: Callable[[], tuple[bool, str]], start_msg: str = "", on_done: Optional[Callable[[bool, str], None]] = None) -> None:
        if start_msg:
            self._log(start_msg)
            self._toast(start_msg)

        def worker() -> None:
            ok, msg = fn()
            self.bridge.bg_finished.emit(ok, msg, on_done)

        threading.Thread(target=worker, daemon=True).start()

    def _on_bg_finished(self, ok: bool, msg: str, on_done: object) -> None:
        self._log(("OK: " if ok else "ERROR: ") + msg)
        self._toast(msg)
        if callable(on_done):
            on_done(ok, msg)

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
            QTimer.singleShot(1200, lambda: self.refresh_status(manual=False))

    def _on_stop_foreground_app(self) -> None:
        serial = self._require_connected()
        if not serial or not self.status.foreground_pkg:
            return
        pkg = self.status.foreground_pkg
        self._run_bg(lambda: force_stop_app(serial, pkg), f"Menghentikan {self.status.foreground_name}...", on_done=lambda ok, _: QTimer.singleShot(900, lambda: self.refresh_status(False)) if ok else None)

    def _on_open_tv_settings(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: open_android_settings(serial))

    def _on_send_text(self, press_enter: bool) -> None:
        serial = self._require_connected()
        txt = self.tv_text_edit.text()
        if not serial or not txt:
            return
        self.tv_text_edit.clear()
        self._run_bg(lambda: send_text(serial, txt, press_enter=press_enter))

    def _on_open_url(self) -> None:
        serial = self._require_connected()
        url = self.tv_url_edit.text().strip()
        if not serial or not url:
            return
        self.tv_url_edit.clear()
        self._run_bg(lambda: open_url_on_tv(serial, url))

    def _on_screenshot(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if not serial or not dev:
            return
        self._toast("Mengambil screenshot...")
        threading.Thread(target=lambda: self.bridge.screenshot_done.emit(*take_screenshot(serial, dev.name)), daemon=True).start()

    def _on_screenshot_done(self, ok: bool, path_or_err: str, is_black: bool) -> None:
        if not ok:
            self._toast(path_or_err)
            return
        self._last_screenshot_path = path_or_err
        self.open_ss_btn.show()
        self._toast("Screenshot tersimpan (video HW tampil hitam)" if is_black else f"Screenshot tersimpan: {Path(path_or_err).name}")

    def _on_open_last_screenshot(self) -> None:
        if self._last_screenshot_path and Path(self._last_screenshot_path).exists():
            open_local_path(self._last_screenshot_path)

    def _on_push_file(self, target_dir: str = "/sdcard/Download") -> None:
        serial = self._require_connected()
        if not serial:
            return
        fp, _ = QFileDialog.getOpenFileName(self, f"Pilih File untuk Dikirim ke {target_dir}")
        if fp:
            self._run_bg(lambda: push_file(serial, fp, remote_dir=target_dir), f"Mengirim {Path(fp).name}...", on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None)

    def _on_clear_ram(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: clear_ram_cache(serial), "Membersihkan RAM...", on_done=lambda ok, _: self.refresh_status(False) if ok else None)

    def _on_trim_caches(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: trim_all_caches(serial), "Memangkas cache semua app...", on_done=lambda ok, _: self.refresh_status(False) if ok else None)

    def _on_home_or_wake_now(self) -> None:
        if self.status.connected and not self.status.screen_awake:
            self._run_bg(
                lambda: send_keyevent(self._active_serial(), "KEYCODE_WAKEUP"),
                "Membangunkan layar TV...",
                on_done=lambda ok, _: QTimer.singleShot(1200, lambda: self.refresh_status(False)) if ok else None,
            )
        else:
            self._send_key("KEYCODE_HOME")

    def _on_toggle_sleep_wake(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        if not self.status.screen_awake:
            self._run_bg(
                lambda: send_keyevent(serial, "KEYCODE_WAKEUP"),
                "Membangunkan layar TV...",
                on_done=lambda ok, _: QTimer.singleShot(1200, lambda: self.refresh_status(False)) if ok else None,
            )
        else:
            self._run_bg(
                lambda: send_keyevent(serial, "KEYCODE_SLEEP"),
                "Menidurkan layar TV (Sleep)...",
                on_done=lambda ok, _: QTimer.singleShot(1200, lambda: self.refresh_status(False)) if ok else None,
            )

    def _on_restart_tailscale(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if serial and dev and QMessageBox.question(
            self,
            f"Restart Tailscale di {dev.name}?",
            f"Target: {dev.name} ({serial})\n\nLayanan Tailscale di STB akan di-restart. Koneksi remote akan terputus 5–10 detik lalu tersambung lagi otomatis.",
        ) == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: restart_tailscale_on_stb(serial), "Me-restart Tailscale di STB...")

    def _on_reboot_stb(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if serial and dev and QMessageBox.question(
            self,
            f"Reboot {dev.name}?",
            f"Target: {dev.name} ({serial})\n\nSTB akan di-restart ulang dan kembali online otomatis setelah booting selesai.",
        ) == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: reboot_stb(serial, recovery=False), f"Mengirim reboot ke {dev.name}...")

    def _on_reboot_recovery(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        nm = dev.name if dev else serial
        if serial and QMessageBox.question(
            self,
            f"Reboot {nm} ke Recovery?",
            f"Target: {nm} ({serial})\n\nSTB akan masuk ke mode Recovery (remote ADB tidak aktif saat di Recovery).",
        ) == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: reboot_stb(serial, recovery=True), "Reboot ke Recovery...")

    def _on_file_go_up(self) -> None:
        cur = self._current_remote_dir.rstrip("/")
        if cur and cur != "/":
            self._load_remote_dir(str(Path(cur).parent).replace("\\", "/"))

    def _load_remote_dir(self, directory: str) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self._current_remote_dir = directory
        self.path_lbl.setText(directory)
        self.files_loading.set_loading(True, f"Membaca {directory}...", "Mengambil daftar file dari penyimpanan STB...")
        def _load_dir_bg() -> None:
            try:
                items = list_remote_dir(serial, directory)
            except Exception:
                items = []
            self.bridge.dir_loaded.emit(serial, items)

        threading.Thread(target=_load_dir_bg, daemon=True).start()

    def _render_remote_dir(self, serial: str, items: list[RemoteFileEntry]) -> None:
        self.files_loading.set_loading(False)
        self._dir_entries_cache = items
        self._dir_serial_cache = serial
        self._filter_remote_dir_ui()

    def _filter_remote_dir_ui(self) -> None:
        serial = self._dir_serial_cache or self._active_serial()
        items = self._dir_entries_cache
        q = self.files_search_edit.text().strip().lower() if hasattr(self, "files_search_edit") else ""
        filtered = [e for e in items if not q or q in e.name.lower()]
        _clear_layout(self.files_lay)
        if not filtered:
            lbl = QLabel("Folder kosong atau tidak ada berkas yang cocok.")
            lbl.setProperty("role", "muted")
            self.files_lay.addWidget(lbl)
            self.files_lay.addStretch(1)
            return
        tag_map = {"dir": "[DIR] ", "apk": "[APK] ", "image": "[IMG] ", "video": "[VID] ", "audio": "[AUD] ", "text": "[TXT] "}
        for entry in filtered:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 6, 10, 6)
            col = QVBoxLayout()
            col.setSpacing(1)
            nl = QLabel(tag_map.get(entry.kind, "") + entry.name)
            col.addWidget(nl)
            meta_s = f"{entry.size}  •  {entry.modified}" if entry.modified else entry.size
            sl = QLabel(meta_s)
            sl.setProperty("role", "muted")
            col.addWidget(sl)
            rl.addLayout(col, 1)
            if entry.is_dir:
                b = _make_btn("Buka", "secondary")
                b.clicked.connect(lambda _=False, p=entry.full_path: self._load_remote_dir(p))
                rl.addWidget(b)
            else:
                b = _make_btn("Download", "primary")
                b.setToolTip(f"Download {entry.name} dari STB ke PC ini")
                b.clicked.connect(lambda _=False, e=entry: self._on_download_remote_file(serial, e))
                rl.addWidget(b)
                if entry.kind == "apk":
                    bi = _make_btn("Install", "emerald")
                    bi.clicked.connect(lambda _=False, p=entry.full_path, n=entry.name: self._run_bg(lambda: install_remote_apk(serial, p), f"Memasang {n}..."))
                    rl.addWidget(bi)
            brn = _make_btn("Rename", "secondary")
            brn.clicked.connect(lambda _=False, e=entry: self._on_rename_remote_file(serial, e))
            rl.addWidget(brn)
            rm = _make_btn("Hapus", "danger")
            rm.clicked.connect(lambda _=False, e=entry: self._confirm_delete_file(serial, e))
            rl.addWidget(rm)
            self.files_lay.addWidget(row)
        self.files_lay.addStretch(1)

    def _on_download_remote_file(self, serial: str, entry: RemoteFileEntry) -> None:
        dest, _ = QFileDialog.getSaveFileName(
            self, f"Simpan {entry.name} ke Komputer", str(Path.home() / "Downloads" / entry.name), "All Files (*.*)"
        )
        if dest:
            self._run_bg(lambda: pull_file(serial, entry.full_path, local_dest=dest), f"Mengunduh {entry.name} ke PC...")

    def _on_mkdir_remote(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        nm, ok = QInputDialog.getText(self, "Folder Baru di STB", f"Nama folder baru di {self._current_remote_dir}:")
        nm = (nm or "").strip().replace("/", "")
        if ok and nm:
            target = f"{self._current_remote_dir.rstrip('/')}/{nm}"
            self._run_bg(lambda: mkdir_remote(serial, target), f"Membuat folder {nm}...", on_done=lambda o, _: self._load_remote_dir(self._current_remote_dir) if o else None)

    def _on_rename_remote_file(self, serial: str, entry: RemoteFileEntry) -> None:
        nm, ok = QInputDialog.getText(self, "Ubah Nama File / Folder", "Nama baru:", text=entry.name)
        nm = (nm or "").strip().replace("/", "")
        if ok and nm and nm != entry.name:
            new_p = f"{str(Path(entry.full_path).parent).replace(chr(92), '/').rstrip('/')}/{nm}"
            self._run_bg(lambda: rename_remote(serial, entry.full_path, new_p), f"Mengubah nama ke {nm}...", on_done=lambda o, _: self._load_remote_dir(self._current_remote_dir) if o else None)

    def _confirm_delete_file(self, serial: str, entry: RemoteFileEntry) -> None:
        if QMessageBox.question(self, "Hapus File?", f"Hapus permanen '{entry.full_path}'?") == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: delete_remote_file(serial, entry.full_path), f"Menghapus {entry.name}...", on_done=lambda ok, _: self._load_remote_dir(self._current_remote_dir) if ok else None)

    def _load_device_details(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.sys_loading.set_loading(True)
        threading.Thread(target=lambda: self.bridge.details_loaded.emit(get_device_details(serial)), daemon=True).start()

    def _render_device_details(self, d: StbDeviceDetails) -> None:
        self.sys_loading.set_loading(False)
        self._sys_vals["model"].setText(d.model)
        self._sys_vals["board"].setText(d.board)
        self._sys_vals["android"].setText(f"{d.android_ver} ({d.sdk})")
        self._sys_vals["abi"].setText(d.abi)
        self._sys_vals["kernel"].setText(d.kernel)
        self._sys_vals["cpu"].setText(d.cpu_info)
        self._sys_vals["res"].setText(d.resolution)
        self._sys_vals["lan_ip"].setText(d.lan_ip)
        self._sys_vals["ts_ip"].setText(d.tailscale_ip)
        self._sys_vals["root"].setText(d.root_info)
        self._sys_vals["tailscaled"].setText(d.tailscaled_info)

    def _on_view_tailscale_log(self) -> None:
        serial = self._require_connected()
        if serial:
            threading.Thread(target=lambda: self.bridge.show_text.emit("Log Tailscale STB", get_tailscale_log(serial)), daemon=True).start()

    def _on_view_magisk_log(self) -> None:
        serial = self._require_connected()
        if serial:
            threading.Thread(target=lambda: self.bridge.show_text.emit("Log Magisk STB", get_magisk_log(serial)), daemon=True).start()

    def _log(self, text: str) -> None:
        ts = datetime.now().strftime("%H:%M:%S")
        self.log_view.appendPlainText(f"[{ts}] {text}")

    def _toast(self, message: str) -> None:
        self.toast_lbl.setText(message)
        self.toast_lbl.show()
        self._position_toast()
        self._toast_timer.start(3200)


def main() -> int:
    smoke = "--smoke-test" in sys.argv
    if not smoke:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
        QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = QApplication(sys.argv)
    app.setApplicationName(__app_name__)
    app.setOrganizationName("Ruang Rifai")
    app.setStyleSheet(APP_QSS)
    win = RifStbControlWindow()
    if smoke:
        # Verify every single page switches, lays out cleanly, and fits small laptops (1366x768 @ 125% = 1092x614, 800x600)
        for key in ("fleet", "billing", "provision", "dashboard", "apps", "apk", "remote", "lock", "files", "wallpaper", "updates", "settings"):
            win._switch_page(key)
        win.show()
        for w_sz, h_sz in ((1600, 900), (1366, 728), (1092, 614), (800, 600), (640, 500)):
            win.resize(w_sz, h_sz)
            win._apply_responsive_layout()
            app.processEvents()
        min_w = win.minimumSizeHint().width()
        actual_w = win.width()
        # Verify FlowLayout reports natural horizontal width (not collapsed into 1-column vertical tower)
        fl = FlowLayout(h_spacing=6, v_spacing=6)
        probe_host = QWidget()
        probe_host.setLayout(fl)
        for lbl in ("Scrcpy", "Kontrol", "Rename", "Edit", "Hapus"):
            fl.addWidget(_make_btn(lbl, "secondary"))
        fl_w = fl.sizeHint().width()
        if min_w > 680 or actual_w > 680 or fl_w < 240:
            print(f"WINDOWS_SMOKE_TEST_FAIL: min_w={min_w} actual_w={actual_w} flow_w={fl_w}")
            return 2
        QTimer.singleShot(350, app.quit)
        rc = app.exec()
        print(f"WINDOWS_SMOKE_TEST_OK min_w={min_w} actual_w={actual_w} flow_w={fl_w}")
        return rc
    win.showMaximized()
    return app.exec()
