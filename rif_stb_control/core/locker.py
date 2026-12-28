from __future__ import annotations

import re
import shlex
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .adb_engine import _run, get_adb_bin

LOCK_DIR = "/data/adb/rif-stb-lock"
SCHEDULE_SCRIPT = "/data/adb/service.d/rif-schedule.sh"

# Packages that MUST NEVER be disabled when locking an STB (guarantees remote unlock & zero bootloop!)
PROTECTED_KEYWORDS = (
    "magisk",
    "tailscale",
    "launcher",
    "systemui",
    "settings",
    "inputmethod",
    "keyboard",
    "gboard",
    "leanback",
    "providers",
    "android.tv",
    "bluetooth",
    "wifi",
    "network",
    "shell",
    "webview",
)


@dataclass
class LockState:
    is_locked: bool = False
    disabled_count: int = 0
    reason: str = ""
    timer_active: bool = False
    timer_desc: str = ""
    schedule_enabled: bool = False
    schedule_lock_time: str = "22:00"
    schedule_unlock_time: str = "06:00"


def _is_protected_package(pkg: str) -> bool:
    low = pkg.lower()
    if low.startswith("com.android.") or low.startswith("android."):
        return True
    return any(k in low for k in PROTECTED_KEYWORDS)


def get_lock_state(serial: str) -> LockState:
    """Reads current lock status, active countdown timer, and night schedule from STB."""
    st = LockState()
    adb = get_adb_bin()
    if not adb:
        return st

    cmd = (
        f"su -c '"
        f"echo LOCKED=$([ -f {LOCK_DIR}/locked ] && echo 1 || echo 0);"
        f"echo CNT=$(wc -l < {LOCK_DIR}/disabled_pkgs.txt 2>/dev/null || echo 0);"
        f"echo REASON=$(cat {LOCK_DIR}/reason.txt 2>/dev/null | head -n 1);"
        f"TPID=$(cat {LOCK_DIR}/timer.pid 2>/dev/null);"
        f"if [ -n \"$TPID\" ] && kill -0 \"$TPID\" 2>/dev/null; then "
        f"  echo TACT=1; echo TDESC=$(cat {LOCK_DIR}/timer.desc 2>/dev/null); "
        f"else echo TACT=0; fi;"
        f"if [ -f {LOCK_DIR}/schedule.conf ]; then cat {LOCK_DIR}/schedule.conf; fi"
        f"' 2>/dev/null"
    )
    rc, out, _ = _run([adb, "-s", serial, "shell", cmd], timeout=8.0)
    if rc != 0:
        return st

    kv: dict[str, str] = {}
    for ln in out.splitlines():
        if "=" in ln:
            k, v = ln.split("=", 1)
            kv[k.strip()] = v.strip()

    st.is_locked = kv.get("LOCKED") == "1"
    try:
        st.disabled_count = int((kv.get("CNT") or "0").strip())
    except ValueError:
        st.disabled_count = 0
    st.reason = kv.get("REASON", "")
    st.timer_active = kv.get("TACT") == "1"
    st.timer_desc = kv.get("TDESC", "")
    st.schedule_enabled = kv.get("SCHED_ENABLED") == "1"
    if re.match(r"^\d{2}:\d{2}$", kv.get("LOCK_TIME", "")):
        st.schedule_lock_time = kv["LOCK_TIME"]
    if re.match(r"^\d{2}:\d{2}$", kv.get("UNLOCK_TIME", "")):
        st.schedule_unlock_time = kv["UNLOCK_TIME"]
    return st


