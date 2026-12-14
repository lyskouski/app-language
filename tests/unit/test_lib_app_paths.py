# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

import sys
from pathlib import Path

from lib.app_paths import ASSETS_DIR, app_root


def test_sources_resolve_assets_next_to_src():
    """Test that a source checkout finds the repository assets."""
    assert (ASSETS_DIR / 'fonts' / 'DejaVuSans.ttf').is_file()
    assert (app_root() / 'src').is_dir()


def test_packaged_build_resolves_assets_next_to_executable(monkeypatch, tmp_path):
    """Test that a PyInstaller build looks next to the executable, not into its extraction folder."""
    executable = tmp_path / 'dist' / 'tlum.exe'
    monkeypatch.setattr(sys, 'frozen', True, raising=False)
    monkeypatch.setattr(sys, 'executable', str(executable))

    assert app_root() == Path(executable).resolve().parent
