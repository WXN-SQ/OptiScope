"""PyInstaller --onedir build specification for OptiScope."""

from __future__ import annotations

from importlib.metadata import PackageNotFoundError
from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, copy_metadata

PROJECT_ROOT = Path(SPECPATH).resolve().parent  # noqa: F821
ICON_PATH = PROJECT_ROOT / "assets" / "icons" / "optiscope_icon.ico"

_METADATA_PACKAGES: tuple[str, ...] = (
    "fastmcp",
    "fastmcp-slim",
    "mcp",
    "mcp-types",
    "httpx2",
    "httpx",
    "uvicorn",
    "starlette",
    "pydantic",
)


def _safe_copy_metadata(package_names: tuple[str, ...]) -> list[tuple[str, str]]:
    collected: list[tuple[str, str]] = []
    for package_name in package_names:
        try:
            collected.extend(copy_metadata(package_name))
        except (PackageNotFoundError, OSError, ValueError):
            continue
    return collected


def _safe_collect_data_files(package_names: tuple[str, ...]) -> list[tuple[str, str]]:
    collected: list[tuple[str, str]] = []
    for package_name in package_names:
        try:
            collected.extend(collect_data_files(package_name))
        except (ImportError, OSError, RuntimeError, ValueError):
            continue
    return collected


datas: list[tuple[str, str]] = [
    (str(PROJECT_ROOT / "configs" / "app_config.yaml"), "configs"),
    (str(PROJECT_ROOT / "assets" / "icons" / "optiscope_icon.ico"), "assets/icons"),
    (str(PROJECT_ROOT / "assets" / "icons" / "optiscope_icon.png"), "assets/icons"),
    (str(PROJECT_ROOT / "bridge" / "dss_server.js"), "bridge"),
    *_safe_copy_metadata(_METADATA_PACKAGES),
    *_safe_collect_data_files(("fastmcp", "mcp", "jsonschema_specifications")),
]

_explicit_hiddenimports: list[str] = [
    # OptiScope internal modules (loaded lazily or dynamically)
    "bridge.base_bridge",
    "bridge.factory",
    "bridge.mock_dss",
    "bridge.dss_client",
    "core.config",
    "core.engine",
    "core.version",
    "core.updater",
    "core.parsers.ti_step_dat_parser",
    "core.analyzers.step_metrics",
    "core.plotters.step_plotter",
    "agent.mcp_server",
    "ui.main_window",
    "ui.theme",
    "ui.widgets.curve_list_panel",
    "ui.widgets.dss_control_panel",
    "ui.widgets.file_config_panel",
    "ui.widgets.metrics_table_panel",
    "ui.widgets.status_log_bar",
    "ui.widgets.waveform_canvas",
    # Qt / Plotting backends
    "PySide6.QtCore",
    "PySide6.QtGui",
    "PySide6.QtWidgets",
    "PySide6.QtSvg",
    "PySide6.QtOpenGL",
    "PySide6.QtOpenGLWidgets",
    "pyqtgraph",
    "pyqtgraph.Qt",
    "matplotlib.backends.backend_agg",
    "matplotlib.backends.backend_svg",
    # FastMCP / ASGI stack
    "fastmcp",
    "mcp",
    "uvicorn",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "starlette",
    "starlette.applications",
    "starlette.middleware",
    "starlette.responses",
    "starlette.routing",
    "starlette.types",
    "anyio._backends._asyncio",
]

hiddenimports: list[str] = list(
    dict.fromkeys(
        [
            *_explicit_hiddenimports,
        ]
    )
)

excludes: list[str] = [
    "pytest",
    "ruff",
    "PyQt5",
    "PyQt6",
    "PySide2",
    "PySide6.QtPdf",
    "PySide6.QtQml",
    "PySide6.QtQuick",
    "PySide6.QtTest",
    "PySide6.QtVirtualKeyboard",
    "tkinter",
    "pyqtgraph.opengl",
]

a = Analysis(  # noqa: F821
    [str(PROJECT_ROOT / "main.py")],
    pathex=[str(PROJECT_ROOT)],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[str(PROJECT_ROOT / "packaging" / "rthook_mcp_lazy_qt.py")],
    excludes=excludes,
    noarchive=False,
    optimize=0,
)


def _runtime_artifact_required(entry: tuple[str, str, str]) -> bool:
    """Discard Qt feature families that the Widgets + QtSvg application never loads."""

    destination = entry[0].replace("\\", "/").lower()
    unwanted_files = {
        "pyside6/opengl32sw.dll",
        "pyside6/qt6pdf.dll",
        "pyside6/qt6qml.dll",
        "pyside6/qt6qmlmeta.dll",
        "pyside6/qt6qmlmodels.dll",
        "pyside6/qt6qmlworkerscript.dll",
        "pyside6/qt6quick.dll",
        "pyside6/qt6virtualkeyboard.dll",
        "pyside6/plugins/imageformats/qpdf.dll",
        "pyside6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll",
    }
    return (
        destination not in unwanted_files
        and not destination.startswith("pyside6/translations/")
        and "/matplotlib/mpl-data/sample_data/" not in f"/{destination}"
    )


a.binaries = [entry for entry in a.binaries if _runtime_artifact_required(entry)]
a.datas = [entry for entry in a.datas if _runtime_artifact_required(entry)]

pyz = PYZ(a.pure)  # noqa: F821

exe = EXE(  # noqa: F821
    pyz,
    a.scripts,
    [],
    name="OptiScope",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=str(ICON_PATH),
    exclude_binaries=True,
)

coll = COLLECT(  # noqa: F821
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="OptiScope",
)
