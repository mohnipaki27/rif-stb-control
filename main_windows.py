#!/usr/bin/env python3
"""Windows entrypoint for RR STB Control (PyInstaller .exe target — avoids GTK imports)."""

import sys

from rr_stb_control.ui_qt.app import main

if __name__ == "__main__":
    sys.exit(main())
