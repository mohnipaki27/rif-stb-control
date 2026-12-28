from __future__ import annotations

import threading
from typing import Callable, Optional

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, GLib, Gtk

from ..core.config import StbDevice
from ..core.fleet import (
    LanDiscoveredHost,
    TailscalePeer,
    discover_tailscale_peers,
    scan_lan_adb_devices,
)


class DeviceEditorDialog(Adw.Window):
    """Add or Edit a single STB device in the Fleet."""

    def __init__(
        self,
        parent: Gtk.Window,
        device: Optional[StbDevice],
        on_save: Callable[[StbDevice], None],
    ) -> None:
        is_edit = device is not None
        super().__init__(
            transient_for=parent,
            modal=True,
            title="Edit Perangkat STB" if is_edit else "Tambah Perangkat STB",
            default_width=500,
            default_height=620,
        )
        self._device = device or StbDevice(name="", group="Umum")
        self._on_save = on_save
        self._mode_keys = ["auto_ts", "auto_lan", "tailscale", "lan"]

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        btn_cancel = Gtk.Button(label="Batal")
        btn_cancel.connect("clicked", lambda *_: self.close())
        hb.pack_start(btn_cancel)

        btn_save = Gtk.Button(label="Simpan")
        btn_save.add_css_class("btn-primary")
        btn_save.connect("clicked", self._save)
        hb.pack_end(btn_save)
        tv.add_top_bar(hb)

        page = Adw.PreferencesPage()
        grp = Adw.PreferencesGroup(
            title="Identitas dan Alamat STB",
            description="Isi minimal IP Tailscale atau IP LAN Lokal. Keduanya boleh diisi agar otomatis berpindah.",
        )

        self.name_row = Adw.EntryRow(title="Nama Perangkat / Klien")
        self.name_row.set_text(self._device.name)
        grp.add(self.name_row)

        self.group_row = Adw.EntryRow(title="Grup / Lokasi")
        self.group_row.set_text(self._device.group or "Umum")
        grp.add(self.group_row)

        self.ts_row = Adw.EntryRow(title="IP Tailscale (mis. 100.x.x.x)")
        self.ts_row.set_text(self._device.tailscale_ip)
        grp.add(self.ts_row)

        self.lan_row = Adw.EntryRow(title="IP LAN Lokal (mis. 192.168.1.x)")
        self.lan_row.set_text(self._device.lan_ip)
        grp.add(self.lan_row)

        self.port_row = Adw.SpinRow.new_with_range(1, 65535, 1)
        self.port_row.set_title("Port ADB TCP")
        self.port_row.set_value(self._device.adb_port or 5555)
        grp.add(self.port_row)

        self.mode_row = Adw.ComboRow(title="Prioritas Koneksi")
        self.mode_row.set_model(
            Gtk.StringList.new(
                [
                    "Otomatis (Tailscale → LAN)",
                    "Otomatis (LAN → Tailscale)",
                    "Hanya Tailscale",
                    "Hanya LAN Lokal",
                ]
            )
        )
        idx = self._mode_keys.index(self._device.connection_mode) if self._device.connection_mode in self._mode_keys else 0
        self.mode_row.set_selected(idx)
        grp.add(self.mode_row)

        self.notes_row = Adw.EntryRow(title="Catatan (opsional: alamat / pemilik)")
        self.notes_row.set_text(self._device.notes)
        grp.add(self.notes_row)

        page.add(grp)

        bill_grp = Adw.PreferencesGroup(
            title="Sewa dan Tagihan Klien (Opsional)",
            description="Isi jika STB disewakan agar otomatis muncul di menu Tagihan dan Sewa STB.",
        )
        self.phone_row = Adw.EntryRow(title="No. WhatsApp / HP Klien")
        self.phone_row.set_text(self._device.customer_phone)
        bill_grp.add(self.phone_row)

        self.due_row = Adw.EntryRow(title="Jatuh Tempo Sewa (YYYY-MM-DD)")
        self.due_row.set_text(self._device.rental_due_date)
        bill_grp.add(self.due_row)

        self.price_row = Adw.SpinRow.new_with_range(0, 10_000_000, 5000)
        self.price_row.set_title("Tarif Sewa per Siklus (Rp)")
        self.price_row.set_value(int(self._device.rental_price or 0))
        bill_grp.add(self.price_row)

        self.cycle_row = Adw.SpinRow.new_with_range(1, 366, 1)
        self.cycle_row.set_title("Siklus Perpanjangan (Hari)")
        self.cycle_row.set_value(int(self._device.rental_cycle_days or 30))
        bill_grp.add(self.cycle_row)

        page.add(bill_grp)
        tv.set_content(page)
        self.set_content(tv)

    def _save(self, *_) -> None:
        ts_ip = self.ts_row.get_text().strip()
        lan_ip = self.lan_row.get_text().strip()
        if not ts_ip and not lan_ip:
            return
        name = self.name_row.get_text().strip() or ts_ip or lan_ip
        self._device.name = name
        self._device.group = self.group_row.get_text().strip() or "Umum"
        self._device.tailscale_ip = ts_ip
        self._device.lan_ip = lan_ip
        self._device.adb_port = int(self.port_row.get_value())
        self._device.connection_mode = self._mode_keys[self.mode_row.get_selected()]
        self._device.notes = self.notes_row.get_text().strip()
        self._device.customer_phone = self.phone_row.get_text().strip()
        self._device.rental_due_date = self.due_row.get_text().strip()
        self._device.rental_price = int(self.price_row.get_value())
        self._device.rental_cycle_days = int(self.cycle_row.get_value())
        self._on_save(self._device)
        self.close()


