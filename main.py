"""Unified desktop GUI and FastMCP entry point for OptiScope v0.2."""

from __future__ import annotations

import argparse
import asyncio
import ctypes
import inspect
import os
import sys
from collections.abc import Iterator, Mapping
from contextlib import ExitStack, contextmanager
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

import yaml

from core.config import load_app_config
from core.version import APP_VERSION

if TYPE_CHECKING:
    from PySide6.QtWidgets import QApplication

    from bridge.base_bridge import BaseTargetBridge
    from ui.main_window import MainWindow

WINDOWS_APP_USER_MODEL_ID = "OptiScope.Desktop.v1"

_MCP_TRANSPORTS: tuple[str, ...] = ("stdio", "sse", "streamable-http")
_EXPECTED_MCP_TOOLS: frozenset[str] = frozenset(
    {
        "inspect_data_file",
        "analyze_step_response",
        "plot_and_export",
        "ccs_connect",
        "ccs_status",
        "ccs_read_symbol",
        "ccs_write_symbol",
    }
)
_RECOVERABLE_ERRORS = (
    OSError,
    RuntimeError,
    ValueError,
    TypeError,
    ImportError,
    AttributeError,
    LookupError,
    yaml.YAMLError,
)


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
        if sys.stderr is not None:
            print(f"Warning: failed to set Windows AppUserModelID: {exc}", file=sys.stderr)
        return False


@contextmanager
def _guard_mcp_streams(
    transport: Literal["stdio", "sse", "streamable-http"] | None = None,
) -> Iterator[None]:
    """Guard None stdio streams when running frozen with console=False on Windows."""

    effective_transport = transport or "stdio"
    replaced_stderr = False
    replaced_stdout = False
    with ExitStack() as stack:
        if sys.stderr is None:
            sys.stderr = stack.enter_context(Path(os.devnull).open("w", encoding="utf-8"))
            replaced_stderr = True
        if effective_transport != "stdio" and sys.stdout is None:
            sys.stdout = stack.enter_context(Path(os.devnull).open("w", encoding="utf-8"))
            replaced_stdout = True
        try:
            yield
        finally:
            if replaced_stderr:
                sys.stderr = None
            if replaced_stdout:
                sys.stdout = None


def build_application(
    argv: list[str] | None = None,
    config: Mapping[str, Any] | None = None,
    bridge: BaseTargetBridge | None = None,
    persist_settings: bool = True,
) -> tuple[QApplication, MainWindow]:
    """Configure Qt high-DPI, icons, QApplication, and MainWindow."""

    os.environ.setdefault("PYQTGRAPH_QT_LIB", "PySide6")

    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from ui.main_window import MainWindow
    from ui.theme import load_app_icon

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
    app.setApplicationVersion(APP_VERSION)
    app.setOrganizationName("OptiScope")

    icon = load_app_icon(resolved_config)
    if not icon.isNull():
        app.setWindowIcon(icon)

    window = MainWindow(
        config=resolved_config,
        bridge=bridge,
        persist_settings=persist_settings,
    )
    if not icon.isNull():
        window.setWindowIcon(icon)
    return app, window


def _collect_registered_mcp_tools(server: Any) -> set[str]:
    """Extract registered tool names from a FastMCP server instance."""

    for attr_name in ("list_tools", "get_tools"):
        method = getattr(server, attr_name, None)
        if not callable(method):
            continue
        result = method()
        if inspect.isawaitable(result):
            result = asyncio.run(result)
        if isinstance(result, Mapping):
            return {str(key) for key in result}
        return {
            str(getattr(tool, "name", tool))
            for tool in result
        }
    raise RuntimeError("Unable to inspect registered tools on FastMCP server instance.")


def _extract_server_version(server: Any) -> str | None:
    """Read server version from FastMCP server or its underlying MCP server."""

    direct = getattr(server, "version", None)
    if direct is not None:
        return str(direct)
    inner = getattr(server, "_mcp_server", None)
    inner_ver = getattr(inner, "version", None)
    if inner_ver is not None:
        return str(inner_ver)
    return None


