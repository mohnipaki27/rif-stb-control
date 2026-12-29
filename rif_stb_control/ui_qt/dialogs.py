from __future__ import annotations

import threading
from typing import Callable, Optional

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..core.config import StbDevice
from ..core.fleet import (
    LanDiscoveredHost,
    TailscalePeer,
    discover_tailscale_peers,
    scan_lan_adb_devices,
)


def _style_btn(btn: QPushButton, kind: str = "secondary") -> QPushButton:
    btn.setProperty("btn", kind)
    btn.setCursor(Qt.CursorShape.PointingHandCursor)
    return btn


class DeviceEditorDialog(QDialog):
    """Add or Edit a single STB device in the Fleet."""

    def __init__(
        self,
        parent: QWidget,
        device: Optional[StbDevice],
        on_save: Callable[[StbDevice], None],
    ) -> None:
        super().__init__(parent)
        self._device = device or StbDevice(name="", group="Umum")
        self._on_save = on_save
        self._mode_keys = ["auto_ts", "auto_lan", "tailscale", "lan"]

        self.setWindowTitle("Edit Perangkat STB" if device else "Tambah Perangkat STB")
        self.resize(500, 540)

        root = QVBoxLayout(self)
        root.setContentsMargins(18, 18, 18, 18)
        root.setSpacing(12)

        sub = QLabel("Isi minimal IP Tailscale atau IP LAN / Wi-Fi STB. Keduanya boleh diisi agar otomatis berpindah.")
        sub.setProperty("role", "muted")
        sub.setWordWrap(True)
        root.addWidget(sub)

        form = QFormLayout()
        form.setSpacing(10)

        self.name_edit = QLineEdit(self._device.name)
        self.name_edit.setPlaceholderText("mis. STB Ruang Tamu / Pak Budi - Pati")
        self.group_edit = QLineEdit(self._device.group or "Umum")
        self.ts_edit = QLineEdit(self._device.tailscale_ip)
        self.ts_edit.setPlaceholderText("mis. 100.x.x.x")
        self.lan_edit = QLineEdit(self._device.lan_ip)
        self.lan_edit.setPlaceholderText("mis. 192.168.1.10")

        self.port_spin = QSpinBox()
        self.port_spin.setRange(1, 65535)
        self.port_spin.setValue(self._device.adb_port or 5555)

        self.mode_combo = QComboBox()
        self.mode_combo.addItems(
            [
                "Otomatis (Tailscale → LAN)",
                "Otomatis (LAN → Tailscale)",
                "Hanya Tailscale",
                "Hanya LAN / Wi-Fi Lokal",
            ]
        )
        idx = self._mode_keys.index(self._device.connection_mode) if self._device.connection_mode in self._mode_keys else 0
        self.mode_combo.setCurrentIndex(idx)

        self.notes_edit = QLineEdit(self._device.notes)
        self.notes_edit.setPlaceholderText("Opsional: alamat klien / catatan")

        self.phone_edit = QLineEdit(self._device.customer_phone)
        self.phone_edit.setPlaceholderText("Opsional: 08xx-xxxx-xxxx")

        self.due_edit = QLineEdit(self._device.rental_due_date)
        self.due_edit.setPlaceholderText("Opsional: YYYY-MM-DD (jatuh tempo sewa)")

        self.price_spin = QSpinBox()
        self.price_spin.setRange(0, 10_000_000)
        self.price_spin.setSingleStep(5000)
        self.price_spin.setPrefix("Rp ")
        self.price_spin.setValue(int(self._device.rental_price or 0))

        self.cycle_spin = QSpinBox()
        self.cycle_spin.setRange(1, 366)
        self.cycle_spin.setSuffix(" hari")
        self.cycle_spin.setValue(int(self._device.rental_cycle_days or 30))

        form.addRow("Nama Perangkat:", self.name_edit)
        form.addRow("Grup / Lokasi:", self.group_edit)
        form.addRow("IP Tailscale:", self.ts_edit)
        form.addRow("IP LAN / Wi-Fi:", self.lan_edit)
        form.addRow("Port ADB TCP:", self.port_spin)
        form.addRow("Prioritas:", self.mode_combo)
        form.addRow("Catatan:", self.notes_edit)
        form.addRow("WA / HP Klien:", self.phone_edit)
        form.addRow("Jatuh Tempo:", self.due_edit)
        form.addRow("Tarif Sewa:", self.price_spin)
        form.addRow("Siklus Sewa:", self.cycle_spin)
        root.addLayout(form)

        root.addStretch(1)
        btns = QHBoxLayout()
        btns.addStretch(1)
        b_cancel = _style_btn(QPushButton("Batal"), "secondary")
        b_cancel.clicked.connect(self.reject)
        b_save = _style_btn(QPushButton("Simpan"), "primary")
        b_save.clicked.connect(self._save)
        btns.addWidget(b_cancel)
        btns.addWidget(b_save)
        root.addLayout(btns)

    def _save(self) -> None:
        ts_ip = self.ts_edit.text().strip()
        lan_ip = self.lan_edit.text().strip()
        if not ts_ip and not lan_ip:
            return
        self._device.name = self.name_edit.text().strip() or ts_ip or lan_ip
        self._device.group = self.group_edit.text().strip() or "Umum"
        self._device.tailscale_ip = ts_ip
        self._device.lan_ip = lan_ip
        self._device.adb_port = int(self.port_spin.value())
        self._device.connection_mode = self._mode_keys[self.mode_combo.currentIndex()]
        self._device.notes = self.notes_edit.text().strip()
        self._device.customer_phone = self.phone_edit.text().strip()
        self._device.rental_due_date = self.due_edit.text().strip()
        self._device.rental_price = int(self.price_spin.value())
        self._device.rental_cycle_days = int(self.cycle_spin.value())
        self._on_save(self._device)
        self.accept()