class TailscaleImportDialog(Adw.Window):
    """1-Click bulk import of STB peers from local `tailscale status --json`."""

    def __init__(
        self,
        parent: Gtk.Window,
        existing_ips: set[str],
        on_import: Callable[[list[StbDevice]], None],
    ) -> None:
        super().__init__(
            transient_for=parent,
            modal=True,
            title="Import STB dari Tailscale",
            default_width=640,
            default_height=520,
        )
        self._existing_ips = existing_ips
        self._on_import = on_import
        self._checks: list[tuple[Gtk.CheckButton, TailscalePeer]] = []

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        btn_cancel = Gtk.Button(label="Tutup")
        btn_cancel.connect("clicked", lambda *_: self.close())
        hb.pack_start(btn_cancel)

        self.import_btn = Gtk.Button(label="Import Terpilih")
        self.import_btn.add_css_class("btn-emerald")
        self.import_btn.set_sensitive(False)
        self.import_btn.connect("clicked", self._do_import)
        hb.pack_end(self.import_btn)
        tv.add_top_bar(hb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.spinner = Gtk.Spinner()
        self.spinner.start()
        top.append(self.spinner)
        self.info_lbl = Gtk.Label(label="Membaca daftar perangkat dari Tailscale lokal...", xalign=0)
        self.info_lbl.add_css_class("card-muted")
        self.info_lbl.set_hexpand(True)
        top.append(self.info_lbl)

        self.group_entry = Gtk.Entry()
        self.group_entry.set_placeholder_text("Nama Grup (mis. Klien Tailscale)")
        self.group_entry.set_text("Tailscale")
        self.group_entry.set_width_chars(20)
        top.append(self.group_entry)
        root.append(top)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        sc.set_child(self.listbox)
        root.append(sc)

        tv.set_content(root)
        self.set_content(tv)
        threading.Thread(target=self._load, daemon=True).start()

    def _load(self) -> None:
        peers, err = discover_tailscale_peers()
        GLib.idle_add(self._render, peers, err)

    def _render(self, peers: list[TailscalePeer], err: str) -> None:
        self.spinner.stop()
        if err:
            self.info_lbl.set_label(err)
            return
        if not peers:
            self.info_lbl.set_label("Tidak ada peer lain di akun Tailscale ini.")
            return

        self.info_lbl.set_label(f"Ditemukan {len(peers)} peer di Tailscale. Centang STB yang ingin ditambahkan:")
        for p in peers:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("list-row-pad")

            already = p.ip in self._existing_ips
            chk = Gtk.CheckButton()
            chk.set_sensitive(not already)
            # Pre-check Linux/Android peers whose hostname looks like an STB
            low = (p.hostname + " " + " ".join(p.tags)).lower()
            if not already and any(k in low for k in ("stb", "b860", "hg680", "akari", "tv", "box")):
                chk.set_active(True)
            row.append(chk)

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.set_hexpand(True)
            n_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            nl = Gtk.Label(label=p.hostname, xalign=0)
            nl.add_css_class("card-title")
            n_row.append(nl)
            st_b = Gtk.Label(label="Online" if p.online else "Offline")
            st_b.add_css_class("badge-online" if p.online else "badge-neutral")
            n_row.append(st_b)
            if already:
                al = Gtk.Label(label="Sudah ada")
                al.add_css_class("badge-user")
                n_row.append(al)
            col.append(n_row)

            sub = Gtk.Label(label=f"{p.ip}  •  OS: {p.os_name}  •  {p.route}", xalign=0)
            sub.add_css_class("card-muted")
            col.append(sub)
            row.append(col)

            self.listbox.append(row)
            if not already:
                self._checks.append((chk, p))

        self.import_btn.set_sensitive(bool(self._checks))

    def _do_import(self, *_) -> None:
        grp = self.group_entry.get_text().strip() or "Tailscale"
        selected: list[StbDevice] = []
        for chk, p in self._checks:
            if chk.get_active():
                selected.append(
                    StbDevice(
                        name=p.hostname,
                        group=grp,
                        tailscale_ip=p.ip,
                        adb_port=5555,
                        connection_mode="auto_ts",
                    )
                )
        if selected:
            self._on_import(selected)
        self.close()


class LanScanDialog(Adw.Window):
    """Fast parallel LAN /24 scanner for ADB TCP port 5555 devices."""

    def __init__(
        self,
        parent: Gtk.Window,
        existing_ips: set[str],
        on_import: Optional[Callable[[list[StbDevice]], None]] = None,
        on_pick_ip: Optional[Callable[[str, str], None]] = None,
    ) -> None:
        super().__init__(
            transient_for=parent,
            modal=True,
            title="Scan STB di Jaringan LAN (Port 5555)",
            default_width=600,
            default_height=460,
        )
        self._existing_ips = existing_ips
        self._on_import = on_import
        self._on_pick_ip = on_pick_ip
        self._checks: list[tuple[Gtk.CheckButton, LanDiscoveredHost]] = []

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        btn_cancel = Gtk.Button(label="Tutup")
        btn_cancel.connect("clicked", lambda *_: self.close())
        hb.pack_start(btn_cancel)

        self.import_btn = Gtk.Button(label="Tambahkan Terpilih")
        self.import_btn.add_css_class("btn-emerald")
        self.import_btn.set_visible(on_import is not None)
        self.import_btn.set_sensitive(False)
        self.import_btn.connect("clicked", self._do_import)
        hb.pack_end(self.import_btn)
        tv.add_top_bar(hb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)

        top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.spinner = Gtk.Spinner()
        self.spinner.start()
        top.append(self.spinner)
        self.info_lbl = Gtk.Label(label="Memindai subnet LAN lokal pada port ADB 5555...", xalign=0)
        self.info_lbl.add_css_class("card-muted")
        self.info_lbl.set_hexpand(True)
        top.append(self.info_lbl)
        root.append(top)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        self.listbox = Gtk.ListBox()
        self.listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        self.listbox.add_css_class("boxed-list")
        sc.set_child(self.listbox)
        root.append(sc)

        tv.set_content(root)
        self.set_content(tv)
        threading.Thread(target=self._run_scan, daemon=True).start()

    def _run_scan(self) -> None:
        hosts, err = scan_lan_adb_devices(port=5555)
        GLib.idle_add(self._render, hosts, err)

    def _render(self, hosts: list[LanDiscoveredHost], err: str) -> None:
        self.spinner.stop()
        if err:
            self.info_lbl.set_label(err)
            return
        if not hosts:
            self.info_lbl.set_label("Tidak ditemukan STB dengan port ADB 5555 terbuka di LAN ini.")
            return

        self.info_lbl.set_label(f"Ditemukan {len(hosts)} STB aktif di jaringan LAN lokal:")
        for h in hosts:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("list-row-pad")
            already = h.ip in self._existing_ips

            if self._on_import is not None:
                chk = Gtk.CheckButton()
                chk.set_sensitive(not already)
                chk.set_active(not already)
                row.append(chk)
                if not already:
                    self._checks.append((chk, h))

            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.set_hexpand(True)
            t1 = Gtk.Label(label=f"{h.model} ({h.ip}:{h.port})", xalign=0)
            t1.add_css_class("card-title")
            t2 = Gtk.Label(label=f"{h.android_ver or 'Android TV'}  •  Latency {h.latency_ms:.0f} ms", xalign=0)
            t2.add_css_class("card-muted")
            col.append(t1)
            col.append(t2)
            row.append(col)

            if self._on_pick_ip is not None:
                pick = Gtk.Button(label="Pilih STB Ini")
                pick.add_css_class("btn-primary")
                pick.connect("clicked", lambda _, host=h: (self._on_pick_ip(host.ip, host.model), self.close()))
                row.append(pick)
            elif already:
                al = Gtk.Label(label="Sudah terdaftar")
                al.add_css_class("badge-user")
                row.append(al)

            self.listbox.append(row)

        if self._on_import is not None:
            self.import_btn.set_sensitive(bool(self._checks))

    def _do_import(self, *_) -> None:
        if not self._on_import:
            return
        selected = [
            StbDevice(
                name=f"{h.model} ({h.ip.split('.')[-1]})",
                group="LAN Lokal",
                lan_ip=h.ip,
                adb_port=h.port,
                connection_mode="auto_lan",
                last_model=h.model,
                last_android=h.android_ver,
            )
            for chk, h in self._checks
            if chk.get_active()
        ]
        if selected:
            self._on_import(selected)
        self.close()


class BatchOperationWindow(Adw.Window):
    """Live per-device progress dashboard for mass Fleet operations (10+ STBs)."""

    def __init__(self, parent: Gtk.Window, title: str, devices: list[StbDevice]) -> None:
        super().__init__(
            transient_for=parent,
            modal=False,
            title=title,
            default_width=640,
            default_height=460,
        )
        self._rows: dict[str, tuple[Gtk.Label, Gtk.Label]] = {}

        tv = Adw.ToolbarView()
        hb = Adw.HeaderBar()
        tv.add_top_bar(hb)

        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        root.set_margin_top(14)
        root.set_margin_bottom(16)
        root.set_margin_start(16)
        root.set_margin_end(16)

        hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        self.spinner = Gtk.Spinner()
        self.spinner.start()
        hdr.append(self.spinner)
        self.summary_lbl = Gtk.Label(label=f"Menjalankan pada {len(devices)} perangkat STB...", xalign=0)
        self.summary_lbl.add_css_class("card-title")
        self.summary_lbl.set_hexpand(True)
        hdr.append(self.summary_lbl)
        root.append(hdr)

        sc = Gtk.ScrolledWindow()
        sc.set_vexpand(True)
        lb = Gtk.ListBox()
        lb.set_selection_mode(Gtk.SelectionMode.NONE)
        lb.add_css_class("boxed-list")

        for dev in devices:
            row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
            row.add_css_class("list-row-pad")
            col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            col.set_hexpand(True)
            t1 = Gtk.Label(label=f"{dev.name} ({dev.preferred_ip()})", xalign=0)
            t1.add_css_class("card-title")
            t2 = Gtk.Label(label="Menunggu antrean...", xalign=0)
            t2.add_css_class("card-muted")
            t2.set_ellipsize(3)
            col.append(t1)
            col.append(t2)
            row.append(col)

            badge = Gtk.Label(label="Antre")
            badge.add_css_class("badge-neutral")
            row.append(badge)
            lb.append(row)
            self._rows[dev.id] = (t2, badge)

        sc.set_child(lb)
        root.append(sc)
        tv.set_content(root)
        self.set_content(tv)

    def update_device(self, dev_id: str, detail: str, ok: Optional[bool]) -> None:
        if dev_id not in self._rows:
            return
        detail_lbl, badge = self._rows[dev_id]
        detail_lbl.set_label(detail)
        for cls in ("badge-neutral", "badge-checking", "badge-online", "badge-offline"):
            badge.remove_css_class(cls)
        if ok is None:
            badge.set_label("Proses")
            badge.add_css_class("badge-checking")
        elif ok:
            badge.set_label("Berhasil")
            badge.add_css_class("badge-online")
        else:
            badge.set_label("Gagal")
            badge.add_css_class("badge-offline")

    def mark_finished(self, ok_cnt: int, fail_cnt: int) -> None:
        self.spinner.stop()
        self.summary_lbl.set_label(f"Selesai — {ok_cnt} berhasil, {fail_cnt} gagal.")
