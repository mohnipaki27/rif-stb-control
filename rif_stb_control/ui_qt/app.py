from __future__ import annotations

import subprocess
import sys
import threading
import webbrowser
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

from PySide6.QtCore import QObject, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QCompleter,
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
    open_local_path,
    open_url_on_tv,
    probe_device,
    pull_file,
    push_file,
    reboot_stb,
    resolve_scrcpy_profile,
    restart_tailscale_on_stb,
    send_keyevent,
    send_text,
    subprocess_hidden_kwargs,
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
    BatchOperationDialog,
    DeviceEditorDialog,
    LanScanDialog,
    TailscaleImportDialog,
    TextViewerDialog,
)
from .style import APP_QSS
from .widgets import (
    HeroWaveWidget,
    IconBadge,
    LiveActivityBarsWidget,
    ModernLoadingBannerWidget,
    ModernLoadingBarWidget,
    StudioGaugeWidget,
    TileButton,
    make_status_dot_icon,
)


def _repolish(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)
    w.update()


def _make_btn(text: str, kind: str = "secondary") -> QPushButton:
    b = QPushButton(text)
    b.setProperty("btn", kind)
    b.setCursor(Qt.CursorShape.PointingHandCursor)
    return b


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
    apk_progress = Signal(float, str)
    apk_file_label = Signal(str)
    apk_history = Signal(str, float, bool, str)
    apk_finished = Signal(int, int, str)
    prov_check_done = Signal(object)
    prov_progress = Signal(float, str)
    prov_finished = Signal(object, str, int, str, str)
    dir_loaded = Signal(str, object)
    details_loaded = Signal(object)
    lock_state_loaded = Signal(object)
    screenshot_done = Signal(bool, str, bool)
    scrcpy_running = Signal(bool)
    record_running = Signal(bool)
    bg_finished = Signal(bool, str, object)
    ts_account_loaded = Signal(object, bool)
    show_text = Signal(str, str)
    toast = Signal(str)
    log = Signal(str)


class RifStbControlWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle(f"{__app_name__} — {__developer__}")
        self.resize(1220, 790)
        self.setMinimumSize(860, 600)

        assets = app_base_dir() / "assets"
        self._icon_png = assets / "rif-stb-control-256.png"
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
        self._record_proc: Optional[subprocess.Popen] = None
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

        if self.fleet.devices and not self.fleet.get(self.cfg.active_device_id):
            self.cfg.active_device_id = self.fleet.devices[0].id
            self.cfg.save()

        self.bridge = UiBridge(self)
        self._connect_bridge()

        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._auto_refresh_tick)

        self._toast_timer = QTimer(self)
        self._toast_timer.setSingleShot(True)
        self._toast_timer.timeout.connect(lambda: self.toast_lbl.hide())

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
        b.apk_progress.connect(self._update_apk_progress)
        b.apk_file_label.connect(lambda s: self.apk_file_lbl.setText(s))
        b.apk_history.connect(self._append_apk_history)
        b.apk_finished.connect(self._finish_apk_batch)
        b.prov_check_done.connect(self._on_prov_check_done)
        b.prov_progress.connect(self._update_prov_progress)
        b.prov_finished.connect(self._on_prov_finished)
        b.dir_loaded.connect(self._render_remote_dir)
        b.details_loaded.connect(self._render_device_details)
        b.lock_state_loaded.connect(self._render_lock_state)
        b.screenshot_done.connect(self._on_screenshot_done)
        b.scrcpy_running.connect(self._set_scrcpy_running)
        b.record_running.connect(self._set_record_running)
        b.bg_finished.connect(self._on_bg_finished)
        b.ts_account_loaded.connect(self._on_tailscale_account_loaded)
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

        # Top Bar
        top_bar = QFrame()
        top_bar.setObjectName("TopBar")
        top_bar.setFixedHeight(50)
        tl = QHBoxLayout(top_bar)
        tl.setContentsMargins(18, 0, 18, 0)
        tl.setSpacing(10)

        self.header_title_lbl = QLabel(__app_name__)
        self.header_title_lbl.setObjectName("HeaderTitle")
        tl.addWidget(self.header_title_lbl)
        tl.addStretch(1)

        self.header_mode_badge = QLabel("On-Demand • 0% Loop")
        self.header_mode_badge.setProperty("badge", "neutral")
        tl.addWidget(self.header_mode_badge)

        ref_btn = _make_btn("Perbarui", "secondary")
        ref_btn.clicked.connect(lambda: (self.refresh_status(manual=True), self._refresh_tailscale_account()))
        tl.addWidget(ref_btn)
        outer.addWidget(top_bar)

        # Body: Sidebar + Stacked Pages
        body = QHBoxLayout()
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(0)
        body.addWidget(self._build_sidebar())

        self.page_stack = QStackedWidget()
        pages = [
            ("fleet", self._build_fleet_page()),
            ("provision", self._build_provision_page()),
            ("dashboard", self._build_dashboard_page()),
            ("apps", self._build_apps_page()),
            ("apk", self._build_apk_page()),
            ("remote", self._build_remote_page()),
            ("lock", self._build_lock_page()),
            ("files", self._build_files_system_page()),
            ("settings", self._build_settings_page()),
        ]
        for key, widget in pages:
            self._page_index[key] = self.page_stack.addWidget(widget)
        body.addWidget(self.page_stack, 1)
        outer.addLayout(body, 1)

        # Floating toast banner
        self.toast_lbl = QLabel(root_widget)
        self.toast_lbl.setObjectName("ToastBanner")
        self.toast_lbl.hide()

    def resizeEvent(self, ev) -> None:
        super().resizeEvent(ev)
        if hasattr(self, "toast_lbl") and self.toast_lbl.isVisible():
            self._position_toast()

    def _position_toast(self) -> None:
        self.toast_lbl.adjustSize()
        x = max(20, self.width() - self.toast_lbl.width() - 24)
        y = max(60, self.height() - self.toast_lbl.height() - 22)
        self.toast_lbl.move(x, y)
        self.toast_lbl.raise_()

    def _build_sidebar(self) -> QWidget:
        sb = QFrame()
        sb.setObjectName("Sidebar")
        sb.setFixedWidth(256)
        lay = QVBoxLayout(sb)
        lay.setContentsMargins(12, 16, 12, 12)
        lay.setSpacing(4)

        # Brand
        brand = QHBoxLayout()
        brand.setSpacing(10)
        if self._icon_png.exists():
            pic = QLabel()
            pic.setPixmap(QPixmap(str(self._icon_png)).scaled(36, 36, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            brand.addWidget(pic)
        bt = QVBoxLayout()
        bt.setSpacing(1)
        t1 = QLabel(__app_name__)
        t1.setObjectName("BrandName")
        t2 = QLabel(__developer__)
        t2.setObjectName("BrandCredit")
        bt.addWidget(t1)
        bt.addWidget(t2)
        brand.addLayout(bt, 1)
        lay.addLayout(brand)
        lay.addSpacing(8)

        # Active STB Searchable Switcher + Quick Rename
        sw = QFrame()
        sw.setObjectName("SwitcherBox")
        swl = QVBoxLayout(sw)
        swl.setContentsMargins(10, 8, 10, 8)
        swl.setSpacing(5)
        sw_top = QHBoxLayout()
        swk = QLabel("STB AKTIF SAAT INI")
        swk.setProperty("role", "kicker")
        sw_top.addWidget(swk, 1)
        b_ren_sw = _make_btn("Rename", "secondary")
        b_ren_sw.setStyleSheet("padding: 2px 8px; font-size: 10.5px;")
        b_ren_sw.clicked.connect(lambda: self._open_quick_rename(self._active_device()))
        sw_top.addWidget(b_ren_sw)
        swl.addLayout(sw_top)

        self.device_switcher = QComboBox()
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
            btn.setMinimumHeight(36)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            bl = QHBoxLayout(btn)
            bl.setContentsMargins(12, 0, 10, 0)
            bl.setSpacing(6)
            nl = QLabel(label)
            nl.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            nl.setStyleSheet("font-size: 13px; font-weight: 600; color: #94a3b8; background: transparent;")
            dot = QLabel("●")
            dot.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            dot.setStyleSheet("font-size: 9px; color: #fbbf24; background: transparent;")
            bl.addWidget(nl, 1)
            bl.addWidget(dot)
            btn.clicked.connect(lambda _=False, k=key: self._switch_page(k))
            self._nav_buttons[key] = btn
            self._ctrl_nav_lbls[key] = nl
            self._ctrl_nav_dots[key] = dot
            lay.addWidget(btn)

        add_sec("ARMADA STB")
        add_nav("fleet", "Daftar STB (Multi-STB)")
        add_nav("provision", "Setup STB Baru (1-Klik)")

        ctrl_hdr = QHBoxLayout()
        ctrl_hdr.setContentsMargins(0, 8, 4, 2)
        ctrl_hdr.setSpacing(6)
        ctrl_sec_lbl = QLabel("KONTROL STB AKTIF")
        ctrl_sec_lbl.setObjectName("SectionLabel")
        ctrl_sec_lbl.setStyleSheet("padding-top: 0px;")
        self.sidebar_ctrl_pill = QLabel("● Cek...")
        self.sidebar_ctrl_pill.setProperty("navPill", "checking")
        ctrl_hdr.addWidget(ctrl_sec_lbl, 1)
        ctrl_hdr.addWidget(self.sidebar_ctrl_pill)
        lay.addLayout(ctrl_hdr)

        add_nav("dashboard", "Dashboard", is_ctrl=True)
        add_nav("apps", "Aplikasi Terinstall", is_ctrl=True)
        add_nav("apk", "Install / Update APK", is_ctrl=True)
        add_nav("remote", "Remote TV", is_ctrl=True)
        add_nav("lock", "Kunci & Jadwal", is_ctrl=True)
        add_nav("files", "File & Sistem", is_ctrl=True)

        add_sec("APLIKASI")
        add_nav("settings", "Pengaturan")

        lay.addStretch(1)

        # Tailscale Account Info Card
        self.ts_card = QFrame()
        self.ts_card.setObjectName("TailscaleCard")
        self.ts_card.setProperty("tsState", "ok")
        tsl = QVBoxLayout(self.ts_card)
        tsl.setContentsMargins(10, 9, 10, 9)
        tsl.setSpacing(5)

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
        lay.addWidget(self.ts_card)

        # Connection Footer
        foot = QFrame()
        foot.setObjectName("SidebarFooter")
        fl = QVBoxLayout(foot)
        fl.setContentsMargins(11, 10, 11, 10)
        fl.setSpacing(3)
        self.side_status_lbl = QLabel("● Memeriksa...")
        self.side_status_lbl.setStyleSheet("font-size: 12.5px; font-weight: 700; color: #fbbf24;")
        self.side_ip_lbl = QLabel("—")
        self.side_ip_lbl.setProperty("role", "muted")
        self.side_meta_lbl = QLabel("Pilih atau tambah STB")
        self.side_meta_lbl.setStyleSheet("font-size: 11px; color: #64748b;")
        fl.addWidget(self.side_status_lbl)
        fl.addWidget(self.side_ip_lbl)
        fl.addWidget(self.side_meta_lbl)
        lay.addWidget(foot)

        ver = QLabel(f"{__developer__} • v{__version__}")
        ver.setAlignment(Qt.AlignmentFlag.AlignCenter)
        ver.setStyleSheet("font-size: 10.5px; color: #64748b; padding-top: 4px;")
        lay.addWidget(ver)

        sb_scroll = QScrollArea()
        sb_scroll.setWidgetResizable(True)
        sb_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sb_scroll.setFixedWidth(258)
        sb_scroll.setFrameShape(QFrame.Shape.NoFrame)
        sb_scroll.setWidget(sb)
        return sb_scroll

    def _refresh_tailscale_account(self, manual: bool = False) -> None:
        threading.Thread(
            target=lambda: self.bridge.ts_account_loaded.emit(get_tailscale_account_info(), manual),
            daemon=True,
        ).start()

    def _on_tailscale_account_loaded(self, info: TailscaleAccountInfo, manual: bool) -> None:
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
            rv = f"{info.relay or '-'} • v{info.version}" if info.version else (info.relay or "—")
            self.ts_relay_val.setText(_cut(rv, 14))
            self.ts_relay_val.setToolTip(rv)
            self.ts_hint_lbl.hide()
            self.ts_install_btn.hide()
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
            self.ts_hint_lbl.setText(info.error or "Aktifkan Tailscale untuk remote lintas kota.")
            self.ts_hint_lbl.show()
            self.ts_install_btn.hide()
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
            if manual:
                self._toast("Tailscale belum terpasang di komputer ini.")
        _repolish(self.ts_card)
        _repolish(self.ts_status_pill)

    def _on_install_tailscale_pc(self) -> None:
        ok, msg = launch_tailscale_installer()
        self._toast(msg)
        self._log(("OK: " if ok else "ERROR: ") + msg)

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
        if page_key == "apps" and not self._installed_apps and self.status.connected:
            self._load_installed_apps()
        elif page_key == "lock" and self.status.connected:
            self._load_lock_state()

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
        root = QVBoxLayout(page)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        hdr_top = QHBoxLayout()
        hdr_top.setSpacing(12)
        hdr_top.addWidget(IconBadge("fleet", "sky"))
        ht = QVBoxLayout()
        ht.setSpacing(2)
        t1 = QLabel("Daftar Armada STB (Multi-STB)")
        t1.setProperty("role", "pageTitle")
        t2 = QLabel("Kelola 1 hingga 100+ STB lintas jaringan (Tailscale / Wi-Fi / LAN) serta jalankan aksi massal dalam sekali klik.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hdr_top.addLayout(ht, 1)
        root.addLayout(hdr_top)

        acts = QHBoxLayout()
        acts.setSpacing(8)
        for text, kind, cb in [
            ("Import Tailscale", "emerald", self._on_import_tailscale),
            ("Scan LAN / Wi-Fi", "secondary", self._on_scan_lan_for_fleet),
            ("Tambah STB", "primary", lambda: self._open_device_editor(None)),
            ("Cek Semua STB", "secondary", self._on_probe_all_fleet),
        ]:
            b = _make_btn(text, kind)
            b.clicked.connect(cb)
            acts.addWidget(b)
        acts.addStretch(1)
        root.addLayout(acts)

        # Toolbar
        tb = QFrame()
        tb.setProperty("card", "surface")
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(12, 10, 12, 10)
        tbl.setSpacing(8)

        self.fleet_search_edit = QLineEdit()
        self.fleet_search_edit.setPlaceholderText("Cari nama klien, IP, grup, atau model STB...")
        self.fleet_search_edit.textChanged.connect(lambda _: self._render_fleet_list())
        tbl.addWidget(self.fleet_search_edit, 1)

        self.fleet_group_combo = QComboBox()
        self.fleet_group_combo.addItem("Semua Grup")
        self.fleet_group_combo.currentIndexChanged.connect(self._on_fleet_group_changed)
        tbl.addWidget(self.fleet_group_combo)

        b_exp = _make_btn("Export JSON", "secondary")
        b_exp.setToolTip("Backup seluruh daftar STB ke file .json")
        b_exp.clicked.connect(self._on_export_fleet)
        b_imp = _make_btn("Import JSON", "secondary")
        b_imp.setToolTip("Restore daftar STB dari file backup .json")
        b_imp.clicked.connect(self._on_import_fleet_json)
        tbl.addWidget(b_exp)
        tbl.addWidget(b_imp)
        root.addWidget(tb)

        # Batch Bar
        self.batch_bar = QFrame()
        self.batch_bar.setProperty("card", "batch")
        self.batch_bar.hide()
        bbl = QHBoxLayout(self.batch_bar)
        bbl.setContentsMargins(12, 9, 12, 9)
        bbl.setSpacing(8)
        self.batch_sel_lbl = QLabel("0 STB dipilih")
        self.batch_sel_lbl.setProperty("role", "cardTitle")
        bbl.addWidget(self.batch_sel_lbl, 1)

        for lbl, kind, cb in [
            ("Batch Install APK", "emerald", self._on_batch_apk),
            ("Batch Kunci", "danger", self._on_batch_lock),
            ("Batch Buka Kunci", "secondary", lambda: self._run_batch_action("unlock", "Batch Buka Kunci STB")),
            ("Batch RAM", "secondary", lambda: self._run_batch_action("clear_ram", "Batch Bersihkan RAM")),
            ("Batch Reboot", "danger", self._on_batch_reboot),
            ("Batal", "secondary", self._clear_fleet_selection),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            bbl.addWidget(b)
        root.addWidget(self.batch_bar)

        # List Card
        card = QFrame()
        card.setProperty("card", "surface")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(14, 12, 14, 14)
        cl.setSpacing(10)

        sel_row = QHBoxLayout()
        self.fleet_select_all_chk = QCheckBox("Pilih semua STB yang tampil untuk Aksi Massal")
        self.fleet_select_all_chk.toggled.connect(self._on_fleet_select_all_toggled)
        sel_row.addWidget(self.fleet_select_all_chk)
        sel_row.addStretch(1)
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
                "Belum ada STB terdaftar.\nKlik 'Import Tailscale', 'Scan LAN / Wi-Fi', 'Tambah STB', atau 'Setup STB Baru (1-Klik)'."
            )
            empty.setProperty("role", "muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setWordWrap(True)
            empty.setContentsMargins(20, 44, 20, 44)
            self.fleet_list_lay.addWidget(empty)
            self.fleet_list_lay.addStretch(1)
            self._update_batch_bar()
            return

        for dev in devs:
            st = self._fleet_statuses.get(dev.id)
            row = QFrame()
            row.setProperty("rowItem", True)
            row.setProperty("activeRow", dev.id == active_id)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(12, 10, 12, 10)
            rl.setSpacing(10)

            chk = QCheckBox()
            chk.setChecked(dev.id in self._fleet_selected_ids)
            chk.toggled.connect(lambda checked, did=dev.id: self._on_fleet_row_checked(did, checked))
            rl.addWidget(chk)

            tone = "emerald" if (st and st.connected) else ("coral" if st else "sky")
            rl.addWidget(IconBadge("tv", tone))

            col = QVBoxLayout()
            col.setSpacing(3)
            l1 = QHBoxLayout()
            l1.setSpacing(8)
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
            l1.addStretch(1)
            col.addLayout(l1)

            meta = [dev.endpoint_summary()]
            if st and st.connected and st.foreground_name:
                meta.append(f"Layar: {st.foreground_name}")
            elif dev.notes:
                meta.append(dev.notes)
            l2 = QLabel("  •  ".join(meta))
            l2.setProperty("role", "muted")
            col.addWidget(l2)
            rl.addLayout(col, 1)

            b_ctrl = _make_btn("Aktif" if dev.id == active_id else "Kontrol", "primary" if dev.id == active_id else "secondary")
            b_ctrl.clicked.connect(lambda _=False, did=dev.id: self._select_active_device(did, open_dashboard=True))
            b_ren = _make_btn("Rename", "secondary")
            b_ren.clicked.connect(lambda _=False, d=dev: self._open_quick_rename(d))
            b_edit = _make_btn("Edit", "secondary")
            b_edit.clicked.connect(lambda _=False, d=dev: self._open_device_editor(d))
            b_del = _make_btn("Hapus", "danger")
            b_del.clicked.connect(lambda _=False, d=dev: self._confirm_delete_device(d))
            rl.addWidget(b_ctrl)
            rl.addWidget(b_ren)
            rl.addWidget(b_edit)
            rl.addWidget(b_del)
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
        apk_path, _ = QFileDialog.getOpenFileName(self, f"Pilih File APK untuk {len(devs)} STB", "", "Android Package (*.apk)")
        if not apk_path:
            return
        dlg = BatchOperationDialog(self, f"Batch Install APK ({Path(apk_path).name})", devs)
        dlg.show()

        def worker() -> None:
            ok_c, fail_c = batch_install_apk(
                devs,
                apk_path,
                lambda d, stage, ok, msg: dlg.device_updated.emit(d.id, msg or stage, ok),
            )
            dlg.finished_all.emit(ok_c, fail_c)
            self.bridge.log.emit(f"Batch Install {Path(apk_path).name}: {ok_c} berhasil, {fail_c} gagal.")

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
        if QMessageBox.question(
            self,
            f"Kunci {len(devs)} STB Sekaligus?",
            "Aplikasi hiburan pihak ketiga akan dibekukan & layar ditidurkan (Tailscale & akses admin tetap aktif).",
        ) == QMessageBox.StandardButton.Yes:
            self._run_batch_action("lock", f"Batch Kunci ({len(devs)} STB)")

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
                self._toast(f"Import selesai: {added} ditambah, {skipped} duplikat dilewati.")
            except Exception as exc:
                self._toast(f"Gagal membaca JSON: {exc}")

    # ------------------------------------------------------------------
    # PAGE 1: 1-CLICK TAILSCALE & MAGISK PROVISIONING WIZARD
    # ------------------------------------------------------------------
    def _build_provision_page(self) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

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
        b_ts_pc = _make_btn("0. Pasang Tailscale PC", "secondary")
        b_ts_pc.clicked.connect(self._on_install_tailscale_pc)
        b_acl = _make_btn("1. Buka Web JSON Editor", "secondary")
        b_acl.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/acls/file"))
        b_copy = _make_btn("2. Salin JSON tag:stb", "primary")
        b_copy.clicked.connect(self._on_copy_tag_json)
        b_keys = _make_btn("3. Buka Web Buat Auth Key", "emerald")
        b_keys.clicked.connect(lambda: self._open_web_url("https://login.tailscale.com/admin/settings/keys"))
        s0_row.addWidget(b_ts_pc)
        s0_row.addWidget(b_acl)
        s0_row.addWidget(b_copy)
        s0_row.addWidget(b_keys)
        s0_row.addStretch(1)
        s0l.addLayout(s0_row)

        s0_note = QLabel(
            "Info: Auth Key maksimal 90 hari hanya untuk mendaftarkan STB baru — STB yang sudah terdaftar dengan tag:stb tetap aktif permanen (Key expiry: Never). Untuk STB non-root, pasang aplikasi Tailscale Android biasa di STB."
        )
        s0_note.setStyleSheet("font-size: 11px; color: #64748b;")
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

        # Step 2
        s2 = QFrame()
        s2.setProperty("card", "surface")
        s2l = QVBoxLayout(s2)
        s2l.setContentsMargins(16, 14, 16, 14)
        s2l.setSpacing(10)
        s2h = QHBoxLayout()
        s2h.addWidget(IconBadge("key", "amber", small=True))
        k2 = QLabel("LANGKAH 2 — IDENTITAS KLIEN & KUNCI TAILSCALE")
        k2.setProperty("role", "kicker")
        s2h.addWidget(k2, 1)
        s2l.addLayout(s2h)

        grid = QGridLayout()
        grid.setSpacing(10)
        self.prov_name_edit = QLineEdit()
        self.prov_name_edit.setPlaceholderText("Nama Klien (mis. Pak Budi - Pati)")
        self.prov_group_edit = QLineEdit("Klien")
        self.prov_host_edit = QLineEdit()
        self.prov_host_edit.setPlaceholderText("Hostname Tailscale (mis. stb-pak-budi)")
        self.prov_tags_edit = QLineEdit()
        self.prov_tags_edit.setPlaceholderText("Opsional Tag (mis. tag:stb — bebas expiry!)")

        for idx, (lbl, w) in enumerate([
            ("Nama di Daftar Aplikasi", self.prov_name_edit),
            ("Grup / Lokasi", self.prov_group_edit),
            ("Hostname Tailscale", self.prov_host_edit),
            ("Tailscale Tag (Opsional)", self.prov_tags_edit),
        ]):
            box = QVBoxLayout()
            box.setSpacing(4)
            kl = QLabel(lbl)
            kl.setProperty("role", "kvKey")
            box.addWidget(kl)
            box.addWidget(w)
            grid.addLayout(box, idx // 2, idx % 2)
        s2l.addLayout(grid)

        kl_key = QLabel("Tailscale Reusable Auth Key (rahasia — hanya dipakai sekali di RAM, tidak pernah disimpan ke disk)")
        kl_key.setProperty("role", "kvKey")
        s2l.addWidget(kl_key)
        self.prov_key_edit = QLineEdit()
        self.prov_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.prov_key_edit.setPlaceholderText("tskey-auth-...")
        s2l.addWidget(self.prov_key_edit)

        ar = QHBoxLayout()
        self.prov_run_btn = _make_btn("Pasang Tailscale di STB (1-Klik)", "emerald")
        self.prov_run_btn.clicked.connect(self._on_prov_run)
        b_rm = _make_btn("Hapus Tailscale dari STB", "danger")
        b_rm.clicked.connect(self._on_prov_remove_ts)
        ar.addWidget(self.prov_run_btn)
        ar.addWidget(b_rm)
        ar.addStretch(1)
        s2l.addLayout(ar)
        root.addWidget(s2)

        # Progress Card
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
        self.prov_result_lbl = QLabel("")
        self.prov_result_lbl.setWordWrap(True)
        self.prov_result_lbl.hide()
        pl.addWidget(self.prov_result_lbl)
        root.addWidget(self.prov_prog_card)

        root.addStretch(1)
        sc.setWidget(host)
        return sc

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

    def _on_prov_run(self) -> None:
        if self._provisioning:
            return
        ip = self.prov_ip_edit.text().strip()
        port = self._safe_prov_port()
        name = self.prov_name_edit.text().strip() or f"STB {ip}"
        group = self.prov_group_edit.text().strip() or "Klien"
        hostname = self.prov_host_edit.text().strip() or name
        tags = self.prov_tags_edit.text().strip()
        auth_key = self.prov_key_edit.text().strip()
        if not ip:
            self._toast("Isi IP lokal STB terlebih dahulu.")
            return
        if not auth_key.startswith("tskey-"):
            self._toast("Masukkan Tailscale Auth Key yang valid (tskey-auth-...).")
            return
        self._provisioning = True
        self.prov_run_btn.setEnabled(False)
        self.prov_prog_card.show()
        self.prov_result_lbl.hide()

        def worker() -> None:
            res = provision_tailscale_on_stb(
                ip, port, hostname, auth_key, tags=tags, on_progress=lambda f, s: self.bridge.prov_progress.emit(f, s)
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
        self.prov_result_lbl.show()
        if res.ok:
            self.prov_result_lbl.setStyleSheet(
                "background: rgba(16,185,129,0.14); border: 1px solid rgba(16,185,129,0.40); border-radius: 10px; padding: 10px; color: #34d399; font-weight: 600;"
            )
            self.prov_result_lbl.setText(f"{res.message}\nSTB otomatis disimpan ke Daftar STB (Tailscale: {res.tailscale_ip}, LAN: {lan_ip}).")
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
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

        # Hero Banner with live animated HeroWaveWidget underneath
        self.hero_frame = QFrame()
        self.hero_frame.setProperty("card", "hero")
        hero_grid = QGridLayout(self.hero_frame)
        hero_grid.setContentsMargins(0, 0, 0, 0)

        self.hero_wave = HeroWaveWidget()
        hero_grid.addWidget(self.hero_wave, 0, 0)

        hero_fg = QWidget()
        hero_fg.setStyleSheet("background: transparent;")
        hl = QHBoxLayout(hero_fg)
        hl.setContentsMargins(22, 18, 22, 18)
        hl.setSpacing(16)

        if self._icon_png.exists():
            hi = QLabel()
            hi.setPixmap(QPixmap(str(self._icon_png)).scaled(56, 56, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
            hl.addWidget(hi)

        hinfo = QVBoxLayout()
        hinfo.setSpacing(4)
        trow = QHBoxLayout()
        trow.setSpacing(10)
        self.hero_title = QLabel(__app_name__)
        self.hero_title.setProperty("role", "pageTitle")
        b_ren_hero = _make_btn("Rename", "secondary")
        b_ren_hero.setStyleSheet("padding: 3px 9px; font-size: 11px;")
        b_ren_hero.clicked.connect(lambda: self._open_quick_rename(self._active_device()))
        self.status_badge = QLabel("Menunggu")
        self.status_badge.setProperty("badge", "checking")
        trow.addWidget(self.hero_title)
        trow.addWidget(b_ren_hero)
        trow.addWidget(self.status_badge)
        trow.addStretch(1)
        hinfo.addLayout(trow)

        self.hero_subtitle = QLabel("Pilih perangkat STB dari Daftar STB untuk mulai mengontrol.")
        self.hero_subtitle.setProperty("role", "pageSub")
        hinfo.addWidget(self.hero_subtitle)

        chips = QHBoxLayout()
        chips.setSpacing(8)
        self.chip_ip = QLabel("IP: —")
        self.chip_route = QLabel("Jalur: —")
        self.chip_ping = QLabel("Ping: —")
        self.chip_uptime = QLabel("Uptime: —")
        for c in (self.chip_ip, self.chip_route, self.chip_ping, self.chip_uptime):
            c.setProperty("role", "monoChip")
            chips.addWidget(c)
        chips.addStretch(1)
        hinfo.addLayout(chips)
        hl.addLayout(hinfo, 1)

        self.scrcpy_btn = _make_btn("Buka Scrcpy", "primary")
        self.scrcpy_btn.clicked.connect(self._on_scrcpy_clicked)
        self.term_btn = _make_btn("Terminal STB", "emerald")
        self.term_btn.clicked.connect(self._on_terminal_clicked)
        hl.addWidget(self.scrcpy_btn)
        hl.addWidget(self.term_btn)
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
        obl = QHBoxLayout(self.offline_banner)
        obl.setContentsMargins(16, 12, 16, 12)
        obl.setSpacing(12)
        obl.addWidget(IconBadge("warn", "coral"))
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
        obl.addLayout(ob_txt, 1)
        b_retry = _make_btn("Coba Sambungkan Ulang", "danger")
        b_retry.clicked.connect(lambda: self.refresh_status(manual=True))
        obl.addWidget(b_retry)
        root.addWidget(self.offline_banner)

        # Row 2: Active TV App + Hardware Gauges
        mid = QHBoxLayout()
        mid.setSpacing(14)

        now_card = QFrame()
        now_card.setProperty("card", "surface")
        nl = QVBoxLayout(now_card)
        nl.setContentsMargins(16, 14, 16, 14)
        nl.setSpacing(11)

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
        nsl.setContentsMargins(13, 11, 13, 11)
        nsl.setSpacing(8)

        nt = QHBoxLayout()
        nt.setSpacing(12)
        self.live_bars = LiveActivityBarsWidget()
        nt.addWidget(self.live_bars)

        ncol = QVBoxLayout()
        ncol.setSpacing(4)
        self.now_app_lbl = QLabel("—")
        self.now_app_lbl.setProperty("role", "nowApp")
        ncol.addWidget(self.now_app_lbl)

        pkg_row = QHBoxLayout()
        pkg_row.setContentsMargins(0, 0, 0, 0)
        self.now_pkg_lbl = QLabel("—")
        self.now_pkg_lbl.setProperty("role", "nowPkgChip")
        pkg_row.addWidget(self.now_pkg_lbl)
        pkg_row.addStretch(1)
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
        nsl.addWidget(self.now_hint_box)
        nl.addWidget(self.now_showcase)

        # Uniform 3-Column Modern Action Dock
        nb = QHBoxLayout()
        nb.setSpacing(8)
        self.btn_home_now = QPushButton("Ke Home TV")
        self.btn_home_now.setProperty("dock", "home")
        self.btn_home_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_home_now.clicked.connect(lambda: self._send_key("KEYCODE_HOME"))
        self.btn_stop_now = QPushButton("Hentikan App")
        self.btn_stop_now.setProperty("dock", "stop")
        self.btn_stop_now.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_stop_now.clicked.connect(self._on_stop_foreground_app)
        self.record_btn = QPushButton("Rekam Layar")
        self.record_btn.setProperty("dock", "rec")
        self.record_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.record_btn.clicked.connect(self._on_record_clicked)
        nb.addWidget(self.btn_home_now, 1)
        nb.addWidget(self.btn_stop_now, 1)
        nb.addWidget(self.record_btn, 1)
        self._dash_ctrl_widgets.extend([self.btn_home_now, self.btn_stop_now, self.record_btn])
        nl.addLayout(nb)

        # Clean Recent Apps Shelf
        self.recent_apps_wrap = QFrame()
        self.recent_apps_wrap.setObjectName("NowRecentSep")
        self.recent_apps_wrap.hide()
        rwl = QVBoxLayout(self.recent_apps_wrap)
        rwl.setContentsMargins(0, 8, 0, 0)
        rwl.setSpacing(5)
        rk = QLabel("TERAKHIR DIBUKA")
        rk.setProperty("role", "kicker")
        rwl.addWidget(rk)
        self.recent_apps_lay = QHBoxLayout()
        self.recent_apps_lay.setSpacing(6)
        rwl.addLayout(self.recent_apps_lay)
        nl.addWidget(self.recent_apps_wrap)
        nl.addStretch(1)
        mid.addWidget(now_card, 1)

        # Hardware Gauges Card
        hw_card = QFrame()
        hw_card.setProperty("card", "surface")
        hwl = QVBoxLayout(hw_card)
        hwl.setContentsMargins(16, 14, 16, 14)
        hwl.setSpacing(8)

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
        self.gauge_temp = StudioGaugeWidget("SUHU CPU", (16, 199, 143), (56, 189, 248))
        self.gauge_ram = StudioGaugeWidget("MEMORI RAM", (38, 100, 235), (56, 189, 248))
        self.gauge_disk = StudioGaugeWidget("STORAGE", (13, 148, 136), (52, 211, 153))
        grow.addWidget(self.gauge_temp, 1)
        grow.addWidget(self.gauge_ram, 1)
        grow.addWidget(self.gauge_disk, 1)
        hwl.addLayout(grow)

        self.cpu_freq_lbl = QLabel("CPU: —  •  Scrcpy: AUTO")
        self.cpu_freq_lbl.setProperty("role", "muted")
        hwl.addWidget(self.cpu_freq_lbl)
        mid.addWidget(hw_card, 1)
        root.addLayout(mid)

        # Row 3: 12 Tactile Control Center Tiles
        ctrl = QFrame()
        ctrl.setProperty("card", "surface")
        cl = QVBoxLayout(ctrl)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(12)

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
        tgrid.setSpacing(10)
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
            ("Sleep / Wake", "Standby layar TV", "moon", "amber", lambda: self._send_key("KEYCODE_POWER"), False),
            ("Reboot STB", "Restart perangkat", "reboot", "coral", self._on_reboot_stb, True),
        ]
        for idx, (title, sub, glyph, tone, cb, danger) in enumerate(tiles):
            tb = TileButton(title, sub, glyph, tone, danger=danger)
            tb.clicked.connect(cb)
            self._dash_ctrl_widgets.append(tb)
            tgrid.addWidget(tb, idx // 4, idx % 4)
        cl.addLayout(tgrid)
        root.addWidget(ctrl)

        # Row 4: Log
        log_card = QFrame()
        log_card.setProperty("card", "surface")
        ll = QVBoxLayout(log_card)
        ll.setContentsMargins(16, 12, 16, 14)
        ll.setSpacing(8)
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
        self.log_view.setFixedHeight(115)
        ll.addWidget(self.log_view)
        root.addWidget(log_card)

        sc.setWidget(host)
        return sc

    # ------------------------------------------------------------------
    # PAGE 3: APLIKASI TERINSTALL
    # ------------------------------------------------------------------
    def _build_apps_page(self) -> QWidget:
        page = QWidget()
        root = QVBoxLayout(page)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        hdr = QHBoxLayout()
        hdr.setSpacing(12)
        hdr.addWidget(IconBadge("apps", "blue"))
        ht = QVBoxLayout()
        ht.setSpacing(2)
        t1 = QLabel("Aplikasi Terinstall di STB")
        t1.setProperty("role", "pageTitle")
        t2 = QLabel("Lihat versi aplikasi, buka, bersihkan cache, atau hapus aplikasi pihak ketiga (aplikasi sistem dilindungi).")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        ht.addWidget(t1)
        ht.addWidget(t2)
        hdr.addLayout(ht, 1)
        b_inst = _make_btn("Install / Update APK", "emerald")
        b_inst.clicked.connect(lambda: (self._switch_page("apk"), self._on_install_apk()))
        b_ref = _make_btn("Muat Ulang", "secondary")
        b_ref.clicked.connect(self._load_installed_apps)
        hdr.addWidget(b_inst)
        hdr.addWidget(b_ref)
        root.addLayout(hdr)

        tb = QFrame()
        tb.setProperty("card", "surface")
        tbl = QHBoxLayout(tb)
        tbl.setContentsMargins(12, 9, 12, 9)
        tbl.setSpacing(8)
        for fkey, flbl in [("user", "Aplikasi Biasa"), ("system", "Aplikasi Sistem"), ("all", "Semua")]:
            b = QPushButton(flbl)
            b.setProperty("seg", True)
            b.setProperty("active", fkey == self._app_filter)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.clicked.connect(lambda _=False, k=fkey: self._set_app_filter(k))
            self._app_filter_btns[fkey] = b
            tbl.addWidget(b)
        self.app_search_edit = QLineEdit()
        self.app_search_edit.setPlaceholderText("Cari nama aplikasi, paket, atau versi...")
        self.app_search_edit.textChanged.connect(lambda _: self._render_installed_apps())
        tbl.addWidget(self.app_search_edit, 1)
        self.apps_count_badge = QLabel("0 aplikasi")
        self.apps_count_badge.setProperty("badge", "neutral")
        tbl.addWidget(self.apps_count_badge)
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
        threading.Thread(target=lambda: self.bridge.apps_loaded.emit(list_installed_apps(serial)), daemon=True).start()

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
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **subprocess_hidden_kwargs())
                _, err = proc.communicate()
                if proc.returncode not in (0, -15, 143):
                    last = (err or "").strip().splitlines()[-1:] or [f"Exit {proc.returncode}"]
                    self.bridge.toast.emit(f"Scrcpy ({app.name}): {last[0]}")
            except Exception as exc:
                self.bridge.toast.emit(f"Gagal membuka Scrcpy: {exc}")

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

        for app in filtered:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(10)
            rl.addWidget(self._make_app_icon_slot(app))

            col = QVBoxLayout()
            col.setSpacing(2)
            l1 = QHBoxLayout()
            l1.setSpacing(8)
            nl = QLabel(app.name)
            nl.setProperty("role", "cardTitle")
            tb = QLabel("Sistem" if app.is_system else "Biasa")
            tb.setProperty("badge", "system" if app.is_system else "user")
            vl = QLabel(f"v{app.version}" if app.version and app.version != "-" else "v-")
            vl.setProperty("role", "versionPill")
            l1.addWidget(nl)
            l1.addWidget(tb)
            l1.addWidget(vl)
            l1.addStretch(1)
            col.addLayout(l1)
            pl = QLabel(app.package)
            pl.setProperty("role", "muted")
            col.addWidget(pl)
            rl.addLayout(col, 1)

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
            rl.addWidget(b_tv)
            rl.addWidget(b_sc)
            rl.addWidget(b_stop)
            rl.addWidget(b_cache)

            if not app.is_system:
                b_del = _make_btn("Hapus", "danger")
                b_del.clicked.connect(lambda _=False, a=app: self._confirm_uninstall_app(serial, a))
                rl.addWidget(b_del)
            else:
                lk = QLabel("Dilindungi")
                lk.setProperty("badge", "system")
                rl.addWidget(lk)
            self.apps_list_lay.addWidget(row)
        self.apps_list_lay.addStretch(1)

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
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

        card = QFrame()
        card.setProperty("card", "surface")
        cl = QHBoxLayout(card)
        cl.setContentsMargins(16, 14, 16, 14)
        cl.setSpacing(14)
        cl.addWidget(IconBadge("apk", "emerald"))
        t = QVBoxLayout()
        t1 = QLabel("Install & Update APK Otomatis")
        t1.setProperty("role", "pageTitle")
        t2 = QLabel("Pilih 1 atau beberapa file .apk untuk STB aktif (otomatis silent via Root pm install, atau fallback ADB untuk STB non-root). Untuk 10+ STB sekaligus, gunakan Batch Install APK di Daftar STB.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        t.addWidget(t1)
        t.addWidget(t2)
        cl.addLayout(t, 1)
        self.apk_pick_btn = _make_btn("Pilih File APK", "emerald")
        self.apk_pick_btn.clicked.connect(self._on_install_apk)
        cl.addWidget(self.apk_pick_btn)
        root.addWidget(card)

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
        sc.setWidget(host)
        return sc

    # ------------------------------------------------------------------
    # PAGE 5: REMOTE TV
    # ------------------------------------------------------------------
    def _build_remote_page(self) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        outer = QHBoxLayout(host)
        outer.setContentsMargins(22, 18, 22, 24)
        outer.setSpacing(16)

        left = QFrame()
        left.setProperty("card", "surface")
        left.setFixedWidth(340)
        ll = QVBoxLayout(left)
        ll.setContentsMargins(16, 16, 16, 16)
        ll.setSpacing(12)

        lh = QHBoxLayout()
        lh.addWidget(IconBadge("remote", "sky", small=True))
        lk = QLabel("NAVIGASI ANDROID TV")
        lk.setProperty("role", "kicker")
        lh.addWidget(lk, 1)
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
        tb = QHBoxLayout()
        for lbl, kind, cb in [
            ("Kirim Teks", "secondary", lambda: self._on_send_text(False)),
            ("Kirim + Enter", "primary", lambda: self._on_send_text(True)),
            ("Backspace", "secondary", lambda: self._send_key("KEYCODE_DEL")),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            tb.addWidget(b)
        tb.addStretch(1)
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
        right.addStretch(1)
        outer.addLayout(right, 1)
        sc.setWidget(host)
        return sc

    # ------------------------------------------------------------------
    # PAGE 5B: KUNCI STB, TIMER TIDUR & JADWAL JAM MALAM (SEWA / PARENTAL)
    # ------------------------------------------------------------------
    def _build_lock_page(self) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

        lock_card = QFrame()
        lock_card.setProperty("card", "surface")
        ll = QVBoxLayout(lock_card)
        ll.setContentsMargins(16, 14, 16, 14)
        ll.setSpacing(10)

        lh = QHBoxLayout()
        lh.setSpacing(12)
        lh.addWidget(IconBadge("key", "coral"))
        lt = QVBoxLayout()
        t1 = QLabel("Kunci STB & Kontrol Sewa / Orang Tua")
        t1.setProperty("role", "pageTitle")
        t2 = QLabel("Bekukan aplikasi hiburan (YouTube, MeeTube, IPTV, dll.) dari jarak jauh, tidurkan/matikan STB, atau atur jadwal jam malam otomatis. Tailscale & akses admin tetap aktif 100%.")
        t2.setProperty("role", "pageSub")
        t2.setWordWrap(True)
        lt.addWidget(t1)
        lt.addWidget(t2)
        lh.addLayout(lt, 1)
        self.lock_status_badge = QLabel("Normal")
        self.lock_status_badge.setProperty("badge", "online")
        lh.addWidget(self.lock_status_badge)
        ll.addLayout(lh)

        self.lock_detail_lbl = QLabel("Klik 'Cek Status' untuk membaca status kunci, timer, dan jadwal aktif di STB.")
        self.lock_detail_lbl.setProperty("role", "muted")
        self.lock_detail_lbl.setWordWrap(True)
        ll.addWidget(self.lock_detail_lbl)

        self.lock_loading = ModernLoadingBannerWidget(
            "Membaca Status Kunci & Jadwal STB...",
            "Mengecek daftar aplikasi terkunci, timer aktif, dan jadwal jam malam...",
        )
        ll.addWidget(self.lock_loading)

        self.lock_reason_edit = QLineEdit()
        self.lock_reason_edit.setPlaceholderText("Alasan kunci (mis. Sewa belum diperpanjang / Waktunya tidur)")
        ll.addWidget(self.lock_reason_edit)

        lb = QHBoxLayout()
        for lbl, kind, cb in [
            ("Kunci STB + Sleep", "danger", lambda: self._on_lock_stb(True, False)),
            ("Buka Kunci STB", "emerald", self._on_unlock_stb),
            ("Matikan STB (Shutdown)", "danger", self._on_shutdown_stb),
            ("Cek Status", "secondary", self._load_lock_state),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            lb.addWidget(b)
        lb.addStretch(1)
        ll.addLayout(lb)
        root.addWidget(lock_card)

        cols = QHBoxLayout()
        cols.setSpacing(14)

        # Left: Countdown Timer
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
        tcl.addLayout(th)

        self.timer_state_lbl = QLabel("Tidak ada timer aktif. Timer tetap berjalan di STB walau laptop ditutup.")
        self.timer_state_lbl.setProperty("role", "muted")
        self.timer_state_lbl.setWordWrap(True)
        tcl.addWidget(self.timer_state_lbl)

        tr1 = QHBoxLayout()
        tr1.addWidget(QLabel("Durasi (menit):"))
        self.timer_min_spin = QSpinBox()
        self.timer_min_spin.setRange(1, 720)
        self.timer_min_spin.setValue(30)
        tr1.addWidget(self.timer_min_spin)
        for m in (15, 30, 60, 120):
            qb = _make_btn(f"{m}m", "secondary")
            qb.clicked.connect(lambda _=False, mins=m: self.timer_min_spin.setValue(mins))
            tr1.addWidget(qb)
        tr1.addStretch(1)
        tcl.addLayout(tr1)

        self.timer_action_keys = ["lock_sleep", "sleep", "shutdown"]
        self.timer_action_combo = QComboBox()
        self.timer_action_combo.addItems([
            "Kunci Semua App + Tidurkan Layar",
            "Hanya Tidurkan Layar (Sleep)",
            "Matikan STB Total (Shutdown)",
        ])
        tcl.addWidget(self.timer_action_combo)

        tr2 = QHBoxLayout()
        b_st = _make_btn("Mulai Timer", "primary")
        b_st.clicked.connect(self._on_start_timer)
        b_ct = _make_btn("Batalkan Timer", "secondary")
        b_ct.clicked.connect(self._on_cancel_timer)
        tr2.addWidget(b_st)
        tr2.addWidget(b_ct)
        tr2.addStretch(1)
        tcl.addLayout(tr2)
        cols.addWidget(tc, 1)

        # Right: Night Schedule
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
        scl.addLayout(sh)

        self.sched_state_lbl = QLabel("Otomatis kunci app & tidurkan TV setiap malam (mis. 22:00) dan buka pagi hari (06:00). Tahan reboot!")
        self.sched_state_lbl.setProperty("role", "muted")
        self.sched_state_lbl.setWordWrap(True)
        scl.addWidget(self.sched_state_lbl)

        sr1 = QHBoxLayout()
        self.sched_lock_edit = QLineEdit("22:00")
        self.sched_lock_edit.setFixedWidth(74)
        self.sched_unlock_edit = QLineEdit("06:00")
        self.sched_unlock_edit.setFixedWidth(74)
        sr1.addWidget(QLabel("Jam Kunci:"))
        sr1.addWidget(self.sched_lock_edit)
        sr1.addWidget(QLabel("Jam Buka:"))
        sr1.addWidget(self.sched_unlock_edit)
        sr1.addStretch(1)
        scl.addLayout(sr1)

        sr2 = QHBoxLayout()
        b_son = _make_btn("Aktifkan Jadwal", "emerald")
        b_son.clicked.connect(lambda: self._on_set_schedule(True))
        b_soff = _make_btn("Matikan Jadwal", "secondary")
        b_soff.clicked.connect(lambda: self._on_set_schedule(False))
        sr2.addWidget(b_son)
        sr2.addWidget(b_soff)
        sr2.addStretch(1)
        scl.addLayout(sr2)
        cols.addWidget(sc_card, 1)

        root.addLayout(cols)
        root.addStretch(1)
        sc.setWidget(host)
        return sc

    def _load_lock_state(self) -> None:
        serial = self._require_connected()
        if not serial:
            return
        self.lock_loading.set_loading(True)
        threading.Thread(target=lambda: self.bridge.lock_state_loaded.emit(get_lock_state(serial)), daemon=True).start()

    def _render_lock_state(self, st: LockState) -> None:
        self.lock_loading.set_loading(False)
        dev = self._active_device()
        if dev and dev.is_locked != st.is_locked:
            dev.is_locked = st.is_locked
            self.fleet.save()
            self._render_fleet_list()

        if st.is_locked:
            self.lock_status_badge.setText(f"TERKUNCI ({st.disabled_count} app)")
            self.lock_status_badge.setProperty("badge", "offline")
            self.lock_detail_lbl.setText(f"STB sedang dikunci ({st.disabled_count} app hiburan dibekukan). Alasan: {st.reason or '-'}")
        else:
            self.lock_status_badge.setText("Normal / Terbuka")
            self.lock_status_badge.setProperty("badge", "online")
            self.lock_detail_lbl.setText("STB dalam kondisi normal (semua aplikasi dapat dibuka).")
        _repolish(self.lock_status_badge)

        self.timer_state_lbl.setText(f"Timer aktif: {st.timer_desc}" if st.timer_active else "Tidak ada timer aktif.")
        self.sched_lock_edit.setText(st.schedule_lock_time)
        self.sched_unlock_edit.setText(st.schedule_unlock_time)
        if st.schedule_enabled:
            self.sched_state_lbl.setText(f"Jadwal AKTIF di STB: kunci tiap jam {st.schedule_lock_time}, buka tiap jam {st.schedule_unlock_time}.")
        else:
            self.sched_state_lbl.setText("Jadwal jam malam belum aktif. Atur jam kunci & buka lalu klik 'Aktifkan Jadwal'.")

    def _on_lock_stb(self, sleep_screen: bool = True, shutdown_after: bool = False) -> None:
        serial = self._require_connected()
        if not serial:
            return
        reason = self.lock_reason_edit.text().strip() or "Dikunci oleh admin"
        self._run_bg(
            lambda: lock_stb(serial, reason=reason, sleep_screen=sleep_screen, shutdown_after=shutdown_after),
            "Mengunci aplikasi hiburan di STB...",
            on_done=lambda ok, _: self._load_lock_state() if ok and not shutdown_after else None,
        )

    def _on_unlock_stb(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: unlock_stb(serial, wake_screen=True), "Membuka kunci STB...", on_done=lambda ok, _: self._load_lock_state() if ok else None)

    def _on_shutdown_stb(self) -> None:
        serial = self._require_connected()
        if serial and QMessageBox.question(self, "Matikan STB Total (Shutdown)?", "STB akan mati total hingga power dinyalakan kembali.") == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: shutdown_stb(serial), "Mematikan STB...")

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
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

        fc = QFrame()
        fc.setProperty("card", "surface")
        fl = QVBoxLayout(fc)
        fl.setContentsMargins(16, 14, 16, 14)
        fl.setSpacing(10)

        ft = QHBoxLayout()
        ft.addWidget(IconBadge("folder", "sky", small=True))
        fk = QLabel("FILE EXPLORER STB")
        fk.setProperty("role", "kicker")
        ft.addWidget(fk, 1)
        for lbl, d in [("Download", "/sdcard/Download"), ("Internal", "/sdcard"), ("Tailscale", "/data/adb/tailscale")]:
            b = _make_btn(lbl, "secondary")
            b.clicked.connect(lambda _=False, t=d: self._load_remote_dir(t))
            ft.addWidget(b)
        b_up = _make_btn("Upload", "primary")
        b_up.clicked.connect(lambda: self._on_push_file(target_dir=self._current_remote_dir))
        ft.addWidget(b_up)
        fl.addLayout(ft)

        self.files_loading = ModernLoadingBannerWidget(
            "Membaca Isi Folder STB...",
            "Mengambil daftar berkas dari penyimpanan STB...",
        )
        fl.addWidget(self.files_loading)

        pr = QHBoxLayout()
        b_parent = _make_btn("Naik", "secondary")
        b_parent.clicked.connect(self._on_file_go_up)
        self.path_lbl = QLabel(self._current_remote_dir)
        self.path_lbl.setProperty("role", "monoChip")
        b_ref = _make_btn("Refresh", "secondary")
        b_ref.clicked.connect(lambda: self._load_remote_dir(self._current_remote_dir))
        pr.addWidget(b_parent)
        pr.addWidget(self.path_lbl, 1)
        pr.addWidget(b_ref)
        fl.addLayout(pr)

        fsc = QScrollArea()
        fsc.setWidgetResizable(True)
        fsc.setFixedHeight(220)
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

        grid = QGridLayout()
        grid.setSpacing(10)
        self._sys_vals: dict[str, QLabel] = {}
        fields = [
            ("model", "Model"), ("board", "Chipset / Board"), ("android", "OS / SDK"), ("abi", "Arsitektur"),
            ("kernel", "Kernel"), ("cpu", "CPU Freq"), ("res", "Resolusi HDMI"), ("lan_ip", "IP LAN"),
            ("ts_ip", "IP Tailscale"), ("root", "Root / Magisk"), ("tailscaled", "Daemon Tailscale"),
        ]
        for idx, (key, title) in enumerate(fields):
            box = QVBoxLayout()
            box.setSpacing(2)
            kl = QLabel(title)
            kl.setProperty("role", "kvKey")
            vl = QLabel("—")
            vl.setProperty("role", "kvVal")
            vl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            box.addWidget(kl)
            box.addWidget(vl)
            grid.addLayout(box, idx // 4, idx % 4)
            self._sys_vals[key] = vl
        sl.addLayout(grid)

        mr = QHBoxLayout()
        for lbl, kind, cb in [
            ("Log Tailscale", "secondary", self._on_view_tailscale_log),
            ("Log Magisk", "secondary", self._on_view_magisk_log),
            ("Pangkas Cache Semua App", "secondary", self._on_trim_caches),
            ("Reboot Recovery", "danger", self._on_reboot_recovery),
        ]:
            b = _make_btn(lbl, kind)
            b.clicked.connect(cb)
            mr.addWidget(b)
        mr.addStretch(1)
        sl.addLayout(mr)
        root.addWidget(sysc)
        root.addStretch(1)
        sc.setWidget(host)
        return sc

    # ------------------------------------------------------------------
    # PAGE 7: SETTINGS
    # ------------------------------------------------------------------
    def _build_settings_page(self) -> QWidget:
        sc = QScrollArea()
        sc.setWidgetResizable(True)
        host = QWidget()
        root = QVBoxLayout(host)
        root.setContentsMargins(22, 18, 22, 24)
        root.setSpacing(14)

        # Power & Polling
        c1 = QFrame()
        c1.setProperty("card", "surface")
        f1 = QFormLayout(c1)
        f1.setContentsMargins(16, 14, 16, 14)
        f1.setSpacing(10)
        k1 = QLabel("KEBIJAKAN HEMAT DAYA STB (DEFAULT 0% LOOP)")
        k1.setProperty("role", "kicker")
        f1.addRow(k1)
        self.auto_ref_chk = QCheckBox("Aktifkan Auto-Refresh Berkala (opsional — biarkan mati untuk 0% loop)")
        self.auto_ref_chk.toggled.connect(self._on_settings_changed)
        self.pause_unfocus_chk = QCheckBox("Jeda Auto-Refresh saat jendela tidak aktif")
        self.pause_unfocus_chk.toggled.connect(self._on_settings_changed)
        self.interval_spin = QSpinBox()
        self.interval_spin.setRange(10, 180)
        self.interval_spin.setSingleStep(5)
        self.interval_spin.valueChanged.connect(self._on_settings_changed)
        self.hw_accel_chk = QCheckBox("Akselerasi Perangkat Keras (GPU Direct3D 11 — berlaku setelah buka ulang)")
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
        f2.setContentsMargins(16, 14, 16, 14)
        f2.setSpacing(10)
        k2 = QLabel("REMOTE LAYAR SCRCPY (TUNED LOW-LATENCY & ADAPTIF)")
        k2.setProperty("role", "kicker")
        f2.addRow(k2)
        self.preset_keys = ["fast", "ultra", "balanced", "hd", "custom"]
        self.preset_combo = QComboBox()
        self.preset_combo.addItems([
            "Sat-Set / Ringan (Disarankan — responsif & hemat CPU STB)",
            "Ultra Cepat (480p / 1 Mbps / 20 FPS — koneksi pelan / relay)",
            "Seimbang (720p / 2 Mbps / 30 FPS)",
            "Tajam HD (1080p / 6 Mbps / 30 FPS — khusus LAN cepat)",
            "Custom (Atur Manual di bawah)",
        ])
        self.preset_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.codec_keys = ["auto", "vp8", "h264_sw", "h264", "h265"]
        self.codec_combo = QComboBox()
        self.codec_combo.addItems([
            "Otomatis (Adaptif chipset)",
            "VP8 — Google Software (Stabil Amlogic)",
            "H.264 — Google Software (Alternatif cepat)",
            "H.264 — Hardware (STB Modern)",
            "H.265 — HEVC (STB Modern)",
        ])
        self.codec_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.res_keys = ["480", "540", "640", "720", "1080", "0"]
        self.res_combo = QComboBox()
        self.res_combo.addItems(["480p (Paling ringan)", "540p", "640p (Ringan)", "720p", "1080p", "Asli (Original)"])
        self.res_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.bitrate_keys = ["1M", "1.5M", "2M", "4M", "8M", "12M"]
        self.bitrate_combo = QComboBox()
        self.bitrate_combo.addItems(["1 Mbps", "1.5 Mbps", "2 Mbps", "4 Mbps", "8 Mbps", "12 Mbps"])
        self.bitrate_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.fps_keys = ["15", "20", "24", "30", "60"]
        self.fps_combo = QComboBox()
        self.fps_combo.addItems(["15 FPS", "20 FPS", "24 FPS", "30 FPS", "60 FPS"])
        self.fps_combo.currentIndexChanged.connect(self._on_settings_changed)
        self.audio_chk = QCheckBox("Teruskan Audio TV (otomatis aktif hanya untuk Android 11 ke atas)")
        self.audio_chk.toggled.connect(self._on_settings_changed)
        self.fs_chk = QCheckBox("Buka Scrcpy Fullscreen")
        self.fs_chk.toggled.connect(self._on_settings_changed)
        self.awake_chk = QCheckBox("Tetap Nyala (Stay Awake) saat Remote")
        self.awake_chk.toggled.connect(self._on_settings_changed)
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
        f2.addRow(self.root_chk)
        root.addWidget(c2)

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
        ab.setContentsMargins(0, 8, 0, 0)
        l3.addWidget(ab)
        root.addWidget(c3)

        root.addStretch(1)
        sc.setWidget(host)
        return sc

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
            self.res_combo.setCurrentIndex(self.res_keys.index(self.cfg.scrcpy_max_size) if self.cfg.scrcpy_max_size in self.res_keys else 2)
            self.bitrate_combo.setCurrentIndex(self.bitrate_keys.index(self.cfg.scrcpy_bitrate) if self.cfg.scrcpy_bitrate in self.bitrate_keys else 1)
            self.fps_combo.setCurrentIndex(self.fps_keys.index(self.cfg.scrcpy_max_fps) if self.cfg.scrcpy_max_fps in self.fps_keys else 2)
            self.audio_chk.setChecked(self.cfg.scrcpy_audio)
            self.fs_chk.setChecked(self.cfg.scrcpy_fullscreen)
            self.awake_chk.setChecked(self.cfg.scrcpy_stay_awake)
            self.root_chk.setChecked(self.cfg.terminal_root)
            self._sync_scrcpy_custom_rows()
            self._update_mode_labels()
        finally:
            self._loading_cfg = False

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
        self.cfg.terminal_root = self.root_chk.isChecked()
        self.cfg.save()
        self._sync_scrcpy_custom_rows()
        self._update_mode_labels()
        self._schedule_auto_refresh()

    def _update_mode_labels(self) -> None:
        self.header_mode_badge.setText(f"Auto {self.cfg.refresh_interval} dtk" if self.cfg.auto_refresh else "On-Demand • 0% Loop")
        codec, max_sz, br, fps = resolve_scrcpy_profile(self.cfg, self.status)
        res = "Asli" if max_sz == "0" else f"{max_sz}p"
        freq = f"{self.status.cpu_freq_mhz} MHz ({self.status.cpu_gov})" if self.status.cpu_freq_mhz else "—"
        audio_s = "Audio ON" if (self.cfg.scrcpy_audio and self.status.sdk_int >= 30) else "No Audio"
        self.cpu_freq_lbl.setText(f"CPU: {freq}  •  Scrcpy: {codec.upper()} {res} {br} {fps}fps ({audio_s})")

    def _schedule_auto_refresh(self) -> None:
        self._auto_timer.stop()
        if self.cfg.auto_refresh:
            self._auto_timer.start(max(10, self.cfg.refresh_interval) * 1000)

    def _auto_refresh_tick(self) -> None:
        if not self.cfg.auto_refresh:
            return
        if self.cfg.pause_when_unfocused and not self.isActiveWindow():
            return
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
        self._set_status_state("checking", "Memeriksa...")

        def worker() -> None:
            st = probe_device(dev)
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
            dev.last_model = st.model
            dev.last_android = st.android_ver
            dev.last_sdk = st.sdk_int
            dev.last_abi = st.abi
            dev.last_rooted = st.is_rooted
            self.fleet.save()

            self._set_status_state("online", "Tersambung")
            root_tag = "Root Magisk" if st.is_rooted else "Non-Root"
            self.hero_subtitle.setText(f"{st.model} • {st.android_ver} (SDK {st.sdk_int}) • {st.abi} • {root_tag}")
            self.chip_ip.setText(st.serial)
            self.chip_route.setText(st.via_label)
            ps = f"{st.latency_ms:.0f} ms" if st.latency_ms is not None else "—"
            self.chip_ping.setText(f"Ping {ps}")
            self.chip_uptime.setText(f"Uptime {st.uptime_str}")
            self.side_ip_lbl.setText(f"{dev.name} • {st.active_ip}")
            self.side_meta_lbl.setText(f"Ping {ps} • {st.via_label}")

            self.now_app_lbl.setText(st.foreground_name or "Home / Launcher")
            act = f" ({st.foreground_activity})" if st.foreground_activity else ""
            self.now_pkg_lbl.setText(f"{st.foreground_pkg or '—'}{act}")
            self.btn_stop_now.setEnabled(bool(st.foreground_pkg) and "launcher" not in st.foreground_pkg.lower())

            if st.foreground_is_video:
                self.live_bars.set_mode("video")
                self.now_showcase.setProperty("card", "nowShowcaseVideo")
                self.now_icon_badge.set_tone("amber")
                self.now_mode_badge.setText("Video Hardware")
                self.now_mode_badge.setProperty("badge", "checking")
                if st.is_amlogic:
                    self.now_hint_lbl.setText("Video fullscreen Amlogic (/dev/amvideo) tampil hitam di Scrcpy/Screenshot. Klik 'Ke Home TV' untuk menampilkan menu.")
                    self.now_hint_box.show()
                else:
                    self.now_hint_box.hide()
            else:
                self.live_bars.set_mode("ui")
                self.now_showcase.setProperty("card", "nowShowcaseUi")
                self.now_icon_badge.set_tone("emerald")
                self.now_mode_badge.setText("UI Aktif")
                self.now_mode_badge.setProperty("badge", "online")
                self.now_hint_box.hide()
            _repolish(self.now_showcase)
            _repolish(self.now_mode_badge)

            _clear_layout(self.recent_apps_lay)
            if st.recent_apps:
                for pkg in st.recent_apps:
                    fname, _ = friendly_app_info(pkg)
                    chip = _make_btn(fname, "secondary")
                    chip.setStyleSheet("padding: 4px 10px; font-size: 11px;")
                    chip.clicked.connect(lambda _=False, p=pkg: self._run_bg(lambda: launch_app(st.serial, p)))
                    self.recent_apps_lay.addWidget(chip)
                self.recent_apps_lay.addStretch(1)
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
            self._log(f"Tersambung ke {dev.name} ({st.serial}, {st.via_label}, {ps}) — Layar: {st.foreground_name}")
            if manual:
                self._toast(f"{dev.name} tersambung ({ps})")
        else:
            self._set_status_state("offline", "Terputus")
            self.offline_banner_title.setText(f"{dev.name} Sedang Mati / Offline")
            self.offline_banner_sub.setText(
                f"{st.error or 'STB tidak merespons.'} Semua tombol kontrol di Dashboard dinonaktifkan sementara."
            )
            self.live_bars.set_mode("offline")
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
            self._log(f"{dev.name} offline: {st.error}")
            if manual:
                self._toast(f"{dev.name} tidak tersambung")

    def _set_status_state(self, state: str, label: str) -> None:
        self._nav_state = state
        self.status_badge.setText(label)
        self.status_badge.setProperty("badge", state)
        _repolish(self.status_badge)
        self.hero_wave.set_state(state)
        col = "#34d399" if state == "online" else ("#fbbf24" if state == "checking" else "#fb7185")
        self.side_status_lbl.setText(f"● {label}")
        self.side_status_lbl.setStyleSheet(f"font-size: 12.5px; font-weight: 700; color: {col};")

        # Sidebar Control Section live pill (Siap / Offline / Cek...) & per-item dots
        if state == "online":
            self.sidebar_ctrl_pill.setText("● Siap")
            self.sidebar_ctrl_pill.setProperty("navPill", "ready")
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
        is_online = state == "online"
        if hasattr(self, "hero_frame"):
            self.hero_frame.setProperty("card", "heroOffline" if state == "offline" else "hero")
            _repolish(self.hero_frame)
        if hasattr(self, "offline_banner"):
            self.offline_banner.setVisible(state == "offline")
        for w in self._dash_ctrl_widgets:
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

    def _on_scrcpy_clicked(self) -> None:
        if self._scrcpy_proc and self._scrcpy_proc.poll() is None:
            self._scrcpy_proc.terminate()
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

        def run_sc() -> None:
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **subprocess_hidden_kwargs())
            except Exception as exc:
                self.bridge.toast.emit(f"Gagal membuka Scrcpy: {exc}")
                return
            self._scrcpy_proc = proc
            self.bridge.scrcpy_running.emit(True)
            _, err = proc.communicate()
            rc = proc.returncode
            self._scrcpy_proc = None
            self.bridge.scrcpy_running.emit(False)
            if rc not in (0, -15, 143):
                last = (err or "").strip().splitlines()[-1:] or [f"Exit {rc}"]
                self.bridge.toast.emit(f"Scrcpy berhenti: {last[0]}")

        threading.Thread(target=run_sc, daemon=True).start()

    def _set_scrcpy_running(self, running: bool) -> None:
        self.scrcpy_btn.setText("Hentikan Scrcpy" if running else "Buka Scrcpy")
        self.scrcpy_btn.setProperty("btn", "dangerSolid" if running else "primary")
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
            proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, **subprocess_hidden_kwargs())
            self._record_proc = proc
            self.bridge.record_running.emit(True)
            proc.communicate()
            self._record_proc = None
            self.bridge.record_running.emit(False)
            self.bridge.toast.emit(f"Rekaman tersimpan: {Path(out_path).name}")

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

    def _on_restart_tailscale(self) -> None:
        serial = self._require_connected()
        if serial:
            self._run_bg(lambda: restart_tailscale_on_stb(serial), "Me-restart Tailscale di STB...")

    def _on_reboot_stb(self) -> None:
        serial = self._require_connected()
        dev = self._active_device()
        if serial and dev and QMessageBox.question(self, f"Reboot {dev.name}?", "STB akan restart dan kembali online otomatis.") == QMessageBox.StandardButton.Yes:
            self._run_bg(lambda: reboot_stb(serial, recovery=False), f"Mengirim reboot ke {dev.name}...")

    def _on_reboot_recovery(self) -> None:
        serial = self._require_connected()
        if serial and QMessageBox.question(self, "Reboot ke Recovery?", "STB akan masuk ke mode Recovery.") == QMessageBox.StandardButton.Yes:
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
        threading.Thread(target=lambda: self.bridge.dir_loaded.emit(serial, list_remote_dir(serial, directory)), daemon=True).start()

    def _render_remote_dir(self, serial: str, items: list[RemoteFileEntry]) -> None:
        self.files_loading.set_loading(False)
        _clear_layout(self.files_lay)
        if not items:
            lbl = QLabel("Folder kosong atau tidak dapat diakses.")
            lbl.setProperty("role", "muted")
            self.files_lay.addWidget(lbl)
            self.files_lay.addStretch(1)
            return
        for entry in items:
            row = QFrame()
            row.setProperty("rowItem", True)
            rl = QHBoxLayout(row)
            rl.setContentsMargins(10, 6, 10, 6)
            nl = QLabel(("[DIR] " if entry.is_dir else "") + entry.name)
            sl = QLabel(entry.size)
            sl.setProperty("role", "muted")
            rl.addWidget(nl, 1)
            rl.addWidget(sl)
            if entry.is_dir:
                b = _make_btn("Buka", "secondary")
                b.clicked.connect(lambda _=False, p=entry.full_path: self._load_remote_dir(p))
                rl.addWidget(b)
            else:
                b = _make_btn("Unduh", "secondary")
                b.clicked.connect(lambda _=False, p=entry.full_path: self._run_bg(lambda: pull_file(serial, p), f"Mengunduh {Path(p).name}..."))
                rl.addWidget(b)
            rm = _make_btn("Hapus", "danger")
            rm.clicked.connect(lambda _=False, e=entry: self._confirm_delete_file(serial, e))
            rl.addWidget(rm)
            self.files_lay.addWidget(row)
        self.files_lay.addStretch(1)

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
        # Verify every single page switches & lays out cleanly without exceptions
        for key in ("fleet", "provision", "dashboard", "apps", "apk", "remote", "lock", "files", "settings"):
            win._switch_page(key)
        win.show()
        QTimer.singleShot(350, app.quit)
        rc = app.exec()
        print("WINDOWS_SMOKE_TEST_OK")
        return rc
    win.show()
    return app.exec()
