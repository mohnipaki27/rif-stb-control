#!/usr/bin/env bash
# RIF STB Control — Clean Uninstaller (Developed by Ruang Rifai)
set -euo pipefail

APP_SLUG="rif-stb-control"
INSTALL_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/$APP_SLUG"
BIN_FILE="$HOME/.local/bin/$APP_SLUG"
DESKTOP_FILE="${XDG_DATA_HOME:-$HOME/.local/share}/applications/$APP_SLUG.desktop"
ICON_BASE="${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor"
CONFIG_DIR="$HOME/.config/$APP_SLUG"
CACHE_DIR="$HOME/.cache/$APP_SLUG"

echo "Menghapus RIF STB Control..."
rm -rf "$INSTALL_DIR" "$BIN_FILE" "$DESKTOP_FILE"
for sz in 48 64 128 256 512; do
  rm -f "$ICON_BASE/${sz}x${sz}/apps/$APP_SLUG.png"
done
rm -f "$ICON_BASE/scalable/apps/$APP_SLUG.svg"

command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "${XDG_DATA_HOME:-$HOME/.local/share}/applications" 2>/dev/null || true
command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$ICON_BASE" 2>/dev/null || true

if [[ -d "$CONFIG_DIR" || -d "$CACHE_DIR" ]]; then
  read -r -p "Hapus juga daftar STB & cache lokal ($CONFIG_DIR)? [y/N] " ans
  if [[ "${ans,,}" == "y" ]]; then
    rm -rf "$CONFIG_DIR" "$CACHE_DIR"
    echo "Konfigurasi & cache dihapus."
  else
    echo "Daftar STB kamu di $CONFIG_DIR tetap dipertahankan."
  fi
fi

echo "RIF STB Control berhasil di-uninstall."
