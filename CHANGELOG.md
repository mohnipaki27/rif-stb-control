# Changelog

Catatan perubahan setiap rilis **RIF STB Control** (*Developed by Ruang Rifai*).

## [8.8.0] — Fix Layout Windows Rapi Total (`FlowLayout`), Tombol Scrcpy Langsung di Daftar Armada STB, & Dashboard Mode Adem Lebih Bersih
- **Fix Tata Letak Windows Qt6 di Seluruh 12 Halaman (`ui_qt/widgets.py` & `ui_qt/app.py`):**
  - Memperbaiki bug kritis `FlowLayout.sizeHint()` yang sebelumnya mengembalikan lebar 1 tombol saja (`minimumSize()`) sehingga seluruh bar tombol aksi di Windows (*Daftar Armada STB*, *Toolbar Filter/Export/Import*, *Tagihan*, *Aplikasi Terinstall*, *Wallpaper*, *Pembaruan*, dll.) terlipat paksa menjadi menara vertikal berantakan di sebelah kanan.
  - Kini `FlowLayout` melaporkan lebar alami 1 baris + perataan tengah vertikal per baris, sementara `minimumSize()` tetap ringkas agar jendela kecil tetap muat tanpa terpotong.
  - Merapikan sidebar Windows (`KONTROL STB` + pill status anti-terpotong, serta `setCursorPosition(0)` pada dropdown switcher STB agar nama STB tidak tergeser keluar kiri) dan perataan vertikal seluruh baris kartu.
- **Tombol `Scrcpy` Langsung di Daftar Armada STB (Linux & Windows):**
  - Menambahkan tombol **`Scrcpy`** langsung di setiap baris perangkat pada menu *Daftar Armada STB (Multi-STB)* — 1 klik langsung menyambungkan & membuka layar Scrcpy STB tersebut (otomatis *auto-wake* jika sedang Sleep + Thermal Guard + overlay loading 4-tahap).
- **Kartu Dashboard `Aktif di Layar TV` Lebih Tenang & Bersih (Linux & Windows):**
  - Menghilangkan kotak peringatan kuning yang terus muncul saat STB berjalan sehat di **Mode Adem (`/dev/amvideo`)**, menggantinya dengan pill hijau tenang **`Video Hardware • Adem`**. Peringatan kuning kini hanya tampil bila benar-benar diperlukan (misal mode OSD tertinggal aktif saat Scrcpy mati, atau STB sedang Sleep/Lockscreen).

## [8.7.3] — Fix Kritis Kernel Amlogic: Hapus Pembacaan `/sys/class/video/video_inuse` (Penyebab IPTV & YouTube Gagal Putar `Error 0x80001000`)
- **Fix Kritis Decoder Video Amlogic Terkunci (`core/adb_engine.py`):**
  - Di driver kernel Amlogic (`video_inuse_show`), sekadar **membaca** `/sys/class/video/video_inuse` dengan `cat` ternyata bersifat *atomic test-and-set* (`video_inuse return 0,set 1`) yang langsung mengunci decoder hardware `/dev/amvideo` sehingga seluruh aplikasi video (**YouTube/MeeTube**, **IPTV/AuraStream/DopamineTV**) gagal memutar dengan `Decoder failed: OMX.amlogic.avc.decoder.awesome` (`ERROR 0x80001000`).
  - Kini seluruh pembacaan `cat /sys/class/video/video_inuse` **dihapus 100%** dan diganti pembacaan murni *read-only* `/sys/class/vdec/vdec_status`, dilengkapi *auto-heal* `echo 0 > /sys/class/video/video_inuse` otomatis saat pertama tersambung ketika tidak ada video aktif (`No vdec`) untuk memulihkan STB yang sempat terkunci versi sebelumnya tanpa perlu reboot.

## [8.7.2] — Fix `ERROR: Terminated` Restart Tailscale & Audit Seluruh `pkill -f` Self-Kill (Wallpaper & Tailscale)
- **Fix `Restart Tailscale` (`ERROR: Terminated`) & Aman Remote Jarak Jauh (`core/adb_engine.py`):**
  - Menghapus jebakan *self-kill* `pkill -f "5240.*fwmark"` (diganti pola aman `[5]240.*fwmark` + deteksi `PPID` watchdog lama via `/proc`) serta memperbaiki argumen `_build_boot_script(has_tun=...)` agar upgrade skrip boot lama ke versi **0-loop** benar-benar berjalan.
  - Memisahkan proses restart ke dalam `nohup sh -c 'sleep 1; ...'` agar respon `RESTARTED` kembali ke PC sebelum `tailscaled` direstart — 100% aman dijalankan jarak jauh lewat Tailscale tanpa risiko terputus di tengah jalan.
- **Fix Jebakan `pkill -f` Self-Kill di Menu Wallpaper (`core/wallpaper.py`):**
  - Mengganti `pkill -f com.android.systemui` di `_apply_pushed_wallpaper_on_stb()` dan `restore_original_wallpaper()` dengan `pidof com.android.systemui` + `kill` per PID agar proses terapkan & kembalikan wallpaper awal pada STB ber-root tidak lagi mematikan subshell `su -c`-nya sendiri.

## [8.7.1] — Audit & Optimasi Ultra-Ringan STB (0 `su` Fork, Hemat Binder >70%, & Auto-Upgrade Skrip Boot 0-Loop)
- **Polling Dashboard Ultra-Ringan (`core/adb_engine.py` — 0 `su -c` Fork & Hemat Binder >70%):**
  - Menghapus seluruh pemanggilan `su -c` (Magisk fork) dari tick auto-refresh 20 detik, melewati `df -h /data` & `dumpsys activity recents` yang tidak perlu pada tick ringan (riwayat aplikasi diperbarui secara inkremental & tidak lagi memicu spam log SELinux), serta hanya memeriksa properti video Amlogic pada STB Amlogic.
- **Auto-Upgrade Skrip Boot Tailscale Lama ke 0-Loop (`restart_tailscale_on_stb`):**
  - Saat klik **Restart Tailscale**, STB yang pernah di-setup pakai versi lama (`v6`/`v7` dengan loop `while true; sleep 15`) otomatis dibersihkan dan di-upgrade ke skrip boot modern **0-loop** tanpa menghapus sesi login `/data/adb/tailscale/state`.
- **Jeda Polling Cerdas, Nol Penulisan Disk Redundan, & Jaminan Mode Adem Saat Tutup Aplikasi (`ui/app.py` & `ui_qt/app.py`):**
  - Auto-refresh kini ikut dijeda saat **Scrcpy Aplikasi Mandiri**, **Rekam Layar**, maupun saat membuka halaman non-monitoring (*Daftar STB*, *Tagihan*, *Setup*, *Pembaruan*, *Pengaturan*).
  - `devices.json` hanya disimpan ulang saat metadata STB benar-benar berubah (tidak lagi menulis disk tiap 20 detik).
  - Jika jendela utama ditutup saat Mode Live Video sementara sedang aktif, aplikasi otomatis mengembalikan `media.omx.display_mode=1` (Mode Adem) sebelum keluar.
  - Jeda penjaga *Banner Tagihan* diperhalus ke `sleep 20`, serta timer animasi widget Qt6 otomatis berhenti penuh saat STB `offline`/`sleep`.