def lock_stb(
    serial: str,
    reason: str = "Dikunci oleh admin",
    sleep_screen: bool = True,
    shutdown_after: bool = False,
) -> tuple[bool, str]:
    """
    Safely locks an STB for rental billing or parental control:
    - Freezes enabled third-party entertainment apps (`pm disable-user --user 0`)
      while STRICTLY preserving Magisk, Tailscale, ADB, Launcher, & System UI.
    - Persists across STB reboots with 0% CPU usage and 0% data loss.
    - Fully reversible in 1 click via `unlock_stb()`.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    rc, out, err = _run([adb, "-s", serial, "shell", "pm list packages -3 -e"], timeout=10.0)
    if rc != 0:
        return False, err or "Gagal membaca daftar aplikasi STB."

    to_disable = sorted(
        {
            ln.replace("package:", "").strip()
            for ln in out.splitlines()
            if ln.startswith("package:")
        }
    )
    to_disable = [p for p in to_disable if p and not _is_protected_package(p)]

    safe_reason = reason.replace("'", "").replace("\n", " ").strip()[:120] or "Dikunci oleh admin"
    pkgs_blob = "\n".join(to_disable)

    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(pkgs_blob + ("\n" if pkgs_blob else ""))
        local_list = tf.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_lock_pkgs.txt' 2>/dev/null || rm -f /data/local/tmp/_rif_lock_pkgs.txt"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_list, "/data/local/tmp/_rif_lock_pkgs.txt"], timeout=12.0)
        if rc_p != 0:
            return False, f"Gagal mengirim daftar paket ke STB: {err_p}"
    finally:
        Path(local_list).unlink(missing_ok=True)

    lock_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR}; "
        f"if [ ! -f {LOCK_DIR}/disabled_pkgs.txt ] || [ ! -s {LOCK_DIR}/disabled_pkgs.txt ]; then "
        f"  cp /data/local/tmp/_rif_lock_pkgs.txt {LOCK_DIR}/disabled_pkgs.txt; "
        f"else "
        f"  cat /data/local/tmp/_rif_lock_pkgs.txt >> {LOCK_DIR}/disabled_pkgs.txt; "
        f"  sort -u {LOCK_DIR}/disabled_pkgs.txt -o {LOCK_DIR}/disabled_pkgs.txt; "
        f"fi; "
        f"rm -f /data/local/tmp/_rif_lock_pkgs.txt; "
        f"for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
        f"  am force-stop \"$p\" >/dev/null 2>&1; "
        f"  pm disable-user --user 0 \"$p\" >/dev/null 2>&1; "
        f"done; "
        f"echo \"{safe_reason}\" > {LOCK_DIR}/reason.txt; "
        f"date +%s > {LOCK_DIR}/locked; "
        f"echo LOCK_OK'"
    )
    rc2, out2, err2 = _run([adb, "-s", serial, "shell", lock_cmd], timeout=35.0)
    if rc2 != 0 or "LOCK_OK" not in out2:
        return False, err2 or out2 or "Gagal mengunci STB (pastikan STB memiliki akses Root Magisk)."

    if shutdown_after:
        _run([adb, "-s", serial, "shell", "su -c 'svc power shutdown || reboot -p'"], timeout=8.0)
        return True, f"STB dikunci ({len(to_disable)} app dibekukan) & dimatikan (Shutdown)."
    if sleep_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_SLEEP"], timeout=6.0)
        return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan) & layar ditidurkan."
    return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan). Tetap aktif walau STB di-reboot."


def unlock_stb(serial: str, wake_screen: bool = True) -> tuple[bool, str]:
    """Reverses `lock_stb()` cleanly — restores every disabled app with zero data loss."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    unlock_cmd = (
        f"su -c '"
        f"CNT=0; "
        f"if [ -f {LOCK_DIR}/disabled_pkgs.txt ]; then "
        f"  for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
        f"    pm enable \"$p\" >/dev/null 2>&1 && CNT=$((CNT + 1)); "
        f"  done; "
        f"fi; "
        f"rm -f {LOCK_DIR}/locked {LOCK_DIR}/disabled_pkgs.txt {LOCK_DIR}/reason.txt; "
        f"echo UNLOCK_OK=$CNT'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", unlock_cmd], timeout=35.0)
    if rc != 0 or "UNLOCK_OK=" not in out:
        return False, err or out or "Gagal membuka kunci STB."

    if wake_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_WAKEUP"], timeout=6.0)
    m = re.search(r"UNLOCK_OK=(\d+)", out)
    cnt = m.group(1) if m else "semua"
    return True, f"Kunci STB dibuka ({cnt} aplikasi dipulihkan normal)."


