#!/usr/bin/env python3
"""Windows entrypoint for RIF STB Control (PyInstaller .exe target — GPU hardware accelerated)."""

import json
import os
import sys
from pathlib import Path


def _configure_windows_gpu() -> None:
    if "--smoke-test" in sys.argv or os.environ.get("QT_QPA_PLATFORM") == "offscreen":
        return
    hw_accel = True
    try:
        cfg_path = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "RIF-STB-Control" / "config.json"
        if cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            hw_accel = bool(data.get("hardware_accel", True))
    except Exception:
        pass

    os.environ.setdefault("QT_ENABLE_HIGHDPI_SCALING", "1")
    if hw_accel:
        os.environ.setdefault("QSG_RHI_BACKEND", "d3d11")
    else:
        os.environ.setdefault("QT_OPENGL", "software")


_configure_windows_gpu()

from rif_stb_control.ui_qt.app import main

if __name__ == "__main__":
    sys.exit(main())
