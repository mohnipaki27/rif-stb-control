#!/usr/bin/env bash
set -u

SERIAL="${1:-}"
MODE="${2:-auto}"
DEVICE_NAME="${3:-STB Android}"
ADB_BIN="${4:-}"

if [[ -z "$SERIAL" ]]; then
  printf '\033[1;31mUsage: stb-shell.sh <ip:port> [root|user|auto] [device_name] [adb_bin]\033[0m\n'
  exit 1
fi

if [[ -z "$ADB_BIN" || ! -x "$ADB_BIN" ]]; then
  ADB_BIN="$(command -v adb 2>/dev/null || true)"
  if [[ -z "$ADB_BIN" && -x /opt/android-sdk/platform-tools/adb ]]; then
    ADB_BIN="/opt/android-sdk/platform-tools/adb"
  fi
fi

if [[ -z "$ADB_BIN" ]]; then
  printf '\033[1;31mADB tidak ditemukan di PATH. Jalankan ./install.sh terlebih dahulu.\033[0m\n'
  read -r _
  exit 1
fi

clear
printf '\033[90m──────────────────────────────────────────────────────────────────\033[0m\n'
printf '  \033[1;37mRIF STB Control\033[0m  \033[90m•\033[0m  \033[36mDeveloped by Ruang Rifai\033[0m\n'
printf '  \033[90mPerangkat:\033[0m \033[1;37m%s\033[0m  \033[90m│\033[0m  \033[36m%s\033[0m\n' "$DEVICE_NAME" "$SERIAL"
printf '  \033[90mPerintah cepat: ll  •  ts status  •  df -h  •  top  •  exit\033[0m\n'
printf '\033[90m──────────────────────────────────────────────────────────────────\033[0m\n\n'

"$ADB_BIN" connect "$SERIAL" >/dev/null 2>&1

if ! "$ADB_BIN" -s "$SERIAL" get-state >/dev/null 2>&1; then
  printf '\033[1;31mGagal terhubung ke %s.\033[0m\n' "$SERIAL"
  printf '\033[90mPastikan STB menyala dan koneksi LAN / Tailscale aktif. Tekan Enter untuk menutup...\033[0m'
  read -r _
  exit 1
fi

# Detect root automatically when MODE=auto or MODE=root
USE_ROOT="0"
if [[ "$MODE" == "root" || "$MODE" == "auto" ]]; then
  if "$ADB_BIN" -s "$SERIAL" shell 'su -c id 2>/dev/null' 2>/dev/null | grep -q 'uid=0'; then
    USE_ROOT="1"
  fi
fi

"$ADB_BIN" -s "$SERIAL" shell 'cat << "EOF" > /data/local/tmp/.rif_mkshrc
export TERM=xterm-256color
export HOME=/data/local/tmp
alias ll="ls -la"
if [ -x /data/adb/tailscale/tailscale ]; then
  alias ts="/data/adb/tailscale/tailscale --socket=/data/adb/tailscale/tailscaled.sock"
fi
ESC=$(printf "\033")
if [ "$(id -u)" = "0" ]; then
  PS1="${ESC}[1;37mrif-stb${ESC}[90m:${ESC}[1;36m\$PWD ${ESC}[1;32m# ${ESC}[0m"
else
  PS1="${ESC}[1;37mrif-stb${ESC}[90m:${ESC}[1;36m\$PWD ${ESC}[90m\$ ${ESC}[0m"
fi
EOF' >/dev/null 2>&1

if [[ "$USE_ROOT" == "1" ]]; then
  printf '\033[1;32m[ROOT Magisk aktif]\033[0m\n\n'
  "$ADB_BIN" -s "$SERIAL" shell -t 'su -c "ENV=/data/local/tmp/.rif_mkshrc TERM=xterm-256color /system/bin/sh -i"'
else
  printf '\033[1;36m[Shell User]\033[0m\n\n'
  "$ADB_BIN" -s "$SERIAL" shell -t 'ENV=/data/local/tmp/.rif_mkshrc TERM=xterm-256color /system/bin/sh -i'
fi

printf '\n\033[90mSesi berakhir. Tekan Enter untuk menutup...\033[0m'
read -r _
