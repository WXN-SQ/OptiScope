"""Regression coverage for the v1.1 frozen entry point and resource precedence."""

import subprocess
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = Path("configs/app_config.yaml")
SCRIPT = Path("bridge/dss_server.js")
ICO = Path("assets/icons/optiscope_icon.ico")
PNG = Path("assets/icons/optiscope_icon.png")


def write_config(path, marker):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "features: {enable_dss_bridge: false, bridge_mode: mock}\n"
        f"step_analysis_defaults: {{}}\ndss: {{}}\nui: {{theme: {marker}}}\n",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def frozen_layout(monkeypatch, tmp_path):
    exe_dir, bundle, cwd = (tmp_path / name for name in ("exe", "bundle", "cwd"))
    for directory in (exe_dir, bundle, cwd):
        directory.mkdir()
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(exe_dir / "OptiScope.exe"))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.chdir(cwd)
    return exe_dir, bundle


def test_frozen_config_precedence(frozen_layout, tmp_path):
    from core.config import load_app_config

    exe, bundle = frozen_layout
    bundled = write_config(bundle / CONFIG, "bundled")
    adjacent = write_config(exe / CONFIG.name, "adjacent")
    nested = write_config(exe / CONFIG, "nested")
    explicit = write_config(tmp_path / "override.yaml", "explicit")
    write_config(Path.cwd() / CONFIG, "wrong_cwd")
    assert load_app_config(str(explicit))["ui"]["theme"] == "explicit"
    explicit.unlink()
    with pytest.raises(FileNotFoundError) as error:
        load_app_config(explicit)
    assert Path(error.value.filename) == explicit
    for path, marker in ((nested, "nested"), (adjacent, "adjacent"), (bundled, "bundled")):
        assert load_app_config()["ui"]["theme"] == marker
        path.unlink()
    with pytest.raises(FileNotFoundError):
        load_app_config()


def test_legacy_four_section_config_gets_updater_defaults(tmp_path):
    from core.config import load_app_config
    from core.updater import UpdaterConfig, parse_updater_config

    path = write_config(tmp_path / "legacy.yaml", "legacy")
    loaded = load_app_config(path)
    assert set(loaded) == {"features", "step_analysis_defaults", "dss", "ui", "updater"}
    assert parse_updater_config(loaded) == UpdaterConfig()
    assert loaded["ui"]["theme"] == "legacy"
    assert "updater" not in path.read_text(encoding="utf-8")


def test_source_config_ignores_cwd_and_meipass(frozen_layout, monkeypatch):
    from core.config import load_app_config

    exe, bundle = frozen_layout
    monkeypatch.delattr(sys, "frozen")
    for root in (exe, bundle, Path.cwd()):
        write_config(root / CONFIG, "not_source")
    assert load_app_config() == load_app_config(ROOT / CONFIG)


def touch_resource(root, relative):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch()
    return path


def test_frozen_dss_paths(frozen_layout, tmp_path):
    from bridge.dss_client import DSSClientBridge

    exe, bundle = frozen_layout
    external = touch_resource(exe, SCRIPT)
    bundled = touch_resource(bundle, SCRIPT)
    touch_resource(Path.cwd(), SCRIPT)
    explicit = tmp_path / "custom.js"  # The constructor preserves it even if absent.
    assert DSSClientBridge(server_script_path=str(explicit))._server_script_path == explicit
    assert DSSClientBridge()._server_script_path == external
    external.unlink()
    assert DSSClientBridge()._server_script_path == bundled


def test_source_dss_path(frozen_layout, monkeypatch):
    from bridge.dss_client import DSSClientBridge

    monkeypatch.delattr(sys, "frozen")
    for root in (*frozen_layout, Path.cwd()):
        touch_resource(root, SCRIPT)
    assert DSSClientBridge()._server_script_path == ROOT / SCRIPT


