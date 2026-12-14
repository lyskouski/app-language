# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

"""Location of the application files (assets), the same for a source checkout and packaged builds."""

import sys
from pathlib import Path


def app_root() -> Path:
    """Directory holding `assets/`.

    PyInstaller builds (Windows, Linux, AppImage) ship `assets/` next to the executable, while
    `__file__` points into the bundle: `_internal/` for a one-folder build, a temporary `_MEIxxxx`
    extraction folder for a one-file build (Windows). Everywhere else (sources, Buildozer, Snap,
    Flatpak) `assets/` sits next to `src/`.
    """
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]  # src/lib/app_paths.py -> project root


APP_ROOT = app_root()
ASSETS_DIR = APP_ROOT / 'assets'