## [8.7.0] — Fix Suhu STB Adem & Stabil (Mode `/dev/amvideo` + Thermal Guard Scrcpy) & Fix Pesan + Foto TV Anti-Crash
- **Fix Suhu STB Amlogic Lebih Adem & Stabil (`media.omx.display_mode=1` Default + Auto-Restore):**
  - Menghapus aktivasi permanen `media.omx.display_mode=0` (`ionvideo` / GPU compositing) saat Dashboard tersambung — sebelumnya mode ini membuat Mali-450 GPU mentok 500 MHz + `surfaceflinger` naik tinggi saat menonton YouTube/IPTV di STB tanpa kipas (`B860H V2.1` / `S905X`).
  - Kini STB otomatis berjalan di **Mode Adem Pabrik (`/dev/amvideo`)**. Opsi *Anti-Blank Live Video* menjadi **sementara hanya saat Scrcpy dibuka** dan otomatis dikembalikan ke **Mode Adem** tepat saat jendela Scrcpy ditutup, lengkap dengan tombol 1-klik **`Mode Adem`** di Dashboard + migrasi otomatis konfigurasi pengguna `v8.5`/`v8.6`.
- **Scrcpy Thermal Guard & Profil VP8 Lebih Dingin (`core/adb_engine.py`):**
  - Menurunkan beban CPU software encoder `VP8` default (`640p 15fps` di Direct/LAN & `576p 12fps` di Relay — hemat beban CPU hingga 35%–55% sambil tetap tajam).
  - Menambahkan **Thermal Guard otomatis**: jika suhu STB sudah `>= 78°C` saat membuka Scrcpy VP8, aplikasi otomatis turun ke **`Pintar • Mode Adem` (`512p 650K 10fps`)** agar STB tidak *overheat* atau *thermal throttling*.
- **Fix Pesan TV + Foto & Banner Tagihan/QRIS Anti-Gagal di ROM RRDroid/Custom (`core/locker.py`):**
  - Memperbaiki kasus pesan + foto tidak muncul di TV (meski log mencatat `OK`) akibat `HTMLViewer.apk` stub 16 KB tanpa `classes.dex` yang langsung crash `ClassNotFoundException`.
  - Kini otomatis mendeteksi `HTMLViewer` rusak/stub, menyajikan halaman pesan + foto/QRIS lewat micro-server lokal 0% CPU (`busybox httpd` di `127.0.0.1:18923`) ke **TV Bro / Chrome / BrowseHere / Firefox TV** via `http://127.0.0.1`, melakukan **verifikasi nyata pasca-buka** (`dumpsys` + `pidof`) sehingga nol laporan sukses palsu, serta membersihkan viewer & micro-server otomatis saat timer pesan habis.

## [8.6.0] — Tata Letak Responsif Penuh di Semua Ukuran Layar (Linux & Windows) + Collapsible Sidebar
- **Anti Terpotong di Laptop Layar Kecil (1366×768, 1280×720, DPI 125%–150%, & Half-Screen Tiling):**
  - Menghapus batasan lebar minimum berlebih (`ScrollBarAlwaysOff` pada Dashboard Qt6, `QComboBox` tanpa batas minimum, dan `hhomogeneous` pada `Gtk.Stack`) sehingga lebar minimum jendela kini hanya `~620–640 px` (sebelumnya `~1.400 px` yang keluar batas layar laptop Windows).
  - Menambahkan tombol **`☰` Toggle Sidebar** di Top Bar (Linux `Adw.OverlaySplitView` & Windows Qt6) yang otomatis melipat sidebar di layar sempit (`< 920–960 px`) namun tetap bisa dibuka/tutup 1-klik kapan saja.
- **Auto-Wrap & Reflow Adaptif di Seluruh 12 Halaman (Linux GTK4 & Windows Qt6):**
  - **Dashboard:** Chip info Hero (`IP`, `Jalur`, `Ping`, `Uptime`) & daftar *Terakhir Dibuka* kini membungkus otomatis (`FlowLayout` / `Adw.WrapBox`), kartu *Aktif di Layar TV* & *Kondisi Hardware STB* otomatis menumpuk vertikal saat ruang sempit, ukuran 3 gauge ikut menyesuaikan, dan grid 16 tombol *Kontrol Cepat* menyesuaikan otomatis `4 → 3 → 2 kolom`.
  - **Aplikasi Terinstall, Daftar STB, & Tagihan:** Deretan 4–9 tombol aksi per baris, 7 filter tagihan, 4 kartu KPI, dan toolbar pencarian kini berpindah rapi ke baris bawah tanpa pernah meluber keluar kanan layar.
  - **Remote, Kunci & Jadwal, File & Sistem, Wallpaper, Pembaruan, Pengaturan, & Pop-up QRIS:** Semua panel 2–3 kolom otomatis menumpuk vertikal di layar kecil, pratinjau wallpaper & grid preset (`3 → 2 → 1 kolom`) serta pop-up QRIS menyesuaikan tinggi layar laptop.

## [8.5.0] — Fix Preview Wallpaper Live Streaming, Loading Modern "Akses Layar STB", & Anti-Blank Live Video Amlogic (YouTube / IPTV)
- **Fix Preview Wallpaper Aktif Anti-Hitam & Anti-Timeout (`core/wallpaper.py`):**
  - Mengganti `adb pull` yang macet di koneksi Tailscale lambat dengan streaming `adb exec-out` bertahap + progres persentase/KB langsung di dalam bingkai TV, validasi header gambar & pembersihan otomatis cache rusak, serta auto-recovery ADB 1× bila byte pertama macet.
  - Menambahkan guard *generation token* agar memilih Preset HD, Foto PC, atau gambar `/sdcard/` saat preview masih berjalan tidak pernah tertimpa atau membuat spinner macet.
- **Animasi Loading Modern Saat Membuka `Akses Layar STB` (Scrcpy):**
  - Menampilkan overlay loading modern dengan progres 4 tahap akurat (*Menghubungkan ADB → Mengirim Server → Menyalakan Encoder → Membuka Jendela*), timer waktu nyata, tombol **Batal**, dan kunci anti-spam tombol.
  - Overlay otomatis menghilang tepat saat frame pertama jendela Scrcpy benar-benar tampil (mendukung `scrcpy 5.2` VA-API/D3D11/Vulkan di Linux & `EnumWindows` PID di Windows), lengkap dengan perbaikan `diagnose_scrcpy_exit()` agar penutupan normal tidak memicu relaunch palsu.
- **Anti-Blank Live Video Amlogic untuk YouTube & IPTV (`media.omx.display_mode=0`):**
  - Pada STB Amlogic ber-root (seperti B860H V2.1 / HG680P), decoder hardware bawaan mengalihkan video ke plane `/dev/amvideo` sehingga tampil hitam di Scrcpy. Kini tersedia mode otomatis **Anti-Blank Live Video Amlogic (OSD / `ionvideo`)** tanpa menyentuh `/system` dan 100% bisa dimatikan kembali di Pengaturan, plus tombol 1-klik **`Muat Ulang Live`** di kartu Dashboard agar video YouTube/IPTV yang sedang diputar langsung tampil live di Scrcpy!

