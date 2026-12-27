#!/usr/bin/env bash
# ==============================================================================
#  RR STB Control — Universal 1-Click Linux Installer
#  Developed by Ruang Rifai (MIT License)
#  Supports: Arch / CachyOS / Manjaro, Ubuntu / Debian / Mint, Fedora, openSUSE
# ==============================================================================
set -euo pipefail

APP_SLUG="rr-stb-control"
APP_NAME="RR STB Control"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/$APP_SLUG"
BIN_DIR="$HOME/.local/bin"
APP_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
ICON_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"

SKIP_DEPS=0
AUTO_YES=0
for arg in "$@"; do
  case "$arg" in
    --no-deps) SKIP_DEPS=1 ;;
    -y|--yes)  AUTO_YES=1 ;;
    -h|--help)
      echo "Usage: ./install.sh [--no-deps] [-y|--yes]"
      exit 0
      ;;
  esac
done

c_info() { printf '\033[1;36m[INFO]\033[0m %s\n' "$*"; }
c_ok()   { printf '\033[1;32m[ OK ]\033[0m %s\n' "$*"; }
c_warn() { printf '\033[1;33m[WARN]\033[0m %s\n' "$*"; }
c_err()  { printf '\033[1;31m[ERR ]\033[0m %s\n' "$*" >&2; }

printf '\n\033[1;37m══════════════════════════════════════════════════════════════\033[0m\n'
printf '  \033[1;36m%s\033[0m  •  Universal Linux Installer\n' "$APP_NAME"
printf '  \033[90mDeveloped by Ruang Rifai  (Multi-STB • Tailscale • Scrcpy)\033[0m\n'
printf '\033[1;37m══════════════════════════════════════════════════════════════\033[0m\n\n'

# 1. Detect Linux distribution
DISTRO_ID="unknown"
DISTRO_LIKE=""
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  DISTRO_ID="${ID:-unknown}"
  DISTRO_LIKE="${ID_LIKE:-}"
fi

PKG_MGR="unknown"
if command -v pacman >/dev/null 2>&1; then
  PKG_MGR="pacman"
elif command -v apt-get >/dev/null 2>&1; then
  PKG_MGR="apt"
elif command -v dnf >/dev/null 2>&1; then
  PKG_MGR="dnf"
elif command -v zypper >/dev/null 2>&1; then
  PKG_MGR="zypper"
fi
c_info "Distro terdeteksi: ${DISTRO_ID} (package manager: ${PKG_MGR})"

# 2. Check & install missing dependencies automatically
check_python_gtk() {
  python3 - <<'PY' >/dev/null 2>&1
import gi, cairo
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw
PY
}

has_any_terminal() {
  for t in kitty alacritty ghostty wezterm konsole gnome-terminal xfce4-terminal foot xterm; do
    command -v "$t" >/dev/null 2>&1 && return 0
  done
  return 1
}

if [[ "$SKIP_DEPS" -eq 0 ]]; then
  NEED_DEPS=0
  check_python_gtk || NEED_DEPS=1
  command -v adb >/dev/null 2>&1 || [[ -x /opt/android-sdk/platform-tools/adb ]] || NEED_DEPS=1
  command -v scrcpy >/dev/null 2>&1 || NEED_DEPS=1
  command -v tailscale >/dev/null 2>&1 || NEED_DEPS=1
  has_any_terminal || NEED_DEPS=1

  if [[ "$NEED_DEPS" -eq 1 ]]; then
    c_info "Beberapa dependensi belum terpasang. Memasang otomatis via ${PKG_MGR}..."
    case "$PKG_MGR" in
      pacman)
        PKGS=(python python-gobject python-cairo gtk4 libadwaita android-tools scrcpy tailscale curl tar)
        has_any_terminal || PKGS+=(kitty)
        sudo pacman -Sy --needed ${AUTO_YES:+--noconfirm} "${PKGS[@]}"
        if systemctl list-unit-files tailscaled.service >/dev/null 2>&1; then
          sudo systemctl enable --now tailscaled >/dev/null 2>&1 || true
        fi
        ;;
      apt)
        PKGS=(python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 adb scrcpy curl tar)
        has_any_terminal || PKGS+=(kitty)
        sudo apt-get update
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${PKGS[@]}"
        if ! command -v tailscale >/dev/null 2>&1; then
          c_info "Memasang Tailscale resmi dari tailscale.com..."
          curl -fsSL https://tailscale.com/install.sh | sh
        fi
        ;;
      dnf)
        PKGS=(python3 python3-gobject python3-cairo gtk4 libadwaita android-tools curl tar)
        has_any_terminal || PKGS+=(kitty)
        sudo dnf install -y "${PKGS[@]}"
        if ! command -v scrcpy >/dev/null 2>&1; then
          c_info "Mencoba memasang scrcpy..."
          sudo dnf install -y scrcpy || c_warn "scrcpy tidak tersedia di repo default Fedora; aktifkan RPMFusion / COPR zeno/scrcpy jika perlu."
        fi
        if ! command -v tailscale >/dev/null 2>&1; then
          c_info "Memasang Tailscale resmi dari tailscale.com..."
          curl -fsSL https://tailscale.com/install.sh | sh
        fi
        ;;
      zypper)
        PKGS=(python3 python3-gobject python3-gobject-cairo gtk4 typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 android-tools scrcpy tailscale curl tar)
        has_any_terminal || PKGS+=(kitty)
        sudo zypper --non-interactive install "${PKGS[@]}" || true
        sudo systemctl enable --now tailscaled >/dev/null 2>&1 || true
        ;;
      *)
        c_warn "Package manager tidak dikenali. Pastikan sudah terpasang: python3, PyGObject, PyCairo, GTK4, Libadwaita, adb, scrcpy, tailscale."
        ;;
    esac
  else
    c_ok "Semua dependensi utama (GTK4, Libadwaita, PyCairo, ADB, Scrcpy, Tailscale) sudah terpasang!"
  fi
