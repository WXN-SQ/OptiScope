"""Desktop application entry point for OptiScope v1.0."""

from __future__ import annotations

import argparse
import ctypes
import sys
from collections.abc import Mapping
from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QApplication

from bridge.base_bridge import BaseTargetBridge
from core.config import load_app_config
from ui.main_window import MainWindow
from ui.theme import load_app_icon

WINDOWS_APP_USER_MODEL_ID = "OptiScope.Desktop.v1"


def set_windows_app_user_model_id(app_id: str = WINDOWS_APP_USER_MODEL_ID) -> bool:
    """Register explicit Windows AppUserModelID for proper taskbar icon binding."""

    if sys.platform != "win32":
        return False
    try:
        shell32 = getattr(ctypes, "windll", None)
        if shell32 is None:
            return False
        result = int(shell32.shell32.SetCurrentProcessExplicitAppUserModelID(app_id))
        return result == 0
    except (AttributeError, OSError, ValueError) as exc:
        print(f"Warning: failed to set Windows AppUserModelID: {exc}", file=sys.stderr)
        return False


def build_application(
    argv: list[str] | None = None,
    config: Mapping[str, Any] | None = None,
    bridge: BaseTargetBridge | None = None,
) -> tuple[QApplication, MainWindow]:
    """Configure Qt high-DPI, icons, QApplication, and MainWindow."""

    resolved_config = dict(config) if config is not None else load_app_config()
    set_windows_app_user_model_id()

    existing = QApplication.instance()
    if isinstance(existing, QApplication):
        app = existing
    else:
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
            Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
        )
        app = QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("OptiScope")
    app.setOrganizationName("OptiScope")

    icon = load_app_icon(resolved_config)
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = MainWindow(config=resolved_config, bridge=bridge)
    if not icon.isNull():
        window.setWindowIcon(icon)
    return app, window


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OptiScope Desktop Application")
    parser.add_argument(
        "--config",
        default=None,
        help="Optional path to configs/app_config.yaml",
    )
    args, qt_args = parser.parse_known_args(argv)
    config = load_app_config(args.config) if args.config else load_app_config()
    app, window = build_application(
        argv=[sys.argv[0], *qt_args],
        config=config,
    )
    window.show()
    return int(app.exec())


if __name__ == "__main__":
    raise SystemExit(main())
