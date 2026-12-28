<div align="center">

<img src="assets/rif-stb-control-256.png" alt="RIF STB Control" width="104" height="104" />

# RIF STB Control

**Aplikasi desktop native untuk Linux & Windows (`.exe`) — kontrol & manajemen 1 sampai 100+ STB Android TV lewat Wi-Fi, Hotspot HP, LAN, maupun lintas kota pakai Tailscale.**

*Developed by **Ruang Rifai***

[![Platform](https://img.shields.io/badge/Platform-Linux_%7C_Windows-0ea5e9?style=for-the-badge&logo=linux&logoColor=white)](#-instalasi-cepat)
[![UI](https://img.shields.io/badge/UI-GTK4_%7C_Qt6_PySide6-2563eb?style=for-the-badge&logo=qt&logoColor=white)](#️-tech-stack--arsitektur)
[![Python](https://img.shields.io/badge/Python-3.10+-10b981?style=for-the-badge&logo=python&logoColor=white)](#️-tech-stack--arsitektur)
[![Tailscale](https://img.shields.io/badge/Remote-Tailscale_P2P-14b8a6?style=for-the-badge&logo=tailscale&logoColor=white)](#-panduan-setup-tailscale-dari-nol-simpel-untuk-pemula--teknisi-10-stb)
[![Release](https://img.shields.io/badge/Release-v8.0.0-f59e0b?style=for-the-badge&logo=github&logoColor=white)](https://github.com/mohnipaki27/rif-stb-control/releases/latest)
[![License](https://img.shields.io/badge/License-MIT-64748b?style=for-the-badge)](LICENSE)

[🪟 Download Windows (.exe)](https://github.com/mohnipaki27/rif-stb-control/releases/latest) •
[🐧 Install Linux](#-instalasi-cepat) •
[📖 Wiki Panduan](https://github.com/mohnipaki27/rif-stb-control/wiki) •
[✨ Fitur](#-fitur-utama) •
[🌐 Setup Tailscale](#-panduan-setup-tailscale-dari-nol-simpel-untuk-pemula--teknisi-10-stb) •
[🔒 Verifikasi Keamanan](#-keamanan--verifikasi-keaslian-file-exe)

</div>

> [!IMPORTANT]
> **🎉 Baru di v8.0.0 — RIF STB Control untuk Windows (`.exe`) & Linux!**
> - Pengguna **Windows 10 / 11 (64-bit)** cukup unduh installer modern **`RIF-STB-Control-v8.0.0-Windows-Setup.exe`** di halaman **[GitHub Releases](https://github.com/mohnipaki27/rif-stb-control/releases/latest)** (sudah termasuk Python, `adb.exe`, `scrcpy.exe`, dan opsi installer resmi **Tailscale Windows** — aman langsung timpa versi lama tanpa pop-up `adb.exe` nyangkut!).
> - Pembaruan besar v8.0.0: **Verifikasi Package ID & Versi APK Cerdas**, **Dialog `Kirim Pesan` Dashboard (Timer Otomatis Hilang + Upload Foto TV)**, **Upload Foto QRIS/Info di Banner Lock & Tagihan**, **Pisahkan STB Pribadi dari Daftar Sewa**, **Ikon Aplikasi Beranimasi**, **File Explorer Pro (Download ke PC + Rename + Folder Baru)**, **Highlight Uptime Detail**, & **Scrcpy Pintar Adaptif**!

---

## 💡 Kenapa Bikin Ini?

Awalnya capek harus bolak-balik buka terminal buat ngetik perintah `adb`, atur encoder `scrcpy` biar nggak layar hitam di chipset Amlogic, dan pasang Tailscale manual satu-satu tiap kali kirim STB ke klien di luar kota.

Jadinya dibikin **RIF STB Control** — aplikasi desktop **native Linux** (bukan Electron yang rakus RAM) supaya satu laptop bisa pegang **1 sampai 100+ STB Android TV** (B860H V1/V2/V5, HG680P, Akari, MXQ, Mi Box, dll.) dengan gampang, rapi, dan tetap ringan di STB.

> [!NOTE]
> **Prinsip On-Demand (0% Background Loop):** Secara default aplikasi **tidak pernah** nge-ping STB diam-diam di latar belakang. STB hanya dihubungi saat aplikasi dibuka, saat kamu klik *Perbarui*, atau saat menjalankan perintah — jadi CPU STB nggak pernah terbebani.

---

## ✨ Fitur Utama

| Kategori | Yang Bisa Dilakukan |
| :--- | :--- |
| 🌐 **Armada Multi-STB (10–100+)** | Simpan banyak STB lengkap dengan nama klien, grup/lokasi, IP Tailscale, IP LAN, dan catatan. Ada **Import 1-Klik dari Tailscale** (`tailscale status`), **Scan LAN** port `5555`, **Cek Semua STB secara paralel**, serta **Backup / Restore JSON**. |
| ⚡ **Aksi Massal (Batch)** | Centang puluhan STB sekaligus lalu kirim **Batch Install / Update APK** (1 file APK langsung ditanam ke semua STB terpilih), **Batch Kirim File**, **Batch Bersihkan RAM**, atau **Batch Reboot**. |
| 🚀 **Setup STB Baru (1-Klik)** | Pasang daemon Tailscale + auto-start Magisk di STB klien langsung dari UI. Binary Tailscale (`arm` / `arm64`) di-cache lokal — jadi setup 20 STB cukup unduh sekali. **0 sentuh partisi `/system` (anti-bootloop).** |
| 🖥️ **Dashboard & Scrcpy Adaptif** | Pantau aplikasi yang sedang tampil di TV, suhu CPU, RAM, storage, dan uptime. Scrcpy otomatis memilih **VP8** di Amlogic Android 9 (anti layar hitam) atau **H.264** di STB modern. Opsi **Audio Scrcpy** otomatis aktif hanya di Android 11+. |
| 📦 **Aplikasi & Silent APK** | Daftar aplikasi terpisah antara **Aplikasi Biasa** vs **Aplikasi Sistem** lengkap dengan versi (`vX.Y.Z`). Bisa buka, stop, bersihkan cache, dan hapus khusus aplikasi pihak ketiga (aplikasi sistem dikunci aman). Install/update APK otomatis tanpa klik di TV lewat root (`pm install -r -d -g`), atau otomatis fallback ke `adb install` untuk STB non-root. |
| 🔒 **Kunci STB & Jadwal (Sewa / Parental)** | **Kunci / Buka Kunci STB** jarak jauh (bekukan app hiburan, tahan reboot, Tailscale & akses admin tetap aktif 100%), **Tanggal Jatuh Tempo Sewa** di Daftar STB, **Timer Hitung Mundur** (15–120+ menit, jalan mandiri di STB walau laptop ditutup), dan **Jadwal Jam Malam Otomatis** (mis. kunci jam `22:00`, buka jam `06:00`). |
| 🎮 **Remote, Terminal & File** | D-Pad TV, volume, media, ketik teks langsung ke kolom pencarian TV, kirim link YouTube/URL ke TV, File Explorer (upload/download/hapus), Log Tailscale & Magisk, serta Terminal interaktif otomatis pakai terminal yang ada (`kitty`, `alacritty`, `konsole`, `gnome-terminal`, `xfce4-terminal`, `xterm`, Windows Terminal/PowerShell). |

---

## ⚡ Instalasi Cepat

### 🪟 Windows 10 / 11 (64-bit) — Langsung Pakai (`.exe`)
Tidak perlu install **Python**, **ADB**, maupun **Scrcpy** — semuanya sudah dibungkus *all-in-one* di dalam installer!

1. Unduh **`RIF-STB-Control-v8.0.0-Windows-Setup.exe`** di halaman **[Releases terbaru](https://github.com/mohnipaki27/rif-stb-control/releases/latest)** *(tersedia juga versi `Windows-Portable.zip` tanpa install)*.
2. Jalankan installer → **Next → Install → Finish** *(jika update dari versi sebelumnya, installer otomatis menutup `adb.exe` latar belakang dan daftar STB kamu tetap aman)*.
3. **Untuk kontrol di 1 Wi-Fi / LAN yang sama:** langsung pakai, **0 alat tambahan**.
4. **Untuk remote STB beda Wi-Fi / beda kota:** di layar Finish installer sudah tersedia centang otomatis **"Pasang Tailscale Windows"** (installer resmi Tailscale sudah ikut dibundel, atau bisa juga diklik kapan saja lewat tombol **Pasang Tailscale** di dalam aplikasi) lalu login ke akun Tailscale kamu agar laptop Windows terhubung ke IP `100.x.x.x` STB.

> [!TIP]
> Tailscale tetap dipasang sebagai layanan VPN Windows terpisah (menggunakan installer resmi `tailscale-setup-latest.exe` yang sudah kami sertakan) karena membutuhkan driver jaringan Windows & login akun milik kamu sendiri.

### 🐧 Linux (1 Baris — Semua Distro)
Cukup clone lalu jalankan `./install.sh`. Script otomatis mendeteksi distro Linux kamu (**Arch / CachyOS / Manjaro**, **Ubuntu / Debian / Mint / Pop!_OS**, **Fedora / Nobara**, **openSUSE**) dan memasang semua dependensi yang belum ada (`GTK 4`, `Libadwaita`, `PyGObject`, `PyCairo`, `ADB`, `Scrcpy`, `Tailscale`, dan terminal).

```bash
git clone https://github.com/mohnipaki27/rif-stb-control.git
cd rif-stb-control
chmod +x install.sh
./install.sh
```

Setelah selesai, buka **RIF STB Control** dari menu aplikasi Linux kamu, atau ketik di terminal:

```bash
rif-stb-control
```

<details>
<summary><b>📦 Pengguna Arch Linux / CachyOS (via PKGBUILD)</b></summary>

```bash
cd packaging/arch
makepkg -si
```

</details>

<details>
<summary><b>🪟 Alternatif: Menjalankan Versi Linux di Windows via WSL2 + WSLg (Opsional)</b></summary>

Versi native Windows `.exe` sudah tersedia di atas, tapi kalau kamu tetap ingin menjalankan versi Linux di **Windows 11 / 10 (WSLg)** lewat **WSL2 Ubuntu**:

1. Buka terminal **WSL2 Ubuntu**, lalu install seperti biasa:
   ```bash
   git clone https://github.com/mohnipaki27/rif-stb-control.git
   cd rif-stb-control
   ./install.sh
   ```
2. Jalankan `rif-stb-control` — jendela GUI (termasuk Scrcpy) otomatis tampil langsung di desktop Windows via WSLg.
3. **Tips Jaringan WSL2:**
   - Jika sudah memasang **Tailscale di Windows**, kamu tidak perlu login Tailscale lagi di dalam WSL2 — cukup klik **Tambah STB** dan masukkan IP Tailscale (`100.x.x.x`) atau IP lokal STB (`192.168.1.x`).
   - Agar tombol **Scan LAN / Wi-Fi** juga bekerja otomatis di Windows 11, tambahkan baris berikut ke `C:\Users\<NamaUser>\.wslconfig` lalu jalankan `wsl --shutdown`:
     ```ini
     [wsl2]
     networkingMode=mirrored
     ```

</details>

<details>
<summary><b>🗑️ Cara Uninstall</b></summary>

```bash
./uninstall.sh
```
*(Installer akan menanyakan apakah daftar STB kamu di `~/.config/rif-stb-control` mau dipertahankan atau ikut dihapus).*

</details>

---

## 🧭 Alur Instalasi & Setup

```mermaid
flowchart LR
    A["1. Install RIF STB Control<br/>Windows .exe / Linux ./install.sh"] --> B["2. Buka RIF STB Control<br/>Halaman Daftar STB"]
    B --> C{"Pakai di mana?"}
    C -- "1 Jaringan (Wi-Fi / Hotspot / LAN)" --> D["Klik Scan LAN / Wi-Fi<br/>Langsung kontrol STB"]
    C -- "Lintas Kota / Klien" --> E["Install & Login Tailscale<br/>lalu Setup STB 1-Klik"]
    E --> F["STB Otomatis Masuk Fleet<br/>Siap Remote Dari Mana Saja"]
```

---

## 🌐 Panduan Setup Tailscale dari Nol (Simpel untuk Pemula & Teknisi 10+ STB)

Kalau kamu mau kontrol STB dari **beda Wi-Fi / beda kota** (misal STB di rumah orang tua atau di rumah 20 klien), pakai **Tailscale** (gratis sampai 100 perangkat!). Ikuti 4 langkah mudah ini:

### Langkah 1 — Pasang & Login Tailscale di Laptop / PC (Cukup Sekali)
1. Buka **[tailscale.com](https://tailscale.com)** lalu daftar gratis (bisa langsung login pakai akun **Google / GitHub**).
2. Hubungkan komputer kamu ke akun Tailscale tersebut:
   - **Di Windows:** Unduh & install **[Tailscale for Windows](https://tailscale.com/download/windows)**, buka dari tray pojok kanan bawah, lalu klik **Log in**.
   - **Di Linux:** Tailscale sudah otomatis dipasang oleh `./install.sh`, tinggal jalankan:
     ```bash
     sudo tailscale up
     ```
     Lalu buka link login yang muncul di terminal dan klik **Connect**.

### Langkah 2 — Buat Kunci Otomatis (*Reusable Auth Key*) di Web Admin Console
> [!WARNING]
> **Jangan bingung dengan Aplikasi Tailscale Desktop di Windows!**
> Aplikasi Tailscale di Windows hanya menampilkan menu *Devices* & *Settings* (fungsinya cuma menyambungkan PC). Pembuatan **`tag:stb`** dan **Auth Key** dilakukan di **browser** lewat **Tailscale Web Admin Console** (bisa dibuka 1 klik lewat tombol di menu *Setup STB Baru* dalam aplikasi RIF STB Control).

1. Buka **[Tailscale Web Admin Console → Access controls → JSON editor](https://login.tailscale.com/admin/acls/file)** *(di tampilan Tailscale terbaru, menu `Access controls` sudah dipecah — pilih sub-menu **`JSON editor`**)*.
2. Tambahkan blok `tagOwners` berikut di dalam kurung `{ ... }` lalu klik **Save**:
   ```json
   "tagOwners": {
     "tag:stb": ["autogroup:admin"]
   },
   ```
   *(Selama kamu tidak menghapus aturan ACL bawaan Tailscale, PC Windows/Linux langsung bisa mengakses STB ber-`tag:stb` tanpa perlu menambah aturan izin baru.)*
3. Buka menu **[Settings → Keys](https://login.tailscale.com/admin/settings/keys)** → klik **Generate auth key...**:
   - Centang **Reusable** *(supaya 1 kunci bisa dipakai untuk mendaftarkan banyak STB)*
   - Centang **Tags** → pilih **`tag:stb`**
   - Klik **Generate key** lalu salin kunci yang muncul (`tskey-auth-...`).
   *(Simpan kunci ini untuk diri sendiri, jangan dibagikan ke publik!)*

> [!TIP]
> **Masa berlaku Auth Key (maks. 90 hari) ≠ STB ikut mati!**
> Batas 90 hari itu **hanya masa berlaku kunci untuk mendaftarkan STB baru**. Semua STB yang sudah selesai didaftarkan dengan `tag:stb` akan tetap **aktif permanen (`Key expiry: Never`)** dan tidak perlu daftar ulang.

### Langkah 3 — Pasang Tailscale di STB Klien (1 Klik di Aplikasi!)
1. Sambungkan laptop kamu dan STB ke **jaringan lokal yang sama** — bebas pakai **Wi-Fi yang sama**, **Hotspot HP teknisi**, atau kabel LAN.
   - Pastikan **ADB TCP port 5555** aktif di STB.
   - Fitur **1-Klik Tailscale Auto-Start saat Boot** memerlukan STB yang sudah ter-root **Magisk** (seperti RRDroid, ATV Mod, Box Project). **Punya STB non-root?** Cukup install aplikasi Tailscale Android biasa di STB tersebut lalu tambahkan IP `100.x.x.x`-nya di menu **Daftar STB**.
2. Buka **RIF STB Control** → masuk menu **Setup STB Baru (1-Klik)** → klik **Scan LAN** → pilih STB → klik **Cek Kesiapan STB**.
3. Isi:
   - **Nama di Daftar Aplikasi:** mis. `Pak Budi - Pati`
   - **Grup / Lokasi:** mis. `Klien Pati`
   - **Hostname Tailscale:** mis. `stb-pak-budi`
   - **Tailscale Tag:** `tag:stb`
   - **Auth Key:** tempel `tskey-auth-...` tadi
4. Klik **Pasang Tailscale di STB (1-Klik)**. Tunggu ~15 detik sampai muncul IP `100.x.x.x` — STB otomatis tersimpan ke **Daftar STB**!

### Langkah 4 — Cabut & Kirim ke Klien!
Sekarang STB bisa dicabut dan dipasang di rumah klien di kota mana pun. Begitu klien menyalakan STB & konek ke Wi-Fi/internet mereka, Tailscale otomatis nyala saat boot dan STB langsung **Online** di **RIF STB Control** kamu!

> [!IMPORTANT]
> **Privasi & Keamanan:** Auth Key yang kamu tempel di Wizard hanya dipakai sekali di memori (RAM) saat login awal. Kunci **tidak pernah** disimpan ke file config, tidak ditulis ke script boot STB, dan tidak pernah muncul di log.

---

## 🔒 Keamanan & Verifikasi Keaslian File `.exe`

Semua rilis Windows (`.exe` dan `.zip`) di repo ini dibangun **100% otomatis dari source code terbuka** oleh server **GitHub Actions** (bukan di-compile manual di komputer pribadi) dan dilengkapi:
- **GitHub Build Provenance Attestation** (bukti kriptografi resmi dari GitHub bahwa file berasal langsung dari commit di repo ini).
- **`SHA256SUMS.txt`** pada setiap rilis untuk verifikasi integritas file.

Cara cek hash di PowerShell Windows sebelum menjalankan installer:
```powershell
Get-FileHash RIF-STB-Control-v8.0.0-Windows-Setup.exe -Algorithm SHA256
```
Cocokkan hasilnya dengan isi file `SHA256SUMS.txt` di halaman Release.

> [!NOTE]
> **Tentang Pop-up Windows SmartScreen:** Karena proyek ini *open-source* gratis dan belum memakai sertifikat Code Signing komersial berbayar, Windows SmartScreen mungkin menampilkan *"Windows protected your PC"* pada rilis baru. Cukup klik **More info → Run anyway** (atau kamu selalu bisa mem-build `.exe`-nya sendiri dari source code ini dengan menjalankan `.\packaging\windows\build_windows.ps1`).

---

## 🛠️ Catatan Lapangan & Troubleshooting

- **Layar Scrcpy / Screenshot hitam saat nonton YouTube / MeeTube / IPTV di STB Amlogic (B860H / HG680P):**
  Normal di Android 9 Amlogic karena video diputar langsung lewat hardware overlay `/dev/amvideo`. Klik tombol **Ke Home TV** di Dashboard untuk memunculkan menu/UI STB di Scrcpy.
- **Kenapa Audio Scrcpy tidak jalan di STB Android 9 / 10?**
  Fitur audio forwarding native di Scrcpy memang butuh **Android 11 (SDK 30) ke atas**. RIF STB Control mendeteksi versi Android otomatis dan menonaktifkan audio pada Android ≤ 10 supaya Scrcpy tetap lancar.
- **STB belum di-root, apakah tetap bisa dipakai?**
  Bisa! Untuk koneksi LAN (atau STB yang pakai aplikasi Tailscale Android biasa), fitur Dashboard, Scrcpy, Remote TV, File Explorer, dan Install APK tetap berjalan dengan fallback non-root. Root Magisk hanya dibutuhkan untuk *silent install via `pm`* dan *daemon Tailscale auto-start latar belakang*.
- **Mau kontribusi / PR ke repo ini?**
  Selalu jalankan audit privasi sebelum push untuk memastikan tidak ada IP atau kunci pribadi ikut masuk:
  ```bash
  ./scripts/audit_privacy.sh
  ```

---

## 🏗️ Tech Stack & Arsitektur

Folder `core/` sengaja dipisah bersih dari UI Linux supaya kode intinya bisa dipakai ulang saat porting ke Windows nanti.

| Bagian | Stack | Lokasi |
| :--- | :--- | :--- |
| **Core Engine (OS-Agnostic)** | Python 3 (ADB, Fleet, Provisioner, Config) | [`rif_stb_control/core/`](rif_stb_control/core/) |
| **Linux Desktop UI** | GTK 4 + Libadwaita + PyCairo + GTK4 CSS | [`rif_stb_control/ui/`](rif_stb_control/ui/) |
| **Windows Desktop UI** | Qt 6 (PySide6) + QPainter 60 FPS + QSS | [`rif_stb_control/ui_qt/`](rif_stb_control/ui_qt/) |
| **Interactive Shell** | Bash + PowerShell + Android `mksh` PTY | [`rif_stb_control/scripts/`](rif_stb_control/scripts/) |
| **Installer & Packaging** | Universal Linux Installer, Arch `PKGBUILD`, Inno Setup `.exe` | [`install.sh`](install.sh), [`packaging/`](packaging/) |

### 🗺️ Changelog & Roadmap
- [x] **v7.1.0 — Deteksi Sleep/Lockscreen, Fix Scrcpy 1500K, Live Refresh 20 Detik, Power Off & Auto-Updater 1-Klik (Terbaru):**
  - Fix bug bitrate Scrcpy (`1.5M` → `1500K`) + otomatis bangun saat Sleep; deteksi status layar TV (`Layar Nyala` / `Sleep Lampu Merah` / `Lockscreen`); smart Live Refresh 20 detik (jeda otomatis 0% ping saat jendela tidak fokus); tombol **Matikan STB (Power Off Total)** + konfirmasi semua aksi krusial; serta menu khusus **Cek Pembaruan** dengan **Auto-Updater 1-Klik** (Windows & Linux).
- [x] **v7.0.0 — Tagihan & Sewa STB, Banner Jatuh Tempo TV, Redesign Kunci/Jadwal & Fitur Lengkap Teknisi:**
  - Menu baru **Tagihan & Sewa STB** (4 kartu KPI, badge telat di sidebar, 1-klik Lunas +30h & buka kunci otomatis, pengingat H-3, proteksi konfirmasi ketat per STB).
  - **Mode Kunci Banner Jatuh Tempo (Layar TV Hidup)** menampilkan info pembayaran & kontak admin di TV, plus **Redesign total Kunci & Jadwal** (Timeline 24 jam, Timer monospace, Selective App Lock / Whitelist).
  - **Kirim Pengumuman ke TV**, **Shortcut Keyboard PC di Remote TV**, **Batch Multi-APK Bundel**, **Backup/Restore Data App**, **Private DNS AdGuard (Blokir Iklan)**, **Ping Test**, **HDMI/DPI**, **Auto-Start Boot App**, **Logcat Error**, dan **Cek Update Otomatis**.
- [x] **v6.8.1 — Audit Kode Menyeluruh & Perbaikan Stabilitas:**
  - Perbaikan `pkill -f` self-kill & `nohup` hang di Setup Tailscale 1-Klik, Timer, dan Jadwal Malam; update Windows mulus otomatis tutup `adb.exe`; perbaikan tombol `Pasang Tailscale` di Windows `.exe`; escaping karakter khusus di Ketik Teks/URL YouTube; serta penyimpanan atomik `devices.json` anti-korup.
- [x] **v6.8 — Fix Stuck 55% Tailscale, Ikon Asli Aplikasi & Scrcpy App Mandiri:**
  - Perbaikan bug `Permission denied` (stuck 55%) saat mengirim `tailscaled` ke STB B860H V2 / V2.1.
  - Ikon asli PNG/WebP aplikasi otomatis tampil di Daftar Aplikasi (cached lokal) + tombol **Buka di TV** dan **Scrcpy** (Virtual Display mandiri di Android 10+ tanpa mengganggu TV).
- [x] **v6.7 — Include Installer Tailscale, Animasi Loading Modern, Akselerasi GPU & Redesign Now-Playing:**
  - Installer Windows `.exe` kini menyertakan installer resmi **Tailscale Windows** (ditawarkan otomatis jika belum terpasang + tombol 1-klik di aplikasi).
  - Animasi loading orbital + shimmer bar di seluruh menu pemuat data, indikator hijau/merah modern di dropdown STB, akselerasi GPU hardware (NGL / Direct3D 11), serta redesign kartu **"Aktif di Layar TV"** & 3 tombol Action Dock.
- [x] **v6.6 — Scrcpy Sat-Set Low-Latency Tuning & 1-Klik Shortcut Web Tailscale:**
  - Profil Scrcpy baru **Sat-Set / Ringan** (default) & **Ultra Cepat** (`480p / 1M / 20fps`) dengan buffer `0ms`, `--no-mipmaps`, dan keyframe cepat agar remote STB jauh lebih responsif dan tidak memberatkan CPU STB.
  - Panel **Langkah 0** di Wizard Setup STB berisi tombol 1-klik **Buka Web JSON Editor**, **Salin JSON `tag:stb`**, dan **Buka Web Buat Auth Key** lengkap dengan panduan antarmuka Tailscale terbaru.
- [x] **v6.5 — Kartu Info Akun Tailscale Live di Sidebar:**
  - Panel khusus **Tailscale VPN** di sidebar menampilkan nama akun, email/login Tailscale, IP PC ini (`100.x.x.x`), hostname perangkat, jumlah peer online di Tailnet, region relay DERP, versi Tailscale, dan tombol refresh cepat (0% beban ke STB).
- [x] **v6.4 — Live Offline Guard, Sidebar Status & Switcher Indicators:**
  - **Dashboard Offline Highlight & Proteksi Tombol:** Banner peringatan merah + highlight Hero saat STB mati/offline, sekaligus menonaktifkan tombol kontrol Dashboard otomatis agar tidak salah klik.
  - **Indikator Live Sidebar (`Siap` / `Offline`):** Bagian menu **Kontrol STB Aktif** (`Dashboard` – `File & Sistem`) menampilkan dot hijau + badge **`Siap`** saat terhubung atau dot merah + badge **`Offline`** saat STB mati.
  - **Status Online/Offline di Dropdown Switcher:** Pilihan STB pada dropdown **STB Aktif Saat Ini** langsung memperlihatkan status koneksi setiap STB (`Online` / `Offline` / `Belum dicek`).
- [x] **v6.3 — Searchable Switcher, Quick Rename & Backup/Restore JSON:**
  - **Searchable STB Switcher** di sidebar (cari STB cepat di antara puluhan/ratusan perangkat).
  - **Rename STB 1-Klik** langsung dari sidebar, Dashboard, dan Daftar STB.
  - Tombol **Export JSON** & **Import JSON** di Daftar STB dan Pengaturan untuk backup/restore saat install ulang atau ganti PC (tanpa kunci rahasia).
- [x] **v6.2 — RIF STB Control + Kunci & Jadwal:**
  - Rebrand resmi menjadi **RIF STB Control** (*Developed by Ruang Rifai*).
  - Menu baru **Kunci & Jadwal**: Kunci/Buka Kunci aplikasi hiburan jarak jauh (tahan reboot, 0% hilang data, Tailscale tetap aktif), **Batch Kunci/Buka Kunci**, **Tanggal Jatuh Tempo Sewa**, **Timer Hitung Mundur mandiri di STB**, dan **Jadwal Jam Malam Otomatis** (mis. `22:00` → `06:00`).
- [x] **v6.0 — Windows Native Edition (`.exe`):** UI Qt 6 (PySide6) + bundle Python, `adb.exe`, & `scrcpy.exe` + Modern Inno Setup Installer + `SHA256SUMS.txt` & GitHub Build Provenance Attestation.
- [x] **v5.0 — Linux Native Edition:** Multi-STB Fleet (10–100+ STB), Batch Install APK, 1-Klik Tailscale & Magisk Wizard, Universal Linux Installer.

---

## 📄 Lisensi

Dirilis di bawah lisensi **[MIT](LICENSE)** — bebas dipakai, dimodifikasi, dan dibagikan kembali.

<div align="center">
<sub>Built with care for the STB & Linux community • <b>Developed by Ruang Rifai</b></sub>
</div>
