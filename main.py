#!/usr/bin/env python3
"""RIF STB Control — Multi-STB Fleet & Remote Control Center (Developed by Ruang Rifai)."""

import json
import os
import sys
from pathlib import Path


def _configure_hardware_accel() -> None:
    """Enable GPU hardware acceleration (GTK4 NGL / Qt6 Direct3D 11) based on user preference."""
    hw_accel = True
    try:
        if sys.platform == "win32":
            cfg_path = Path(os.environ.get("APPDATA") or (Path.home() / "AppData" / "Roaming")) / "RIF-STB-Control" / "config.json"
        else:
            cfg_path = Path.home() / ".config" / "rif-stb-control" / "config.json"
        if cfg_path.exists():
            data = json.loads(cfg_path.read_text(encoding="utf-8"))
            hw_accel = bool(data.get("hardware_accel", True))
    except Exception:
        pass

    if sys.platform == "win32":
        if "--smoke-test" not in sys.argv and os.environ.get("QT_QPA_PLATFORM") != "offscreen":
            if hw_accel:
                os.environ.setdefault("QSG_RHI_BACKEND", "d3d11")
            else:
                os.environ.setdefault("QT_OPENGL", "software")
    else:
        if not hw_accel:
            os.environ.setdefault("GSK_RENDERER", "cairo")
        else:
            # Let GTK 4 select the fastest native GPU renderer (Vulkan / GL) without forcing deprecated names
            if os.environ.get("GSK_RENDERER") == "cairo":
                os.environ.pop("GSK_RENDERER", None)


def main() -> int:
    _configure_hardware_accel()
    if sys.platform == "win32":
        from rif_stb_control.ui_qt.app import main as win_main

        return win_main()
    from rif_stb_control.ui.app import main as linux_main

    return linux_main()


if __name__ == "__main__":
    sys.exit(main())