class TailscaleImportDialog(QDialog):
    """1-Click bulk import of STB peers from local `tailscale status --json`."""

    loaded = Signal(object, str)

    def __init__(
        self,
        parent: QWidget,
        existing_ips: set[str],
        on_import: Callable[[list[StbDevice]], None],
    ) -> None:
        super().__init__(parent)
        self._existing_ips = existing_ips
        self._on_import = on_import
        self._checks: list[tuple[QCheckBox, TailscalePeer]] = []

        self.setWindowTitle("Import STB dari Tailscale")
        self.resize(620, 490)
        self.loaded.connect(self._render)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        top = QHBoxLayout()
        self.info_lbl = QLabel("Membaca daftar perangkat dari Tailscale lokal...")
        self.info_lbl.setProperty("role", "muted")
        self.info_lbl.setWordWrap(True)
        top.addWidget(self.info_lbl, 1)

        self.group_edit = QLineEdit("Tailscale")
        self.group_edit.setFixedWidth(150)
        self.group_edit.setPlaceholderText("Nama Grup")
        top.addWidget(self.group_edit)
        root.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setSpacing(8)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.addStretch(1)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        btns = QHBoxLayout()
        self.sel_all_btn = _style_btn(QPushButton("Pilih Semua"), "secondary")
        self.sel_all_btn.setEnabled(False)
        self.sel_all_btn.clicked.connect(lambda: [chk.setChecked(True) for chk, _ in self._checks])
        btns.addWidget(self.sel_all_btn)
        btns.addStretch(1)
        b_close = _style_btn(QPushButton("Tutup"), "secondary")
        b_close.clicked.connect(self.reject)
        self.import_btn = _style_btn(QPushButton("Import Terpilih"), "emerald")
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._do_import)
        btns.addWidget(b_close)
        btns.addWidget(self.import_btn)
        root.addLayout(btns)

        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        peers, err = discover_tailscale_peers()
        self.loaded.emit(peers, err)

    def _render(self, peers: list[TailscalePeer], err: str) -> None:
        if err:
            self.info_lbl.setText(err)
            return
        if not peers:
            self.info_lbl.setText("Tidak ada peer lain di akun Tailscale ini.")
            return

        self.info_lbl.setText(
            f"Ditemukan {len(peers)} peer di akun Tailscale ini (termasuk STB Mode Pemula & Teknisi). "
            "Jika PC baru install ulang, cukup centang STB lalu klik Import — tidak perlu setup STB dari 0!"
        )
        for p in peers:
            card = QFrame()
            card.setProperty("rowItem", True)
            rl = QHBoxLayout(card)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(10)

            already = p.ip in self._existing_ips
            chk = QCheckBox()
            chk.setEnabled(not already)
            low = (p.hostname + " " + " ".join(p.tags)).lower()
            if not already and any(k in low for k in ("stb", "b860", "hg680", "akari", "tv", "box")):
                chk.setChecked(True)
            rl.addWidget(chk)

            col = QVBoxLayout()
            col.setSpacing(2)
            t1 = QLabel(p.hostname)
            t1.setProperty("role", "cardTitle")
            t2 = QLabel(f"{p.ip}  •  OS: {p.os_name}  •  {p.route}")
            t2.setProperty("role", "muted")
            col.addWidget(t1)
            col.addWidget(t2)
            rl.addLayout(col, 1)

            st = QLabel("Online" if p.online else "Offline")
            st.setProperty("badge", "online" if p.online else "neutral")
            rl.addWidget(st)
            if already:
                al = QLabel("Sudah ada")
                al.setProperty("badge", "user")
                rl.addWidget(al)

            self.list_lay.insertWidget(self.list_lay.count() - 1, card)
            if not already:
                self._checks.append((chk, p))

        self.import_btn.setEnabled(bool(self._checks))
        self.sel_all_btn.setEnabled(bool(self._checks))

    def _do_import(self) -> None:
        grp = self.group_edit.text().strip() or "Tailscale"
        selected = [
            StbDevice(
                name=p.hostname,
                group=grp,
                tailscale_ip=p.ip,
                adb_port=5555,
                connection_mode="auto_ts",
            )
            for chk, p in self._checks
            if chk.isChecked()
        ]
        if selected:
            self._on_import(selected)
        self.accept()


