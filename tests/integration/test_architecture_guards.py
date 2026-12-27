"""Freeze layer boundaries and desktop resources without importing GUI packages."""

import ast
import struct
import subprocess
import sys
from pathlib import Path

import pytest

from core.errors import ErrorCode

ROOT = Path(__file__).resolve().parents[2]
LAYERS = {
    "core": {"ui", "bridge", "agent", "PySide6", "pyqtgraph", "fastmcp", "mcp"},
    "bridge": {"core", "ui", "agent", "PySide6", "pyqtgraph", "fastmcp", "mcp", "matplotlib"},
    "ui": {"agent", "fastmcp", "mcp"},
    "agent": {"ui", "PySide6", "PySide2", "PyQt6", "PyQt5", "qtpy", "pyqtgraph"},
}
PURE_LAYER_DEPS = {
    "core": {"numpy", "matplotlib", "yaml"},
    "bridge": {"yaml"},
}
PUBLIC = {
    "core": {"config", "engine", "errors", "models", "updater", "version"}
    | {
        "load_app_config",
        "inspect_data_file",
        "parse_step_file",
        "deduplicate_refs",
        "compute_step_metrics",
        "analyze_step_files",
        "export_step_plot",
        "ErrorCode",
        "OptiScopeError",
        "AxisConfig",
        "MergedRefGroup",
        "ParsedStepData",
        "PlotExportConfig",
        "PlotExportResult",
        "StepAnalysisBundle",
        "StepMetricsConfig",
        "StepMetricsResult",
        "StepParseConfig",
        "ChannelOrder",
        "ExportFormat",
    },
    "bridge": {
        "factory",
        "base_bridge",
        "create_bridge",
        "BaseTargetBridge",
        "BridgeError",
        "BridgeStatus",
        "SymbolLimitSpec",
        "SymbolReadResult",
        "SymbolWriteResult",
    },
}


def imports(tree, package):
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for name in node.names:
                yield node.lineno, name.name
        elif isinstance(node, ast.ImportFrom):
            if node.level > len(package):
                # Invalid beyond-top-level for a top-level import of the project,
                # but still detect the target of e.g. `from .. import bridge`.
                base = ()
            elif node.level:
                base = tuple(package[: len(package) - node.level + 1])
            else:
                base = ()
            if node.module:
                base += tuple(node.module.split("."))
            for name in node.names:
                yield node.lineno, ".".join((*base, name.name))


def forbidden(layer, target):
    root, _, member = target.partition(".")
    if root in LAYERS[layer]:
        return True
    if layer in PURE_LAYER_DEPS and root != layer:
        return root not in sys.stdlib_module_names and root not in PURE_LAYER_DEPS[layer]
    if layer in {"agent", "ui"} and root in PUBLIC and member:
        return member.split(".", 1)[0] not in PUBLIC[root]
    return False


@pytest.mark.parametrize("layer", sorted(LAYERS))
def test_layer_import_boundaries(layer):
    violations = []
    sources = sorted((ROOT / layer).rglob("*.py"))
    assert sources, f"missing source layer: {layer}"
    for source in sources:
        relative = source.relative_to(ROOT)
        tree = ast.parse(source.read_text(encoding="utf-8"), filename=str(relative))
        for lineno, target in imports(tree, relative.parts[:-1]):
            if forbidden(layer, target):
                violations.append(f"{relative}:{lineno}: {target}")
    assert not violations, "Forbidden imports:\n" + "\n".join(violations)


@pytest.mark.parametrize(
    ("layer", "source", "package", "expected"),
    [
        ("core", "from .. import ui as desktop", ("core", "parsers"), False),
        ("core", "from ... import ui as desktop", ("core", "parsers"), True),
        ("bridge", "from ..core import engine", ("bridge",), True),
        ("ui", "from ...core import parsers as p", ("ui", "widgets"), True),
        ("ui", "from bridge import mock_dss", ("ui",), True),
        ("agent", "import bridge.dss_client as dss", ("agent",), True),
        ("agent", "from bridge import create_bridge", ("agent",), False),
        ("ui", "from core.engine import analyze_step_files", ("ui",), False),
        ("ui", "from core import updater", ("ui",), False),
        ("agent", "from core.version import APP_VERSION", ("agent",), False),
        ("ui", "from mcp import ClientSession", ("ui",), True),
        ("agent", "from PySide6 import QtCore", ("agent",), True),
        ("core", "from fastmcp import FastMCP", ("core",), True),
    ],
)
def test_import_guard_resolves_relative_and_from_imports(layer, source, package, expected):
    [(line, target)] = list(imports(ast.parse(source), package))
    assert line == 1
    assert forbidden(layer, target) is expected, target


