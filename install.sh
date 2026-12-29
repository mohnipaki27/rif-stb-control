#!/usr/bin/env bash
# ==============================================================================
#  RIF STB Control — Modern Universal Linux Installer
#  Developed by Ruang Rifai (MIT License)
#  Supports: Arch / CachyOS / Manjaro, Ubuntu / Debian / Mint, Fedora, openSUSE, WSL2
# ==============================================================================
set -euo pipefail

APP_SLUG="rif-stb-control"
APP_NAME="RIF STB Control"
APP_VER="8.2.0"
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

# Modern color palette (gracefully disabled if non-TTY)
if [[ -t 1 ]]; then
  RST=$'\033[0m'
  BOLD=$'\033[1m'
  DIM=$'\033[90m'
  SKY=$'\033[38;5;75m'
  TEAL=$'\033[38;5;43m'
  GRN=$'\033[38;5;78m'
  AMB=$'\033[38;5;214m'
  RED=$'\033[38;5;203m'
  WHT=$'\033[97m'
else
  RST=""; BOLD=""; DIM=""; SKY=""; TEAL=""; GRN=""; AMB=""; RED=""; WHT=""
fi

step_hdr() { printf '\n%s[%s]%s %s%s%s\n' "$SKY$BOLD" "$1" "$RST" "$WHT$BOLD" "$2" "$RST"; }
ui_ok()    { printf '  %s✔%s  %s\n' "$GRN$BOLD" "$RST" "$*"; }
ui_info()  { printf '  %s•%s  %s\n' "$SKY" "$RST" "$*"; }
ui_warn()  { printf '  %s!%s  %s%s%s\n' "$AMB$BOLD" "$RST" "$AMB" "$*" "$RST"; }
ui_err()   { printf '  %s✖%s  %s%s%s\n' "$RED$BOLD" "$RST" "$RED" "$*" "$RST" >&2; }

clear_if_tty() { [[ -t 1 ]] && printf '\n' || true; }

clear_if_tty
printf '%s╭──────────────────────────────────────────────────────────────╮%s\n' "$SKY" "$RST"
printf '%s│%s  %s%s%s %sv%s%s  %s•%s  %sUniversal Linux Installer%s        %s│%s\n' \
  "$SKY" "$RST" "$WHT$BOLD" "$APP_NAME" "$RST" "$TEAL" "$APP_VER" "$RST" "$DIM" "$RST" "$SKY" "$RST" "$SKY" "$RST"
printf '%s│%s  %sDeveloped by Ruang Rifai • Multi-STB • Tailscale • Scrcpy%s   %s│%s\n' \
  "$SKY" "$RST" "$DIM" "$RST" "$SKY" "$RST"
printf '%s╰──────────────────────────────────────────────────────────────╯%s\n' "$SKY" "$RST"

# ------------------------------------------------------------------------------
# [1/5] Detect Linux Distribution & Environment
# ------------------------------------------------------------------------------
step_hdr "1/5" "Mendeteksi Sistem & Distro Linux"

DISTRO_NAME="Linux"
DISTRO_ID="unknown"
if [[ -r /etc/os-release ]]; then
  # shellcheck disable=SC1091
  source /etc/os-release
  DISTRO_ID="${ID:-unknown}"
  DISTRO_NAME="${PRETTY_NAME:-$DISTRO_ID}"
fi

IS_WSL=0
grep -qiE 'microsoft|wsl' /proc/version 2>/dev/null && IS_WSL=1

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

ui_ok "Distro      : ${WHT}${DISTRO_NAME}${RST}"
ui_info "Package Mgr : ${TEAL}${PKG_MGR}${RST}"
[[ "$IS_WSL" -eq 1 ]] && ui_info "Lingkungan  : ${AMB}WSL2 (Windows Subsystem for Linux)${RST}"

# ------------------------------------------------------------------------------
# [2/5] Check & Install Required Dependencies Automatically
# ------------------------------------------------------------------------------
step_hdr "2/5" "Memeriksa & Memasang Dependensi"

check_python_gtk() {
  python3 - <<'PY' >/dev/null 2>&1
import gi, cairo
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Gtk, Adw
PY
}

has_adb()      { command -v adb >/dev/null 2>&1 || [[ -x /opt/android-sdk/platform-tools/adb ]]; }
has_scrcpy()   { command -v scrcpy >/dev/null 2>&1; }
has_ts()       { command -v tailscale >/dev/null 2>&1; }
has_terminal() {
  for t in kitty alacritty ghostty wezterm konsole gnome-terminal xfce4-terminal foot xterm; do
    command -v "$t" >/dev/null 2>&1 && return 0
  done
  return 1
}