def _run_desktop_mode(
    *,
    config_path: str | None,
    qt_args: list[str],
    smoke_test: bool,
) -> int:
    try:
        config = load_app_config(config_path) if config_path else load_app_config()
        app, window = build_application(
            argv=[sys.argv[0], *qt_args],
            config=config,
            persist_settings=not smoke_test,
        )
        if config_path and hasattr(window, "set_active_config_path"):
            window.set_active_config_path(config_path)
        if smoke_test and hasattr(window, "cancel_startup_update_check"):
            window.cancel_startup_update_check()
    except _RECOVERABLE_ERRORS as exc:
        if sys.stderr is not None:
            print(f"OptiScope desktop startup failed: {exc}", file=sys.stderr)
        return 1

    if not smoke_test:
        window.show()
        return int(app.exec())

    from PySide6.QtCore import QCoreApplication, QEvent

    try:
        if window.windowIcon().isNull():
            raise RuntimeError("MainWindow windowIcon is null; desktop icon failed to load.")
        theme_name = getattr(window, "current_theme_name", "unknown")
        print(
            f"OptiScope desktop smoke-test OK "
            f"(version={APP_VERSION}, window={type(window).__name__}, "
            f"theme={theme_name}, icon_loaded=True)"
        )
        return 0
    except _RECOVERABLE_ERRORS as exc:
        if sys.stderr is not None:
            print(f"OptiScope desktop smoke-test failed: {exc}", file=sys.stderr)
        return 1
    finally:
        window.close()
        window.deleteLater()
        QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        app.processEvents()


def _run_mcp_mode(
    *,
    config_path: str | None,
    transport: Literal["stdio", "sse", "streamable-http"] | None,
    smoke_test: bool,
) -> int:
    os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")
    os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")
    with _guard_mcp_streams(transport):
        try:
            config = load_app_config(config_path) if config_path else load_app_config()
            if smoke_test:
                from agent.mcp_server import create_mcp_server

                server = create_mcp_server(config=config)
                service = getattr(server, "service", None)
                try:
                    registered = _collect_registered_mcp_tools(server)
                    missing = sorted(_EXPECTED_MCP_TOOLS - registered)
                    extra = sorted(registered - _EXPECTED_MCP_TOOLS)
                    if missing or extra:
                        raise RuntimeError(
                            f"MCP tool registry mismatch (missing={missing}, extra={extra})."
                        )
                    server_version = _extract_server_version(server)
                    if server_version != APP_VERSION:
                        raise RuntimeError(
                            f"MCP server version mismatch: expected {APP_VERSION!r}, "
                            f"got {server_version!r}."
                        )
                    forbidden_loaded = [
                        mod
                        for mod in ("matplotlib", "PySide6", "pyqtgraph")
                        if mod in sys.modules
                    ]
                    if forbidden_loaded:
                        raise RuntimeError(
                            "Forbidden heavy modules loaded during MCP smoke-test: "
                            f"{forbidden_loaded}"
                        )
                    print(
                        f"OptiScope MCP smoke-test OK "
                        f"(version={server_version}, tools={len(registered)})"
                    )
                    return 0
                finally:
                    close_fn = getattr(service, "close", None)
                    if callable(close_fn):
                        close_fn()

            from agent.mcp_server import run_mcp_server

            return int(run_mcp_server(config=config, transport=transport))
        except _RECOVERABLE_ERRORS as exc:
            if sys.stderr is not None:
                mode_label = "MCP smoke-test" if smoke_test else "MCP server"
                print(f"OptiScope {mode_label} failed: {exc}", file=sys.stderr)
            return 1


def _build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="OptiScope Desktop Application & FastMCP Server",
    )
    parser.add_argument(
        "--mcp",
        action="store_true",
        help="Run headless FastMCP server instead of desktop GUI",
    )
    parser.add_argument(
        "--config",
        default=None,
        help="Optional path to configs/app_config.yaml",
    )
    parser.add_argument(
        "--transport",
        choices=_MCP_TRANSPORTS,
        default=None,
        help="Optional FastMCP transport override (requires --mcp)",
    )
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Compatibility alias for --transport stdio (requires --mcp)",
    )
    parser.add_argument(
        "--smoke-test",
        action="store_true",
        help="Run startup self-check and exit without entering event/server loop",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_argument_parser()
    args, unknown_args = parser.parse_known_args(argv)

    if args.mcp:
        if unknown_args:
            with _guard_mcp_streams(args.transport):
                if sys.stderr is not None:
                    print(
                        f"Unrecognized arguments for --mcp mode: {' '.join(unknown_args)}",
                        file=sys.stderr,
                    )
            return 2
        effective_transport: Literal["stdio", "sse", "streamable-http"] | None = args.transport
        if args.stdio:
            if args.transport is not None and args.transport != "stdio":
                with _guard_mcp_streams(args.transport):
                    if sys.stderr is not None:
                        print(
                            "Error: --stdio conflicts with "
                            f"--transport {args.transport!r}.",
                            file=sys.stderr,
                        )
                return 2
            effective_transport = "stdio"
        return _run_mcp_mode(
            config_path=args.config,
            transport=effective_transport,
            smoke_test=args.smoke_test,
        )

    if args.transport is not None or args.stdio:
        if sys.stderr is not None:
            print(
                "Error: --transport and --stdio can only be used together with --mcp.",
                file=sys.stderr,
            )
        return 2

    return _run_desktop_mode(
        config_path=args.config,
        qt_args=unknown_args,
        smoke_test=args.smoke_test,
    )


if __name__ == "__main__":
    raise SystemExit(main())
