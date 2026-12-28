"""Pure-Python APK AndroidManifest.xml (AXML) inspector & version comparator (zero external tools)."""

from __future__ import annotations

import hashlib
import re
import struct
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Sequence

# AXML chunk types
_RES_STRING_POOL_TYPE = 0x0001
_RES_XML_TYPE = 0x0003
_RES_XML_RESOURCE_MAP_TYPE = 0x0180
_RES_XML_START_ELEMENT_TYPE = 0x0102

# Android resource IDs for manifest attributes
_ATTR_VERSION_CODE = 0x0101021B
_ATTR_VERSION_NAME = 0x0101021C
_ATTR_MIN_SDK = 0x0101020C
_ATTR_TARGET_SDK = 0x01010270

# Typed value types
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11


@dataclass
class ApkMetadata:
    path: str
    filename: str
    size_bytes: int = 0
    size_text: str = "—"
    package_id: str = ""
    version_name: str = ""
    version_code: int = 0
    min_sdk: int = 0
    target_sdk: int = 0
    cert_sha256: str = ""
    valid: bool = False
    error: str = ""


@dataclass
class ApkComparison:
    apk: ApkMetadata
    kind: str  # "update" | "same" | "downgrade" | "new" | "mismatch" | "unknown"
    badge_text: str
    detail_text: str
    installed_pkg: str = ""
    installed_version: str = ""
    installed_name: str = ""
    is_warning: bool = False


def format_size_bytes(n: int) -> str:
    if n < 0:
        return "—"
    if n < 1024:
        return f"{n} B"
    if n < 1024 * 1024:
        return f"{n / 1024:.1f} KB"
    if n < 1024 * 1024 * 1024:
        return f"{n / (1024 * 1024):.1f} MB"
    return f"{n / (1024 * 1024 * 1024):.2f} GB"