class LanScanDialog(QDialog):
    """Fast parallel LAN / Wi-Fi / Hotspot scanner for ADB TCP port 5555."""

    scanned = Signal(object, str)

    def __init__(
        self,
        parent: QWidget,
        existing_ips: set[str],
        on_import: Optional[Callable[[list[StbDevice]], None]] = None,
        on_pick_ip: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        super().__init__(parent)
        self._existing_ips = existing_ips
        self._on_import = on_import
        self._on_pick_ip = on_pick_ip
        self._checks: list[tuple[QCheckBox, LanDiscoveredHost]] = []

        self.setWindowTitle("Scan STB di Jaringan LAN / Wi-Fi (Port 5555)")
        self.resize(580, 440)
        self.scanned.connect(self._render)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.info_lbl = QLabel("Memindai jaringan LAN / Wi-Fi lokal pada port ADB 5555...")
        self.info_lbl.setProperty("role", "muted")
        self.info_lbl.setWordWrap(True)
        root.addWidget(self.info_lbl)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.list_host = QWidget()
        self.list_lay = QVBoxLayout(self.list_host)
        self.list_lay.setSpacing(8)
        self.list_lay.setContentsMargins(0, 0, 0, 0)
        self.list_lay.addStretch(1)
        self.scroll.setWidget(self.list_host)
        root.addWidget(self.scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_close = _style_btn(QPushButton("Tutup"), "secondary")
        b_close.clicked.connect(self.reject)
        btns.addWidget(b_close)

        self.import_btn = _style_btn(QPushButton("Tambahkan Terpilih"), "emerald")
        self.import_btn.setVisible(on_import is not None)
        self.import_btn.setEnabled(False)
        self.import_btn.clicked.connect(self._do_import)
        btns.addWidget(self.import_btn)
        root.addLayout(btns)

        threading.Thread(target=self._run_scan, daemon=True).start()

    def _run_scan(self) -> None:
        hosts, err = scan_lan_adb_devices(port=5555)
        self.scanned.emit(hosts, err)

    def _render(self, hosts: list[LanDiscoveredHost], err: str) -> None:
        if err:
            self.info_lbl.setText(err)
            return
        if not hosts:
            self.info_lbl.setText("Tidak ditemukan STB dengan port ADB 5555 terbuka di jaringan lokal ini.")
            return

        self.info_lbl.setText(f"Ditemukan {len(hosts)} STB aktif di jaringan lokal:")
        for h in hosts:
            card = QFrame()
            card.setProperty("rowItem", True)
            rl = QHBoxLayout(card)
            rl.setContentsMargins(10, 8, 10, 8)
            rl.setSpacing(10)
            already = h.ip in self._existing_ips

            if self._on_import is not None:
                chk = QCheckBox()
                chk.setEnabled(not already)
                chk.setChecked(not already)
                rl.addWidget(chk)
                if not already:
                    self._checks.append((chk, h))

            col = QVBoxLayout()
            col.setSpacing(2)
            t1 = QLabel(f"{h.model} ({h.ip}:{h.port})")
            t1.setProperty("role", "cardTitle")
            t2 = QLabel(f"{h.android_ver or 'Android TV'}  •  Latency {h.latency_ms:.0f} ms")
            t2.setProperty("role", "muted")
            col.addWidget(t1)
            col.addWidget(t2)
            rl.addLayout(col, 1)

            if self._on_pick_ip is not None:
                pick = _style_btn(QPushButton("Pilih STB Ini"), "primary")
                pick.clicked.connect(lambda _=False, host=h: (self._on_pick_ip(host.ip, host.model), self.accept()))
                rl.addWidget(pick)
            elif already:
                al = QLabel("Sudah terdaftar")
                al.setProperty("badge", "user")
                rl.addWidget(al)

            self.list_lay.insertWidget(self.list_lay.count() - 1, card)

        if self._on_import is not None:
            self.import_btn.setEnabled(bool(self._checks))
        self.sel_all_btn.setEnabled(bool(self._checks))

    def _do_import(self) -> None:
        if not self._on_import:
            return
        selected = [
            StbDevice(
                name=f"{h.model} ({h.ip.split('.')[-1]})",
                group="LAN / Wi-Fi",
                lan_ip=h.ip,
                adb_port=h.port,
                connection_mode="auto_lan",
                last_model=h.model,
                last_android=h.android_ver,
            )
            for chk, h in self._checks
            if chk.isChecked()
        ]
        if selected:
            self._on_import(selected)
        self.accept()


class BatchOperationDialog(QDialog):
    """Live per-device progress window for mass Fleet actions (10+ STBs)."""

    device_updated = Signal(str, str, object)
    finished_all = Signal(int, int)

    def __init__(self, parent: QWidget, title: str, devices: list[StbDevice]) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(620, 440)
        self._rows: dict[str, tuple[QLabel, QLabel]] = {}

        self.device_updated.connect(self._on_device_updated)
        self.finished_all.connect(self._on_finished)

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        self.summary_lbl = QLabel(f"Menjalankan pada {len(devices)} perangkat STB...")
        self.summary_lbl.setProperty("role", "cardTitle")
        root.addWidget(self.summary_lbl)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setSpacing(8)
        lay.setContentsMargins(0, 0, 0, 0)

        for dev in devices:
            card = QFrame()
            card.setProperty("rowItem", True)
            rl = QHBoxLayout(card)
            rl.setContentsMargins(10, 8, 10, 8)
            col = QVBoxLayout()
            col.setSpacing(2)
            t1 = QLabel(f"{dev.name} ({dev.preferred_ip()})")
            t1.setProperty("role", "cardTitle")
            t2 = QLabel("Menunggu antrean...")
            t2.setProperty("role", "muted")
            col.addWidget(t1)
            col.addWidget(t2)
            rl.addLayout(col, 1)

            badge = QLabel("Antre")
            badge.setProperty("badge", "neutral")
            rl.addWidget(badge)
            lay.addWidget(card)
            self._rows[dev.id] = (t2, badge)

        lay.addStretch(1)
        scroll.setWidget(host)
        root.addWidget(scroll, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_close = _style_btn(QPushButton("Tutup"), "secondary")
        b_close.clicked.connect(self.accept)
        btns.addWidget(b_close)
        root.addLayout(btns)

    def _on_device_updated(self, dev_id: str, detail: str, ok: Optional[bool]) -> None:
        if dev_id not in self._rows:
            return
        detail_lbl, badge = self._rows[dev_id]
        detail_lbl.setText(detail)
        if ok is None:
            badge.setText("Proses")
            badge.setProperty("badge", "checking")
        elif ok:
            badge.setText("Berhasil")
            badge.setProperty("badge", "online")
        else:
            badge.setText("Gagal")
            badge.setProperty("badge", "offline")
        badge.style().unpolish(badge)
        badge.style().polish(badge)

    def _on_finished(self, ok_cnt: int, fail_cnt: int) -> None:
        self.summary_lbl.setText(f"Selesai — {ok_cnt} berhasil, {fail_cnt} gagal.")


class TextViewerDialog(QDialog):
    """Monospace viewer for Tailscale/Magisk logs and setup guide."""

    def __init__(self, parent: QWidget, title: str, content: str) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.resize(740, 480)
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 14)
        root.setSpacing(10)

        view = QPlainTextEdit()
        view.setReadOnly(True)
        view.setPlainText(content)
        root.addWidget(view, 1)

        btns = QHBoxLayout()
        btns.addStretch(1)
        b_ok = _style_btn(QPushButton("Tutup"), "primary")
        b_ok.clicked.connect(self.accept)
        btns.addWidget(b_ok)
        root.addLayout(btns)
