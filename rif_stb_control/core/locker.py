from __future__ import annotations

import html
import re
import shlex
import tempfile
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Optional

from .adb_engine import _run, get_adb_bin

LOCK_DIR = "/data/adb/rif-stb-lock"
SCHEDULE_SCRIPT = "/data/adb/service.d/rif-schedule.sh"
BANNER_BOOT_SCRIPT = "/data/adb/service.d/99-rif-billing-banner.sh"
BANNER_HTML_PATH = "/sdcard/rif_billing_banner.html"
NOTICE_HTML_PATH = "/sdcard/rif_tv_notice.html"

# Packages that MUST NEVER be disabled when locking an STB (guarantees remote unlock, banner viewer & zero bootloop!)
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
    "htmlviewer",
    "tvwebbrowser",
)


@dataclass
class LockState:
    is_locked: bool = False
    lock_mode: str = ""  # "" | "sleep" | "banner"
    banner_active: bool = False
    disabled_count: int = 0
    disabled_packages: list[str] = field(default_factory=list)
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


def render_tv_notice_html(
    title: str,
    message: str,
    *,
    theme: str = "billing",  # "billing" | "announcement"
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    footer_note: str = "",
) -> str:
    """Renders a self-contained, zero-CDN, TV-readable HTML5 fullscreen notice banner."""
    e = html.escape
    is_billing = theme == "billing"
    accent = "#ef4444" if is_billing else "#38bdf8"
    accent_soft = "rgba(239, 68, 68, 0.16)" if is_billing else "rgba(56, 189, 248, 0.16)"
    accent_border = "rgba(248, 113, 113, 0.55)" if is_billing else "rgba(56, 189, 248, 0.50)"
    badge_txt = "TAGIHAN JATUH TEMPO • LAYANAN DIKUNCI" if is_billing else "PENGUMUMAN ADMIN STB"
    icon_svg = (
        '<svg width="46" height="46" viewBox="0 0 24 24" fill="none" stroke="#f87171" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="11" width="18" height="11" rx="2"/>'
        '<path d="M7 11V7a5 5 0 0 1 10 0v4"/></svg>'
        if is_billing
        else '<svg width="46" height="46" viewBox="0 0 24 24" fill="none" stroke="#38bdf8" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"><path d="M18 8A6 6 0 0 0 6 8c0 7-3 9-3 9h18s-3-2-3-9"/>'
        '<path d="M13.73 21a2 2 0 0 1-3.46 0"/></svg>'
    )

    meta_cards = []
    if customer_name:
        meta_cards.append(f'<div class="mcard"><div class="mk">PERANGKAT / PELANGGAN</div><div class="mv">{e(customer_name)}</div></div>')
    if due_date_text and due_date_text != "—":
        meta_cards.append(f'<div class="mcard"><div class="mk">JATUH TEMPO</div><div class="mv warn">{e(due_date_text)}</div></div>')
    if amount_text and amount_text != "—":
        meta_cards.append(f'<div class="mcard"><div class="mk">TAGIHAN SEWA</div><div class="mv">{e(amount_text)}</div></div>')
    meta_html = f'<div class="mgrid">{"".join(meta_cards)}</div>' if meta_cards else ""

    contact_html = ""
    if admin_contact:
        contact_html = (
            f'<div class="contact">'
            f'<div class="ck">KONTAK & PEMBAYARAN ({e(admin_name or "Admin")})</div>'
            f'<div class="cv">{e(admin_contact)}</div>'
            f'</div>'
        )

    now_str = datetime.now().strftime("%d/%m/%Y %H:%M")
    foot = footer_note or (
        "Perangkat tetap menyala. Layanan otomatis aktif kembali setelah pembayaran dikonfirmasi admin."
        if is_billing
        else "Tekan tombol Back atau Home pada remote TV untuk menutup pesan ini."
    )

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(title)}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  html, body {{
    width: 100%; height: 100%; overflow: hidden;
    background: radial-gradient(circle at 20% 20%, #152238 0%, #090e18 70%, #060a12 100%);
    color: #f8fafc;
    font-family: "Roboto", "Noto Sans", system-ui, -apple-system, sans-serif;
    display: flex; align-items: center; justify-content: center;
  }}
  .card {{
    width: 88vw; max-width: 1060px;
    background: rgba(15, 23, 38, 0.94);
    border: 2px solid {accent_border};
    border-radius: 26px;
    padding: 40px 48px;
    box-shadow: 0 24px 70px rgba(0,0,0,0.65);
  }}
  .top {{ display: flex; align-items: center; gap: 20px; margin-bottom: 24px; }}
  .ico {{
    width: 78px; height: 78px; border-radius: 20px;
    background: {accent_soft}; border: 1.5px solid {accent_border};
    display: flex; align-items: center; justify-content: center; flex-shrink: 0;
  }}
  .badge {{
    display: inline-block; padding: 7px 16px; border-radius: 999px;
    background: {accent_soft}; border: 1px solid {accent_border};
    color: {accent}; font-size: 16px; font-weight: 800; letter-spacing: 1.2px;
    margin-bottom: 10px;
  }}
  h1 {{ font-size: 38px; font-weight: 900; letter-spacing: -0.5px; color: #ffffff; line-height: 1.15; }}
  .msg {{
    font-size: 24px; line-height: 1.5; color: #cbd5e1;
    margin: 18px 0 26px 0;
  }}
  .mgrid {{
    display: flex; flex-wrap: wrap; gap: 16px; margin-bottom: 24px;
  }}
  .mcard {{
    flex: 1 1 220px;
    background: rgba(255,255,255,0.04);
    border: 1px solid rgba(148,163,184,0.22);
    border-radius: 16px; padding: 16px 20px;
  }}
  .mk {{ font-size: 13px; font-weight: 700; color: #94a3b8; letter-spacing: 0.9px; margin-bottom: 6px; }}
  .mv {{ font-size: 24px; font-weight: 800; color: #f8fafc; }}
  .mv.warn {{ color: #fbbf24; }}
  .contact {{
    background: rgba(16, 185, 129, 0.12);
    border: 1.5px solid rgba(52, 211, 153, 0.45);
    border-radius: 18px; padding: 18px 24px; margin-bottom: 22px;
  }}
  .ck {{ font-size: 14px; font-weight: 800; color: #34d399; letter-spacing: 0.8px; margin-bottom: 6px; }}
  .cv {{ font-size: 26px; font-weight: 800; color: #ecfdf5; }}
  .foot {{
    display: flex; justify-content: space-between; align-items: center;
    padding-top: 16px; border-top: 1px solid rgba(148,163,184,0.18);
    font-size: 16px; color: #94a3b8;
  }}
  .brand {{ color: #64748b; font-weight: 700; }}
</style>
</head>
<body>
  <div class="card">
    <div class="top">
      <div class="ico">{icon_svg}</div>
      <div>
        <div class="badge">{badge_txt}</div>
        <h1>{e(title)}</h1>
      </div>
    </div>
    <div class="msg">{e(message)}</div>
    {meta_html}
    {contact_html}
    <div class="foot">
      <div>{e(foot)}</div>
      <div class="brand">RIF STB Control • {now_str}</div>
    </div>
  </div>
</body>
</html>
"""


def _launch_html_on_tv_cmd(remote_html_path: str) -> str:
    """Builds a safe shell command to display an HTML banner fullscreen on Android TV (HTMLViewer -> Browser fallback)."""
    q_path = shlex.quote(remote_html_path)
    return (
        f"chmod 644 {q_path} 2>/dev/null; "
        f"pm grant com.android.htmlviewer android.permission.READ_EXTERNAL_STORAGE >/dev/null 2>&1 || true; "
        f"input keyevent KEYCODE_WAKEUP >/dev/null 2>&1; "
        f"if pm path com.android.htmlviewer >/dev/null 2>&1; then "
        f"  am force-stop com.android.htmlviewer >/dev/null 2>&1; "
        f"  am start -n com.android.htmlviewer/.HTMLViewerActivity -a android.intent.action.VIEW "
        f"    -d 'file://{remote_html_path}' -t 'text/html' --activity-clear-top >/dev/null 2>&1 && echo VIEW_HTML_OK; "
        f"elif pm path com.phlox.tvwebbrowser >/dev/null 2>&1; then "
        f"  am start -p com.phlox.tvwebbrowser -a android.intent.action.VIEW -d 'file://{remote_html_path}' >/dev/null 2>&1 && echo VIEW_BROWSER_OK; "
        f"else "
        f"  am start -a android.intent.action.VIEW -d 'file://{remote_html_path}' -t 'text/html' >/dev/null 2>&1 && echo VIEW_FALLBACK_OK; "
        f"fi"
    )


def show_tv_banner(
    serial: str,
    title: str,
    message: str,
    *,
    theme: str = "announcement",
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    remote_path: str = NOTICE_HTML_PATH,
) -> tuple[bool, str]:
    """Displays a crisp fullscreen HTML banner directly on the TV screen without touching /system."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    doc = render_tv_notice_html(
        title=title.strip() or "Pesan Admin STB",
        message=message.strip() or "Pemberitahuan dari admin perangkat STB.",
        theme=theme,
        customer_name=customer_name,
        due_date_text=due_date_text,
        amount_text=amount_text,
        admin_name=admin_name,
        admin_contact=admin_contact,
    )
    with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tf:
        tf.write(doc)
        local_html = tf.name

    try:
        _run([adb, "-s", serial, "shell", f"su -c 'rm -f {remote_path}' 2>/dev/null || rm -f {remote_path}"], timeout=6.0)
        rc_p, _, err_p = _run([adb, "-s", serial, "push", local_html, remote_path], timeout=12.0)
        if rc_p != 0:
            return False, f"Gagal mengirim banner ke STB: {err_p}"
    finally:
        Path(local_html).unlink(missing_ok=True)

    launch_sh = _launch_html_on_tv_cmd(remote_path)
    rc, out, err = _run([adb, "-s", serial, "shell", f"su -c {shlex.quote(launch_sh)} 2>/dev/null || ({launch_sh})"], timeout=12.0)
    if rc == 0 and any(tok in out for tok in ("VIEW_HTML_OK", "VIEW_BROWSER_OK", "VIEW_FALLBACK_OK")):
        return True, "Banner berhasil ditampilkan di layar TV!"
    return False, err or out or "Gagal menampilkan banner di layar TV (viewer HTML tidak ditemukan)."


def dismiss_tv_banner(serial: str) -> tuple[bool, str]:
    """Closes any displayed TV notice/billing banner and returns the TV to Home."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."
    cmd = (
        f"su -c '"
        f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
        f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
        f"rm -f {BANNER_BOOT_SCRIPT} {LOCK_DIR}/banner.pid {LOCK_DIR}/billing_banner {BANNER_HTML_PATH} {NOTICE_HTML_PATH}; "
        f"svc power stayon false >/dev/null 2>&1 || true; "
        f"am force-stop com.android.htmlviewer >/dev/null 2>&1 || true; "
        f"input keyevent KEYCODE_HOME >/dev/null 2>&1; "
        f"echo DISMISS_OK' 2>/dev/null || "
        f"(am force-stop com.android.htmlviewer >/dev/null 2>&1; rm -f {NOTICE_HTML_PATH} {BANNER_HTML_PATH}; input keyevent KEYCODE_HOME; echo DISMISS_OK)"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", cmd], timeout=10.0)
    return (rc == 0 and "DISMISS_OK" in out, "Banner TV ditutup & kembali ke Home." if rc == 0 else (err or "Gagal menutup banner TV."))


def get_lock_state(serial: str) -> LockState:
    """Reads current lock status, lock mode (sleep/banner), disabled packages, countdown timer, and night schedule from STB."""
    st = LockState()
    adb = get_adb_bin()
    if not adb:
        return st

    cmd = (
        f"su -c '"
        f"echo LOCKED=$([ -f {LOCK_DIR}/locked ] && echo 1 || echo 0);"
        f"echo MODE=$(cat {LOCK_DIR}/lock_mode 2>/dev/null | head -n 1);"
        f"echo BANNER=$([ -f {LOCK_DIR}/billing_banner ] && echo 1 || echo 0);"
        f"echo CNT=$(wc -l < {LOCK_DIR}/disabled_pkgs.txt 2>/dev/null || echo 0);"
        f"echo REASON=$(cat {LOCK_DIR}/reason.txt 2>/dev/null | head -n 1);"
        f"echo PKGS=$(tr \"\\n\" \",\" < {LOCK_DIR}/disabled_pkgs.txt 2>/dev/null);"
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
    st.banner_active = kv.get("BANNER") == "1"
    st.lock_mode = kv.get("MODE") or ("banner" if st.banner_active else ("sleep" if st.is_locked else ""))
    try:
        st.disabled_count = int((kv.get("CNT") or "0").strip())
    except ValueError:
        st.disabled_count = 0
    raw_pkgs = kv.get("PKGS", "")
    st.disabled_packages = [p.strip() for p in raw_pkgs.split(",") if p.strip()]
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
    *,
    billing_banner: bool = False,
    banner_title: str = "LAYANAN STB DITANGGUHKAN",
    banner_message: str = "Masa sewa STB Anda telah berakhir. Silakan lakukan pembayaran agar layanan aktif kembali.",
    customer_name: str = "",
    due_date_text: str = "",
    amount_text: str = "",
    admin_name: str = "Admin Layanan STB",
    admin_contact: str = "",
    selected_packages: Optional[list[str]] = None,
    excluded_packages: Optional[list[str]] = None,
) -> tuple[bool, str]:
    """
    Safely locks a SPECIFIC STB (strictly scoped by `serial`) for rental billing or parental control:
    - Freezes enabled third-party entertainment apps (`pm disable-user --user 0`)
      while STRICTLY preserving Magisk, Tailscale, ADB, Launcher, HTMLViewer, & System UI.
    - Supports Selective Lock (`selected_packages`) and Whitelist (`excluded_packages`).
    - When `billing_banner=True`: keeps STB alive & screen ON showing a fullscreen Billing Banner
      that survives reboots and resists accidental Home/Back presses until admin unlocks.
    - Fully reversible in 1 click via `unlock_stb()` with zero data loss.
    """
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    excl = {p.strip() for p in (excluded_packages or []) if p and p.strip()}
    if selected_packages is not None:
        to_disable = sorted({p.strip() for p in selected_packages if p and p.strip() and not _is_protected_package(p) and p.strip() not in excl})
    else:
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
        to_disable = [p for p in to_disable if p and not _is_protected_package(p) and p not in excl]

    safe_reason = reason.replace("'", "").replace('"', "").replace("\n", " ").strip()[:140] or "Dikunci oleh admin"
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

    mode_str = "banner" if billing_banner else "sleep"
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
        f"echo \"{mode_str}\" > {LOCK_DIR}/lock_mode; "
        f"date +%s > {LOCK_DIR}/locked; "
        f"echo LOCK_OK'"
    )
    rc2, out2, err2 = _run([adb, "-s", serial, "shell", lock_cmd], timeout=35.0)
    if rc2 != 0 or "LOCK_OK" not in out2:
        return False, err2 or out2 or "Gagal mengunci STB (pastikan STB memiliki akses Root Magisk)."

    if billing_banner:
        ok_b, msg_b = show_tv_banner(
            serial,
            title=banner_title,
            message=banner_message,
            theme="billing",
            customer_name=customer_name,
            due_date_text=due_date_text,
            amount_text=amount_text,
            admin_name=admin_name,
            admin_contact=admin_contact,
            remote_path=BANNER_HTML_PATH,
        )
        # Install lightweight boot + foreground guard script so banner stays visible until admin unlocks
        guard_script = f"""#!/system/bin/sh
# RIF STB Control — Billing Banner Lock Guard (auto-exits immediately on unlock)
LOCK_DIR="{LOCK_DIR}"
HTML="{BANNER_HTML_PATH}"

i=0
while [ "$(getprop sys.boot_completed)" != "1" ] && [ "$i" -lt 45 ]; do
  sleep 2
  i=$((i + 1))
done
sleep 4

svc power stayon true >/dev/null 2>&1 || true
pm grant com.android.htmlviewer android.permission.READ_EXTERNAL_STORAGE >/dev/null 2>&1 || true

while [ -f "$LOCK_DIR/billing_banner" ] && [ -f "$HTML" ]; do
  TOP="$(dumpsys window windows 2>/dev/null | grep -E 'mCurrentFocus|mFocusedApp' | head -n 2)"
  case "$TOP" in
    *htmlviewer*|*tvwebbrowser*) ;;
    *)
      input keyevent KEYCODE_WAKEUP >/dev/null 2>&1
      if pm path com.android.htmlviewer >/dev/null 2>&1; then
        am start -n com.android.htmlviewer/.HTMLViewerActivity -a android.intent.action.VIEW -d "file://$HTML" -t "text/html" --activity-clear-top >/dev/null 2>&1
      elif pm path com.phlox.tvwebbrowser >/dev/null 2>&1; then
        am start -p com.phlox.tvwebbrowser -a android.intent.action.VIEW -d "file://$HTML" >/dev/null 2>&1
      fi
      ;;
  esac
  sleep 12
done
"""
        with tempfile.NamedTemporaryFile("w", delete=False, encoding="utf-8", newline="\n") as tfb:
            tfb.write(guard_script)
            local_guard = tfb.name
        try:
            _run([adb, "-s", serial, "shell", "su -c 'rm -f /data/local/tmp/_rif_banner_guard.sh' 2>/dev/null || rm -f /data/local/tmp/_rif_banner_guard.sh"], timeout=6.0)
            rc_g, _, _ = _run([adb, "-s", serial, "push", local_guard, "/data/local/tmp/_rif_banner_guard.sh"], timeout=10.0)
            if rc_g == 0:
                guard_cmd = (
                    f"su -c '"
                    f"mkdir -p {LOCK_DIR} /data/adb/service.d; "
                    f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
                    f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
                    f"touch {LOCK_DIR}/billing_banner; "
                    f"svc power stayon true >/dev/null 2>&1 || true; "
                    f"mv /data/local/tmp/_rif_banner_guard.sh {BANNER_BOOT_SCRIPT} && chmod 755 {BANNER_BOOT_SCRIPT}; "
                    f"nohup sh {BANNER_BOOT_SCRIPT} </dev/null >/dev/null 2>&1 & echo $! > {LOCK_DIR}/banner.pid'"
                )
                _run([adb, "-s", serial, "shell", guard_cmd], timeout=12.0)
        finally:
            Path(local_guard).unlink(missing_ok=True)

        if ok_b:
            return True, f"STB dikunci ({len(to_disable)} app dibekukan) & Banner Jatuh Tempo aktif di layar TV (layar tetap menyala)."
        return True, f"STB dikunci ({len(to_disable)} app dibekukan), namun banner TV gagal terbuka: {msg_b}"

    if shutdown_after:
        _run([adb, "-s", serial, "shell", "su -c 'svc power shutdown || reboot -p'"], timeout=8.0)
        return True, f"STB dikunci ({len(to_disable)} app dibekukan) & dimatikan (Shutdown)."
    if sleep_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_SLEEP"], timeout=6.0)
        return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan) & layar ditidurkan."
    return True, f"STB berhasil dikunci ({len(to_disable)} app hiburan dibekukan). Tetap aktif walau STB di-reboot."


def unlock_stb(serial: str, wake_screen: bool = True) -> tuple[bool, str]:
    """Reverses `lock_stb()` cleanly — closes billing banner, stops guard, and restores every disabled app with zero data loss."""
    adb = get_adb_bin()
    if not adb:
        return False, "ADB tidak ditemukan."

    unlock_cmd = (
        f"su -c '"
        f"BPID=$(cat {LOCK_DIR}/banner.pid 2>/dev/null); [ -n \"$BPID\" ] && kill \"$BPID\" 2>/dev/null || true; "
        f"pkill -f \"[9]9-rif-billing-banner\\.sh\" 2>/dev/null || true; "
        f"rm -f {BANNER_BOOT_SCRIPT} {LOCK_DIR}/banner.pid {LOCK_DIR}/billing_banner {BANNER_HTML_PATH}; "
        f"svc power stayon false >/dev/null 2>&1 || true; "
        f"am force-stop com.android.htmlviewer >/dev/null 2>&1 || true; "
        f"CNT=0; "
        f"if [ -f {LOCK_DIR}/disabled_pkgs.txt ]; then "
        f"  for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
        f"    pm enable \"$p\" >/dev/null 2>&1 && CNT=$((CNT + 1)); "
        f"  done; "
        f"fi; "
        f"rm -f {LOCK_DIR}/locked {LOCK_DIR}/disabled_pkgs.txt {LOCK_DIR}/reason.txt {LOCK_DIR}/lock_mode; "
        f"echo UNLOCK_OK=$CNT'"
    )
    rc, out, err = _run([adb, "-s", serial, "shell", unlock_cmd], timeout=35.0)
    if rc != 0 or "UNLOCK_OK=" not in out:
        return False, err or out or "Gagal membuka kunci STB."

    if wake_screen:
        _run([adb, "-s", serial, "shell", "input keyevent KEYCODE_WAKEUP; input keyevent KEYCODE_HOME"], timeout=6.0)
    m = re.search(r"UNLOCK_OK=(\d+)", out)
    cnt = m.group(1) if m else "semua"
    return True, f"Kunci STB dibuka ({cnt} aplikasi dipulihkan & banner ditutup)."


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
            f"grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview|htmlviewer|tvwebbrowser' "
            f"> {LOCK_DIR}/disabled_pkgs.txt; "
            f"for p in $(cat {LOCK_DIR}/disabled_pkgs.txt); do "
            f"  am force-stop \"$p\" >/dev/null 2>&1; pm disable-user --user 0 \"$p\" >/dev/null 2>&1; "
            f"done; "
            f"echo 'Timer otomatis aktif' > {LOCK_DIR}/reason.txt; "
            f"echo 'sleep' > {LOCK_DIR}/lock_mode; "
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
      pm list packages -3 -e | sed 's/package://' | grep -viE 'magisk|tailscale|launcher|systemui|settings|inputmethod|keyboard|gboard|leanback|webview|htmlviewer|tvwebbrowser' > "$LOCK_DIR/disabled_pkgs.txt"
      for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
        am force-stop "$p" >/dev/null 2>&1
        pm disable-user --user 0 "$p" >/dev/null 2>&1
      done
      echo "Jadwal jam malam ($LOCK_TIME - $UNLOCK_TIME)" > "$LOCK_DIR/reason.txt"
      echo "sleep" > "$LOCK_DIR/lock_mode"
      date +%s > "$LOCK_DIR/locked"
      input keyevent KEYCODE_SLEEP >/dev/null 2>&1
    elif [ "$NOW" = "$UNLOCK_TIME" ] && [ -f "$LOCK_DIR/locked" ] && [ ! -f "$LOCK_DIR/billing_banner" ]; then
      if [ -f "$LOCK_DIR/disabled_pkgs.txt" ]; then
        for p in $(cat "$LOCK_DIR/disabled_pkgs.txt"); do
          pm enable "$p" >/dev/null 2>&1
        done
      fi
      rm -f "$LOCK_DIR/locked" "$LOCK_DIR/disabled_pkgs.txt" "$LOCK_DIR/reason.txt" "$LOCK_DIR/lock_mode"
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
