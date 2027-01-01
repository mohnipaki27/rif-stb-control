<div align="center">

<img src="assets/rif-stb-control-256.png" alt="RIF STB Control" width="108" height="108" />

# RIF STB Control

**Aplikasi desktop native untuk Linux & Windows (`.exe`) — kontrol, monitoring, tagihan sewa, dan manajemen 1 hingga 100+ STB Android TV lewat Wi-Fi, Hotspot HP, LAN, maupun lintas kota via Tailscale.**

*Developed by **Ruang Rifai***

[![Platform](https://img.shields.io/badge/Platform-Linux_%7C_Windows_64bit-0ea5e9?style=for-the-badge&logo=linux&logoColor=white)](#-instalasi-cepat)
[![UI](https://img.shields.io/badge/UI-GTK4_%7C_Qt6_PySide6-2563eb?style=for-the-badge&logo=qt&logoColor=white)](#️-tech-stack--arsitektur)
[![Android](https://img.shields.io/badge/STB_Target-Android_7_–_14-10b981?style=for-the-badge&logo=android&logoColor=white)](#-kompatibilitas-stb--android)
[![Tailscale](https://img.shields.io/badge/Remote-Tailscale_P2P-14b8a6?style=for-the-badge&logo=tailscale&logoColor=white)](#-panduan-setup-tailscale-pemula--teknisi-100-stb)
[![Release](https://img.shields.io/badge/Release-v8.8.0-f59e0b?style=for-the-badge&logo=github&logoColor=white)](https://github.com/mohnipaki27/rif-stb-control/releases/latest)
[![License](https://img.shields.io/badge/License-MIT-64748b?style=for-the-badge)](LICENSE)

[🪟 Download Windows (.exe)](https://github.com/mohnipaki27/rif-stb-control/releases/latest) •
[🐧 Install Linux](#-instalasi-cepat) •
[✨ Fitur Lengkap](#-fitur-lengkap) •
[🌐 Setup Tailscale](#-panduan-setup-tailscale-pemula--teknisi-100-stb) •
[📖 Wiki](https://github.com/mohnipaki27/rif-stb-control/wiki) •
[🔒 Verifikasi `.exe`](#-keamanan--verifikasi-keaslian-file-exe)

</div>

---

> [!IMPORTANT]
> **🎉 Rilis Terbaru `v8.8.0` — Linux & Windows (`.exe`) 100% Gratis & Open-Source!**
> - **Layout Windows Rapi Total + Tombol `Scrcpy` Langsung di Daftar Armada STB:** Memperbaiki `FlowLayout` Qt6 di seluruh 12 halaman Windows agar tombol aksi & toolbar duduk rapi 1 baris horizontal (tidak lagi bertumpuk vertikal), menambah tombol **`Scrcpy`** 1-klik di setiap kartu Armada STB (Linux & Windows), serta tampilan Dashboard Mode Adem yang lebih bersih tanpa kotak kuning mengganggu.
> - **Ultra-Ringan & Nol Beban STB (`v8.7.0`–`v8.7.1`):** Polling 20 detik kini **0 `su` fork** & hemat Binder >70%, auto-jeda di halaman non-monitoring & semua sesi Scrcpy/Rekam, **Mode Adem Pabrik (`/dev/amvideo`)** otomatis dipulihkan saat Scrcpy/aplikasi tutup, **Scrcpy Thermal Guard (`>= 78°C`)**, serta auto-upgrade skrip boot Tailscale lama ke **0-loop**.
> - **Fix Pesan TV + Foto & Banner QRIS di Semua ROM (Android 7–14):** Otomatis mendeteksi `HTMLViewer` bawaan ROM yang rusak/stub lalu menayangkan pesan + foto/QRIS lewat micro-server lokal `127.0.0.1` ke **TV Bro / Chrome / BrowseHere** dengan verifikasi tampilan nyata.
> - **Tampilan Responsif Penuh di Semua Ukuran Layar (Linux & Windows):** Rapi tanpa terpotong di laptop layar kecil (`1366×768`, `1280×720`, skala DPI `125%–150%`, maupun *half-screen tiling*) hingga monitor 4K — lengkap dengan tombol **`☰` Toggle Sidebar** otomatis & grid/tombol adaptif di seluruh 12 halaman.
> - **Menu `Wallpaper STB` & Loading Modern `Akses Layar STB`:** Preview live streaming anti-hitam, 6 koleksi Studio HD, pindai penuh `/sdcard/`, upload foto PC, serta overlay loading 4-tahap Scrcpy.
> - **All-in-One Windows `.exe`:** Unduh **`RIF-STB-Control-v8.8.0-Windows-Setup.exe`** di **[GitHub Releases](https://github.com/mohnipaki27/rif-stb-control/releases/latest)** — sudah termasuk Python, `adb.exe`, `scrcpy.exe`, serta installer resmi **Tailscale + Tailscale CLI**.

---

## 💡 Latar Belakang

Mengelola satu atau puluhan STB Android TV untuk keluarga maupun klien sewa biasanya ribet: bolak-balik buka terminal `adb`, setting encoder `scrcpy` supaya tidak layar hitam di chipset Amlogic, kirim APK satu per satu, sampai setup Tailscale manual tiap kirim unit ke luar kota.

**RIF STB Control** hadir sebagai aplikasi desktop **native** (GTK 4 di Linux & Qt 6 di Windows — bukan Electron yang berat di RAM) agar satu laptop/PC cukup untuk menangani **1 sampai 100+ STB** dengan cepat, rapi, aman dari bootloop, dan tetap ringan di sisi STB.

> [!NOTE]
> **Ringan di STB & Laptop:** Live refresh otomatis dijeda (`0%` ping) saat jendela aplikasi tidak fokus atau saat sesi Scrcpy aktif, serta otomatis melambat ke interval 60 detik saat STB sedang *Sleep/Standby*.

---

## ✨ Fitur Lengkap

### 🖥️ Kontrol & Monitoring STB Aktif
| Menu / Modul | Kemampuan Utama |
| :--- | :--- |
| **📊 Dashboard & `Akses Layar STB`** | Pantau aplikasi aktif di layar TV lengkap dengan ikon beranimasi, daftar *Terakhir Dibuka*, status layar (**Layar Nyala / Sleep Lampu Merah / Lockscreen**), suhu CPU (Android 7–14), RAM, storage, uptime detail, dan ping/rute Tailscale. **`Akses Layar STB` (Scrcpy)** pintar adaptif (Direct/LAN vs Relay/Tethering), auto-reconnect 3×, overlay loading 4-tahap anti-spam, serta **Anti-Blank Live Video Amlogic** untuk YouTube & IPTV. |
| **📦 Aplikasi Terinstall & APK Inspector** | Pisahkan **Aplikasi Biasa** vs **Aplikasi Sistem** lengkap dengan ikon asli & nomor versi (`vX.Y.Z`). Tersedia **Buka di TV**, **Scrcpy Mandiri** (*Virtual Display* tanpa mengganggu TV pada Android 10+), **Update APK per baris** dengan *APK Inspector* (cek kecocokan Package ID & versi otomatis biar nggak salah pasang mod), **Backup/Restore data**, **Bersihkan Cache**, dan **Hapus** (khusus aplikasi pihak ketiga). |
| **📥 Install / Update APK (Silent)** | Pasang atau update 1 maupun banyak APK sekaligus (*batch*) secara *silent* tanpa perlu klik *Install* di TV (`pm install -r -d -g` via Magisk root, otomatis fallback `adb install` untuk non-root) lengkap dengan progress bar & riwayat status. |
| **🎮 Remote TV & Pesan Layar (+ Foto)** | D-Pad lengkap dengan **shortcut keyboard PC**, volume, media, ketik teks langsung ke TV, kirim link YouTube/URL, serta dialog **Kirim Pesan TV** berdurasi (detik/menit, hilang otomatis mandiri di STB dengan bar progres pure-CSS) dan dukungan **lampiran foto** (*auto-compress* foto besar 5–20 MB). |
| **🖼️ Wallpaper STB (Android 7–14)** | Tampilkan **preview wallpaper aktif TV**, **6 koleksi Wallpaper Studio Full HD (`1920×1080`)** siap pakai offline, **pindai penuh seluruh `.jpg`/`.jpeg`/`.png`/`.webp` di internal storage `/sdcard/`** + pencarian & terapkan langsung di STB (`< 1 detik`), **upload foto PC** (pilih *Target Home / Lockscreen* & mode *Cover / Fit*), **Unduh Aktif**, dan **1-Klik Kembalikan Awal** (backup otomatis, 0 sentuh `/system`, anti-bootloop). |
| **📁 File, Jaringan & Sistem** | **File Explorer Pro** (jelajah folder, upload, download *Save As*, buat folder, rename, hapus, & install APK langsung — aman untuk nama file berspasi/karakter khusus), info Wi-Fi/RSSI, 1-klik **Private DNS (AdGuard Blokir Iklan / Cloudflare / Off)**, **Ping Test dari STB**, **Resolusi HDMI & DPI**, **Auto-Start Boot App**, **Log Tailscale/Magisk/Logcat**, serta **Terminal STB** interaktif. |

### 🌐 Armada Multi-STB, Tagihan Sewa & Kunci Jarak Jauh
| Menu / Modul | Kemampuan Utama |
| :--- | :--- |
| **🗂️ Daftar Armada STB (1–100+ Unit)** | Kelola banyak STB berdasarkan nama klien, grup/lokasi, IP Tailscale & LAN, **Searchable Switcher** & **Rename 1-Klik**, status Live **Siap / Offline** di sidebar & dropdown, **Import 1-Klik dari Tailscale** (termasuk `Pilih Semua` untuk pemulihan instan pasca install ulang PC), **Scan LAN / Wi-Fi**, **Cek Semua STB paralel**, **Export / Import JSON**, serta **Aksi Massal** (Batch APK, Batch File, Batch Pesan TV, Batch Kunci, Batch Reboot). |
| **💰 Tagihan & Sewa STB** | Khusus teknisi/rental STB: 4 kartu ringkasan KPI (*Total Sewa, Aktif, H-3 Jatuh Tempo, Telat Bayar*), pisahkan STB pribadi agar tidak masuk tagihan, **1-Klik Lunas (+30 hari & buka kunci otomatis)**, **Kirim Pengingat** satuan maupun **H-3 Massal** (langsung ikut menampilkan **foto QRIS pembayaran**), serta **Kunci Massal STB Telat Bayar** dengan konfirmasi ketat per perangkat. |
| **🔒 Kunci & Jadwal (Sewa / Parental)** | **Mode Kunci Banner Jatuh Tempo + QRIS** (layar TV tetap menyala menampilkan info tagihan & QRIS, tahan tombol Home/Back & tahan reboot sampai admin klik Lunas) atau **Mode Tidur (Sleep)**, dukungan *Selective Lock / Whitelist* aplikasi, **Timer Hitung Mundur** (jalan mandiri di STB walau laptop ditutup), dan **Jadwal Jam Malam Harian** (mis. kunci `22:00`, buka `06:00`). |
| **🚀 Setup STB Baru (1-Klik Tailscale)** | Pasang daemon Tailscale + auto-start boot Magisk langsung dari aplikasi dalam 1 klik. Tersedia **Mode Pemula (Login Browser 1-Klik — 0 Auth Key, 0 JSON)** dan **Mode Teknisi Massal (Reusable Auth Key `tag:stb`)**, sudah mencakup perbaikan SSL CA & policy routing Android 7–14 (`fwmark 0x80000`), **0 sentuh `/system`**. |
| **🔄 Cek Pembaruan Realtime** | Deteksi rilis baru otomatis (ETag hemat bandwidth) dengan pill **`Versi Baru Tersedia`** di top bar dan **Auto-Updater 1-Klik** untuk Linux maupun Windows. |

---

## 📱 Kompatibilitas STB & Android

| Komponen | Dukungan |
| :--- | :--- |
| **Versi Android STB** | **Android 7 – Android 14** *(teruji langsung pada B860H V1/V2/V2.1 Android 9, B860H V5 Android 12, HG680P, HG680FJ Android 12 EBS, Akari, MXQ, Mi Box, dll.)* |
| **Arsitektur CPU** | `armeabi-v7a` (32-bit ARM) & `arm64-v8a` (64-bit ARM) |
| **Akses Root** | **Root Magisk disarankan** (untuk *silent install `pm`*, *Tailscale auto-start*, *Kunci STB*, *Wallpaper langsung*, & *Anti-Blank Video Amlogic*). **Non-Root tetap bisa dipakai** dengan fallback otomatis untuk Dashboard, Scrcpy, Remote, File Explorer, Install APK, & Wallpaper Cropper. |
| **Aplikasi Mandiri Scrcpy** | **Android 10–14:** Virtual Display terpisah (`--new-display`, tanpa mengganggu TV). **Android 9 ke bawah:** Fallback layar utama TV dengan dialog konfirmasi. |
| **Audio Scrcpy** | **Android 11–14** *(otomatis nonaktif pada Android ≤ 10 agar koneksi tetap stabil)*. |

---

## ⚡ Instalasi Cepat

### 🪟 Windows 10 / 11 (64-bit) — Installer All-in-One (`.exe`)
Tidak perlu install **Python**, **ADB**, maupun **Scrcpy** secara terpisah — semua sudah dibungkus siap pakai.

1. Unduh **`RIF-STB-Control-v8.8.0-Windows-Setup.exe`** di halaman **[GitHub Releases](https://github.com/mohnipaki27/rif-stb-control/releases/latest)** *(tersedia juga versi `Windows-Portable.zip` tanpa install)*.
2. Jalankan installer → **Next → Install → Finish** *(saat update dari versi lama, installer otomatis menutup `adb.exe` latar belakang dan seluruh daftar STB tetap aman)*.
3. **Satu jaringan Wi-Fi / LAN:** Langsung pakai, nol alat tambahan.
4. **Remote lintas kota / beda Wi-Fi:** Centang **"Pasang Tailscale Windows"** di layar akhir installer (atau klik **Pasang Tailscale** di sidebar aplikasi), lalu klik **`Login Tailscale PC (CLI)`**.

### 🐧 Linux (Universal 1-Baris — Semua Distro)
Script `./install.sh` otomatis mendeteksi distro (**Arch / CachyOS / Manjaro**, **Ubuntu / Debian / Mint / Pop!_OS**, **Fedora / Nobara**, **openSUSE**) dan memasang dependensi yang belum ada (`GTK 4`, `Libadwaita`, `PyGObject`, `PyCairo`, `ADB`, `Scrcpy`, `Tailscale`, dan terminal).

```bash
git clone https://github.com/mohnipaki27/rif-stb-control.git
cd rif-stb-control
chmod +x install.sh
./install.sh
```

Buka **RIF STB Control** dari menu aplikasi Linux kamu, atau jalankan dari terminal:

```bash
rif-stb-control
```

<details>
<summary><b>📦 Arch Linux / CachyOS (via PKGBUILD)</b></summary>

```bash
cd packaging/arch
makepkg -si
```

</details>

<details>
<summary><b>🪟 Alternatif WSL2 + WSLg di Windows (Opsional)</b></summary>

1. Jalankan perintah instalasi Linux di atas dari terminal **WSL2 Ubuntu**, lalu ketik `rif-stb-control`.
2. Jika Tailscale sudah terpasang di Windows, cukup klik **Tambah STB** dan masukkan IP Tailscale (`100.x.x.x`) atau IP LAN STB.
3. Agar **Scan LAN / Wi-Fi** berjalan mulus di Windows 11, tambahkan di `C:\Users\<NamaUser>\.wslconfig` lalu jalankan `wsl --shutdown`:
   ```ini
   [wsl2]
   networkingMode=mirrored
   ```

</details>

<details>
<summary><b>🗑️ Uninstall Linux</b></summary>

```bash
./uninstall.sh
```
*(Akan menanyakan apakah daftar STB di `~/.config/rif-stb-control` ingin dipertahankan atau ikut dihapus.)*

</details>

---

## 🧭 Alur Kerja Singkat

```mermaid
flowchart LR
    A["1. Install RIF STB Control<br/>Windows .exe / Linux ./install.sh"] --> B["2. Buka Aplikasi<br/>Daftar Armada STB"]
    B --> C{"Lokasi STB?"}
    C -- "1 Wi-Fi / Hotspot / LAN" --> D["Scan LAN / Wi-Fi<br/>Langsung Kontrol STB"]
    C -- "Beda Wi-Fi / Lintas Kota" --> E["Login Tailscale PC<br/>+ Setup STB 1-Klik"]
    E --> F["STB Online Otomatis<br/>Siap Remote, Tagihan & Wallpaper"]
```

---

## 🌐 Panduan Setup Tailscale (Pemula & Teknisi 100+ STB)

Untuk remote STB beda kota (gratis sampai 100 perangkat di Tailscale), cukup 3 langkah:

### 1. Login Tailscale di Laptop / PC (Sekali Saja)
- **Windows:** Pasang Tailscale dari bundling installer → klik **`Login Tailscale PC (CLI)`** di sidebar aplikasi → klik **Connect** di browser.
- **Linux:** `./install.sh` otomatis memasang Tailscale + CLI → klik **`Login Tailscale PC (CLI)`** di aplikasi atau jalankan `tailscale up`.

### 2. Pasang Tailscale ke STB lewat Menu *Setup STB Baru (1-Klik)*
- **🟢 Mode Pemula (Default — 0 Auth Key, 0 Edit JSON):**
  1. Sambungkan laptop & STB ke **Wi-Fi / Hotspot HP / LAN yang sama** (ADB port `5555` aktif).
  2. Klik **Scan LAN** → pilih STB → klik **Cek Kesiapan STB**.
  3. Isi **Nama STB** → klik **`Pasang Tailscale (Login Browser 1-Klik)`** → browser otomatis terbuka *(atau salin link ke HP)* → klik **Connect** → selesai!
  4. *(Opsional)* Klik **`Jadikan Permanen → Disable key expiry`** agar koneksi STB tidak kedaluwarsa tiap 6 bulan.

<details>
<summary><b>⚡ Mode Teknisi Massal — Reusable Auth Key + <code>tag:stb</code> (10–100+ STB Tanpa Klik Browser)</b></summary>

1. Buka **[Tailscale Admin Console → Access controls → JSON editor](https://login.tailscale.com/admin/acls/file)** lalu tambahkan di dalam `{ ... }` dan klik **Save**:
   ```json
   "tagOwners": {
     "tag:stb": ["autogroup:admin"]
   },
   ```
2. Buka **[Settings → Keys](https://login.tailscale.com/admin/settings/keys)** → **Generate auth key...** → centang **Reusable** & **Tags (`tag:stb`)** → salin `tskey-auth-...`.
3. Di menu **Setup STB Baru (1-Klik)**, pilih tab **Mode Teknisi Massal (Auth Key)** → tempel Auth Key → klik **Pasang Tailscale (Auth Key 1-Klik)**. Semua unit dengan `tag:stb` otomatis permanen (`Key expiry: Never`).

</details>

> [!TIP]
> **Ganti PC atau Install Ulang Windows/Linux?** Cukup login akun Tailscale yang sama lalu klik **`Import Tailscale → Pilih Semua`** di halaman Daftar STB — seluruh armada STB langsung kembali dalam 1 klik tanpa setup ulang dari nol.

### 3. Cabut & Pasang di Lokasi Klien
Begitu STB dinyalakan dan tersambung ke internet mana pun, daemon Tailscale otomatis aktif saat boot dan STB langsung berstatus **Online** di aplikasi kamu.

> [!NOTE]
> **Privasi Data Lokal:** Daftar STB (`devices.json`), pengaturan tagihan, dan cache ikon hanya disimpan di komputer lokal kamu (`~/.config/rif-stb-control/` di Linux atau `%APPDATA%\rif-stb-control\` di Windows). Auth Key hanya dipakai di RAM saat registrasi awal dan tidak pernah ditulis ke disk.

---

## 🔒 Keamanan & Verifikasi Keaslian File `.exe`

Seluruh file rilis Windows (`.exe` & `.zip`) dibangun **100% otomatis dari source code publik** oleh server **GitHub Actions** lengkap dengan **GitHub Build Provenance Attestation** dan **`SHA256SUMS.txt`**.

Verifikasi checksum di PowerShell sebelum memasang:
```powershell
Get-FileHash RIF-STB-Control-v8.8.0-Windows-Setup.exe -Algorithm SHA256
```

> [!NOTE]
> Karena proyek ini *open-source* gratis tanpa sertifikat Code Signing berbayar, Windows SmartScreen dapat memunculkan peringatan saat pertama kali dijalankan. Klik **More info → Run anyway** setelah mencocokkan hash SHA-256 di atas, atau build sendiri langsung dari source via `.\packaging\windows\build_windows.ps1`.

---

## 🛠️ Troubleshooting Cepat

- **Video YouTube / IPTV tampil hitam di Scrcpy (STB Amlogic seperti B860H V2.1 / HG680P):**
  Pastikan opsi **Anti-Blank Live Video Amlogic (YouTube & IPTV)** aktif di *Pengaturan* (aktif otomatis untuk STB Amlogic ber-root). Jika video sudah telanjur diputar sebelum mode aktif, klik **`Muat Ulang Live`** di kartu Dashboard atau pindah channel/video sekali — video hingga 1080p langsung tampil live. *(Stream DRM Widevine L1 atau video vertikal >1088px tetap mengikuti batasan hardware Amlogic.)*
- **Koneksi Scrcpy terasa patah-patah di jaringan seluler / Relay:**
  Biarkan profil Scrcpy di **`Pintar Adaptif`**. Aplikasi otomatis menyesuaikan bitrate & resolusi (`VP8 640p 1200K @ 15fps` di Relay, `H.264 720p 2500K @ 30fps` di Direct/LAN).
- **Mau kontribusi / Pull Request?**
  Selalu jalankan audit privasi sebelum commit untuk memastikan nol IP/kunci pribadi ikut terunggah:
  ```bash
  ./scripts/audit_privacy.sh
  ```

---

## 🏗️ Tech Stack & Arsitektur

| Lapisan | Teknologi | Lokasi |
| :--- | :--- | :--- |
| **Core Engine (Lintas OS)** | Python 3 — ADB, Multi-STB Fleet, Tailscale Provisioner, Locker, Billing, APK Inspector, Wallpaper | [`rif_stb_control/core/`](rif_stb_control/core/) |
| **Linux Native UI** | GTK 4 + Libadwaita + PyCairo + GTK4 CSS | [`rif_stb_control/ui/`](rif_stb_control/ui/) |
| **Windows Native UI** | Qt 6 (PySide6) + QPainter + QSS + PyInstaller + Inno Setup 6 | [`rif_stb_control/ui_qt/`](rif_stb_control/ui_qt/) |
| **Interactive Shell** | Bash + PowerShell + Android `mksh` PTY | [`rif_stb_control/scripts/`](rif_stb_control/scripts/) |
| **Build & Packaging** | Universal Linux Installer, Arch `PKGBUILD`, GitHub Actions CI | [`install.sh`](install.sh), [`packaging/`](packaging/) |

---

## 📜 Riwayat Pembaruan

Catatan lengkap seluruh versi tersedia di **[`CHANGELOG.md`](CHANGELOG.md)**.

- **`v8.8.0`** — **Fix Layout Windows Qt6 Total** (`FlowLayout` rapi 1 baris horizontal di semua 12 halaman + sidebar & dropdown anti-terpotong), **Tombol `Scrcpy` 1-klik di Daftar Armada STB** (Linux & Windows), & Dashboard **Mode Adem** lebih tenang tanpa kotak kuning.
- **`v8.7.3`** — **Fix Kritis Kernel Amlogic:** menghapus pembacaan `/sys/class/video/video_inuse` (yang bersifat *test-and-set* di driver Amlogic dan mengunci decoder YouTube/IPTV `Error 0x80001000`), beralih ke `/sys/class/vdec/vdec_status` murni *read-only* + *auto-heal* tanpa reboot.
- **`v8.7.2`** — Fix `ERROR: Terminated` di **Restart Tailscale** (aman remote jarak jauh via `nohup` + auto-upgrade skrip 0-loop) & fix *self-kill* `pkill -f` pada terapkan/kembalikan **Wallpaper STB**.
- **`v8.7.1`** — **Audit & Optimasi Ultra-Ringan STB:** polling 20 detik 0 `su` fork & hemat Binder >70%, jeda polling cerdas di tab non-monitoring & semua sesi Scrcpy/Rekam, nol tulis disk redundan, auto-restore Mode Adem saat tutup aplikasi, serta auto-upgrade skrip boot Tailscale lama ke **0-loop**.
- **`v8.7.0`** — **Mode Adem STB Amlogic** (auto-restore `/dev/amvideo` saat Scrcpy tutup + **Thermal Guard** Scrcpy `>= 78°C` + profil VP8 lebih ringan) & **Fix Pesan TV + Foto / Banner QRIS** anti-crash `HTMLViewer` stub (auto-fallback `busybox httpd` loopback ke TV Bro/Chrome + verifikasi nyata).
- **`v8.6.0`** — Tata letak **Responsif Penuh** untuk Linux & Windows (rapi tanpa terpotong di laptop layar kecil `1366×768` / `1280×720` / DPI 125%–150% hingga 4K), tombol **sembunyikan/tampilkan Sidebar (`☰`)**, serta auto-wrap tombol & grid adaptif di seluruh 12 halaman.
- **`v8.5.0`** — Anti-Blank Live Video Amlogic (`media.omx.display_mode=0` + `Muat Ulang Live`), overlay loading modern 4-tahap `Akses Layar STB`, & fix streaming preview wallpaper anti-hitam.
- **`v8.4.0` – `v8.4.1`** — Menu **Wallpaper STB** (preview aktif, 6 preset Studio HD, pindai penuh `/sdcard/`, terapkan `< 1 detik`, backup awal anti-bootloop), pop-up dukungan *Traktir Kopi* (klik perbesar QRIS), & tombol **`Akses Layar STB`**.
- **`v8.3.0` – `v8.3.2`** — Fix deteksi aplikasi aktif & Suhu CPU Android 11–14 (`HG680FJ` / `B860H V5`), auto-compress foto QRIS besar (5–20 MB), QRIS di Pengingat & H-3 Massal, fix quoting File Explorer berspasi, & hardening shutdown/worker.
- **`v8.1.0` – `v8.2.1`** — Setup Tailscale 1-Klik Login Browser (0 Auth Key/JSON), fix `fwmark 0x80000` Android 7–14 & `Exit 255`, layout Windows 1-layar responsif, fix CPU loop `GLib.idle_add`, & Scrcpy Relay tajam.
- **`v7.0.0` – `v8.0.0`** — Menu *Tagihan & Sewa STB*, Banner Jatuh Tempo + QRIS, *Kirim Pesan TV* bertimer + foto, Pure-Python *APK Inspector*, *File Explorer Pro*, deteksi Sleep/Lockscreen, & Auto-Updater 1-Klik.

<details>
<summary><b>Lihat ringkasan rilis awal (v5.0 – v6.8)</b></summary>

- **`v6.5` – `v6.8.1`** — Kartu info akun Tailscale di sidebar, bundel installer Tailscale Windows, ikon asli aplikasi, Scrcpy app mandiri (Android 10+), animasi loading modern, & audit stabilitas.
- **`v6.0` – `v6.4`** — Rilis perdana **Windows Native (`.exe`)**, rebrand resmi **RIF STB Control**, menu *Kunci & Jadwal*, *Searchable Switcher*, Export/Import JSON, & indikator Live Online/Offline.
- **`v5.0`** — Rilis perdana Linux Native (GTK 4 + Libadwaita) untuk armada Multi-STB + Tailscale & Magisk Wizard.

</details>

---

## ☕ Dukungan Pengembangan (Opsional)

**RIF STB Control 100% Gratis selamanya** — tanpa iklan, tanpa batasan jumlah STB, dan tanpa biaya langganan. Jika aplikasi ini membantu pekerjaan harian atau armada STB kamu dan ingin sekadar mentraktir kopi untuk pengembangan berikutnya:

<details>
<summary><b>☕ Tampilkan QRIS Traktir Kopi (Rifai Store — E-Wallet & Mobile Banking)</b></summary>

<br />
<div align="center">
  <img src="assets/support-qris.jpeg" alt="QRIS Traktir Kopi — Rifai Store" width="260" />
  <br />
  <sub>Scan pakai GoPay, OVO, DANA, ShopeePay, SeaBank, BCA, BRI, Mandiri, dll. Dukungan murni sukarela.</sub>
</div>

</details>

---

## 📄 Lisensi

Dirilis di bawah lisensi **[MIT](LICENSE)** — bebas digunakan, dimodifikasi, dan dibagikan kembali.

<div align="center">
<sub>Built with care for the Android TV STB & Linux/Windows community • <b>Developed by Ruang Rifai</b></sub>
</div>
