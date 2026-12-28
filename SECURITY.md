# Kebijakan Keamanan & Privasi

**RIF STB Control** dibuat sebagai proyek open-source pribadi yang berjalan 100% lokal di komputer kamu. Halaman ini menjelaskan cara kerja privasi aplikasi dan cara melapor kalau menemukan celah keamanan.

## Jaminan Privasi Aplikasi

- **Tanpa server pusat & tanpa telemetri:** Aplikasi hanya berkomunikasi langsung antara laptop/PC kamu dengan STB lewat jaringan LAN/Wi-Fi atau jaringan Tailscale milikmu sendiri.
- **Data STB tersimpan lokal:** Daftar STB dan pengaturan aplikasi cuma ditulis di komputer masing-masing:
  - Linux: `~/.config/rif-stb-control/devices.json`
  - Windows: `%APPDATA%\RIF-STB-Control\devices.json`
- **Auth Key Tailscale tidak disimpan:** Saat memakai Wizard *Setup STB Baru (1-Klik)*, `tskey-auth-...` hanya dipakai sekali di RAM ketika login awal, tidak ditulis ke disk, tidak ditanam di script boot STB, dan tidak dicatat di log.
- **Aman untuk partisi sistem STB:** Setup Tailscale & fitur Kunci STB hanya bekerja di `/data/adb/` dan `/data/local/tmp/` — tidak pernah memodifikasi partisi `/system`.

## Verifikasi File Rilis Windows (`.exe`)

Semua file `.exe` dan `.zip` di halaman [GitHub Releases](https://github.com/mohnipaki27/rif-stb-control/releases) dibangun otomatis oleh GitHub Actions langsung dari source code di repo ini, lengkap dengan:

- **GitHub Build Provenance Attestation**
- **`SHA256SUMS.txt`** di setiap rilis

Cek kecocokan file di PowerShell sebelum menjalankan installer:

```powershell
Get-FileHash RIF-STB-Control-v7.2.0-Windows-Setup.exe -Algorithm SHA256
```

## Melaporkan Celah Keamanan

Jika kamu menemukan bug keamanan (misalnya potensi kebocoran kredensial, command injection pada input ADB, atau masalah hak akses):

1. **Jangan** langsung memposting detail eksploitasi di Issue publik.
2. Gunakan fitur **[Private Vulnerability Reporting](https://github.com/mohnipaki27/rif-stb-control/security/advisories/new)** di tab **Security** repo ini (atau hubungi maintainer secara langsung).
3. Sertakan versi aplikasi, sistem operasi, serta langkah reproduksi singkat supaya bisa segera ditangani.
