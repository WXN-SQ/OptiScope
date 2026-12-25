import subprocess
import sys
from datetime import datetime
from importlib.util import find_spec
from pathlib import Path

import pytest
import yaml

from bridge import mock_dss
from bridge.mock_dss import BridgeError, MockDSSBridge, SymbolLimitSpec


@pytest.fixture
def mock():
    return MockDSSBridge()


def test_mock_default_connection_reads_and_disconnect(mock, assert_error):
    status = mock.status()
    assert isinstance(mock, mock_dss.BaseTargetBridge)
    assert isinstance(status, mock_dss.BridgeStatus)
    assert not status.connected and status.mode == "mock"
    with pytest.raises(BridgeError) as exc:
        mock.read_symbol("g_Kp")
    assert_error(exc.value, "ERR_BRIDGE_NOT_CONNECTED")

    connected = mock.connect("fake.ccxml", "Fake_CPU")
    assert connected.connected and connected.mode == "mock"
    assert connected.ccxml_path == "fake.ccxml" and connected.target_cpu == "Fake_CPU"
    assert connected.uptime_ms >= 0
    assert mock.status().uptime_ms >= connected.uptime_ms

    listing = {spec.symbol: spec for spec in mock.list_writable_symbols()}
    assert set(listing) == {"g_Kp", "g_Ki", "g_Kd"}
    for symbol, default in {"g_Kp": 0.5, "g_Ki": 0.1, "g_Kd": 0.08}.items():
        spec = listing[symbol]
        assert spec.writable and spec.value_type == "float"
        assert (spec.min_value, spec.max_value) == (0.0, 100.0)
        read = mock.read_symbol(symbol)
        assert isinstance(read, mock_dss.SymbolReadResult)
        assert (read.symbol, read.value, read.value_type) == (symbol, default, "float")
        datetime.fromisoformat(read.timestamp_iso)

    assert not mock.disconnect().connected
    assert not mock.disconnect().connected
    with pytest.raises(BridgeError) as exc:
        mock.write_symbol("g_Kp", 1.0)
    assert_error(exc.value, "ERR_BRIDGE_NOT_CONNECTED")


def test_mock_write_readback_and_inclusive_endpoints(mock):
    mock.connect()
    low = mock.write_symbol("g_Kp", 0.0)
    assert isinstance(low, mock_dss.SymbolWriteResult)
    assert low.symbol == "g_Kp" and low.previous_value == 0.5
    assert low.written_value == low.readback_value == 0.0 and low.verified is True
    datetime.fromisoformat(low.timestamp_iso)
    high = mock.write_symbol("g_Kp", 100, verify_readback=False)
    assert high.previous_value == 0.0 and high.written_value == 100.0
    assert high.readback_value is None and high.verified is False
    read = mock.read_symbol("g_Kp")
    assert read.value == 100.0 and type(read.value) is float


@pytest.mark.parametrize(
    ("value", "code"),
    [
        (-0.01, "ERR_VALUE_OUT_OF_RANGE"),
        (100.01, "ERR_VALUE_OUT_OF_RANGE"),
        (float("nan"), "ERR_TYPE_MISMATCH"),
        (float("inf"), "ERR_TYPE_MISMATCH"),
        (float("-inf"), "ERR_TYPE_MISMATCH"),
        (True, "ERR_TYPE_MISMATCH"),
        (False, "ERR_TYPE_MISMATCH"),
        ("1.0", "ERR_TYPE_MISMATCH"),
        (None, "ERR_TYPE_MISMATCH"),
    ],
)
def test_rejected_writes_leave_actual_value_unchanged(mock, assert_error, value, code):
    mock.connect()
    with pytest.raises(BridgeError) as exc:
        mock.write_symbol("g_Kp", value)
    assert_error(exc.value, code)
    assert mock.read_symbol("g_Kp").value == 0.5


