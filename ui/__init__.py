"""OptiScope PySide6 desktop UI package."""

from __future__ import annotations

from ui.icons import render_svg_icon
from ui.main_window import MainWindow
from ui.theme import (
    DARK_PALETTE,
    DARK_THEME_NAME,
    ERROR_UI_MAP,
    LIGHT_PALETTE,
    LIGHT_THEME_NAME,
    ThemePalette,
    build_stylesheet,
    format_local_timestamp,
    format_metric_value,
    get_error_ui_mapping,
    get_theme_palette,
    load_app_icon,
)

__all__ = [
    "DARK_PALETTE",
    "DARK_THEME_NAME",
    "ERROR_UI_MAP",
    "LIGHT_PALETTE",
    "LIGHT_THEME_NAME",
    "MainWindow",
    "ThemePalette",
    "build_stylesheet",
    "format_local_timestamp",
    "format_metric_value",
    "get_error_ui_mapping",
    "get_theme_palette",
    "load_app_icon",
    "render_svg_icon",
]