## [8.4.1] — Fix Pindai Gambar Internal Storage `/sdcard/`, Preview Wallpaper 2-Tahap Anti-Timeout, & Klik Perbesar QRIS
- **Pindai Penuh Internal Storage STB (`/sdcard/` — `.jpg`, `.jpeg`, `.png`, `.webp`):**
  - Memperbaiki pemindaian `list_stb_wallpapers()` agar menelusuri root internal storage `/sdcard/` beserta subfolder hingga kedalaman 4 (termasuk root `/sdcard/*.jpg`, `Pictures`, `DCIM`, `Download`, dll., melewati folder cache `Android/data`) + kotak pencarian instan.
  - Menerapkan gambar yang sudah ada di internal storage STB kini dilakukan **langsung di STB dalam `< 1 detik`** tanpa download/upload ulang lewat jaringan Tailscale.
- **Loading Wallpaper 2-Tahap Anti-Timeout & Auto-Cache:**
  - Metadata wallpaper aktif & daftar seluruh gambar internal storage langsung tampil dalam `< 1 detik` tanpa terblokir unduhan file wallpaper 2+ MB; preview wallpaper ditarik di latar belakang dengan timeout adaptif, auto-recovery koneksi ADB bila koneksi lambat, serta cache instan untuk wallpaper yang baru diterapkan.
- **Klik Gambar QRIS untuk Memperbesar (Linux & Windows):**
  - Foto QRIS di pop-up *Dukungan Pengembangan (Traktir Kopi)* kini menampilkan keterangan **`Klik gambar untuk memperbesar • Scan QRIS`** dan dapat diklik untuk membuka tampilan perbesaran QRIS yang tajam agar mudah di-scan dari kamera HP.

## [8.4.0] — Menu Wallpaper STB (Android 7–14 Anti-Bootloop), Pop-up Dukungan QRIS ("Traktir Kopi"), & Rename "Akses Layar STB"
- **Menu Baru: Wallpaper STB (di bawah `File, Jaringan & Sistem`, Linux GTK4 & Windows Qt6):**
  - **Preview Wallpaper Aktif TV:** Menampilkan live preview wallpaper sistem yang sedang dipakai di STB lengkap dengan info resolusi, ukuran, status launcher, tombol **Unduh Aktif**, serta **1-Klik Kembalikan Awal** (cadangan asli dibuat otomatis sebelum perubahan pertama).
  - **6 Koleksi Wallpaper Studio HD (1920×1080) Siap Pakai** (*Midnight Aurora, Obsidian Cobalt, Emerald Lounge, Cinema Ember, Royal Nebula, Carbon Minimal*) yang bisa langsung di-preview dan diterapkan 1-klik tanpa internet.
  - **Daftar Wallpaper di Memori STB & Upload dari PC:** Memindai folder `/sdcard/Pictures/RIF-Wallpapers`, `/Pictures`, `/Wallpapers`, dan `/Download` di STB (lengkap dengan Preview, Terapkan, & Hapus aman khusus koleksi `RIF-Wallpapers`), plus upload foto PNG/JPG/WebP dari PC dengan pilihan **Target Layar** (`Home TV` / `Home + Lockscreen`) & **Mode 16:9** (`Cover` / `Fit`).
  - **100% Anti-Bootloop & Universal Android 7–14:** Otomatis menormalisasi gambar ke 1920×1080 JPEG ringan di PC, menulis atomik dengan `chown 1000:1000`, `chmod 600`, `chcon u:object_r:wallpaper_file:s0` + `restorecon` tanpa menyentuh `/system`, serta fallback otomatis `CROP_AND_SET_WALLPAPER` untuk STB non-root.
- **Pop-up Dukungan Pengembangan ("Traktir Kopi ☕" + QRIS):**
  - Muncul rapi sekali saat aplikasi dibuka (tidak muncul berulang selama sesi aktif), menegaskan bahwa **RIF STB Control 100% Gratis & Open-Source**, serta dapat ditutup instan dengan tombol **Oke, Siap!** atau **Nanti Saja**.
- **Pembaruan Label Tombol Utama:**
  - Mengubah teks tombol **`Buka Scrcpy`** menjadi **`Akses Layar STB`** (dan **`Tutup Layar STB`** saat aktif) agar lebih ramah dipahami pengguna awam maupun teknisi.

## [8.3.2] — Fix Deteksi Aplikasi Aktif, Terakhir Dibuka, & Suhu CPU di STB Android 11–14 (HG680FJ / B860H V5)
- **Fix Bug `Aktif di Layar TV` Selalu Tampil `Home / Launcher` di Android 11–14 (SDK 30–34):**
  - Pada Android 11–14 (termasuk `HG680_FJ` Android 12 SDK 31), `dumpsys window windows` tidak lagi menampilkan `mCurrentFocus` / `mFocusedApp` sehingga aplikasi streaming yang sedang diputar gagal terdeteksi.
  - Kini deteksi aplikasi aktif memakai jalur berjenjang Android 7–14 (`dumpsys window displays` → `dumpsys activity activities` `topResumedActivity=` / `ResumedActivity:` → `dumpsys window windows`) serta menyaring overlay `SystemUI`/`IME` agar aplikasi yang sedang dibuka di TV selalu tampil akurat (termasuk pada `guard_script` Banner Jatuh Tempo di `locker.py`).
  - Memperluas parser *Terakhir Dibuka* (`dumpsys activity recents`) untuk format `realActivity=`, `mActivityComponent=`, `origActivity=`, `cmp=`, dan `A=<uid>:<pkg>` agar riwayat aplikasi juga tampil normal di Android 11–14.
- **Fix Bug `Suhu CPU N/A` di STB Android 11–14 (`HG680_FJ` / Sensor °C Langsung / SELinux):**
  - Menghapus filter lama `[ "$v" -gt 1000 ]` yang membuang sensor suhu berformat °C langsung (`54`) maupun deci-°C (`545`); kini mendukung milli-°C (`54000`), deci-°C (`545`), plain °C (`54`), `hwmon`, layanan resmi Android 10–14 `dumpsys thermalservice` (`Temperature{mValue=...}`), serta fallback root otomatis hanya ketika SELinux memblokir akses `shell` ke `/sys/class/thermal/`.

## [8.3.1] — Hardening Pesan TV & Foto QRIS (Auto-Compress Foto Besar, Android 11–14, & QRIS di Pengingat)
- **Auto-Resize & Auto-Compress Foto QRIS / Lampiran Besar (Linux & Windows):**
  - Foto QRIS kecil (`<= 650 KB`) tetap dikirim *lossless* 100% tajam tanpa kompresi; foto kamera HP besar (`1–20+ MB`) kini otomatis di-resize (maks `1080px`, *EXIF auto-rotate*, latar putih aman untuk PNG transparan) dan dikompres ringan menggunakan library native bawaan (Pillow / PySide6 `QImage` / GTK `GdkPixbuf`) agar cepat dikirim lewat Tailscale Relay dan tidak lagi diam-diam hilang bila > 4.5 MB.
  - Jika file foto tidak ditemukan atau bermasalah, status pengiriman kini menampilkan catatan peringatan yang jelas.
