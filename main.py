#!/usr/bin/env python3
"""RIF STB Control — Multi-STB Fleet & Remote Control Center (Developed by Ruang Rifai)."""

import sys


def main() -> int:
    if sys.platform == "win32":
        from rif_stb_control.ui_qt.app import main as win_main

        return win_main()
    from rif_stb_control.ui.app import main as linux_main

    return linux_main()


if __name__ == "__main__":
    sys.exit(main())
