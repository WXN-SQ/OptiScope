"""Persistent JSON Lines client for the Rhino DSS bridge process."""

from __future__ import annotations

import json
import logging
import math
import queue
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Self

from .base_bridge import (
    ERR_BRIDGE_CONNECT_FAILED,
    ERR_BRIDGE_NOT_CONNECTED,
    ERR_BRIDGE_PROCESS_EXITED,
    ERR_BRIDGE_PROTOCOL_ERROR,
    ERR_BRIDGE_TIMEOUT,
    BaseTargetBridge,
    BridgeError,
    BridgeStatus,
    SymbolLimitSpec,
    SymbolReadResult,
    SymbolWriteResult,
    validate_write_guard,
)

PROTOCOL_VERSION = "1.0"


class DSSClientBridge(BaseTargetBridge):
    def __init__(
        self,
        dss_bat_path: str = "",
        server_script_path: str | Path | None = None,
        ccxml_path: str = "",
        target_cpu: str | None = None,
        symbol_specs: Mapping[str, SymbolLimitSpec] | None = None,
        timeout_ms: int = 5000,
        connect_timeout_ms: int = 15000,
        command: Sequence[str] | None = None,
    ) -> None:
        if timeout_ms <= 0 or connect_timeout_ms <= 0:
            raise ValueError("DSS timeouts must be positive")
        self._dss_bat_path = dss_bat_path
        if server_script_path is None:
            if getattr(sys, "frozen", False):
                exe_dir = Path(sys.executable).resolve().parent
                meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
                executable_script = exe_dir / "bridge" / "dss_server.js"
                server_script_path = (
                    executable_script
                    if executable_script.exists()
                    else meipass / "bridge" / "dss_server.js"
                )
            else:
                server_script_path = Path(__file__).with_name("dss_server.js")
        self._server_script_path = Path(server_script_path)
        self._command = list(command) if command is not None else None
        self._specs = dict(symbol_specs or {})
        self._default_ccxml = ccxml_path
        self._default_cpu = target_cpu
        self._timeout_ms = timeout_ms
        self._connect_timeout_ms = connect_timeout_ms
        self._heartbeat_interval = min(timeout_ms, 5000) / 1000.0
        self._process: subprocess.Popen[str] | None = None
        self._responses: queue.Queue[object] = queue.Queue()
        self._stderr_tail: list[str] = []
        self._lock = threading.RLock()
        self._connected = False
        self._started_at = 0.0
        self._last_response_at = 0.0
        self._ccxml: str | None = None
        self._cpu: str | None = None
        self._engine_version: str | None = None

    def _reader(self, stream: Any) -> None:
        try:
            for line in stream:
                self._responses.put(line)
        finally:
            self._responses.put(None)

    def _stderr_reader(self, stream: Any) -> None:
        for line in stream:
            self._stderr_tail.append(line.rstrip())
            del self._stderr_tail[:-20]

    def _start(self) -> None:
        if self._process is not None and self._process.poll() is None:
            return
        if self._command is None:
            dss_path = Path(self._dss_bat_path)
            if not self._dss_bat_path or not dss_path.is_file():
                raise BridgeError(
                    ERR_BRIDGE_CONNECT_FAILED,
                    "Configured dss_bat_path is not a file",
                    {"dss_bat_path": self._dss_bat_path},
                )
            if not self._server_script_path.is_file():
                raise BridgeError(
                    ERR_BRIDGE_CONNECT_FAILED,
                    "Configured server_script_path is not a file",
                    {"server_script_path": str(self._server_script_path)},
                )
            command = [str(dss_path), str(self._server_script_path)]
        else:
            # Explicit injection is launched byte-for-byte as argv and skips DSS path checks.
            command = self._command
        self._responses = queue.Queue()
        self._stderr_tail = []
        try:
            self._process = subprocess.Popen(
                command,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                bufsize=1,
            )
        except (OSError, ValueError) as exc:
            raise BridgeError(
                ERR_BRIDGE_CONNECT_FAILED,
                "Failed to launch DSS process",
                {"command": command, "reason": str(exc)},
            ) from exc
        assert self._process.stdout is not None and self._process.stderr is not None
        threading.Thread(target=self._reader, args=(self._process.stdout,), daemon=True).start()
        threading.Thread(
            target=self._stderr_reader, args=(self._process.stderr,), daemon=True
        ).start()
        self._started_at = time.monotonic()
        self._last_response_at = 0.0

    def _terminate(self) -> None:
        process = self._process
        self._connected = False
        self._process = None
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)

    def _request(
        self, cmd: str, params: Mapping[str, Any] | None, timeout_ms: int
    ) -> dict[str, Any]:
        if timeout_ms <= 0:
            raise BridgeError(ERR_BRIDGE_TIMEOUT, "timeout_ms must be positive")
        process = self._process
        if process is None or process.poll() is not None:
            details = {"returncode": None if process is None else process.returncode}
            if self._stderr_tail:
                details["stderr_tail"] = self._stderr_tail[:]
            raise BridgeError(
                ERR_BRIDGE_PROCESS_EXITED,
                "DSS process is not running",
                details,
                recoverable=True,
            )
        request_id = str(uuid.uuid4())
        frame = {
            "protocol_version": PROTOCOL_VERSION,
            "id": request_id,
            "cmd": cmd,
            "params": dict(params or {}),
        }
        try:
            assert process.stdin is not None
            process.stdin.write(json.dumps(frame, separators=(",", ":")) + "\n")
            process.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise BridgeError(
                ERR_BRIDGE_PROCESS_EXITED,
                "DSS process exited while sending a request",
                {"cmd": cmd, "reason": str(exc)},
                recoverable=True,
            ) from exc
        try:
            raw = self._responses.get(timeout=timeout_ms / 1000.0)
        except queue.Empty as exc:
            # The request may have executed. In particular, callers must not replay writes.
            self._terminate()
            raise BridgeError(
                ERR_BRIDGE_TIMEOUT,
                "Timed out waiting for the matching DSS response",
                {"cmd": cmd, "id": request_id, "outcome_unknown": cmd == "write"},
                recoverable=cmd != "write",
            ) from exc
        if raw is None:
            details: dict[str, Any] = {"cmd": cmd, "returncode": process.poll()}
            if self._stderr_tail:
                details["stderr_tail"] = self._stderr_tail[:]
            raise BridgeError(
                ERR_BRIDGE_PROCESS_EXITED,
                "DSS process exited before responding",
                details,
                recoverable=cmd != "write",
            )
        try:
            response = json.loads(str(raw))
        except (TypeError, json.JSONDecodeError) as exc:
            self._terminate()
            raise BridgeError(
                ERR_BRIDGE_PROTOCOL_ERROR,
                "DSS emitted an invalid JSON response",
                {"line": str(raw).rstrip()},
                recoverable=False,
            ) from exc
        required = {"protocol_version", "id", "ok", "data", "error"}
        if (
            not isinstance(response, dict)
            or set(response) != required
            or response.get("protocol_version") != PROTOCOL_VERSION
            or response.get("id") != request_id
            or not isinstance(response.get("ok"), bool)
        ):
            self._terminate()
            raise BridgeError(
                ERR_BRIDGE_PROTOCOL_ERROR,
                "DSS response does not match the frozen protocol",
                {"expected_id": request_id, "response": response},
                recoverable=False,
            )
        self._last_response_at = time.monotonic()
        if not response["ok"]:
            if response["data"] is not None:
                self._terminate()
                raise BridgeError(
                    ERR_BRIDGE_PROTOCOL_ERROR,
                    "DSS error response contains non-null data",
                    {"response": response},
                    recoverable=False,
                )
            error = response["error"]
            if (
                not isinstance(error, dict)
                or set(error) != {"code", "message", "details"}
                or not isinstance(error.get("code"), str)
                or not isinstance(error.get("message"), str)
                or not isinstance(error.get("details"), dict)
            ):
                raise BridgeError(
                    ERR_BRIDGE_PROTOCOL_ERROR,
                    "DSS error response is malformed",
                    {"response": response},
                    recoverable=False,
                )
            raise BridgeError(
                error["code"],
                str(error.get("message", "DSS request failed")),
                error.get("details") if isinstance(error.get("details"), dict) else {},
                recoverable=error["code"] not in {ERR_BRIDGE_PROTOCOL_ERROR},
            )
        if response["error"] is not None or not isinstance(response["data"], dict):
            raise BridgeError(
                ERR_BRIDGE_PROTOCOL_ERROR,
                "DSS success response is malformed",
                {"response": response},
                recoverable=False,
            )
        return response["data"]

    def _heartbeat_if_due(self, timeout_ms: int) -> None:
        if self._last_response_at and (
            time.monotonic() - self._last_response_at >= self._heartbeat_interval
        ):
            data = self._request("ping", {}, min(timeout_ms, self._timeout_ms))
            _validate_ping_data(data)

    def connect(
        self,
        ccxml_path: str | None = None,
        target_cpu: str | None = None,
        timeout_ms: int = 15000,
    ) -> BridgeStatus:
        effective_timeout = _configured_timeout(
            timeout_ms, 15000, self._connect_timeout_ms
        )
        with self._lock:
            self._start()
            try:
                ping_data = self._request(
                    "ping", {}, min(effective_timeout, self._timeout_ms)
                )
                _validate_ping_data(ping_data)
                self._ccxml = ccxml_path or self._default_ccxml
                self._cpu = target_cpu or self._default_cpu or None
                data = self._request(
                    "connect",
                    {"ccxml_path": self._ccxml, "target_cpu": self._cpu},
                    effective_timeout,
                )
                _validate_connect_data(data)
                if (
                    data["ccxml_path"] != self._ccxml
                    or data["target_cpu"] != self._cpu
                ):
                    raise BridgeError(
                        ERR_BRIDGE_PROTOCOL_ERROR,
                        "DSS connect response does not match the request",
                        {"request_ccxml": self._ccxml, "response": data},
                        recoverable=False,
                    )
            except BridgeError as exc:
                self._terminate()
                if exc.code in {
                    ERR_BRIDGE_TIMEOUT,
                    ERR_BRIDGE_PROCESS_EXITED,
                    ERR_BRIDGE_PROTOCOL_ERROR,
                }:
                    raise
                raise BridgeError(
                    ERR_BRIDGE_CONNECT_FAILED,
                    "Failed to connect to the target",
                    {"cause": exc.to_dict()},
                    recoverable=True,
                ) from exc
            self._connected = True
            self._cpu = _optional_str(data.get("target_cpu"))
            self._ccxml = str(data["ccxml_path"])
            self._engine_version = _optional_str(data.get("engine_version"))
            return BridgeStatus(
                connected=True,
                mode="dss",
                target_cpu=self._cpu,
                ccxml_path=self._ccxml,
                engine_version=self._engine_version,
                uptime_ms=0,
            )

    def disconnect(self) -> BridgeStatus:
        with self._lock:
            if self._process is not None and self._process.poll() is None:
                try:
                    disconnect_data = self._request("disconnect", {}, self._timeout_ms)
                    _validate_disconnect_data(disconnect_data)
                    shutdown_data = self._request("shutdown", {}, self._timeout_ms)
                    _validate_shutdown_data(shutdown_data)
                except BridgeError:
                    self._terminate()
                    raise
            self._terminate()
            return BridgeStatus(
                connected=False,
                mode="dss",
                target_cpu=self._cpu,
                ccxml_path=self._ccxml,
                engine_version=self._engine_version,
                uptime_ms=0,
            )

    def status(self) -> BridgeStatus:
        process_alive = self._process is not None and self._process.poll() is None
        if process_alive:
            with self._lock:
                data = self._request("status", {}, self._timeout_ms)
            _validate_status_data(data)
            self._connected = data["connected"]
            self._cpu = _optional_str(data.get("target_cpu"))
            self._ccxml = _optional_str(data.get("ccxml_path"))
            self._engine_version = _optional_str(data.get("engine_version"))
        return BridgeStatus(
            connected=self._connected and process_alive,
            mode="dss",
            target_cpu=self._cpu,
            ccxml_path=self._ccxml,
            engine_version=self._engine_version,
            uptime_ms=(
                _nonnegative_int(data.get("uptime_ms"), "uptime_ms")
                if process_alive
                else 0
            ),
        )

    def _require_connected(self) -> None:
        process_alive = self._process is not None and self._process.poll() is None
        if not self._connected or not process_alive:
            raise BridgeError(
                ERR_BRIDGE_NOT_CONNECTED,
                "The target is not connected",
                recoverable=True,
            )

    def read_symbol(self, symbol: str, timeout_ms: int = 5000) -> SymbolReadResult:
        effective_timeout = _configured_timeout(timeout_ms, 5000, self._timeout_ms)
        with self._lock:
            self._require_connected()
            self._heartbeat_if_due(effective_timeout)
            data = self._request("read", {"symbol": symbol}, effective_timeout)
            _validate_read_data(data)
            _validate_response_symbol(data, symbol, "read")
        return SymbolReadResult(
            symbol=str(data["symbol"]),
            value=data["value"],
            value_type=data["value_type"],
            timestamp_iso=_timestamp(),
        )

    def write_symbol(
        self,
        symbol: str,
        value: float,
        verify_readback: bool = True,
        timeout_ms: int = 5000,
    ) -> SymbolWriteResult:
        guarded = validate_write_guard(symbol, value, self._specs)
        effective_timeout = _configured_timeout(timeout_ms, 5000, self._timeout_ms)
        with self._lock:
            self._require_connected()
            self._heartbeat_if_due(effective_timeout)
            data = self._request(
                "write",
                {
                    "symbol": symbol,
                    "value": guarded,
                    "verify_readback": bool(verify_readback),
                },
                effective_timeout,
            )
            _validate_write_data(data)
            _validate_response_symbol(data, symbol, "write")
            if data["written_value"] != guarded:
                raise BridgeError(
                    ERR_BRIDGE_PROTOCOL_ERROR,
                    "DSS write response does not match the requested value",
                    {"requested": guarded, "response": data["written_value"]},
                    recoverable=False,
                )
        return SymbolWriteResult(
            symbol=str(data["symbol"]),
            previous_value=data["previous_value"],
            written_value=data["written_value"],
            readback_value=data["readback_value"],
            verified=bool(data["verified"]),
            timestamp_iso=_timestamp(),
        )

    def list_writable_symbols(self) -> list[SymbolLimitSpec]:
        return [spec for spec in self._specs.values() if spec.writable]

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> None:
        self.disconnect()

    def __del__(self) -> None:
        try:
            self._terminate()
        except (OSError, RuntimeError, subprocess.SubprocessError, ValueError):
            logging.getLogger(__name__).debug(
                "Failed to terminate DSS process during cleanup", exc_info=True
            )