- **Kompatibilitas Android 11–14 (`appops`) & Validasi Akurat `am start`:**
  - Menambahkan izin `appops MANAGE_EXTERNAL_STORAGE` dan `LEGACY_STORAGE` untuk `HTMLViewer` & `TVBro` (Android 11/12/13/14 seperti HG680FJ EBS & B860H V5), serta memeriksa output `am start` terhadap error nyata (tidak lagi *false-positive*) sehingga otomatis jatuh ke viewer cadangan (`TVBro` / browser) bila diperlukan.
- **Animasi Bar Hitung Mundur Pure-CSS di Layar TV:**
  - Bar progres hitung mundur pesan TV kini memakai animasi CSS murni (`@keyframes`) sehingga tetap bergerak mulus di `HTMLViewer` bawaan Android meski JavaScript nonaktif, serta `dismiss_tv_banner()` otomatis membatalkan timer pesan yang sedang berjalan.
- **Foto QRIS Ikut Tampil di Tombol "Kirim Pengingat" & "Pengingat H-3 Massal":**
  - Menyertakan `image_path=self.cfg.billing_banner_image` pada tombol *Kirim Pengingat* satuan maupun *Pengingat H-3 Massal* di halaman *Tagihan & Sewa STB* (Linux GTK4 & Windows Qt6).

## [8.3.0] — Audit Stabilitas Menyeluruh (Production-Ready Hardening Linux & Windows)
- **Fix Bug Quoting Shell File Explorer & APK Root untuk Nama File Berspasi / Karakter Khusus:**
  - Mengganti seluruh `su -c '...'` bersarang di `adb_engine.py` dengan helper aman `_su_cmd()` (`su -c <shlex.quote>`) di `list_remote_dir`, `push_file`, `pull_file`, `mkdir_remote`, `rename_remote`, `install_remote_apk`, `delete_remote_file`, `clear_app_cache`, dan `uninstall_app` — folder/file bernama spasi, tanda kurung, atau kutip kini 100% aman.
- **Pembersihan Proses Bersih Saat Aplikasi Ditutup (Windows `closeEvent` & Linux `_on_close_request`):**
  - Menambahkan `closeEvent` pada versi Windows Qt6 dan memperluas `_on_close_request` di Linux agar seluruh timer latar belakang dan proses aktif (`scrcpy`, rekam layar) selalu dihentikan rapi tanpa meninggalkan proses yatim di latar belakang.
- **Hardening Subprocess Windows (`stdin=DEVNULL`) & Safe Tarfile Extraction:**
  - Menambahkan `stdin=subprocess.DEVNULL` pada seluruh pemanggilan `adb`, `scrcpy`, `app_icons`, `take_screenshot`, dan auto-updater agar `.exe` Windows `--windowed` bebas error handle stdin, serta memakai `filter="data"` pada ekstraksi update Linux (Python 3.12+).
- **Anti-Stuck Spinner / Worker Protection & Fix Ikon `Aplikasi Terinstall` Linux:**
  - Membungkus worker latar belakang (Aplikasi Terinstall, File Explorer, Cek Pembaruan, Rekam Layar) dengan pelindung `try/except/finally` agar spinner & tombol tidak pernah macet pada kondisi jaringan putus mendadak, serta mengganti `Gtk.Picture` dengan `Gtk.Image` (`36×36px`) di daftar *Aplikasi Terinstall* Linux agar tinggi baris selalu konsisten rapi.

## [8.2.1] — Hotfix Kritis CPU 80% / Loop Refresh (`GLib.idle_add`), Scrcpy Tajam Anti-Burik, & Fix Ikon `Terakhir Dibuka`
- **Hotfix Kritis CPU 80% / Kipas Ngebut / Loop Refresh Tak Berhenti di Linux (`GLib.idle_add`):**
  - Menemukan & menuntaskan bug pada `_run_bg()` yang memanggil `GLib.idle_add(on_done, ok, msg)` — ketika tombol *Sleep / Wake*, *Bangunkan TV*, atau *Hentikan App* mengembalikan `source_id` (integer *truthy*) dari `GLib.timeout_add(...)`, GLib terus memanggil ulang callback tersebut ribuan kali per detik sehingga memicu CPU 80%, ratusan thread `adb`, dan spinner *Refresh* berputar tanpa henti.
  - Kini seluruh `on_done` dibungkus agar selalu mengembalikan `False` (`GLib.SOURCE_REMOVE`) + memakai helper debounced `_schedule_deferred_refresh()`, dan `probe_device()` dilindungi `try/except` serta dijeda otomatis selama sesi Scrcpy aktif (beban CPU idle/aktif turun drastis dari ~80% menjadi `< 2%`).
- **Optimasi Animasi Ultra-Ringan (Linux Cairo & Windows Qt6):**
  - Mematikan total timer `ModernLoadingSpinner` / `ModernLoadingBar` saat tersembunyi (`notify::visible`), menghentikan timer `LiveActivityBars` & `AnimatedAppIcon` saat STB sleep/offline, dan menyetel interval animasi ambient agar laptop/PC selalu adem.
- **Scrcpy Jauh Lebih Tajam & Anti-Burik (Tidak Lagi `480p 400K`):**
  - Menaikkan ambang *Relay Pelan* (`220ms` → `380ms`), meningkatkan bitrate & keyframe **Pintar Adaptif** (`VP8 Relay`: `640p @ 1200K @ 15fps`, keyframe tiap `2 dtk` — 3× lebih tajam!), serta melepas `--no-mipmaps` agar jendela Scrcpy tetap halus saat di-resize.
- **Fix Ukuran Ikon `Terakhir Dibuka` di Linux:**
  - Mengganti `Gtk.Picture` dengan `Gtk.Image` (`pixel_size=18`) sehingga ikon asli aplikasi di chip *Terakhir Dibuka* selalu ramping 18×18px dan tidak lagi membesar.

## [8.2.0] — Layout Windows 1-Layar Responsif, Fix Bug `STB Tidak Tersambung / Lockscreen` Windows, & Fix Mode Teknisi Auth Key
- **Fix Bug Kritis Dashboard Windows (`STB Tidak Tersambung` & `Lockscreen` Palsu Saat STB Menyala):**
  - Memperbaiki kesalahan indentasi pada `_apply_status()` di `ui_qt/app.py` yang sebelumnya membuat kartu *Aktif di Layar TV* di Windows selalu terkunci pada label `Lockscreen` dan tidak memperbarui teks `STB Tidak Tersambung` meski STB sudah tersambung & bisa dikontrol. Sekarang aplikasi aktif, ikon beranimasi, dan status layar tampil akurat 100%.
- **Optimasi Layout Windows (Qt6) Agar Muat 1 Layar Rapi Seperti Linux:**
  - Merampingkan *TopBar* (`42px`), *Sidebar* (`234px`, seluruh menu + Kartu Tailscale + Footer muat tanpa scroll di laptop 1366×768 / 125% scaling), `StudioGaugeWidget` responsif (`min 106px`, 3 gauge Suhu/RAM/Storage tidak lagi terpotong di kanan & tanpa scrollbar horizontal!), *word-wrap* keterangan CPU/Scrcpy, serta proporsi *Kontrol Cepat* & *Log Aktivitas* yang seimbang.