def test_mock_accepts_frozen_dss_section():
    path = Path(__file__).resolve().parents[2] / "configs" / "app_config.yaml"
    dss = yaml.safe_load(path.read_text(encoding="utf-8"))["dss"]
    mock = MockDSSBridge(dss_config=dss)
    assert {item.symbol: item for item in mock.list_writable_symbols()} == {
        name: SymbolLimitSpec(symbol=name, **fields) for name, fields in dss["writable_symbols"].items()
    }
    mock.connect()
    assert [mock.read_symbol(name).value for name in ("g_Kp", "g_Ki", "g_Kd")] == [0.5, 0.1, 0.08]


def test_mock_custom_dss_whitelist_int_and_read_only_guards(assert_error):
    mock = MockDSSBridge(dss_config={
        "ccxml_path": "configured.ccxml",
        "target_cpu": "CPU",
        "writable_symbols": {
            "g_Count": {
                "value_type": "int", "min_value": 0, "max_value": 10,
                "unit": "counts", "description": "sample count",
            },
            "g_Kp": {"value_type": "float", "writable": False},
            "g_Free": {"value_type": "float"},
        },
    })
    status = mock.connect()
    assert (status.ccxml_path, status.target_cpu) == ("configured.ccxml", "CPU")
    listing = {item.symbol: item for item in mock.list_writable_symbols()}
    assert set(listing) == {"g_Count", "g_Free"}
    assert listing["g_Count"].unit == "counts" and listing["g_Count"].description == "sample count"
    assert mock.read_symbol("g_Count").value_type == "int"
    write = mock.write_symbol("g_Count", 10)
    assert write.verified and type(write.readback_value) is int and write.readback_value == 10
    for bad in (1.5, True, "2"):
        with pytest.raises(BridgeError) as exc:
            mock.write_symbol("g_Count", bad)
        assert_error(exc.value, "ERR_TYPE_MISMATCH")
    assert mock.read_symbol("g_Count").value == 10
    assert mock.write_symbol("g_Free", -1000.5).verified
    for read_only in ("g_Kp", "g_Ki", "not-whitelisted"):
        with pytest.raises(BridgeError) as exc:
            mock.write_symbol(read_only, 1.0)
        assert_error(exc.value, "ERR_SYMBOL_READ_ONLY")
    assert mock.read_symbol("g_Kp").value == 0.5
    assert mock.read_symbol("g_Ki").value == 0.1


def test_mock_accepts_factory_specs_and_respects_empty_whitelist(assert_error):
    specs = {"g_Ki": SymbolLimitSpec("g_Ki", "float", min_value=0.0, max_value=2.0)}
    mock = MockDSSBridge(symbol_specs=specs)
    assert mock.list_writable_symbols() == list(specs.values())
    mock.connect()
    assert mock.write_symbol("g_Ki", 1.5).verified
    for empty in (
        MockDSSBridge(symbol_specs={}), MockDSSBridge(dss_config={"writable_symbols": {}}),
    ):
        empty.connect()
        assert not empty.list_writable_symbols()
        with pytest.raises(BridgeError) as exc:
            empty.write_symbol("g_Ki", 1.5)
        assert_error(exc.value, "ERR_SYMBOL_READ_ONLY")


def test_mock_disconnect_fault_and_recovery(mock, assert_error):
    mock.connect()
    mock.write_symbol("g_Kp", 0.9)
    mock.simulate_disconnect()
    assert not mock.status().connected
    for request in (lambda: mock.read_symbol("g_Kp"), lambda: mock.write_symbol("g_Kp", 1.1)):
        with pytest.raises(BridgeError) as exc:
            request()
        assert_error(exc.value, "ERR_BRIDGE_NOT_CONNECTED")
    mock.connect()
    assert mock.read_symbol("g_Kp").value == 0.9