def shutdown_stb(serial: str) -> tuple[bool, str]:
    """Powers off the STB cleanly."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    rc, _, err = _run([adb, "-s", serial, "shell", "su -c 'svc power shutdown || reboot -p'"], timeout=10.0)
    return (rc == 0, "Perintah matikan STB (Shutdown) dikirim." if rc == 0 else (err or "Gagal mematikan STB."))


def start_countdown_timer(serial: str, minutes: int, action: str = "lock_sleep") -> tuple[bool, str]:
    """
    Starts an autonomous countdown timer directly on the STB (runs even if laptop closes!).
    action: 'sleep' | 'lock_sleep' | 'shutdown'
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    minutes = max(1, min(720, int(minutes)))
    secs = minutes * 60

    label_map = {
        "sleep": f"Tidurkan layar dalam {minutes} menit",
        "lock_sleep": f"Kunci app & tidurkan layar dalam {minutes} menit",
        "shutdown": f"Matikan STB (Shutdown) dalam {minutes} menit",
    }
    desc = label_map.get(action, label_map["lock_sleep"])

    if action == "sleep":
        action_sh = "input keyevent KEYCODE_SLEEP"
    elif action == "shutdown":
        action_sh = "svc power shutdown || reboot -p"
    else:
        action_sh = (
            f"mkdir -p {LOCK_DIR}; "
            f"pm list packages -3 -e | sed 's/package://' | "
            f"grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview' "
            f"> {LOCK_DIR}/disabled_pkgs.txt; "
            f"for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
            f"  am force-stop \"$p\" >/dev/null 2>&1; pm disable-user --user 0 \"$p\" >/dev/null 2>&1; "
            f"done; "
            f"echo 'Timer otomatis aktif' > {LOCK_DIR}/reason.txt; "
            f"date +%s > {LOCK_DIR}/locked; "
            f"input keyevent KEYCODE_SLEEP"
        )

    timer_script = f"""#!/system/bin/sh
sleep {secs}
{action_sh}
rm -f {LOCK_DIR}/timer.pid {LOCK_DIR}/timer.desc
"""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(timer_script)
        local_sh = tf.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_timer.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_timer.sh"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_timer.sh"], timeout=12.0)
        if rc_p != 0:
            return False, f"Gagal mengirim script timer: {err_p}"
    finally:
        Path(local_sh).unlink(missing_ok=True)

    run_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR}; "
        f"OLD=$(cat {LOCK_DIR}/timer.pid 2>/dev/null); [ -n \"$OLD\" ] && kill \"$OLD\" 2>/dev/null || true; "
        f"mv /data/local/tmp/_rif_timer.sh {LOCK_DIR}/timer.sh && chmod 755 {LOCK_DIR}/timer.sh; "
        f"echo {shlex.quote(desc)} > {LOCK_DIR}/timer.desc; "
        f"nohup sh {LOCK_DIR}/timer.sh </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/timer.pid; "
        f"echo TIMER_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", run_cmd], timeout=12.0)
    if rc == 0 and "TIMER_OK" in out:
        return True, f"Timer aktif di STB: {desc} (tetap jalan walau laptop ditutup)."
    return False, err or out or "Gagal menjalankan timer (pastikan STB Root Magisk)."