- **Perbaikan Mode Teknisi Massal (Reusable Auth Key):**
  - Menambahkan `tailscale logout` + `--force-reauth` otomatis agar state lama di STB tidak pernah memblokir Auth Key baru, sanitasi karakter khusus Auth Key di `su -c`, **auto-fallback pintar** bila Auth Key sudah membawa tag bawaan, tombol **Lihat / Tutup** & **Bersihkan** Auth Key, serta mempertahankan Reusable Auth Key di RAM sesi untuk pemasangan massal 10–100+ STB.
- **Pemulihan Cepat Setelah Install Ulang / Ganti PC (`Import Tailscale`):**
  - Menambahkan tombol **`Pilih Semua`** dan panduan pemulihan cepat pada dialog `Import Tailscale` & halaman kosong *Daftar STB* — cukup login akun Tailscale yang sama lalu klik `Import Tailscale`, seluruh STB (Mode Pemula & Teknisi) langsung kembali dalam 1 klik tanpa setup STB dari 0.

## [8.1.3] — Hotfix `Exit 255` di B860H V2 Goldenbox / Windows + Pengamanan `stdin=DEVNULL` & Auto-Retry ADB
- **Hotfix `Login Tailscale gagal: Exit 255` pada B860H V2 (Goldenbox / Android 6–9) di Windows:**
  - Menambahkan `stdin=subprocess.DEVNULL` pada seluruh pemanggilan `adb` & `tailscale` (`_run`, `provisioner.py`, `fleet.py`) agar `adb.exe shell` di aplikasi Windows `--windowed` tidak pernah mewarisi handle stdin tidak valid yang memicu `Exit 255`.
  - Menambahkan jeda stabilisasi 1.2 detik + `adb connect` ulang setelah `tailscaled` membuat `tailscale0`, mengarahkan `2>&1` di dalam `su -c` agar link login & error tidak pernah hilang, **auto-retry otomatis 1×** jika ADB berkedip (`Exit 255`), serta selalu menyertakan tail `tailscaled.log` pada diagnosis gagal.
- **Termasuk Hotfix v8.1.2 (Android 7–14 Policy Routing `fwmark 0x80000` pref `5240..5244`):** Menuntaskan `no DNS fallback candidates remain` pada HG680FJ EBS Android 12 maupun seluruh STB Android 7–14.

## [8.1.2] — Hotfix Permanen `no DNS fallback candidates remain` (Android Policy Routing `fwmark 0x80000` pref `5240`)
- **Hotfix Permanen Error `90% failed to resolve "controlplane.tailscale.com": no DNS fallback candidates remain` pada STB Android 7–14 (HG680FJ EBS, B860H, HG680P, dll.):**
  - Akar masalah: `tailscaled` menandai paket keluar miliknya dengan `fwmark 0x80000/0xff0000` dan memasang aturan `5210: lookup main` lalu `5250: unreachable`. Karena Android menempatkan `default route` di tabel per-antarmuka (`table wlan0`, `table eth0`, atau tabel numerik Android 12 seperti `1018`) — bukan di `table main` — seluruh paket DNS & controlplane `tailscaled` langsung jatuh ke `5250: unreachable`!
  - Solusi: Menyuntikkan aturan policy routing `pref 5240..5244` (`fwmark 0x80000/0xff0000 lookup <tabel_aktif / wlan0 / eth0>`) secara otomatis sebelum `5250: unreachable` baik saat setup 1-klik maupun saat boot Magisk (`tailscale.sh`), serta membersihkannya saat *Hapus Tailscale* — 100% kompatibel Android 6–14, Wi-Fi maupun LAN, tanpa menyentuh partisi `/system`.

## [8.1.1] — Hotfix HG680FJ Android 12 EBS (`default route` Policy Routing & `/dev/tun`) + Single-Line `Terakhir Dibuka`
- **Hotfix Setup Tailscale 76% pada HG680FJ (Firmware EBS / Android 9–14):**
  - Memperbaiki pengecekan jalur internet yang sebelumnya hanya membaca tabel `main` (`ip route`) — pada Android 9–14 (termasuk HG680FJ EBS Android 12), `default route` disimpan di tabel policy routing (`table wlan0` / `table eth0`). Kini dicek lewat `ip route get 1.1.1.1`, `ip route show table all`, dan fallback `ping 1.1.1.1` via root `su` — berlaku juga di script boot Magisk (`tailscale.sh`) agar tidak menunggu 60 detik saat reboot.
  - Otomatis membuat symlink `/dev/net/tun -> /dev/tun` di RAM devtmpfs (0 sentuh `/system`) bila firmware STB hanya menyediakan `/dev/tun`, supaya mode kernel TUN (`tailscale0`) aktif penuh untuk koneksi ADB jarak jauh.
- **Perapian Baris `Terakhir Dibuka` di Kartu *Aktif di Layar TV*:**
  - Mengubah `Terakhir Dibuka` menjadi **1 baris horizontal rapi** (*single-line* dengan ikon 18×18 proporsional & lencana huruf tidak melebar) sehingga kartu *Aktif di Layar TV* dan *Kondisi Hardware STB* kembali sejajar tanpa ruang kosong berlebih.

## [8.1.0] — Setup Tailscale 1-Klik Login Browser (Tanpa Auth Key & Tanpa Edit JSON) + Hotfix Timeout 90%
- **Mode Pemula (Default): Setup Tailscale STB 1-Klik via Tailscale CLI — 0 Auth Key, 0 Edit JSON!**
  - Cukup isi nama STB lalu klik **`Pasang Tailscale (Login Browser 1-Klik)`** — aplikasi menjalankan `tailscale up` CLI di STB, menangkap link login resmi (`https://login.tailscale.com/a/...`), dan langsung membuka browser (lengkap dengan tombol **Salin Link** untuk dibuka di HP). Tinggal klik **Connect**, IP `100.x.x.x` langsung tersimpan!
  - Setelah tersambung, muncul tombol pintasan 1-klik **`Jadikan Permanen → Disable key expiry`** yang langsung membuka halaman *Machines* Tailscale.
  - Mode **Teknisi Massal (Reusable Auth Key + `tag:stb`)** tetap tersedia di tab sebelah untuk pasang 10–100+ STB secara massal.
- **Hotfix Permanen Bug Komunitas `90% — Login Tailscale gagal: Timeout`:**
  - Memasang bundel sertifikat TLS **`ca-certificates.crt`** ke `/data/adb/tailscale/ca-certificates.crt` (dengan fallback otomatis membangun PEM dari `/system/etc/security/cacerts/*` di STB) dan mengekspor `SSL_CERT_FILE`, `HOME`, `TMPDIR`, serta `--statedir` di daemon maupun script boot Magisk (`99-tailscale.sh`) agar tidak pernah lagi mentok x509 / timeout di Android 9 (B860H / HG680P / Akari).
  - Menambahkan pra-cek koneksi internet (default route) & jam sistem STB sebelum login, serta diagnosis error Tailscale otomatis dalam bahasa Indonesia yang jelas.
