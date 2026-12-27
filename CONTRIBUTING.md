# Panduan Kontribusi

Terima kasih sudah tertarik ikut mengembangkan **RIF STB Control**! Entah itu laporan bug, usulan fitur dari lapangan, perbaikan UI, atau dukungan chipset STB baru — semuanya sangat membantu.

## Cara Berkontribusi

### 1. Lapor Bug atau Usul Fitur
Buka tab **[Issues](https://github.com/mohnipaki27/rif-stb-control/issues/new/choose)** lalu pilih template **Laporan Bug** atau **Usulan Fitur**. Jelaskan tipe STB (misalnya B860H V2, HG680P, Akari), versi Android, dan OS komputer kamu (Linux/Windows).

### 2. Kirim Pull Request (PR)
1. Fork repo ini lalu clone ke lokal:
   ```bash
   git clone https://github.com/<username-kamu>/rif-stb-control.git
   cd rif-stb-control
   ```
2. Buat branch baru untuk perubahanmu:
   ```bash
   git checkout -b fix/nama-perubahan
   ```
3. Struktur kode:
   - `rif_stb_control/core/` — Engine inti (ADB, fleet, provisioner, locker, config). Usahakan tetap OS-agnostic supaya jalan di Linux dan Windows.
   - `rif_stb_control/ui/` — Antarmuka Linux (GTK 4 + Libadwaita + PyCairo).
   - `rif_stb_control/ui_qt/` — Antarmuka Windows (Qt 6 / PySide6).
4. Uji perubahan sebelum commit:
   ```bash
   python3 -m py_compile main.py main_windows.py rif_stb_control/*.py rif_stb_control/core/*.py rif_stb_control/ui/*.py rif_stb_control/ui_qt/*.py
   ./scripts/audit_privacy.sh
   ```
5. Pastikan `./scripts/audit_privacy.sh` lolos **100% CLEAN** (tidak ada IP pribadi, token Tailscale, path home, atau file `devices.json` yang ikut ter-commit).
6. Push branch dan buat Pull Request ke `main`.

## Aturan Dasar
- Jangan pernah mengubah partisi `/system` pada STB (selalu pakai `/data/adb/` atau `/data/local/tmp/` agar aman dari bootloop).
- Jaga prinsip **On-Demand (0% background loop)** secara default supaya CPU STB tidak terbebani.
- Fitur yang menyentuh UI sebisa mungkin diterapkan di versi Linux (`ui/`) dan Windows (`ui_qt/`) sekaligus.