fi

# 3. Copy application files cleanly to ~/.local/share/rr-stb-control
c_info "Menyalin aplikasi ke ${INSTALL_DIR}..."
rm -rf "$INSTALL_DIR"
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$APP_DIR"
cp -r "$SRC_DIR/main.py" "$SRC_DIR/rr_stb_control" "$SRC_DIR/assets" "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/main.py" "$INSTALL_DIR/rr_stb_control/scripts/stb-shell.sh"

# 4. Install launcher script
cat > "$BIN_DIR/$APP_SLUG" <<EOF
#!/usr/bin/env bash
exec python3 "$INSTALL_DIR/main.py" "\$@"
EOF
chmod +x "$BIN_DIR/$APP_SLUG"

# 5. Install multi-size Freedesktop icons
for sz in 48 64 128 256 512; do
  if [[ -f "$INSTALL_DIR/assets/rr-stb-control-${sz}.png" ]]; then
    mkdir -p "$ICON_BASE/${sz}x${sz}/apps"
    cp "$INSTALL_DIR/assets/rr-stb-control-${sz}.png" "$ICON_BASE/${sz}x${sz}/apps/$APP_SLUG.png"
  fi
done
if [[ -f "$INSTALL_DIR/assets/rr-stb-control.svg" ]]; then
  mkdir -p "$ICON_BASE/scalable/apps"
  cp "$INSTALL_DIR/assets/rr-stb-control.svg" "$ICON_BASE/scalable/apps/$APP_SLUG.svg"
fi

# 6. Install .desktop menu shortcut
cat > "$APP_DIR/$APP_SLUG.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RR STB Control
GenericName=Multi-STB Fleet Manager
Comment=Kontrol & Manajemen Multi-STB Android TV (Tailscale, Scrcpy, APK, Terminal) • Developed by Ruang Rifai
Exec=$BIN_DIR/$APP_SLUG
Icon=$APP_SLUG
Terminal=false
Categories=Utility;Network;AudioVideo;System;
Keywords=rr stb control;ruang rifai;stb;b860;hg680;akari;scrcpy;adb;tailscale;remote;tv;android;
StartupNotify=true
StartupWMClass=id.ruangrifai.RrStbControl
EOF

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$ICON_BASE" 2>/dev/null || true

# 7. Final verification
if check_python_gtk; then
  c_ok "Verifikasi runtime GTK 4 + Libadwaita + PyCairo sukses!"
else
  c_err "Modul Python GTK4/Libadwaita/PyCairo belum siap. Periksa log instalasi di atas."
  exit 1
fi

printf '\n\033[1;32m✔ Instalasi %s selesai dan siap pakai!\033[0m\n' "$APP_NAME"
printf '  • Buka dari Application Launcher: \033[1;37m%s\033[0m\n' "$APP_NAME"
printf '  • Atau jalankan di terminal:      \033[1;36m%s\033[0m\n' "$BIN_DIR/$APP_SLUG"
if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  c_warn "$BIN_DIR belum ada di PATH shell kamu. Tambahkan: export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
if command -v tailscale >/dev/null 2>&1 && ! tailscale status >/dev/null 2>&1; then
  c_info "Tips: Jika ingin remote STB lintas kota via Tailscale, login dulu di laptop dengan: sudo tailscale up"
fi
echo