- **Login Tailscale PC 1-Klik (Tailscale CLI) & Bundel Siap Pakai:**
  - Tombol baru **`Login Tailscale PC (CLI)`** di Kartu Tailscale sidebar & Wizard Setup saat Tailscale PC belum login (`tailscale up` otomatis membuka browser).
  - Tailscale + Tailscale CLI otomatis disertakan di installer Windows (`tailscale-setup-latest.exe`) dan Linux (`install.sh` sekaligus mengaktifkan `--operator=$USER`).

## [8.0.0] — Verifikasi APK Cerdas, Foto QRIS & Pesan Timer TV, Ikon Beranimasi, File Explorer Pro, & Uptime Detail
- **Verifikasi Package ID & Versi APK Cerdas (Pure Python, Tanpa Alat Eksternal):**
  - Tombol **`Update APK`** langsung di setiap baris aplikasi pihak ketiga pada menu **Aplikasi Terinstall** — otomatis membaca `AndroidManifest.xml` (Package ID, Version Name, Version Code) dan membandingkannya dengan aplikasi di STB (menandai **UPDATE**, **VERSI SAMA**, **DOWNGRADE**, atau **PERINGATAN MERAH jika Package ID berbeda / salah APK mod!**).
  - Terintegrasi penuh di menu **Install / Update APK** dengan kartu pemeriksaan antrean sebelum pemasangan.
- **Dialog Cepat `Kirim Pesan` di Dashboard (Teks + Durasi Otomatis Hilang + Upload Foto ke TV):**
  - Klik **Kirim Pesan** di Dashboard untuk mengirim pesan izin kontrol/pemberitahuan langsung ke TV lengkap dengan **durasi otomatis hilang** (detik/menit berjalan mandiri di STB + countdown bar visual) dan **upload foto/gambar**.
- **Upload Foto QRIS / Rekening di Banner Lock STB & Gambar Kustom di `Kunci & Jadwal`:**
  - Template Banner Tagihan kini mendukung upload foto **QRIS / info rekening** (otomatis tampil layout 2-kolom tajam berbingkai putih agar mudah di-scan dari sofa).
  - Halaman **Kunci & Jadwal** juga mendukung upload gambar kustom (mis. *"STB Dalam Perbaikan"*).
- **Keluarkan STB Pribadi dari Daftar Sewa (`Tagihan & Sewa STB`):**
  - Tombol 1-klik **`Pribadi`** / **`Masuk Sewa`** untuk memisahkan STB pribadi dari daftar & KPI tagihan sewa (tersedia tab **`STB Pribadi`** jika ingin dikembalikan sewaktu-waktu).
- **Ikon Aplikasi Asli Beranimasi di *Aktif di Layar TV* & Ikon di *Terakhir Dibuka*:**
  - Widget `AnimatedAppIcon` berhalo animasi halus menampilkan ikon asli aplikasi aktif di TV + ikon mini di setiap chip **Terakhir Dibuka**.
- **File Explorer STB Pro & Perbaikan Symlink `/sdcard`:**
  - Memperbaiki `/sdcard` yang sebelumnya kosong (symlink), menambah pencarian cepat, shortcut `DCIM`/`Tmp`, **Download File ke PC (Save As + auto root staging untuk `/data/adb/*`)**, **Install APK langsung dari Explorer**, **Buat Folder Baru**, dan **Rename**.
- **Sinkronisasi Relay Tailscale, Highlight Uptime Detail, & Refresh 20 dtk Ultra-Ringan:**
  - Kartu Tailscale sidebar kini sinkron dengan jalur Relay STB aktif (`SIN` vs `Direct`), chip **Uptime** di-highlight lengkap (`⏱ Uptime 8 jam 38 mnt • Aktif sejak 11:29`), dan tick live refresh 20 detik kini memakai mode `lightweight=True` (0 `su -c` Magisk fork, 0 `getprop`, 0 redundan `adb connect`).

## [7.3.0] — Scrcpy Pintar Adaptif (Relay/Tethering vs Direct/LAN) & Anti-Force Close
- **Mesin Scrcpy Pintar Adaptif (Otomatis Bedakan Jalur & Chipset):**
  - Mendeteksi otomatis apakah STB tersambung lewat **Tailscale Relay / Tethering HP** (ping ≥100ms / ≥220ms) atau **Direct / LAN Lokal**, lalu menyesuaikan resolusi, FPS, bitrate, keyframe interval, dan jitter buffer secara otomatis (`512p @ 12fps @ 550K + Buffer 80ms` saat Relay; `480p @ 10fps @ 400K + Buffer 100ms` saat Tethering pelan; `640p–768p @ 20–30fps` saat Direct/LAN) — memangkas beban CPU STB & kuota Relay hingga **~75%**.
  - Menambahkan `--no-clipboard-autosync` pada Android ≤9 / Relay serta pelindung keras resolusi (`<= 768p` untuk SW VP8 agar tidak pernah melanggar batas `896x896` MediaCodec; `16x16` alignment otomatis `512/768/1024/1280` untuk HW H.264 Amlogic).
- **Pilihan Encoder Baru `H.264 Hardware Amlogic (16x16)` + Auto-Fallback VP8:**
  - Mendukung `OMX.amlogic.video.encoder.avc` tanpa parameter `profile=1` (bebas error `0x80001001`) dengan **auto-fallback otomatis ke VP8 Aman** bila encoder hardware STB menolak/crash.
- **Anti-Force Close & Auto-Reconnect Otomatis (Hingga 3×):**
  - Mendiagnosis penyebab Scrcpy tertutup (*Encoder crash* vs *Koneksi Relay/ADB kedip* vs *Ditutup normal oleh pengguna*). Jika sinyal tethering/Relay kedip, Scrcpy otomatis menjalankan `adb connect` dan menyambung ulang hingga 3× tanpa harus klik manual, serta menunggu 0.7 detik setelah `KEYCODE_WAKEUP` agar layar STB siap sebelum encode dimulai.

## [7.2.1] — Smart Sleep Power-Saving Probe & Anti-Spam Activity Log
- **Mode Hemat Ekstra Saat STB Sleep (`-75%` Beban `system_server`):** Ketika STB sedang **Sleep / Standby**, probe otomatis melewati 3 query `dumpsys` (`window policy`, `window windows`, `activity recents`) yang tidak perlu saat layar mati.
- **Smart Backoff 60 Detik Saat Sleep / Offline:** Interval auto-refresh otomatis melambat 3× (menjadi 60 detik) selama STB tidur atau offline, lalu langsung kembali ke 20 detik begitu layar TV menyala lagi.
- **Log Aktivitas Bersih (Anti-Spam):** Tidak lagi menumpuk baris kembar tiap 20 detik di Log Aktivitas Dashboard — log hanya ditulis saat status koneksi, mode layar, atau aplikasi aktif berubah (atau saat klik `Refresh STB`).

