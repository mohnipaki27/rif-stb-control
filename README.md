# RR STB Control

**Universal Multi-STB Android TV Fleet & Remote Control Center untuk Linux**
*Developed by Ruang Rifai*

Aplikasi desktop native Linux (**Python 3 + GTK 4 + Libadwaita + PyCairo**) untuk mengelola dan me-remote **1 hingga 100+ STB Android TV** (B860H V1/V2/V5, HG680P, Akari, MXQ, Mi Box, dll.) baik melalui **LAN lokal** maupun **lintas jaringan / antar kota via Tailscale**.

Dirancang khusus untuk **pengguna rumahan maupun teknisi STB** dengan prinsip:
- **0% Background Loop** — default *On-Demand*, STB tidak pernah di-ping terus-menerus di latar belakang sehingga CPU STB tetap dingin.
- **1-Klik Setup Tailscale di STB** — tanpa menyentuh partisi `/system` (**anti-bootloop**).
- **Siap Kelola 10–100+ STB Klien** — cek status paralel, import 1-klik dari Tailscale, scan LAN, dan **Batch Install APK ke banyak STB sekaligus**.

---

## Fitur Utama

### 1. Armada Multi-STB (Fleet Overview)
- Kelola puluhan STB dengan **Nama Klien**, **Grup / Lokasi**, **IP Tailscale**, **IP LAN**, dan **Catatan**.
- **Import 1-Klik dari Tailscale** (`tailscale status --json`) — langsung tambahkan seluruh STB di akun Tailscale kamu.
- **Scan Jaringan LAN** — pindai otomatis semua STB di subnet lokal dengan port ADB `5555` aktif.
- **Cek Semua STB Paralel** — pantau Online/Offline, Ping, dan aplikasi yang sedang dibuka di TV secara serentak.
- **Aksi Massal (Batch Actions)** — centang 10+ STB lalu jalankan:
  - **Batch Install / Update APK** (1 file APK langsung ditanam ke semua STB terpilih)
  - **Batch Kirim File**
  - **Batch Bersihkan RAM**
  - **Batch Reboot**
- **Backup & Restore Daftar STB (JSON)** tanpa menyertakan kunci rahasia.

### 2. Setup STB Baru — 1-Klik Tailscale & Magisk Wizard
Sebelum mengirim STB ke rumah klien di luar kota:
1. Sambungkan STB di Wi-Fi/LAN lokal yang sama dengan laptop teknisi.
2. Buka menu **Setup STB Baru (1-Klik)** → klik **Scan LAN** → klik **Cek Kesiapan STB**.
3. Isi Nama Klien, Hostname Tailscale, (opsional) Tag `tag:stb`, dan tempel **Tailscale Reusable Auth Key** kamu.
4. Klik **Pasang Tailscale di STB (1-Klik)**. Aplikasi otomatis:
   - Mendeteksi arsitektur CPU (`armeabi-v7a` / `arm64-v8a`) & mengunduh binary statis resmi Tailscale **cukup 1 kali saja** (di-cache di `~/.cache/rr-stb-control/` agar STB ke-2 sampai ke-50 selesai dalam hitungan detik).
   - Memperbaiki helper `/data/adb/magisk/` bila diperlukan dan memasang script auto-start di `/data/adb/service.d/tailscale.sh` (**0 sentuh `/system`**, 100% aman dari bootloop).
   - Menjaga port ADB TCP `5555` tetap aktif setelah reboot.
   - Mendaftarkan STB ke Tailscale dan langsung memasukkannya ke Daftar STB aplikasi.

> **Keamanan Auth Key:** Tailscale Auth Key hanya digunakan sekali di memori (RAM) saat login awal. Kunci **tidak pernah disimpan ke file config, script boot STB, maupun log**.

### 3. Kontrol STB Lengkap & Adaptif (Android 7 – Android 14+)
- **Dashboard Modern 60 FPS:** Hero animasi gelombang sinyal, indikator equalizer live aplikasi yang sedang terbuka di TV, serta 3 *Studio Gauge* (Suhu CPU, Memori RAM, Storage `/data`).
- **Scrcpy Adaptif:**
  - Otomatis memilih **VP8 Google** pada STB Amlogic Android 9 (anti layar hitam) dan **H.264** pada STB modern.
  - Opsi **Teruskan Audio TV** otomatis aktif hanya pada STB **Android 11+ (SDK ≥ 30)** dan otomatis nonaktif di Android 9/10.