def _parse_ver_tuple(ver: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", (ver or "").strip())]
    return tuple(nums) if nums else (0,)


def _decode_utf8_len(buf: bytes, pos: int) -> tuple[int, int]:
    b = buf[pos]
    pos += 1
    if b & 0x80:
        b = ((b & 0x7F) << 8) | buf[pos]
        pos += 1
    return b, pos


def _decode_utf16_len(buf: bytes, pos: int) -> tuple[int, int]:
    v = struct.unpack_from("<H", buf, pos)[0]
    pos += 2
    if v & 0x8000:
        v = ((v & 0x7FFF) << 16) | struct.unpack_from("<H", buf, pos)[0]
        pos += 2
    return v, pos


def _parse_string_pool(chunk: bytes) -> list[str]:
    if len(chunk) < 28:
        return []
    _, header_size, _, string_count, _, flags, strings_start, _ = struct.unpack_from("<HHIIIIII", chunk, 0)
    is_utf8 = bool(flags & 0x00000100)
    offsets_base = header_size
    out: list[str] = []
    for i in range(string_count):
        off_pos = offsets_base + i * 4
        if off_pos + 4 > len(chunk):
            out.append("")
            continue
        rel = struct.unpack_from("<I", chunk, off_pos)[0]
        pos = strings_start + rel
        if pos >= len(chunk):
            out.append("")
            continue
        try:
            if is_utf8:
                _, pos = _decode_utf8_len(chunk, pos)  # char len
                byte_len, pos = _decode_utf8_len(chunk, pos)
                raw = chunk[pos : pos + byte_len]
                out.append(raw.decode("utf-8", errors="replace"))
            else:
                char_len, pos = _decode_utf16_len(chunk, pos)
                raw = chunk[pos : pos + char_len * 2]
                out.append(raw.decode("utf-16-le", errors="replace"))
        except Exception:
            out.append("")
    return out


def _parse_axml_manifest(data: bytes) -> tuple[str, str, int, int, int]:
    """Extracts (package_id, version_name, version_code, min_sdk, target_sdk) from Android Binary XML."""
    if len(data) < 8:
        return "", "", 0, 0, 0
    root_type, root_hdr, root_size = struct.unpack_from("<HHI", data, 0)
    if root_type != _RES_XML_TYPE:
        return "", "", 0, 0, 0

    strings: list[str] = []
    res_ids: list[int] = []
    pkg_id = ""
    ver_name = ""
    ver_code = 0
    min_sdk = 0
    target_sdk = 0

    pos = root_hdr
    limit = min(len(data), root_size)
    while pos + 8 <= limit:
        ctype, chdr, csize = struct.unpack_from("<HHI", data, pos)
        if csize < 8 or pos + csize > limit:
            break
        chunk = data[pos : pos + csize]

        if ctype == _RES_STRING_POOL_TYPE:
            strings = _parse_string_pool(chunk)
        elif ctype == _RES_XML_RESOURCE_MAP_TYPE:
            cnt = (csize - chdr) // 4
            res_ids = list(struct.unpack_from(f"<{cnt}I", chunk, chdr))
        elif ctype == _RES_XML_START_ELEMENT_TYPE and len(chunk) >= chdr + 20:
            # Ext header: ns(4), name(4), attrStart(2), attrSize(2), attrCount(2), idIdx(2), classIdx(2), styleIdx(2)
            _, name_idx, attr_start, attr_size, attr_count = struct.unpack_from("<IIHHH", chunk, chdr)
            elem_name = strings[name_idx] if 0 <= name_idx < len(strings) else ""
            if elem_name in ("manifest", "uses-sdk"):
                a_base = chdr + attr_start
                for i in range(attr_count):
                    apos = a_base + i * attr_size
                    if apos + 20 > len(chunk):
                        break
                    _, aname_idx, raw_val_idx, _, _, val_type, val_data = struct.unpack_from("<IIIHBBI", chunk, apos)
                    aname = strings[aname_idx] if 0 <= aname_idx < len(strings) else ""
                    rid = res_ids[aname_idx] if 0 <= aname_idx < len(res_ids) else 0

                    str_val = ""
                    if 0 <= raw_val_idx < len(strings):
                        str_val = strings[raw_val_idx]
                    elif val_type == _TYPE_STRING and 0 <= val_data < len(strings):
                        str_val = strings[val_data]

                    if elem_name == "manifest":
                        if aname == "package" and str_val:
                            pkg_id = str_val.strip()
                        elif aname == "versionName" or rid == _ATTR_VERSION_NAME:
                            if str_val:
                                ver_name = str_val.strip()
                            elif val_type in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                                ver_name = str(val_data)
                        elif aname == "versionCode" or rid == _ATTR_VERSION_CODE:
                            if val_type in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                                ver_code = int(val_data)
                            elif str_val.isdigit():
                                ver_code = int(str_val)
                    elif elem_name == "uses-sdk":
                        if (aname == "minSdkVersion" or rid == _ATTR_MIN_SDK) and val_type in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                            min_sdk = int(val_data)
                        elif (aname == "targetSdkVersion" or rid == _ATTR_TARGET_SDK) and val_type in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                            target_sdk = int(val_data)
            if pkg_id and ver_name and min_sdk:
                break
        pos += csize

    return pkg_id, ver_name, ver_code, min_sdk, target_sdk


def inspect_apk_file(apk_path: str) -> ApkMetadata:
    """Inspects a local .apk file cleanly in <10ms using pure Python (no external aapt needed)."""
    p = Path(apk_path)
    meta = ApkMetadata(path=str(p), filename=p.name)
    if not p.exists() or not p.is_file():
        meta.error = "File APK tidak ditemukan."
        return meta
    try:
        meta.size_bytes = p.stat().st_size
        meta.size_text = format_size_bytes(meta.size_bytes)
    except OSError:
        pass

    try:
        with zipfile.ZipFile(p, "r") as zf:
            if "AndroidManifest.xml" not in zf.namelist():
                meta.error = "Bukan file APK valid (AndroidManifest.xml tidak ada)."
                return meta
            manifest_bytes = zf.read("AndroidManifest.xml")
            pkg, vname, vcode, min_sdk, target_sdk = _parse_axml_manifest(manifest_bytes)
            meta.package_id = pkg
            meta.version_name = vname
            meta.version_code = vcode
            meta.min_sdk = min_sdk
            meta.target_sdk = target_sdk

            # Optional certificate fingerprint from META-INF/*.RSA / .DSA / .EC
            for name in zf.namelist():
                up = name.upper()
                if up.startswith("META-INF/") and up.endswith((".RSA", ".DSA", ".EC")):
                    meta.cert_sha256 = hashlib.sha256(zf.read(name)).hexdigest()[:16].upper()
                    break

            if pkg:
                meta.valid = True
            else:
                meta.error = "Package ID tidak terbaca dari AndroidManifest.xml."
    except zipfile.BadZipFile:
        meta.error = "File rusak atau bukan arsip APK valid."
    except Exception as exc:
        meta.error = f"Gagal membaca APK: {exc}"
    return meta


def compare_apk_with_installed(
    apk: ApkMetadata,
    installed_apps: Sequence,
    expected_pkg: str = "",
) -> ApkComparison:
    """
    Compares a local APK against the STB's installed app list (and optional target row package).
    Detects: Update (newer), Same version, Downgrade (older), New App, or Package ID Mismatch (wrong/mod APK!).
    """
    if not apk.valid or not apk.package_id:
        return ApkComparison(
            apk=apk,
            kind="unknown",
            badge_text="APK Tidak Terbaca",
            detail_text=apk.error or "Gagal membaca Package ID & versi dari APK.",
            is_warning=True,
        )

    by_pkg = {getattr(a, "package", ""): a for a in (installed_apps or []) if getattr(a, "package", "")}
    exp = (expected_pkg or "").strip()
    apk_ver_disp = f"v{apk.version_name}" if apk.version_name else (f"code {apk.version_code}" if apk.version_code else "?")

    if exp and apk.package_id != exp:
        exp_app = by_pkg.get(exp)
        exp_ver = f"v{exp_app.version}" if (exp_app and getattr(exp_app, "version", "")) else "—"
        exp_name = (getattr(exp_app, "name", "") or getattr(exp_app, "label", "")) if exp_app else exp
        also_inst = by_pkg.get(apk.package_id)
        extra = (
            f" (Catatan: {apk.package_id} sudah terpasang versi v{also_inst.version})"
            if also_inst and getattr(also_inst, "version", "")
            else ""
        )
        return ApkComparison(
            apk=apk,
            kind="mismatch",
            badge_text="ID BERBEDA — BUKAN APP INI!",
            detail_text=(
                f"Target: {exp_name} ({exp}, {exp_ver}), tetapi APK yang dipilih ber-ID '{apk.package_id}' ({apk_ver_disp}). "
                f"Kemungkinan salah download atau versi mod dengan Package ID berbeda — akan terinstall sebagai aplikasi terpisah!{extra}"
            ),
            installed_pkg=exp,
            installed_version=getattr(exp_app, "version", "") if exp_app else "",
            installed_name=exp_name,
            is_warning=True,
        )

    matched = by_pkg.get(apk.package_id)
    if not matched:
        return ApkComparison(
            apk=apk,
            kind="new",
            badge_text=f"INSTALL BARU ({apk_ver_disp})",
            detail_text=f"Aplikasi baru '{apk.package_id}' ({apk_ver_disp}) belum terpasang di STB ini.",
            is_warning=False,
        )

    inst_ver = (getattr(matched, "version", "") or "").strip()
    inst_name = getattr(matched, "name", "") or getattr(matched, "label", "") or apk.package_id
    inst_ver_disp = f"v{inst_ver}" if inst_ver else "terpasang"

    if not inst_ver or not apk.version_name:
        return ApkComparison(
            apk=apk,
            kind="update",
            badge_text=f"TIMPA / UPDATE ({apk_ver_disp})",
            detail_text=f"Package ID cocok ({apk.package_id}). Terpasang: {inst_ver_disp} → APK baru: {apk_ver_disp}.",
            installed_pkg=apk.package_id,
            installed_version=inst_ver,
            installed_name=inst_name,
            is_warning=False,
        )

    t_apk = _parse_ver_tuple(apk.version_name)
    t_inst = _parse_ver_tuple(inst_ver)
    # Pad tuples to equal length for accurate comparison (e.g. 1.2 vs 1.2.0)
    max_len = max(len(t_apk), len(t_inst))
    t_apk_p = t_apk + (0,) * (max_len - len(t_apk))
    t_inst_p = t_inst + (0,) * (max_len - len(t_inst))

    if t_apk_p > t_inst_p:
        return ApkComparison(
            apk=apk,
            kind="update",
            badge_text=f"UPDATE {inst_ver_disp} → {apk_ver_disp}",
            detail_text=f"Cocok untuk {inst_name} ({apk.package_id})! Versi lebih baru: {inst_ver_disp} → {apk_ver_disp}.",
            installed_pkg=apk.package_id,
            installed_version=inst_ver,
            installed_name=inst_name,
            is_warning=False,
        )
    if t_apk_p == t_inst_p and apk.version_name.strip() == inst_ver.strip():
        return ApkComparison(
            apk=apk,
            kind="same",
            badge_text=f"VERSI SAMA ({apk_ver_disp})",
            detail_text=f"Package ID cocok ({apk.package_id}), tetapi versi APK ({apk_ver_disp}) sama persis dengan yang sudah terpasang di STB.",
            installed_pkg=apk.package_id,
            installed_version=inst_ver,
            installed_name=inst_name,
            is_warning=False,
        )
    if t_apk_p == t_inst_p:
        return ApkComparison(
            apk=apk,
            kind="update",
            badge_text=f"UPDATE {inst_ver_disp} → {apk_ver_disp}",
            detail_text=f"Package ID cocok ({apk.package_id}). Terpasang: {inst_ver_disp} → APK: {apk_ver_disp}.",
            installed_pkg=apk.package_id,
            installed_version=inst_ver,
            installed_name=inst_name,
            is_warning=False,
        )
    return ApkComparison(
        apk=apk,
        kind="downgrade",
        badge_text=f"DOWNGRADE {inst_ver_disp} → {apk_ver_disp}",
        detail_text=f"Perhatian: APK ({apk_ver_disp}) lebih LAMA dari yang terpasang di STB ({inst_ver_disp}) untuk {inst_name} ({apk.package_id}).",
        installed_pkg=apk.package_id,
        installed_version=inst_ver,
        installed_name=inst_name,
        is_warning=True,
    )