def test_frozen_icons_resolve_independently(frozen_layout, tmp_path):
    from ui.theme import resolve_icon_paths

    exe, bundle = frozen_layout
    external_ico = touch_resource(exe, ICO)
    bundled_ico = touch_resource(bundle, ICO)
    bundled_png = touch_resource(bundle, PNG)
    touch_resource(Path.cwd(), PNG)
    assert resolve_icon_paths() == (external_ico, bundled_png)
    external_ico.unlink()
    external_png = touch_resource(exe, PNG)
    assert resolve_icon_paths() == (bundled_ico, external_png)

    absolute = tmp_path / "absolute.ico"
    config = {"ui": {"icon_ico_path": str(absolute)}}
    assert resolve_icon_paths(config) == (absolute, external_png)
    explicit = tmp_path / "base"
    assert resolve_icon_paths(base_dir=explicit) == (explicit / ICO, explicit / PNG)
    assert resolve_icon_paths(config, explicit) == (absolute, explicit / PNG)


def test_source_icons_are_relative_to_checkout(frozen_layout, monkeypatch):
    from ui.theme import resolve_icon_paths

    monkeypatch.delattr(sys, "frozen")
    for root in (*frozen_layout, Path.cwd()):
        touch_resource(root, ICO)
        touch_resource(root, PNG)
    assert resolve_icon_paths() == (ROOT / ICO, ROOT / PNG)


# Use a fresh interpreter so already-imported modules from pytest collection cannot
# hide eager imports. Record attempted imports even if the app catches ImportError.
IMPORT_TRAP = """
import importlib.abc
import os
import sys

class Trap(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname.split('.')[0] in forbidden:
            attempted.append(fullname)
            raise ImportError(f'unexpected import: {fullname}')

attempted = []
sys.meta_path.insert(0, Trap())
import main
assert not attempted, attempted
assert not ({'PySide6', 'ui', 'fastmcp', 'agent'} & sys.modules.keys())
"""


def run_entry(tmp_path, monkeypatch, forbidden, body):
    monkeypatch.setenv("PYTHONPATH", str(ROOT))
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    monkeypatch.delenv("PYQTGRAPH_QT_LIB", raising=False)
    monkeypatch.setenv("FASTMCP_TELEMETRY_MODE", "off")
    monkeypatch.setenv("FASTMCP_CHECK_FOR_UPDATES", "off")
    monkeypatch.setenv("OTEL_SDK_DISABLED", "true")
    desktop_isolation = (
        """
from PySide6.QtCore import QSettings
from ui import main_window
main_window.QSettings = lambda *_: QSettings('desktop.ini', QSettings.Format.IniFormat)
"""
        if "ui" not in forbidden
        else ""
    )
    child = subprocess.run(
        [
            sys.executable,
            "-B",
            "-c",
            f"forbidden = {forbidden!r}\n"
            + IMPORT_TRAP
            + desktop_isolation
            + textwrap.dedent(body)
            + "\nassert not attempted, attempted\n",
        ],
        cwd=tmp_path,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=45,
        check=False,
    )
    assert child.returncode == 0, f"stdout:\n{child.stdout}\nstderr:\n{child.stderr}"
    return child.stdout


def test_desktop_default_and_qt_passthrough(tmp_path, monkeypatch):
    run_entry(
        tmp_path,
        monkeypatch,
        ("fastmcp", "agent"),
        """
        real_build = main.build_application
        persistence_modes = []
        def build(argv, config, *, persist_settings: bool = True):
            persistence_modes.append(persist_settings)
            assert argv[1:] == ['-platform', 'offscreen']
            app, window = real_build(argv=argv, config=config, persist_settings=persist_settings)
            window.cancel_startup_update_check()
            from PySide6.QtCore import QTimer
            assert os.environ['PYQTGRAPH_QT_LIB'] == 'PySide6'
            QTimer.singleShot(0, lambda: app.exit(17))
            return app, window
        main.build_application = build
        assert main.main(['-platform', 'offscreen']) == 17
        assert len(persistence_modes) == 1 and persistence_modes[0] is True
    """,
    )