def test_ico_contains_all_frozen_sizes():
    data = (ROOT / "assets/icons/optiscope_icon.ico").read_bytes()
    reserved, icon_type, entry_count = struct.unpack_from("<HHH", data)
    assert (reserved, icon_type, entry_count) == (0, 1, 6)
    directory_end = 6 + 16 * entry_count
    assert len(data) > directory_end
    sizes = []
    for index in range(entry_count):
        width, height, _, reserved, _, _, length, offset = struct.unpack_from(
            "<BBBBHHII",
            data,
            6 + index * 16,
        )
        assert reserved == 0
        assert length > 0 and directory_end <= offset <= len(data) - length
        sizes.append((width or 256, height or 256))
    assert sorted(sizes) == [(side, side) for side in (16, 32, 48, 64, 128, 256)]


def test_ui_maps_every_frozen_error_without_gui_import():
    tree = ast.parse((ROOT / "ui/theme.py").read_text(encoding="utf-8"))
    [mapping] = [
        node.value
        for node in tree.body
        if isinstance(node, ast.AnnAssign)
        and isinstance(node.target, ast.Name)
        and node.target.id == "ERROR_UI_MAP"
    ]
    assert isinstance(mapping, ast.Dict)
    frozen = {
        "ERR_FILE_NOT_FOUND",
        "ERR_FILE_EMPTY",
        "ERR_INVALID_NUMERIC",
        "ERR_ODD_SAMPLE_COUNT",
        "ERR_SAMPLE_COUNT_MISMATCH",
        "ERR_INVALID_CHANNEL_ORDER",
        "ERR_UNSUPPORTED_FORMAT",
        "ERR_INSUFFICIENT_SAMPLES",
        "ERR_NO_VISIBLE_CURVES",
        "ERR_EXPORT_FAILED",
        "ERR_BRIDGE_DISABLED",
        "ERR_BRIDGE_NOT_CONNECTED",
        "ERR_BRIDGE_CONNECT_FAILED",
        "ERR_BRIDGE_TIMEOUT",
        "ERR_BRIDGE_PROCESS_EXITED",
        "ERR_BRIDGE_PROTOCOL_ERROR",
        "ERR_SYMBOL_NOT_FOUND",
        "ERR_TYPE_MISMATCH",
        "ERR_VALUE_OUT_OF_RANGE",
        "ERR_SYMBOL_READ_ONLY",
        "ERR_WRITE_CONFIRMATION_REQUIRED",
        "ERR_UPDATE_INVALID_URL",
        "ERR_UPDATE_CHECK_FAILED",
        "ERR_UPDATE_MANIFEST_INVALID",
        "ERR_UPDATE_DOWNLOAD_FAILED",
        "ERR_UPDATE_HASH_MISMATCH",
        "ERR_UPDATE_CANCELLED",
        "ERR_UPDATE_LAUNCH_FAILED",
    }
    assert len(frozen) == 28
    assert {code.value for code in ErrorCode} == frozen
    assert all(code.name == code.value and code.value.startswith("ERR_") for code in ErrorCode)

    def error_value(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return node.value
        assert isinstance(node, ast.Attribute) and node.attr == "value", ast.dump(node)
        member = node.value
        assert isinstance(member, ast.Attribute), ast.dump(member)
        assert isinstance(member.value, ast.Name) and member.value.id == "ErrorCode"
        return ErrorCode[member.attr].value

    codes = [error_value(node) for node in mapping.keys]
    assert len(codes) == len(set(codes))
    assert set(codes) == frozen
    for code, entry in zip(codes, mapping.values, strict=True):
        assert isinstance(entry, ast.Call) and isinstance(entry.func, ast.Name)
        assert entry.func.id == "ErrorUIMapping"
        fields = {field.arg: field.value for field in entry.keywords}
        assert error_value(fields["code"]) == code
        for field in ("short_text", "target_area", "recovery_action"):
            text = fields[field]
            assert isinstance(text, ast.Constant) and isinstance(text.value, str), (code, field)
            assert text.value.strip(), (code, field)


def test_core_imports_leave_gui_and_matplotlib_unloaded():
    script = """
import importlib
import sys
for name in ('core', 'core.config', 'core.version', 'core.updater', 'core.engine'):
    importlib.import_module(name)
    forbidden = {'matplotlib', 'PySide6', 'pyqtgraph'}
    loaded = {module.split('.')[0] for module in sys.modules}
    assert not loaded & forbidden, (name, loaded & forbidden)
"""
    result = subprocess.run(
        [sys.executable, "-B", "-c", script],
        cwd=ROOT,
        capture_output=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 0, result.stderr.decode(errors="replace")