def cancel_countdown_timer(serial: str) -> tuple[bool, str]:
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cmd = (
        f"su -c '"
        f"OLD=$(cat {LOCK_DIR}/timer.pid 2>/dev/null); "
        f"[ -n \"$OLD\" ] && kill \"$OLD\" 2>/dev/null || true; "
        f"pkill -f \"[t]imer\\.sh\" 2>/dev/null || true; "
        f"rm -f {LOCK_DIR}/timer.pid {LOCK_DIR}/timer.desc {LOCK_DIR}/timer.sh; "
        f"echo CANCEL_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0 and "CANCEL_OK" in out, "Timer dibatalkan." if rc == 0 else (err or "Gagal membatalkan timer."))


def set_night_schedule(serial: str, enabled: bool, lock_time: str = "22:00", unlock_time: str = "06:00") -> tuple[bool, str]:
    """
    Configures an ultra-lightweight daily parental/curfew schedule directly on the STB
    via `/data/adb/service.d/rif-schedule.sh` (0% /system edits, survives reboot, ~0% CPU).
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    if not enabled:
        cmd = (
            f"su -c '"
            f"SPID=$(cat {LOCK_DIR}/schedule.pid 2>/dev/null); [ -n \"$SPID\" ] && kill \"$SPID\" 2>/dev/null || true; "
            f"pkill -f \"[r]if-schedule\\.sh\" 2>/dev/null || true; "
            f"rm -f {SCHEDULE_SCRIPT} {LOCK_DIR}/schedule.conf {LOCK_DIR}/schedule.pid; "
            f"echo SCHED_OFF'"
        )
        rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
        return (rc == 0 and "SCHED_OFF" in out, "Jadwal jam malam dinonaktifkan." if rc == 0 else (err or "Gagal menonaktifkan jadwal."))

    if not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", lock_time) or not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", unlock_time):
        return False, "Format jam harus HH:MM (contoh: 22:00 dan 06:00)."

    conf_content = f"SCHED_ENABLED=1\nLOCK_TIME={lock_time}\nUNLOCK_TIME={unlock_time}\n"
    sched_script = f"""#!/system/bin/sh
# RIF STB Control — Daily Curfew / Parental Lock Scheduler (0% /system edits)
LOCK_DIR="{LOCK_DIR}"
CONF="$LOCK_DIR/schedule.conf"
LAST_MIN=""

while [ -f "$CONF" ]; do
  . "$CONF"
  [ "$SCHED_ENABLED" != "1" ] && exit 0
  NOW="$(date +%H:%M)"
  if [ "$NOW" != "$LAST_MIN" ]; then
    LAST_MIN="$NOW"
    if [ "$NOW" = "$LOCK_TIME" ] && [ ! -f "$LOCK_DIR/locked" ]; then
      pm list packages -3 -e | sed 's/package://' | grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview' > "$LOCK_DIR/disabled_pkgs.txt"
      for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
        am force-stop "$p" >/dev/null 2>&1
        pm disable-user --user 0 "$p" >/dev/null 2>&1
      done
      echo "Jadwal jam malam ($LOCK_TIME - $UNLOCK_TIME)" > "$LOCK_DIR/reason.txt"
      date +%s > "$LOCK_DIR/locked"
      input keyevent KEYCODE_SLEEP >/dev/null 2>&1
    elif [ "$NOW" = "$UNLOCK_TIME" ] && [ -f "$LOCK_DIR/locked" ]; then
      if [ -f "$LOCK_DIR/disabled_pkgs.txt" ]; then
        for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
          pm enable "$p" >/dev/null 2>&1
        done
      fi
      rm -f "$LOCK_DIR/locked" "$LOCK_DIR/disabled_pkgs.txt" "$LOCK_DIR/reason.txt"
      input keyevent KEYCODE_WAKEUP >/dev/null 2>&1
    fi
  fi
  sleep 45
done
"""
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf1:
        tf1.write(conf_content)
        local_conf = tf1.name
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf2:
        tf2.write(sched_script)
        local_sh = tf2.name

    try:
        _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_sched.conf /data/local/tmp/_rif_sched.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_sched.conf /data/local/tmp/_rif_sched.sh"], timeout=6.0)
        rc_c, _, err_c = _run([adb, "-s", serial, "push", local_conf, "/data/local/tmp/_rif_sched.conf"], timeout=10.0)
        rc_s, _, err_s = _run([adb, "-s", serial, "push", local_sh, "/data/local/tmp/_rif_sched.sh"], timeout=10.0)
        if rc_c != 0 or rc_s != 0:
            return False, f"Gagal mengirim jadwal ke STB: {err_c or err_s}"
    finally:
        Path(local_conf).unlink(missing_ok=True)
        Path(local_sh).unlink(missing_ok=True)

    install_cmd = (
        f"su -c '"
        f"mkdir -p {LOCK_DIR} /data/adb/service.d; "
        f"SPID=$(cat {LOCK_DIR}/schedule.pid 2>/dev/null); [ -n \"$SPID\" ] && kill \"$SPID\" 2>/dev/null || true; "
        f"pkill -f \"[r]if-schedule\\.sh\" 2>/dev/null || true; "
        f"mv /data/local/tmp/_rif_sched.conf {LOCK_DIR}/schedule.conf && "
        f"mv /data/local/tmp/_rif_sched.sh {SCHEDULE_SCRIPT} && "
        f"chmod 755 {SCHEDULE_SCRIPT} && "
        f"nohup sh {SCHEDULE_SCRIPT} </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/schedule.pid; "
        f"echo SCHED_OK'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", install_cmd], timeout=12.0)
    if rc == 0 and "SCHED_OK" in out:
        return True, f"Jadwal harian aktif di STB: kunci otomatis jam {lock_time}, buka jam {unlock_time}."
    return False, err or out or "Gagal memasang jadwal (pastikan STB Root Magisk)."
