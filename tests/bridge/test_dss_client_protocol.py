"""DSSClientBridge contract tests over local stdin/stdout; never launch CCS/DSP."""

import json
import sys
from datetime import datetime
from pathlib import Path
from uuid import UUID

import pytest

from bridge.base_bridge import BridgeError, SymbolLimitSpec
from bridge.dss_client import DSSClientBridge
from bridge.factory import create_bridge

FAKE_SCRIPT = Path(__file__).resolve().parents[1] / "fixtures" / "fake_dss_jsonl.py"


@pytest.fixture
def make_client(tmp_path):
    clients = []

    def create(scenario="happy"):
        transcript = tmp_path / "requests.jsonl"
        client = DSSClientBridge(
            command=[sys.executable, "-u", str(FAKE_SCRIPT), str(transcript), scenario],
            ccxml_path="fake.ccxml",
            target_cpu="模拟_CPU",
            symbol_specs={
                "g_Kp": SymbolLimitSpec("g_Kp", "float", min_value=0, max_value=100),
                "g_Locked": SymbolLimitSpec("g_Locked", "int", writable=False),
            },
        )
        clients.append(client)
        return client, transcript

    yield create
    for client in clients:
        try:
            client.disconnect()
        except BridgeError as exc:
            # A client may report an already-dead transport during cleanup.
            if exc.code not in {"ERR_BRIDGE_PROCESS_EXITED", "ERR_BRIDGE_NOT_CONNECTED"}:
                raise


def read_frames(path):
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def test_json_lines_connect_status_read_write_disconnect_and_utf8(make_client, assert_error):
    client, transcript = make_client()
    assert not client.status().connected
    with pytest.raises(BridgeError) as exc:
        client.read_symbol("g_Kp")
    assert_error(exc.value, "ERR_BRIDGE_NOT_CONNECTED")
    assert not transcript.exists()

    status = client.connect()
    assert status.connected and status.mode == "dss"
    assert status.target_cpu == "模拟_CPU" and status.ccxml_path == "fake.ccxml"
    assert status.engine_version == "QA"
    assert client.status().connected

    read = client.read_symbol("g_Kp")
    assert (read.symbol, read.value, read.value_type) == ("g_Kp", 0.5, "float")
    datetime.fromisoformat(read.timestamp_iso)
    write = client.write_symbol("g_Kp", 0.75)
    assert (write.symbol, write.previous_value, write.written_value) == ("g_Kp", 0.5, 0.75)
    assert write.verified is True and write.readback_value == 0.75
    datetime.fromisoformat(write.timestamp_iso)

    unverified = client.write_symbol("g_Kp", 1.25, verify_readback=False)
    assert unverified.previous_value == 0.75 and unverified.written_value == 1.25
    assert unverified.verified is False and unverified.readback_value is None
    assert client.read_symbol("g_Kp").value == 1.25

    with pytest.raises(BridgeError) as exc:
        client.read_symbol("未知")
    payload = assert_error(exc.value, "ERR_SYMBOL_NOT_FOUND")
    assert payload["message"] == "符号不存在" and payload["details"]["symbol"] == "未知"
    assert not client.disconnect().connected
    with pytest.raises(BridgeError) as exc:
        client.write_symbol("g_Kp", 2)
    assert_error(exc.value, "ERR_BRIDGE_NOT_CONNECTED")

    frames = read_frames(transcript)
    assert len({UUID(frame["id"]) for frame in frames}) == len(frames)
    assert all(frame["protocol_version"] == "1.0" for frame in frames)
    assert any(
        frame["cmd"] == "connect" and frame["params"] == {
            "ccxml_path": "fake.ccxml", "target_cpu": "模拟_CPU",
        }
        for frame in frames
    )
    assert "disconnect" in [frame["cmd"] for frame in frames]
    assert [frame["params"] for frame in frames if frame["cmd"] == "write"] == [
        {"symbol": "g_Kp", "value": 0.75, "verify_readback": True},
        {"symbol": "g_Kp", "value": 1.25, "verify_readback": False},
    ]


def test_client_prewrite_guards_do_not_transmit_write(make_client, assert_error):
    client, transcript = make_client()
    client.connect()
    for symbol, value, code in (
        ("g_Kp", -1, "ERR_VALUE_OUT_OF_RANGE"),
        ("g_Kp", 101, "ERR_VALUE_OUT_OF_RANGE"),
        ("g_Kp", True, "ERR_TYPE_MISMATCH"),
        ("g_Kp", "1.0", "ERR_TYPE_MISMATCH"),
        ("g_Kp", float("nan"), "ERR_TYPE_MISMATCH"),
        ("g_Kp", float("inf"), "ERR_TYPE_MISMATCH"),
        ("g_Locked", 1, "ERR_SYMBOL_READ_ONLY"),
        ("unlisted", 1, "ERR_SYMBOL_READ_ONLY"),
    ):
        with pytest.raises(BridgeError) as exc:
            client.write_symbol(symbol, value)
        assert_error(exc.value, code)
    assert client.read_symbol("g_Kp").value == 0.5
    assert not any(frame["cmd"] == "write" for frame in read_frames(transcript))


@pytest.mark.parametrize(
    ("scenario", "code"),
    [
        ("bad_json", "ERR_BRIDGE_PROTOCOL_ERROR"),
        ("missing_envelope_field", "ERR_BRIDGE_PROTOCOL_ERROR"),
        ("missing_data_field", "ERR_BRIDGE_PROTOCOL_ERROR"),
        ("wrong_id", "ERR_BRIDGE_PROTOCOL_ERROR"),
        ("wrong_version", "ERR_BRIDGE_PROTOCOL_ERROR"),
        ("timeout", "ERR_BRIDGE_TIMEOUT"),
        ("process_exit", "ERR_BRIDGE_PROCESS_EXITED"),
    ],
)
def test_client_read_transport_errors(make_client, assert_error, scenario, code):
    client, transcript = make_client(scenario)
    client.connect()
    with pytest.raises(BridgeError) as exc:
        client.read_symbol("g_Kp", timeout_ms=750)
    assert_error(exc.value, code)
    assert any(frame["cmd"] == "read" for frame in read_frames(transcript))


def test_client_maps_failed_connect_response(make_client, assert_error):
    client, transcript = make_client("connect_failure")
    with pytest.raises(BridgeError) as exc:
        client.connect()
    assert_error(exc.value, "ERR_BRIDGE_CONNECT_FAILED")
    assert not client.status().connected
    assert any(frame["cmd"] == "connect" for frame in read_frames(transcript))


def test_client_maps_subprocess_startup_error(tmp_path, assert_error):
    client = DSSClientBridge(command=[str(tmp_path / "not-an-executable.exe")], ccxml_path="fake")
    with pytest.raises(BridgeError) as exc:
        client.connect()
    assert_error(exc.value, "ERR_BRIDGE_CONNECT_FAILED")


def test_factory_disabled_rejects_connect_read_and_write(assert_error):
    try:
        bridge = create_bridge({"features": {"enable_dss_bridge": False, "bridge_mode": "mock"}})
    except BridgeError as exc:
        assert_error(exc, "ERR_BRIDGE_DISABLED")
        return
    for operation in (
        bridge.connect, lambda: bridge.read_symbol("g_Kp"), lambda: bridge.write_symbol("g_Kp", 1.0),
    ):
        with pytest.raises(BridgeError) as exc:
            operation()
        assert_error(exc.value, "ERR_BRIDGE_DISABLED")