## [7.2.0] — Realtime Auto-Update, Redesign Cek Pembaruan & Top Bar Modern + Windows Maximized
- **Cek Pembaruan Realtime (ETag Zero-Rate-Limit):** Memeriksa rilis baru secara otomatis setiap 90 detik memakai HTTP `If-None-Match` (`304 Not Modified`) serta langsung re-check setiap kali tab **Cek Pembaruan** dibuka — tanpa perlu klik manual.
- **Top Bar Modern & Pill `Versi Baru Tersedia`:** Menghapus label *"Live 20 dtk • Jeda tak fokus"* yang memenuhi header, mengganti nama tombol *Perbarui* menjadi **`Refresh STB`** agar fungsinya jelas, serta memunculkan tombol pill menyala **`Versi Baru Tersedia (vX.Y.Z)`** langsung di bar atas setiap kali ada versi baru.
- **Redesign Total Halaman `Cek Pembaruan`:** Tampilan kartu Hero gradien modern, 3 kartu ringkasan (*Versi Terpasang*, *Versi Terbaru*, *Tanggal Rilis & Keamanan*), serta **Kartu Sorotan Rilis Visual** yang rapi & mudah dibaca (menggantikan blok markdown mentah monospace) + perbaikan tombol `Pasang Update Otomatis` tanpa huruf terpotong di Qt6.
- **Windows Langsung Terbuka Fullscreen (Maximized):** Di Windows, aplikasi kini langsung terbuka *maximized* (`showMaximized()`) memenuhi layar sehingga seluruh dashboard dan tabel multi-STB langsung lega tanpa perlu klik maximize manual.

## [7.1.1] — Hardening Setup Tailscale 1-Klik (Anti-Terminated & Anti Text-File-Busy)
- **Hardening Step 76% Setup Tailscale (B860H V1 / V2 / V2.1 / V5):** Mengganti `killall`/`pkill` dengan `pidof tailscaled` + `kill`/`kill -9` (0% risiko `Terminated`) serta `rm -f` sebelum `mv` (0% risiko `Text file busy` saat memperbarui binary).
- **Verifikasi Soket `tailscaled.sock` & Pesan Error Ramah:** Mengecek langsung apakah daemon Tailscale menyala (menampilkan tail log jika gagal) dan menerjemahkan error Tag / Auth Key Tailscale ke bahasa Indonesia yang jelas.

## [7.1.0] — Deteksi Sleep/Lockscreen, Fix Scrcpy 1500K, Live Refresh 20 Detik, Power Off & Auto-Updater 1-Klik
- **Fix Bug Scrcpy (`Could not parse bit-rate: 1.5M`):** Mengonversi otomatis bitrate desimal (`1.5M` → `1500K`) pada profil *Sat-Set / Ringan* agar Scrcpy langsung terbuka lancar tanpa error parsing bitrate, plus otomatis membangunkan layar STB (`KEYCODE_WAKEUP`) jika STB sedang Sleep.
- **Deteksi Status Layar TV (Layar Nyala / Mode Sleep / Lockscreen):** Dashboard Hero, Sidebar (`● Siap` vs `● Sleep`), dan kartu *"Aktif di Layar TV"* kini langsung membedakan apakah STB sedang **Layar Nyala**, **Sleep / Standby (Lampu Merah)**, atau **Lockscreen**, lengkap dengan tombol 1-klik **Bangunkan TV**.
- **Smart Live Auto-Refresh 20 Detik (Hemat STB):** Default memperbarui RAM, Suhu CPU, Uptime, & status layar otomatis tiap 20 detik **hanya saat jendela aplikasi sedang aktif/fokus** (otomatis jeda 0% ping saat diminimize/tidak fokus).
- **Tombol `Matikan STB (Power Off)` di Dashboard + Konfirmasi Aksi Penting:** Grid Kontrol Cepat 4×4 kini menyertakan tombol **Matikan STB (Power Off Total)**, **Kunci STB**, **Pesan ke TV**, dan **Cek Pembaruan** — serta seluruh aksi krusial (*Matikan STB*, *Reboot*, *Restart Tailscale*, *Reboot Recovery*, *Kunci*) dilindungi dialog konfirmasi eksplisit berisi nama & IP STB.
- **Menu Khusus `Cek Pembaruan` + Auto-Updater 1-Klik:** Halaman khusus di Sidebar (dengan badge `NEW` otomatis saat ada rilis baru) menampilkan status *Latest* vs *Update Tersedia*, changelog, dan tombol **Unduh & Pasang Otomatis (1-Klik)** lengkap dengan verifikasi SHA-256 (Windows `.exe` otomatis update & restart; Linux otomatis unduh + `./install.sh --no-deps` + tombol *Buka Ulang Aplikasi*).

## [7.0.0] — Tagihan & Sewa STB, Banner Jatuh Tempo TV, Redesign Kunci/Jadwal & Fitur Lengkap Teknisi
- **Menu Baru `Tagihan & Sewa STB` (Khusus Teknisi & Rental STB):**
  - 4 Kartu KPI langsung di atas (Telat Bayar + nominal tertunggak, Segera Jatuh Tempo H-3, Aktif/Lunas + estimasi bulanan, dan jumlah STB Terkunci) plus badge angka merah otomatis di sidebar saat ada klien telat bayar.
  - Filter cepat (`Semua`, `Telat`, `H-3`, `Lunas`, `Terkunci`, `Belum Diatur`), pencarian nama/grup/no WA, tombol 1-klik **Lunas (+30h & Otomatis Buka Kunci)**, **Kunci Banner TV**, **Kirim Pengingat H-3**, serta verifikasi konfirmasi ketat per perangkat agar tidak pernah salah kunci STB lain.
- **Mode Kunci Banner Jatuh Tempo (Layar TV Tetap Menyala):**
  - STB tetap hidup dan layar menyala menampilkan **Banner Jatuh Tempo HTML5 modern** terbaca dari jarak 3–4 meter berisi nama klien, tanggal jatuh tempo, nominal tagihan, pesan instruksi, dan kontak WhatsApp/rekening admin (tahan reboot & langsung hilang bersih saat admin klik Buka Kunci / Lunas).
- **Redesign Total Halaman `Kunci & Jadwal`:**
  - Hero status modern beraksen hijau/merah, pilihan **Mode Kunci** (*Banner Jatuh Tempo — TV Hidup* vs *Kunci + Tidurkan Layar*), chip preset alasan cepat, tampilan **Timer Hitung Mundur** besar monospace, **Visual Timeline Bar 24 Jam** untuk Jadwal Jam Malam (Cairo / QPainter), serta **Selective App Lock / Whitelist** (pilih aplikasi tertentu yang dikunci atau dikecualikan).
- **Kirim Pesan / Pengumuman ke Layar TV + Shortcut Keyboard PC:**
  - Halaman **Remote & Pesan TV** kini mendukung navigasi langsung dari keyboard PC (`↑↓←→`, `Enter`, `Backspace/Esc`, `+/-`) dan pengiriman banner pengumuman ke 1 TV maupun **Batch Pesan TV** ke banyak STB sekaligus.
- **Batch Install Multi-APK (Paket Bundel) & Backup/Restore Data App:**
  - Pilih banyak file `.apk` sekaligus untuk ditanam berurutan ke puluhan STB, serta fitur **Backup & Restore data aplikasi (`.tar.gz` Root)** dan **Auto-Start App saat Boot (Kiosk / IPTV)** langsung dari daftar aplikasi.