def _timestamp() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def _optional_str(value: Any) -> str | None:
    return value if isinstance(value, str) and value else None


def _number(value: Any, field: str) -> int | float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(float(value))
    ):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS response contains a non-numeric field",
            {"field": field, "value": value},
            recoverable=False,
        )
    return value


def _nonnegative_int(value: Any, field: str) -> int:
    number = _number(value, field)
    if not isinstance(number, int) or number < 0:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS response contains an invalid duration",
            {"field": field, "value": value},
            recoverable=False,
        )
    return number


def _configured_timeout(requested: int, contract_default: int, configured: int) -> int:
    effective = configured if requested == contract_default else requested
    if effective <= 0:
        raise BridgeError(ERR_BRIDGE_TIMEOUT, "timeout_ms must be positive")
    return effective


def _require_keys(data: Mapping[str, Any], keys: set[str], command: str) -> None:
    if set(data) != keys:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS command data has unexpected fields",
            {"command": command, "expected": sorted(keys), "actual": sorted(data)},
            recoverable=False,
        )


def _optional_protocol_str(value: Any, field: str) -> None:
    if value is not None and not isinstance(value, str):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS response contains an invalid optional string",
            {"field": field, "value": value},
            recoverable=False,
        )


def _validate_ping_data(data: Mapping[str, Any]) -> None:
    _require_keys(data, {"alive", "engine", "dss_version"}, "ping")
    if data.get("alive") is not True or not isinstance(data.get("engine"), str):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS ping data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )
    _optional_protocol_str(data.get("dss_version"), "dss_version")