- **Terminal STB Interaktif:** Mendukung otomatis emulator terminal yang terpasang (`kitty`, `alacritty`, `konsole`, `gnome-terminal`, `xfce4-terminal`, `xterm`) dengan auto-root Magisk (`su`) atau fallback user shell.
- **Aplikasi Terinstall:** Pisahkan **Aplikasi Biasa** vs **Aplikasi Sistem**, tampilkan versi (`vX.Y.Z`), Buka, Paksa Berhenti, Hapus Cache, dan **Hapus Aplikasi** khusus pihak ketiga dengan dialog konfirmasi (aplikasi sistem dilindungi).
- **Silent Install & Update APK:** Otomatis menanam/memperbarui `.apk` via root (`pm install -r -d -g`) tanpa klik di TV, atau otomatis fallback ke `adb install -r -g` pada STB non-root.
- **Remote TV, Ketik Teks, Buka Link URL, File Explorer, Log Tailscale & Magisk.**

---

## Instalasi 1-Klik (Semua Distro Linux)

Script `./install.sh` otomatis mendeteksi distro Linux kamu (**Arch / CachyOS / Manjaro**, **Ubuntu / Debian / Mint / Pop!_OS**, **Fedora / Nobara**, **openSUSE**) dan mengunduh seluruh dependensi (`GTK 4`, `Libadwaita`, `PyGObject`, `PyCairo`, `ADB`, `Scrcpy`, `Tailscale`, dan terminal) sampai langsung siap pakai.

```bash
git clone https://github.com/mohnipaki27/rr-stb-control.git
cd rr-stb-control
chmod +x install.sh
./install.sh
```

Setelah selesai, buka **RR STB Control** dari menu aplikasi Linux kamu, atau jalankan:
```bash
rr-stb-control
```

Untuk pengguna **Arch Linux / CachyOS**, tersedia juga [packaging/arch/PKGBUILD](packaging/arch/PKGBUILD):
```bash
cd packaging/arch && makepkg -si
```

Untuk menghapus aplikasi:
```bash
./uninstall.sh
```

---

## Panduan Setup untuk Teknisi STB (Lintas Jaringan)

### Langkah 1 — Persiapan di Laptop Teknisi
1. Jalankan `./install.sh` (Tailscale otomatis terpasang).
2. Login akun Tailscale di laptop kamu:
   ```bash
   sudo tailscale up
   ```

### Langkah 2 — Buat Reusable Auth Key Permanen (Pro Tip untuk 10+ STB!)
Agar kamu tidak perlu klik *"Disable key expiry"* satu-persatu untuk puluhan STB klien:
1. Buka **Tailscale Admin Console** → **Access Controls (ACL)**, tambahkan tag owner:
   ```json
   "tagOwners": {
     "tag:stb": ["autogroup:admin"]
   }
   ```
2. Buka **Settings → Keys → Generate auth key**:
   - Centang **Reusable**
   - Centang **Tags** → pilih `tag:stb` *(perangkat ber-tag otomatis bebas key expiry permanen!)*
3. Salin Auth Key (`tskey-auth-...`) tersebut — simpan di password manager pribadi, **jangan pernah dibagikan ke publik**.

### Langkah 3 — Persiapan di STB
- Pastikan **USB Debugging / ADB over TCP (port 5555)** aktif di STB (pada firmware custom seperti RRDroid / Android TV modded biasanya sudah aktif otomatis).
- Untuk fitur **1-Klik Tailscale Auto-Start saat Boot**, STB harus sudah ter-root **Magisk**.
- Untuk penggunaan di jaringan lokal (LAN/Wi-Fi yang sama) **tanpa Tailscale**, STB non-root pun tetap langsung bisa dikontrol!

---

## Troubleshooting

- **Layar Scrcpy / Screenshot hitam saat memutar YouTube / MeeTube / IPTV di STB Amlogic (B860H / HG680P):**
  Ini adalah perilaku *hardware video overlay* Amlogic (`/dev/amvideo`) di Android 9. Klik tombol **Ke Home TV** pada Dashboard untuk menampilkan antarmuka menu STB di Scrcpy.
- **Audio Scrcpy tidak muncul:**
  Fitur audio forwarding Scrcpy secara native membutuhkan **Android 11 atau lebih baru**. Pada STB Android 9/10, RR STB Control otomatis menonaktifkan audio agar sesi Scrcpy tetap lancar.
- **Sebelum Push / Kontribusi ke GitHub:**
  Jalankan audit privasi otomatis untuk memastikan tidak ada kunci/IP pribadi terbawa:
  ```bash
  ./scripts/audit_privacy.sh
  ```

---

## Tech Stack & Roadmap
- **Core (`rr_stb_control/core/`):** Python 3 murni (*OS-agnostic* — disiapkan agar siap di-porting ke Windows).
- **Linux UI (`rr_stb_control/ui/`):** GTK 4 + Libadwaita + PyCairo + GTK4 CSS.
- **Fase Berikutnya:** Porting versi **Windows (`.exe` Installer)** menggunakan engine `core/` yang sama.

---

## Lisensi
Dirilis di bawah lisensi **MIT** — bebas digunakan, dimodifikasi, dan dibagikan ke komunitas.
**Developed by Ruang Rifai**