def test_desktop_smoke_uses_explicit_config_and_icon(tmp_path, monkeypatch):
    config = write_config(tmp_path / "custom.yaml", "optiscope_dark_blue")
    output = run_entry(
        tmp_path,
        monkeypatch,
        ("fastmcp", "agent"),
        f"""
        real_build = main.build_application
        persistence_modes = []
        def build(argv, config, *, persist_settings: bool = True):
            persistence_modes.append(persist_settings)
            return real_build(argv=argv, config=config, persist_settings=persist_settings)
        main.build_application = build
        assert main.main(['--config', {str(config)!r}, '--smoke-test']) == 0
        assert len(persistence_modes) == 1 and persistence_modes[0] is False
    """,
    )
    assert "window=MainWindow" in output
    assert "theme=optiscope_dark_blue" in output
    assert "icon_loaded=True" in output
    assert "version=0.2.0" in output


def test_mcp_smoke_registers_seven_tools_and_closes(tmp_path, monkeypatch):
    output = run_entry(
        tmp_path,
        monkeypatch,
        ("PySide6", "ui"),
        """
        import agent.mcp_server as mcp
        closed = []
        real_close = mcp.OptiScopeMCPService.close
        def close(service):
            real_close(service)
            closed.append(service)
        mcp.OptiScopeMCPService.close = close
        expected = {
            'inspect_data_file', 'analyze_step_response', 'plot_and_export',
            'ccs_connect', 'ccs_status', 'ccs_read_symbol', 'ccs_write_symbol',
        }
        real_create = mcp.create_mcp_server
        def create(*, config):
            assert config['features']['bridge_mode'] == 'mock'
            server = real_create(config=config)
            assert main._collect_registered_mcp_tools(server) == expected
            return server
        mcp.create_mcp_server = create
        assert main.main(['--mcp', '--smoke-test']) == 0
        assert len(closed) == 1
    """,
    )
    assert "version=0.2.0, tools=7" in output


@pytest.mark.parametrize("transport", [None, "stdio", "sse", "streamable-http"])
@pytest.mark.parametrize("missing", [True, False], ids=["windowed-none", "parent-pipes"])
def test_mcp_dispatch_and_console_free_streams(tmp_path, monkeypatch, transport, missing):
    config = write_config(tmp_path / "mcp.yaml", "explicit_mcp")
    run_entry(
        tmp_path,
        monkeypatch,
        ("PySide6", "ui"),
        f"""
        import agent.mcp_server as mcp
        original = sys.stdin, sys.stdout, sys.stderr
        expected_transport = {transport!r}
        missing = {missing!r}
        args = ['--mcp', '--config', {str(config)!r}]
        if expected_transport is not None:
            args += ['--transport', expected_transport]
        seen = []
        def run(*, config, transport):
            assert config['ui']['theme'] == 'explicit_mcp'
            assert transport == expected_transport
            assert sys.stdin is original[0]
            if missing:
                assert isinstance(sys.stderr.isatty(), bool)
                sys.stderr.write('stderr is usable')
                if transport in ('sse', 'streamable-http'):
                    assert isinstance(sys.stdout.isatty(), bool)
                    sys.stdout.write('stdout is usable')
                else:
                    assert sys.stdout is None
                seen.extend(stream for stream in (sys.stdout, sys.stderr) if stream)
            else:
                assert sys.stdout is original[1]
                assert sys.stderr is original[2]
            return 19
        mcp.run_mcp_server = run
        try:
            if missing:
                sys.stdout = sys.stderr = None
            assert main.main(args) == 19
            if missing:
                assert sys.stdout is None and sys.stderr is None
                assert all(stream.closed for stream in seen)
        finally:
            sys.stdin, sys.stdout, sys.stderr = original
    """,
    )
