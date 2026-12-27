#!/usr/bin/env bash
# Pre-Push Privacy & Secret Audit for RIF STB Control
# Ensures ZERO private Tailscale auth keys, personal IPs, or personal paths exist in the repository.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
FAIL=0

check_pattern() {
  local label="$1"
  local pattern="$2"
  local hits
  hits="$(grep -rnE --exclude-dir=.git --exclude-dir=__pycache__ --exclude='audit_privacy.sh' "$pattern" "$REPO_DIR" | grep -v '100\.64\.0\.0/10' || true)"
  if [[ -n "$hits" ]]; then
    printf '\033[1;31m[LEAK DETECTED]\033[0m %s:\n%s\n\n' "$label" "$hits"
    FAIL=1
  else
    printf '\033[1;32m[CLEAN]\033[0m %s\n' "$label"
  fi
}

echo "Menjalankan Audit Privasi & Keamanan pada: $REPO_DIR"
echo "----------------------------------------------------------------"
check_pattern "Tailscale Auth Keys (tskey-auth-XXXX)" 'tskey-auth-[A-Za-z0-9]{8,}'
check_pattern "Tailscale API Keys (tskey-api-XXXX)"   'tskey-api-[A-Za-z0-9]{8,}'
check_pattern "Hardcoded personal Tailscale IP (100.x.x.x)" '100\.(6[4-9]|[7-9][0-9]|1[0-1][0-9]|12[0-7])\.[0-9]{1,3}\.[0-9]{1,3}'
check_pattern "Hardcoded personal user home path"     '/home/[a-zA-Z0-9._-]+/'
check_pattern "Hardcoded personal email"              '[a-zA-Z0-9._%+-]+@gmail\.com'

PRIVATE_FILES="$(find "$REPO_DIR" -maxdepth 4 -not -path '*/.git/*' \( -name 'devices.json' -o -name 'config.json' -o -name '*.key' -o -name '.env' \) || true)"
if [[ -n "$PRIVATE_FILES" ]]; then
  printf '\033[1;31m[LEAK DETECTED]\033[0m Private config/key files inside repo:\n%s\n\n' "$PRIVATE_FILES"
  FAIL=1
else
  printf '\033[1;32m[CLEAN]\033[0m No private config/key files committed inside repo\n'
fi

echo "----------------------------------------------------------------"
if [[ "$FAIL" -ne 0 ]]; then
  printf '\033[1;31mAUDIT GAGAL! Bersihkan temuan di atas sebelum push ke GitHub.\033[0m\n'
  exit 1
fi
printf '\033[1;32mAUDIT LOLOS 100%%! Repo bersih dari kunci rahasia & data pribadi.\033[0m\n'
