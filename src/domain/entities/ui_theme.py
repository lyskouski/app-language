# Copyright 2026 The terCAD team. All rights reserved.
# Use of this source code is governed by a CC BY-NC-ND 4.0 license that can be found in the LICENSE file.

from dataclasses import dataclass


@dataclass(frozen=True)
class UITheme:
    """Immutable UI theme definition consumed by the presentation layer."""

    md3_primary: list[float]
    md3_secondary: list[float]
    md3_surface: list[float]
    md3_surface_container: list[float]
    md3_surface_variant: list[float]
    md3_outline: list[float]
    md3_on_primary: list[float]
    md3_on_secondary: list[float]
    md3_on_surface: list[float]
    md3_on_surface_variant: list[float]
    md3_background: list[float]
    md3_button_height: float
    md3_textinput_height: float
