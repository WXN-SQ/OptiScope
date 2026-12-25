"""Synchronous, in-memory DSS substitute; no subprocess or hardware access."""

from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from importlib.util import find_spec
from math import isfinite
from time import monotonic
from typing import Any, Literal

try:
    from .base_bridge import (
        BaseTargetBridge,
        BridgeError,
        BridgeStatus,
        SymbolLimitSpec,
        SymbolReadResult,
        SymbolWriteResult,
        validate_write_guard,
    )
except ModuleNotFoundError as exc:
    # Only the pre-integration worktree needs this. Never mask a broken real module.
    module_name = f"{__package__}.base_bridge"
    if exc.name != module_name or find_spec(module_name) is not None:
        raise

    class BridgeError(Exception):
        def __init__(
            self, code: str, message: str, details: dict[str, Any] | None = None,
            recoverable: bool = True,
        ) -> None:
            super().__init__(message)
            self.code = code
            self.message = message
            self.details = {} if details is None else dict(details)
            self.recoverable = recoverable

        def to_dict(self) -> dict[str, Any]:
            return {
                "code": self.code,
                "message": self.message,
                "details": dict(self.details),
                "recoverable": self.recoverable,
            }

    @dataclass(frozen=True)
    class SymbolLimitSpec:
        symbol: str
        value_type: Literal["int", "float"]
        min_value: float | None = None
        max_value: float | None = None
        writable: bool = True
        unit: str = ""
        description: str = ""

    @dataclass(frozen=True)
    class BridgeStatus:
        connected: bool
        mode: Literal["dss", "mock"]
        target_cpu: str | None = None
        ccxml_path: str | None = None
        engine_version: str | None = None
        uptime_ms: int = 0

    @dataclass(frozen=True)
    class SymbolReadResult:
        symbol: str
        value: int | float
        value_type: Literal["int", "float"]
        timestamp_iso: str

    @dataclass(frozen=True)
    class SymbolWriteResult:
        symbol: str
        previous_value: int | float
        written_value: int | float
        readback_value: int | float | None
        verified: bool
        timestamp_iso: str

    class BaseTargetBridge(ABC):
        @abstractmethod
        def connect(
            self, ccxml_path: str | None = None, target_cpu: str | None = None,
            timeout_ms: int = 15000,
        ) -> BridgeStatus: ...

        @abstractmethod
        def disconnect(self) -> BridgeStatus: ...

        @abstractmethod
        def status(self) -> BridgeStatus: ...

        @abstractmethod
        def read_symbol(self, symbol: str, timeout_ms: int = 5000) -> SymbolReadResult: ...

        @abstractmethod
        def write_symbol(
            self, symbol: str, value: int | float, verify_readback: bool = True,  # noqa: PYI041
            timeout_ms: int = 5000,
        ) -> SymbolWriteResult: ...

        @abstractmethod
        def list_writable_symbols(self) -> list[SymbolLimitSpec]: ...

    def validate_write_guard(
        symbol: str, value: Any, symbol_specs: Mapping[str, SymbolLimitSpec],
    ) -> int | float:
        spec = symbol_specs.get(symbol)
        details = {"symbol": symbol}
        if spec is None or not spec.writable:
            raise BridgeError("ERR_SYMBOL_READ_ONLY", f"{symbol} is not writable", details)

        if spec.value_type == "int":
            compatible = type(value) is int
        else:
            try:
                compatible = type(value) in (int, float) and isfinite(value)
            except OverflowError:
                compatible = False
        if not compatible:
            raise BridgeError(
                "ERR_TYPE_MISMATCH", f"{symbol} requires a finite {spec.value_type}", details,
            )
        if (spec.min_value is not None and value < spec.min_value) or (
            spec.max_value is not None and value > spec.max_value
        ):
            raise BridgeError(
                "ERR_VALUE_OUT_OF_RANGE", f"{symbol} is outside the safe write range", details,
            )
        return int(value) if spec.value_type == "int" else float(value)


_PID_DEFAULTS = {
    "g_Kp": (0.5, "比例增益"),
    "g_Ki": (0.1, "积分增益"),
    "g_Kd": (0.08, "微分增益"),
}