def test_mock_timeout_fault_cannot_mutate_target(mock, assert_error):
    mock.inject_fault("connect", "ERR_BRIDGE_TIMEOUT")
    with pytest.raises(BridgeError) as exc:
        mock.connect(timeout_ms=70)
    assert_error(exc.value, "ERR_BRIDGE_TIMEOUT")
    assert not mock.status().connected
    mock.clear_faults()
    mock.connect()
    mock.inject_fault("read", "ERR_BRIDGE_TIMEOUT")
    mock.inject_fault("write", "ERR_BRIDGE_TIMEOUT")
    for request in (
        lambda: mock.read_symbol("g_Kp", timeout_ms=35),
        lambda: mock.write_symbol("g_Kp", 42.0, timeout_ms=36),
    ):
        with pytest.raises(BridgeError) as exc:
            request()
        assert_error(exc.value, "ERR_BRIDGE_TIMEOUT")
    mock.clear_faults()
    assert mock.read_symbol("g_Kp").value == 0.5


def test_mock_missing_symbol_fault_and_recovery(mock, assert_error):
    mock.connect()
    with pytest.raises(BridgeError) as exc:
        mock.read_symbol("unknown")
    assert_error(exc.value, "ERR_SYMBOL_NOT_FOUND")
    mock.inject_fault("read", "ERR_SYMBOL_NOT_FOUND", "Injected missing symbol")
    mock.inject_fault("write", "ERR_SYMBOL_NOT_FOUND", "Injected missing symbol")
    for request in (lambda: mock.read_symbol("g_Kd"), lambda: mock.write_symbol("g_Kd", 0.4)):
        with pytest.raises(BridgeError) as exc:
            request()
        payload = assert_error(exc.value, "ERR_SYMBOL_NOT_FOUND")
        assert payload["message"] == "Injected missing symbol"
    mock.clear_faults()
    assert mock.read_symbol("g_Kd").value == 0.08


def test_mock_constructor_initial_values_and_target_defaults():
    defaults = MockDSSBridge()
    assert defaults.connect().target_cpu == "MockDSP_C28xx"
    custom = MockDSSBridge(
        initial_values={"g_Kp": 2, "g_ReadOnlyInt": 19},
        ccxml_path="configured.ccxml", target_cpu="custom",
    )
    status = custom.connect()
    assert (status.ccxml_path, status.target_cpu) == ("configured.ccxml", "custom")
    assert custom.read_symbol("g_Kp").value == 2.0
    assert custom.read_symbol("g_Kp").value_type == "float"
    assert custom.read_symbol("g_ReadOnlyInt").value == 19
    assert custom.read_symbol("g_ReadOnlyInt").value_type == "int"


def test_mock_reuses_formal_contract_when_installed():
    if find_spec("bridge.base_bridge") is not None:
        from bridge import base_bridge
        for name in (
            "BaseTargetBridge", "BridgeError", "BridgeStatus", "SymbolLimitSpec",
            "SymbolReadResult", "SymbolWriteResult", "validate_write_guard",
        ):
            assert getattr(mock_dss, name) is getattr(base_bridge, name)
    else:
        assert issubclass(MockDSSBridge, mock_dss.BaseTargetBridge)
        assert not MockDSSBridge.__abstractmethods__


@pytest.mark.parametrize(
    "broken_source",
    [
        "import qa_missing_bridge_dependency",
        "raise ModuleNotFoundError('broken bridge', name=__name__)",
        "raise ImportError('broken bridge')",
    ],
)
def test_mock_does_not_hide_import_errors_from_present_formal_module(tmp_path, broken_source):
    isolated = tmp_path / "isolated_bridge"
    isolated.mkdir()
    (isolated / "__init__.py").write_text("", encoding="utf-8")
    (isolated / "mock_dss.py").write_bytes(Path(mock_dss.__file__).read_bytes())
    (isolated / "base_bridge.py").write_text(broken_source, encoding="utf-8")
    result = subprocess.run(
        [sys.executable, "-B", "-c", "import isolated_bridge.mock_dss"],
        cwd=tmp_path, text=True, capture_output=True, timeout=10, check=False,
    )
    assert result.returncode != 0
    assert "qa_missing_bridge_dependency" in result.stderr or "broken bridge" in result.stderr
