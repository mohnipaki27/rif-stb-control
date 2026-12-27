<div align="center">

<img src="assets/rr-stb-control-256.png" alt="RR STB Control" width="104" height="104" />

# RR STB Control

**Aplikasi desktop Linux native untuk kontrol & manajemen banyak STB Android TV — lewat Wi-Fi, Hotspot HP, kabel LAN, maupun lintas kota pakai Tailscale.**

*Developed by **Ruang Rifai***

[![Platform](https://img.shields.io/badge/Platform-Linux-0ea5e9?style=for-the-badge&logo=linux&logoColor=white)](#-instalasi-cepat)
[![UI](https://img.shields.io/badge/UI-GTK4_%2B_Libadwaita-2563eb?style=for-the-badge&logo=gnome&logoColor=white)](#️-tech-stack--arsitektur)
[![Python](https://img.shields.io/badge/Python-3.10+-10b981?style=for-the-badge&logo=python&logoColor=white)](#️-tech-stack--arsitektur)
[![Tailscale](https://img.shields.io/badge/Remote-Tailscale_P2P-14b8a6?style=for-the-badge&logo=tailscale&logoColor=white)](#-setup-teknisi-10-stb-lintas-kota)
[![License](https://img.shields.io/badge/License-MIT-64748b?style=for-the-badge)](LICENSE)

[⚡ Instalasi](#-instalasi-cepat) •
[✨ Fitur](#-fitur-utama) •
[🧭 Alur Kerja](#-alur-instalasi--setup) •
[🌐 Setup Teknisi](#-setup-teknisi-10-stb-lintas-kota) •
[🛠️ Troubleshooting](#️-catatan-lapangan--troubleshooting)

</div>

---

## 💡 Kenapa Bikin Ini?

Awalnya capek harus bolak-balik buka terminal buat ngetik perintah `adb`, atur encoder `scrcpy` biar nggak layar hitam di chipset Amlogic, dan pasang Tailscale manual satu-satu tiap kali kirim STB ke klien di luar kota.

Jadinya dibikin **RR STB Control** — aplikasi desktop **native Linux** (bukan Electron yang rakus RAM) supaya satu laptop bisa pegang **1 sampai 100+ STB Android TV** (B860H V1/V2/V5, HG680P, Akari, MXQ, Mi Box, dll.) dengan gampang, rapi, dan tetap ringan di STB.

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
| 🎮 **Remote, Terminal & File** | D-Pad TV, volume, media, ketik teks langsung ke kolom pencarian TV, kirim link YouTube/URL ke TV, File Explorer (upload/download/hapus), Log Tailscale & Magisk, serta Terminal interaktif otomatis pakai terminal yang ada (`kitty`, `alacritty`, `konsole`, `gnome-terminal`, `xfce4-terminal`, `xterm`). |

---

## ⚡ Instalasi Cepat

Cukup clone lalu jalankan `./install.sh`. Script otomatis mendeteksi distro Linux kamu (**Arch / CachyOS / Manjaro**, **Ubuntu / Debian / Mint / Pop!_OS**, **Fedora / Nobara**, **openSUSE**) dan memasang semua dependensi yang belum ada (`GTK 4`, `Libadwaita`, `PyGObject`, `PyCairo`, `ADB`, `Scrcpy`, `Tailscale`, dan terminal).

```bash
git clone https://github.com/mohnipaki27/rr-stb-control.git
cd rr-stb-control
chmod +x install.sh
./install.sh
```

Setelah selesai, buka **RR STB Control** dari menu aplikasi Linux kamu, atau ketik di terminal:

```bash
rr-stb-control
```

<details>
<summary><b>📦 Pengguna Arch Linux / CachyOS (via PKGBUILD)</b></summary>

```bash
cd packaging/arch
makepkg -si
```

</details>

<details>
<summary><b>🪟 Pengguna Windows 11 / Windows 10 (via WSL2 + WSLg)</b></summary>

Sambil menunggu versi native Windows `.exe` (v6.0), pengguna **Windows 11** (atau Windows 10 terbaru dengan **WSLg**) sudah bisa langsung menjalankan RR STB Control lewat **WSL2 Ubuntu**:

1. Buka terminal **WSL2 Ubuntu**, lalu install seperti biasa:
   ```bash
   git clone https://github.com/mohnipaki27/rr-stb-control.git
   cd rr-stb-control
   ./install.sh
   ```
2. Jalankan `rr-stb-control` — jendela GUI (termasuk Scrcpy) otomatis tampil langsung di desktop Windows via WSLg.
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
*(Installer akan menanyakan apakah daftar STB kamu di `~/.config/rr-stb-control` mau dipertahankan atau ikut dihapus).*

</details>

---

## 🧭 Alur Instalasi & Setup

```mermaid
flowchart LR
    A["1. ./install.sh<br/>Auto-install dependensi"] --> B["2. Buka RR STB Control<br/>Halaman Daftar STB"]
    B --> C{"Pakai di mana?"}
    C -- "1 Jaringan (Wi-Fi / Hotspot / LAN)" --> D["Klik Scan LAN<br/>Langsung kontrol STB"]
    C -- "Lintas Kota / Klien" --> E["Setup STB Baru 1-Klik<br/>Pasang Tailscale + Boot Magisk"]
    E --> F["STB Otomatis Masuk Fleet<br/>Siap Remote Dari Mana Saja"]
```

---

## 🌐 Setup Teknisi (10+ STB Lintas Kota)

Kalau kamu teknisi atau punya banyak STB di lokasi berbeda, ikuti alur singkat ini:

### 1. Login Tailscale di Laptop
Setelah `./install.sh` selesai, hubungkan laptop kamu ke akun Tailscale:
```bash
sudo tailscale up
```

### 2. Bikin Auth Key Permanen (Supaya Nggak Perlu Matikan Expiry Satu-Satu!)

> [!TIP]
> Di Tailscale, perangkat yang didaftarkan memakai **Tag** (misal `tag:stb`) otomatis **tidak punya batas kadaluarsa kunci (Key Expiry mati permanen)**. Kamu nggak perlu klik *Disable key expiry* manual buat 20 STB klien.

1. Masuk ke **Tailscale Admin Console** → **Access Controls (ACL)**, tambahkan `tagOwners`:
   ```json
   "tagOwners": {
     "tag:stb": ["autogroup:admin"]
   }
   ```
2. Masuk ke **Settings → Keys → Generate auth key**:
   - Centang **Reusable**
   - Centang **Tags** → pilih `tag:stb`
3. Simpan Auth Key (`tskey-auth-...`) di tempat aman milikmu sendiri.

### 3. Provisioning STB Klien (1 Klik per STB — Tanpa Wajib Kabel LAN!)
1. Sambungkan laptop teknisi dan STB klien ke **jaringan lokal yang sama** — bebas pakai **Wi-Fi yang sama**, **Hotspot HP teknisi**, ataupun kabel LAN ke router yang sama.
   - Pastikan **ADB TCP port 5555** aktif di STB.
   - Fitur **1-Klik Tailscale Auto-Start saat Boot** memerlukan STB yang sudah memiliki **Root Magisk** (firmware komunitas seperti RRDroid / ATV Mod / Box Project umumnya sudah pre-rooted Magisk & ADB aktif). Untuk STB non-root, kontrol lokal & aplikasi tetap bisa digunakan.
2. Buka menu **Setup STB Baru (1-Klik)** → klik **Scan LAN** → klik **Cek Kesiapan STB**.
3. Isi **Nama Klien**, **Grup**, **Hostname** (mis. `stb-pak-budi`), isi Tag `tag:stb`, lalu tempel **Auth Key**.
4. Klik **Pasang Tailscale di STB (1-Klik)**. Tunggu ~15 detik sampai IP `100.x.x.x` muncul dan otomatis masuk ke **Daftar STB**.
5. Cabut STB, pasang di rumah klien — begitu dapat internet, langsung online dan siap dikontrol!

> [!IMPORTANT]
> **Privasi & Keamanan:** Auth Key yang kamu masukkan di Wizard hanya dipakai sekali di memori (RAM) saat login awal. Kunci **tidak pernah** disimpan ke file config, tidak ditulis ke script boot STB, dan tidak pernah muncul di log.

---

## 🛠️ Catatan Lapangan & Troubleshooting

- **Layar Scrcpy / Screenshot hitam saat nonton YouTube / MeeTube / IPTV di STB Amlogic (B860H / HG680P):**
  Normal di Android 9 Amlogic karena video diputar langsung lewat hardware overlay `/dev/amvideo`. Klik tombol **Ke Home TV** di Dashboard untuk memunculkan menu/UI STB di Scrcpy.
- **Kenapa Audio Scrcpy tidak jalan di STB Android 9 / 10?**
  Fitur audio forwarding native di Scrcpy memang butuh **Android 11 (SDK 30) ke atas**. RR STB Control mendeteksi versi Android otomatis dan menonaktifkan audio pada Android ≤ 10 supaya Scrcpy tetap lancar.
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
| **Core Engine (OS-Agnostic)** | Python 3 (ADB, Fleet, Provisioner, Config) | [`rr_stb_control/core/`](rr_stb_control/core/) |
| **Linux Desktop UI** | GTK 4 + Libadwaita + PyCairo + GTK4 CSS | [`rr_stb_control/ui/`](rr_stb_control/ui/) |
| **Interactive Shell** | Bash + Android `mksh` PTY | [`rr_stb_control/scripts/stb-shell.sh`](rr_stb_control/scripts/stb-shell.sh) |
| **Installer & Packaging** | Universal Bash Installer + Arch `PKGBUILD` | [`install.sh`](install.sh), [`packaging/arch/PKGBUILD`](packaging/arch/PKGBUILD) |

### 🗺️ Roadmap
- [x] **v5.0 — Linux Native Edition:** Multi-STB Fleet, Batch Install APK, 1-Klik Tailscale & Magisk Wizard, Universal Linux Installer.
- [ ] **v6.0 — Windows Edition (`.exe`):** Porting UI Windows menggunakan `core/` yang sama + bundle `adb.exe` & `scrcpy.exe`.

---

## 📄 Lisensi

Dirilis di bawah lisensi **[MIT](LICENSE)** — bebas dipakai, dimodifikasi, dan dibagikan kembali.

<div align="center">
<sub>Built with care for the STB & Linux community • <b>Developed by Ruang Rifai</b></sub>
</div>
