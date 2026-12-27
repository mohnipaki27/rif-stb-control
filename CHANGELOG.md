# Changelog

Catatan perubahan setiap rilis **RIF STB Control** (*Developed by Ruang Rifai*).

## [6.5.0] — Kartu Info Akun Tailscale Live di Sidebar
- **Panel Tailscale VPN di Sidebar:** Menampilkan detail akun Tailscale yang terhubung di komputer ini secara lengkap: status (`Aktif` / `Login` / `Nonaktif` / `Belum Ada`), nama akun, login email, IP Tailscale PC ini, hostname perangkat, jumlah peer online di Tailnet, region relay DERP & versi Tailscale, plus tombol refresh on-demand.
- Sidebar mendukung auto-scroll halus di layar rendah agar kartu Tailscale dan footer koneksi STB tidak pernah terpotong.

## [6.4.0] — Live Offline Guard, Sidebar Status & Switcher Indicators
- **Highlight Offline & Proteksi Tombol Dashboard:** Kartu Hero berubah highlight merah + muncul banner *"STB Sedang Mati / Offline"* dengan tombol **Coba Sambungkan Ulang**. Seluruh tombol kontrol di Dashboard otomatis dinonaktifkan saat STB offline agar tidak salah klik.
- **Indikator Live Sidebar (`Siap` / `Offline`):** Bagian menu **Kontrol STB Aktif** (`Dashboard` s/d `File & Sistem`) kini menampilkan dot hijau + badge `Siap` saat terhubung, dot merah + badge `Offline` saat STB mati, dan dot kuning saat memeriksa.
- **Status Koneksi di Dropdown Switcher:** Pilihan STB pada dropdown **STB Aktif Saat Ini** langsung menampilkan status (`Online` / `Offline` / `Belum dicek`) di samping nama dan IP STB.

## [6.3.0] — Searchable Switcher, Quick Rename & Backup/Restore JSON
- **Searchable STB Switcher:** Dropdown pemilih STB aktif di sidebar dilengkapi kolom pencarian cepat (memudahkan pengelolaan puluhan sampai ratusan STB).
- **Rename STB 1-Klik:** Ganti nama STB langsung dari sidebar, Hero Dashboard, atau baris Daftar STB.
- **Export & Import JSON:** Tombol backup & restore daftar STB tersedia langsung di Daftar STB dan Pengaturan (tanpa menyimpan kunci rahasia).

## [6.2.0] — Rebrand RIF STB Control & Fitur Kunci + Jadwal
- Rebrand resmi menjadi **RIF STB Control** (`rif-stb-control`).
- Menu baru **Kunci & Jadwal** untuk keperluan sewa STB bulanan & kontrol jam nonton anak:
  - Kunci / Buka Kunci aplikasi hiburan jarak jauh (tahan reboot, data tidak hilang, Tailscale & akses admin tetap aktif).
  - Batch Kunci & Batch Buka Kunci sekaligus di Daftar STB.
  - Catatan **Tanggal Jatuh Tempo Sewa** per perangkat.
  - **Timer Hitung Mundur** (berjalan mandiri di STB walau laptop ditutup).
  - **Jadwal Jam Malam Otomatis** harian (misalnya kunci `22:00`, buka `06:00`).

## [6.0.0] — Windows Native Edition (`.exe`)
- Antarmuka desktop native Windows menggunakan **Qt 6 (PySide6)** + QPainter 60 FPS.
- Installer modern Windows (`Inno Setup 6`) + versi Portable `.zip`, sudah membungkus Python, `adb.exe`, dan `scrcpy.exe`.
- Pipeline otomatis GitHub Actions lengkap dengan headless `--smoke-test`, `SHA256SUMS.txt`, dan **GitHub Build Provenance Attestation**.

## [5.0.0] — Linux Native Edition (Multi-STB Fleet)
- Rilis perdana Multi-STB Fleet (1–100+ perangkat) untuk Linux (GTK 4 + Libadwaita + PyCairo).
- Import 1-Klik dari Tailscale, Scan LAN / Wi-Fi / Hotspot, cek status paralel, dan Aksi Massal (Batch Install APK, Batch RAM, Batch Reboot).
- Wizard **Setup STB Baru (1-Klik)** untuk pemasangan daemon Tailscale + auto-start Magisk (binary cache lokal, 0 sentuh `/system`).
- Universal Linux Installer (`install.sh`) untuk Arch/CachyOS, Ubuntu/Debian/Mint, Fedora, openSUSE, dan WSL2.