- **Kontrol Jaringan, Private DNS AdGuard (Blokir Iklan), HDMI/DPI & Logcat Error:**
  - Halaman **File, Jaringan & Sistem** diperluas dengan info Wi-Fi/RSSI, 1-klik **AdGuard DNS / Cloudflare / Off**, **Tes Ping Internet dari STB**, atur **Resolusi HDMI & Skala DPI**, kelola **Auto-Start Boot App**, dan **Diagnostic Logcat Error**.
- **Cek Update Otomatis (In-App Update Banner):**
  - Notifikasi banner ringan di dalam aplikasi bila rilis terbaru tersedia di GitHub Releases.

## [6.8.1] — Audit Kode Menyeluruh & Perbaikan Stabilitas (Anti-Nyangkut & Anti-Crash)
- **Fix `pkill -f` Self-Kill Trap (Setup Tailscale, Timer & Jadwal Malam):** Mengganti `pkill -f` yang berpotensi mematikan subshell `su -c` dirinya sendiri dengan `killall`/`pkill -x` serta file PID + pola `[t]imer\.sh`/`[r]if-schedule\.sh`.
- **Fix `nohup` Hang di `adb shell`:** Menambahkan `</dev/null` pada seluruh daemon latar belakang (`tailscaled`, timer, dan jadwal malam) serta polling aktif soket `tailscaled.sock` hingga 15 detik agar tidak gagal atau menggantung pada STB lambat.
- **Fix Upgrade Windows Tanpa Pop-up *"File in use: adb.exe"*:** Menambahkan hook `PrepareToInstall` di Inno Setup untuk menutup `RIF-STB-Control.exe` dan `adb.exe` latar belakang secara halus sebelum menimpa file.
- **Fix Path Installer Tailscale di `.exe` Windows (`PyInstaller --onedir`):** Memperbaiki `get_bundled_tailscale_installer()` agar mencari di folder `tools/` sebelah `.exe` sehingga tombol **Pasang Tailscale** di dalam aplikasi Windows berjalan 100%.
- **Fix Permission Stale `/data/local/tmp`:** Membersihkan file sementara bekas `root` di `/data/local/tmp` sebelum `adb push` pada fitur Kunci STB, Jadwal Malam, dan Install APK agar tidak kena `Permission denied` saat dipakai ulang.
- **Fix Shell Escaping Remote TV & Kirim URL:** Mengamankan karakter khusus (`&`, `;`, `|`, tanda kutip, dll.) pada fitur **Ketik Teks** dan **Buka URL/YouTube** (link YouTube dengan `&t=...` kini terbuka sempurna).
- **Guard `adb` Missing, Validasi Port & Penyimpanan Atomik:** Menambahkan pengecekan `if not adb` di seluruh fungsi ADB, validasi aman input port (`1–65535`), penulisan atomik (`os.replace`) pada `devices.json`, `config.json`, dan cache ikon APK, serta isolasi error per-perangkat pada operasi Batch & Scan LAN.

## [6.8.0] — Perbaikan Stuck 55% Setup Tailscale, Ikon Asli Aplikasi & Scrcpy App Mandiri
- **Fix Bug Stuck 55% Setup Tailscale 1-Klik (`Permission denied`):** Memperbaiki hak akses `/data/local/tmp/rif_ts` agar selalu dapat ditulisi oleh `adb push` (user `shell`), memindahkan temp Magisk ke `/data/adb/tailscale/_bb`, dan menaikkan timeout push ke 240 detik untuk Wi-Fi/Hotspot lambat.
- **Ikon Asli Aplikasi di Daftar Aplikasi:** Ekstraktor ikon APK murni Python (mendukung nama file standar maupun AAPT2 obfuscated) dengan cache disk lokal permanen + monogram berwarna modern sebagai fallback instan.
- **Tombol `Buka di TV` + `Scrcpy` Mandiri:** Pada STB Android 10+, tombol `Scrcpy` membuka aplikasi di layar virtual terpisah (`--new-display --start-app`) tanpa mengganggu tayangan TV; pada Android 9 menampilkan penjelasan jujur dengan opsi 1-klik Buka di TV + Scrcpy.

## [6.7.0] — Bundled Tailscale Installer, Modern Loading, GPU Acceleration & Now-Playing Redesign
- **Include Installer Resmi Tailscale Windows:** Installer Windows `.exe` menyertakan installer resmi Tailscale Windows (`tailscale-setup-latest.exe`) yang otomatis ditawarkan di akhir instalasi jika PC belum memasang Tailscale, plus tombol 1-klik **Pasang Tailscale** di sidebar dan halaman Wizard.
- **Animasi Loading Modern di Semua Menu Data:** Orbital spinner + shimmer bar 60 FPS aktif saat memuat Aplikasi Terinstall, Cek Semua STB (dengan progres `X/Y`), File Explorer, Informasi Sistem, Kunci & Jadwal, Cek Kesiapan STB, dan refresh Dashboard.
- **Indikator Warna Online/Offline di Dropdown STB:** Dot hijau/merah menyala + badge warna `Online` / `Offline` langsung di dropdown **STB Aktif Saat Ini** (GTK4 custom factory & Qt6 glowing status dot).
- **Akselerasi Perangkat Keras (GPU):** Mengaktifkan renderer GPU hardware (GTK 4 `NGL` di Linux, Qt 6 `Direct3D 11` di Windows) + auto-pause animasi saat jendela tidak fokus agar ringan & sat-set (dapat diatur di Pengaturan).
- **Redesign Kartu "Aktif di Layar TV":** Showcase baru beraksen warna status, chip paket monospace, banner info Amlogic, 3 tombol Action Dock sejajar rapi (`Ke Home TV`, `Hentikan App`, `Rekam Layar`), serta rak *"Terakhir Dibuka"* yang rapi.

## [6.6.0] — Scrcpy Sat-Set Low-Latency Tuning & 1-Klik Shortcut Web Tailscale
- **Tuning Scrcpy "Sat-Set" (Anti Lag & Ringan di STB):**
  - Profil performa baru: **Sat-Set / Ringan** (default), **Ultra Cepat** (`480p / 1M / 20fps`), **Seimbang**, **Tajam HD**, dan **Custom**.
  - Otomatis memakai `--video-buffer=0`, `--no-mipmaps`, dan `--video-codec-options=i-frame-interval=2` untuk input yang jauh lebih responsif dan pemulihan frame instan lewat Tailscale/Wi-Fi.
  - Pada STB Amlogic Android ≤ 9 (software VP8), mode *Sat-Set* memakai `640p / 1.5M / 24fps` agar CPU STB tidak penuh dan remote terasa mulus.
  - Tambahan pilihan encoder **H.264 Google Software** (`OMX.google.h264.encoder`).
- **Permudah Setup Tailscale (Langkah 0 di Wizard):**
  - Tombol cepat 1-klik langsung ke **Web JSON Editor**, **Salin JSON `tag:stb`**, dan **Web Buat Auth Key**.
  - Panduan diperbarui sesuai tampilan Web Admin Console Tailscale terbaru (`Access controls → JSON editor` & `Settings → Keys`), membedakan Aplikasi Desktop Windows vs Web Console, serta menjelaskan masa aktif Auth Key 90 hari vs STB permanen dan opsi STB non-root.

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