if [[ "$SKIP_DEPS" -eq 1 ]]; then
  ui_warn "Melewati instalasi paket sistem (--no-deps)."
else
  NEED_DEPS=0
  check_python_gtk || NEED_DEPS=1
  has_adb          || NEED_DEPS=1
  has_scrcpy       || NEED_DEPS=1
  has_ts           || NEED_DEPS=1
  has_terminal     || NEED_DEPS=1

  if [[ "$NEED_DEPS" -eq 0 ]]; then
    ui_ok "Seluruh dependensi utama sudah terpasang!"
  else
    ui_info "Mengunduh paket yang belum terpasang otomatis via ${PKG_MGR}..."
    case "$PKG_MGR" in
      pacman)
        PKGS=(python python-gobject python-cairo gtk4 libadwaita android-tools scrcpy tailscale curl tar)
        has_terminal || PKGS+=(kitty)
        sudo pacman -Sy --needed ${AUTO_YES:+--noconfirm} "${PKGS[@]}"
        if [[ "$IS_WSL" -eq 0 ]] && systemctl list-unit-files tailscaled.service >/dev/null 2>&1; then
          sudo systemctl enable --now tailscaled >/dev/null 2>&1 || true
          sudo tailscale set --operator="$USER" >/dev/null 2>&1 || true
        fi
        ;;
      apt)
        PKGS=(python3 python3-gi python3-gi-cairo gir1.2-gtk-4.0 gir1.2-adw-1 adb scrcpy curl tar)
        has_terminal || PKGS+=(kitty)
        sudo apt-get update
        sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${PKGS[@]}"
        if ! has_ts; then
          ui_info "Memasang Tailscale + Tailscale CLI resmi dari tailscale.com..."
          curl -fsSL https://tailscale.com/install.sh | sh
        fi
        [[ "$IS_WSL" -eq 0 ]] && sudo tailscale set --operator="$USER" >/dev/null 2>&1 || true
        ;;
      dnf)
        PKGS=(python3 python3-gobject python3-cairo gtk4 libadwaita android-tools curl tar)
        has_terminal || PKGS+=(kitty)
        sudo dnf install -y "${PKGS[@]}"
        if ! has_scrcpy; then
          sudo dnf install -y scrcpy || ui_warn "scrcpy belum tersedia di repo default Fedora (opsional: aktifkan RPMFusion / COPR zeno/scrcpy)."
        fi
        if ! has_ts; then
          ui_info "Memasang Tailscale + Tailscale CLI resmi dari tailscale.com..."
          curl -fsSL https://tailscale.com/install.sh | sh
        fi
        [[ "$IS_WSL" -eq 0 ]] && sudo tailscale set --operator="$USER" >/dev/null 2>&1 || true
        ;;
      zypper)
        PKGS=(python3 python3-gobject python3-gobject-cairo gtk4 typelib-1_0-Gtk-4_0 typelib-1_0-Adw-1 android-tools scrcpy tailscale curl tar)
        has_terminal || PKGS+=(kitty)
        sudo zypper --non-interactive install "${PKGS[@]}" || true
        [[ "$IS_WSL" -eq 0 ]] && sudo systemctl enable --now tailscaled >/dev/null 2>&1 || true
        [[ "$IS_WSL" -eq 0 ]] && sudo tailscale set --operator="$USER" >/dev/null 2>&1 || true
        ;;
      *)
        ui_warn "Package manager '${PKG_MGR}' tidak dikenali. Pasang manual: python3, gtk4, libadwaita, pygobject, pycairo, adb, scrcpy, tailscale."
        ;;
    esac
  fi
fi

# ------------------------------------------------------------------------------
# [3/5] Install Application Files & Launcher
# ------------------------------------------------------------------------------
step_hdr "3/5" "Memasang Aplikasi RIF STB Control"

rm -rf "$INSTALL_DIR"
mkdir -p "$INSTALL_DIR" "$BIN_DIR" "$APP_DIR"
cp -r "$SRC_DIR/main.py" "$SRC_DIR/rif_stb_control" "$SRC_DIR/assets" "$INSTALL_DIR/"
chmod +x "$INSTALL_DIR/main.py" "$INSTALL_DIR/rif_stb_control/scripts/stb-shell.sh"
ui_ok "File aplikasi disalin ke ${DIM}${INSTALL_DIR}${RST}"

cat > "$BIN_DIR/$APP_SLUG" <<EOF
#!/usr/bin/env bash
exec python3 "$INSTALL_DIR/main.py" "\$@"
EOF
chmod +x "$BIN_DIR/$APP_SLUG"
ui_ok "Perintah CLI dipasang di ${DIM}${BIN_DIR}/${APP_SLUG}${RST}"

