#!/usr/bin/env python3
"""Generate GitHub Release notes dynamically from CHANGELOG.md for any vX.Y.Z tag."""
from __future__ import annotations

import pathlib
import re
import sys


def build_release_notes(tag: str, changelog_path: pathlib.Path) -> str:
    tag = tag.strip()
    if not tag.startswith("v"):
        tag = f"v{tag}"
    ver = tag.lstrip("v")

    changelog = changelog_path.read_text(encoding="utf-8")
    sec_match = re.search(
        rf"^## \[{re.escape(ver)}\][^\n]*\n(.*?)(?=\n## \[|\Z)",
        changelog,
        re.S | re.M,
    )
    title_match = re.search(
        rf"^## \[{re.escape(ver)}\]\s*(?:—|-)?\s*(.*)$",
        changelog,
        re.M,
    )
    sec_title = title_match.group(1).strip() if title_match else f"Pembaruan {tag}"
    sec_body = sec_match.group(1).strip() if sec_match else "- Pembaruan dan peningkatan stabilitas."

    return f"""## 🚀 RIF STB Control {tag} — Windows (.exe) & Linux
*Developed by **Ruang Rifai***

### 🪟 Windows 10 / 11 (64-bit) — Langsung Pakai!
- **`RIF-STB-Control-{tag}-Windows-Setup.exe`** — Installer modern (sudah **include Python, `adb.exe`, `scrcpy.exe`, dan installer resmi Tailscale + Tailscale CLI Windows** — aman langsung timpa versi lama tanpa pop-up `adb.exe` nyangkut).
- **`RIF-STB-Control-{tag}-Windows-Portable.zip`** — Versi portable tanpa install.
- **`SHA256SUMS.txt`** — Checksum SHA-256 resmi untuk verifikasi keaslian file.

### 🐧 Linux (Arch/CachyOS, Ubuntu/Debian/Mint, Fedora, openSUSE)
```bash
git clone https://github.com/mohnipaki27/rif-stb-control.git
cd rif-stb-control
./install.sh
```

### 🔒 Keamanan & Transparansi Build
- File `.exe` dan `.zip` ini dibangun **100% otomatis dari source code publik** oleh server GitHub Actions (bukan di-compile di komputer pribadi) dan dilengkapi **GitHub Build Provenance Attestation** serta **`SHA256SUMS.txt`**.
- Jika Windows SmartScreen muncul saat pertama kali menjalankan `.exe` (*karena proyek open-source indie belum memakai sertifikat komersial berbayar*), klik **More info → Run anyway** — atau verifikasi hash-nya dulu di PowerShell:
  ```powershell
  Get-FileHash RIF-STB-Control-{tag}-Windows-Setup.exe -Algorithm SHA256
  ```

### ✨ Yang Baru di {tag} ({sec_title})
{sec_body}
"""


def main() -> int:
    if len(sys.argv) < 3:
        print("Usage: generate_release_notes.py <tag> <output_md>", file=sys.stderr)
        return 2
    tag = sys.argv[1]
    out_path = pathlib.Path(sys.argv[2])
    repo_root = pathlib.Path(__file__).resolve().parent.parent
    notes = build_release_notes(tag, repo_root / "CHANGELOG.md")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(notes, encoding="utf-8")
    print(f"Generated release notes for {tag} -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