class MockDSSBridge(BaseTargetBridge):
    """Simulate a target using the raw ``dss`` section or factory-normalized specs.

    Fault controls are synchronous. Injected errors raise immediately (without
    sleeping) until cleared. Simulated disconnects do not erase target memory.
    """

    def __init__(
        self,
        symbol_specs: Mapping[str, SymbolLimitSpec] | None = None,
        initial_values: Mapping[str, int | float] | None = None,
        ccxml_path: str = "",
        target_cpu: str | None = "MockDSP_C28xx",
        timeout_ms: int = 5000,
        connect_timeout_ms: int = 15000,
        *,
        dss_config: Mapping[str, Any] | None = None,
    ) -> None:
        if dss_config is not None:
            if symbol_specs is not None:
                raise TypeError("Provide either dss_config or symbol_specs, not both")
            if "writable_symbols" in dss_config:
                symbol_specs = {
                    symbol: SymbolLimitSpec(symbol=symbol, **fields)
                    for symbol, fields in dss_config["writable_symbols"].items()
                }
            ccxml_path = dss_config.get("ccxml_path") or ccxml_path
            target_cpu = dss_config.get("target_cpu") or target_cpu
            timeout_ms = dss_config.get("timeout_ms", timeout_ms)
            connect_timeout_ms = dss_config.get("connect_timeout_ms", connect_timeout_ms)
        if symbol_specs is not None:
            self._specs = dict(symbol_specs)
        else:
            self._specs = {
                symbol: SymbolLimitSpec(symbol, "float", 0.0, 100.0, description=description)
                for symbol, (_, description) in _PID_DEFAULTS.items()
            }
        self._values: dict[str, int | float] = {
            symbol: value for symbol, (value, _) in _PID_DEFAULTS.items()
        }
        for symbol, spec in self._specs.items():
            default = self._values.get(symbol, 0)
            self._values[symbol] = int(default) if spec.value_type == "int" else float(default)
        if initial_values is not None:
            for symbol, value in initial_values.items():
                spec = self._specs.get(symbol)
                if spec is not None and spec.value_type == "float" and type(value) is int:
                    value = float(value)
                if type(value) not in (int, float) or (
                    type(value) is float and not isfinite(value)
                ) or (spec is not None and spec.value_type == "int" and type(value) is not int):
                    raise ValueError(f"Invalid initial value for {symbol}")
                self._values[symbol] = value
        self._default_ccxml_path = ccxml_path or None
        self._default_target_cpu = target_cpu
        self._timeout_ms = timeout_ms
        self._connect_timeout_ms = connect_timeout_ms
        self._ccxml_path: str | None = None
        self._target_cpu: str | None = None
        self._connected_since: float | None = None
        self._faults: dict[str, tuple[str, str]] = {}

    def inject_fault(self, cmd: str, error_code: str, message: str = "") -> None:
        """Inject a persistent failure for a mock operation (e.g. ``read``)."""
        self._faults[cmd] = (error_code, message)

    def clear_faults(self) -> None:
        self._faults.clear()

    def simulate_disconnect(self) -> None:
        """Drop the connection without running the normal disconnect operation."""
        self._connected_since = None
        self._ccxml_path = None
        self._target_cpu = None

    def _raise_fault(self, cmd: str, **details: Any) -> None:
        fault = self._faults.get(cmd)
        if fault is not None:
            code, message = fault
            raise BridgeError(code, message or f"Simulated {cmd} failure: {code}", details)

    def _require_connection(self) -> None:
        if self._connected_since is None:
            raise BridgeError(
                "ERR_BRIDGE_NOT_CONNECTED", "Mock target is not connected", recoverable=True,
            )

    def _get_value(self, symbol: str) -> int | float:
        if symbol not in self._values:
            raise BridgeError("ERR_SYMBOL_NOT_FOUND", f"Unknown symbol: {symbol}", {"symbol": symbol})
        return self._values[symbol]

    def connect(
        self, ccxml_path: str | None = None, target_cpu: str | None = None,
        timeout_ms: int = 15000,
    ) -> BridgeStatus:
        # Canonical method defaults defer to instance-configured deadlines.
        deadline = self._connect_timeout_ms if timeout_ms == 15000 else timeout_ms
        self._raise_fault("connect", timeout_ms=deadline)
        self._ccxml_path = self._default_ccxml_path if ccxml_path is None else ccxml_path
        self._target_cpu = self._default_target_cpu if target_cpu is None else target_cpu
        self._connected_since = monotonic()
        return self._status_snapshot()

    def disconnect(self) -> BridgeStatus:
        self._raise_fault("disconnect")
        self.simulate_disconnect()
        return self._status_snapshot()

    def status(self) -> BridgeStatus:
        self._raise_fault("status")
        return self._status_snapshot()

    def _status_snapshot(self) -> BridgeStatus:
        connected = self._connected_since is not None
        uptime_ms = (
            int((monotonic() - self._connected_since) * 1000)
            if self._connected_since is not None else 0
        )
        return BridgeStatus(
            connected=connected, mode="mock", target_cpu=self._target_cpu,
            ccxml_path=self._ccxml_path, engine_version="mock", uptime_ms=uptime_ms,
        )

    def read_symbol(self, symbol: str, timeout_ms: int = 5000) -> SymbolReadResult:
        self._require_connection()
        deadline = self._timeout_ms if timeout_ms == 5000 else timeout_ms
        self._raise_fault("read", symbol=symbol, timeout_ms=deadline)
        value = self._get_value(symbol)
        return SymbolReadResult(
            symbol, value, "int" if type(value) is int else "float",
            datetime.now(UTC).isoformat(),
        )

    def write_symbol(
        self, symbol: str, value: int | float, verify_readback: bool = True,  # noqa: PYI041
        timeout_ms: int = 5000,
    ) -> SymbolWriteResult:
        self._require_connection()
        guarded = validate_write_guard(symbol, value, self._specs)
        deadline = self._timeout_ms if timeout_ms == 5000 else timeout_ms
        self._raise_fault("write", symbol=symbol, timeout_ms=deadline)
        previous = self._get_value(symbol)
        self._values[symbol] = guarded
        readback = self._get_value(symbol) if verify_readback else None
        return SymbolWriteResult(
            symbol, previous, guarded, readback, verify_readback and readback == guarded,
            datetime.now(UTC).isoformat(),
        )

    def list_writable_symbols(self) -> list[SymbolLimitSpec]:
        return [spec for spec in self._specs.values() if spec.writable]