# ------------------------------------------------------------------------------
# [4/5] Install Desktop Entry & Multi-Size Icons
# ------------------------------------------------------------------------------
step_hdr "4/5" "Memasang Ikon & Menu Aplikasi"

for sz in 48 64 128 256 512; do
  if [[ -f "$INSTALL_DIR/assets/rif-stb-control-${sz}.png" ]]; then
    mkdir -p "$ICON_BASE/${sz}x${sz}/apps"
    cp "$INSTALL_DIR/assets/rif-stb-control-${sz}.png" "$ICON_BASE/${sz}x${sz}/apps/$APP_SLUG.png"
  fi
done
if [[ -f "$INSTALL_DIR/assets/rif-stb-control.svg" ]]; then
  mkdir -p "$ICON_BASE/scalable/apps"
  cp "$INSTALL_DIR/assets/rif-stb-control.svg" "$ICON_BASE/scalable/apps/$APP_SLUG.svg"
fi

cat > "$APP_DIR/$APP_SLUG.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=RIF STB Control
GenericName=Multi-STB Fleet Manager
Comment=Kontrol & Manajemen Multi-STB Android TV (Tailscale, Scrcpy, APK, Terminal) • Developed by Ruang Rifai
Exec=$BIN_DIR/$APP_SLUG
Icon=$APP_SLUG
Terminal=false
Categories=Utility;Network;AudioVideo;System;
Keywords=rif stb control;ruang rifai;stb;b860;hg680;akari;scrcpy;adb;tailscale;remote;tv;android;
StartupNotify=true
StartupWMClass=id.ruangrifai.RifStbControl
EOF

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$APP_DIR" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$ICON_BASE" 2>/dev/null || true
ui_ok "Ikon modern & shortcut menu aplikasi terpasang"

# ------------------------------------------------------------------------------
# [5/5] Final Health Check & Summary Card
# ------------------------------------------------------------------------------
step_hdr "5/5" "Verifikasi Akhir"

if ! check_python_gtk; then
  ui_err "Modul Python GTK 4 / Libadwaita / PyCairo belum siap. Periksa pesan error di atas."
  exit 1
fi

check_row() {
  local label="$1"
  local ok="$2"
  if [[ "$ok" == "1" ]]; then
    printf '  %s✔%s  %-26s %sSiap%s\n' "$GRN$BOLD" "$RST" "$label" "$GRN" "$RST"
  else
    printf '  %s!%s  %-26s %sOpsional (belum terpasang)%s\n' "$AMB$BOLD" "$RST" "$label" "$AMB" "$RST"
  fi
}

check_row "GTK 4 + Libadwaita + Cairo" "1"
check_row "ADB (Platform Tools)"       "$(has_adb && echo 1 || echo 0)"
check_row "Scrcpy (Remote Layar)"      "$(has_scrcpy && echo 1 || echo 0)"
check_row "Tailscale + CLI (Remote Jauh)" "$(has_ts && echo 1 || echo 0)"
check_row "Terminal Emulator"          "$(has_terminal && echo 1 || echo 0)"

printf '\n%s╭──────────────────────────────────────────────────────────────╮%s\n' "$GRN" "$RST"
printf '%s│%s  %s✔ Instalasi %s selesai & siap dipakai!%s         %s│%s\n' \
  "$GRN" "$RST" "$GRN$BOLD" "$APP_NAME" "$RST" "$GRN" "$RST"
printf '%s├──────────────────────────────────────────────────────────────┤%s\n' "$GRN" "$RST"
printf '%s│%s  %sBuka dari Menu Aplikasi :%s %s%s%s                   %s│%s\n' \
  "$GRN" "$RST" "$DIM" "$RST" "$WHT$BOLD" "$APP_NAME" "$RST" "$GRN" "$RST"
printf '%s│%s  %sAtau lewat Terminal     :%s %srif-stb-control%s                   %s│%s\n' \
  "$GRN" "$RST" "$DIM" "$RST" "$SKY$BOLD" "$RST" "$GRN" "$RST"
printf '%s╰──────────────────────────────────────────────────────────────╯%s\n' "$GRN" "$RST"

if [[ ":$PATH:" != *":$BIN_DIR:"* ]]; then
  ui_warn "${BIN_DIR} belum ada di PATH shell kamu. Tambahkan: export PATH=\"\$HOME/.local/bin:\$PATH\""
fi
if has_ts && [[ "$IS_WSL" -eq 0 ]] && ! tailscale status >/dev/null 2>&1; then
  ui_info "Ingin remote STB beda kota? Login Tailscale dulu: ${SKY}sudo tailscale up${RST}"
fi
echo