def _validate_connect_data(data: Mapping[str, Any]) -> None:
    keys = {"connected", "target_cpu", "ccxml_path", "engine_version"}
    _require_keys(data, keys, "connect")
    if data.get("connected") is not True or not isinstance(data.get("ccxml_path"), str):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS connect data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )
    _optional_protocol_str(data.get("target_cpu"), "target_cpu")
    _optional_protocol_str(data.get("engine_version"), "engine_version")


def _validate_status_data(data: Mapping[str, Any]) -> None:
    keys = {
        "connected",
        "mode",
        "target_cpu",
        "ccxml_path",
        "engine_version",
        "uptime_ms",
    }
    _require_keys(data, keys, "status")
    if not isinstance(data.get("connected"), bool) or data.get("mode") not in {"dss", "mock"}:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS status data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )
    _optional_protocol_str(data.get("target_cpu"), "target_cpu")
    _optional_protocol_str(data.get("ccxml_path"), "ccxml_path")
    _optional_protocol_str(data.get("engine_version"), "engine_version")
    _nonnegative_int(data.get("uptime_ms"), "uptime_ms")


def _validate_disconnect_data(data: Mapping[str, Any]) -> None:
    _require_keys(data, {"connected"}, "disconnect")
    if data.get("connected") is not False:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS disconnect data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )


def _validate_shutdown_data(data: Mapping[str, Any]) -> None:
    _require_keys(data, {"shutdown"}, "shutdown")
    if data.get("shutdown") is not True:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS shutdown data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )


def _validate_read_data(data: Mapping[str, Any]) -> None:
    _require_keys(data, {"symbol", "value", "value_type"}, "read")
    if (
        not isinstance(data.get("symbol"), str)
        or data.get("value_type") not in {"int", "float"}
    ):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS read data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )
    _number(data.get("value"), "value")


def _validate_write_data(data: Mapping[str, Any]) -> None:
    keys = {
        "symbol",
        "previous_value",
        "written_value",
        "readback_value",
        "verified",
    }
    _require_keys(data, keys, "write")
    if not isinstance(data.get("symbol"), str) or not isinstance(data.get("verified"), bool):
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS write data is malformed",
            {"data": dict(data)},
            recoverable=False,
        )
    _number(data.get("previous_value"), "previous_value")
    _number(data.get("written_value"), "written_value")
    if data.get("readback_value") is not None:
        _number(data.get("readback_value"), "readback_value")


def _validate_response_symbol(
    data: Mapping[str, Any], expected_symbol: str, command: str
) -> None:
    if data.get("symbol") != expected_symbol:
        raise BridgeError(
            ERR_BRIDGE_PROTOCOL_ERROR,
            "DSS symbol response does not match the request",
            {
                "command": command,
                "expected": expected_symbol,
                "actual": data.get("symbol"),
            },
            recoverable=False,
        )
