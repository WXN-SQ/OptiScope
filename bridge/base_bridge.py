"""Frozen bridge models, errors, interface, and write safety guard."""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

ERR_BRIDGE_DISABLED = "ERR_BRIDGE_DISABLED"
ERR_BRIDGE_NOT_CONNECTED = "ERR_BRIDGE_NOT_CONNECTED"
ERR_BRIDGE_CONNECT_FAILED = "ERR_BRIDGE_CONNECT_FAILED"
ERR_BRIDGE_TIMEOUT = "ERR_BRIDGE_TIMEOUT"
ERR_BRIDGE_PROCESS_EXITED = "ERR_BRIDGE_PROCESS_EXITED"
ERR_BRIDGE_PROTOCOL_ERROR = "ERR_BRIDGE_PROTOCOL_ERROR"
ERR_SYMBOL_NOT_FOUND = "ERR_SYMBOL_NOT_FOUND"
ERR_TYPE_MISMATCH = "ERR_TYPE_MISMATCH"
ERR_VALUE_OUT_OF_RANGE = "ERR_VALUE_OUT_OF_RANGE"
ERR_SYMBOL_READ_ONLY = "ERR_SYMBOL_READ_ONLY"


class BridgeError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        details: dict[str, Any] | None = None,
        recoverable: bool = True,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = dict(details or {})
        self.recoverable = recoverable

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "message": self.message,
            "details": self.details,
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
        self,
        ccxml_path: str | None = None,
        target_cpu: str | None = None,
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
        self,
        symbol: str,
        value: float,
        verify_readback: bool = True,
        timeout_ms: int = 5000,
    ) -> SymbolWriteResult: ...

    @abstractmethod
    def list_writable_symbols(self) -> list[SymbolLimitSpec]: ...


def validate_write_guard(
    symbol: str,
    value: Any,
    symbol_specs: Mapping[str, SymbolLimitSpec],
) -> int | float:
    spec = symbol_specs.get(symbol)
    if spec is None:
        raise BridgeError(
            ERR_SYMBOL_READ_ONLY,
            "Symbol is not in the writable whitelist",
            {"symbol": symbol},
        )
    if not spec.writable:
        raise BridgeError(ERR_SYMBOL_READ_ONLY, "Symbol is read-only", {"symbol": symbol})
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise BridgeError(
            ERR_TYPE_MISMATCH,
            "Value must be a finite int or float",
            {"symbol": symbol, "value_type": type(value).__name__},
        )
    if not math.isfinite(float(value)):
        raise BridgeError(
            ERR_TYPE_MISMATCH,
            "Value must be finite",
            {"symbol": symbol, "value": repr(value)},
        )
    if spec.value_type == "int":
        if not isinstance(value, int):
            raise BridgeError(
                ERR_TYPE_MISMATCH,
                "Integer symbol requires an integer value",
                {"symbol": symbol, "value": value},
            )
        guarded: int | float = value
    elif spec.value_type == "float":
        guarded = float(value)
    else:
        raise BridgeError(
            ERR_TYPE_MISMATCH,
            "Unsupported symbol value type",
            {"symbol": symbol, "value_type": spec.value_type},
        )
    if spec.min_value is not None and guarded < spec.min_value:
        raise BridgeError(
            ERR_VALUE_OUT_OF_RANGE,
            "Value is below the configured minimum",
            {"symbol": symbol, "value": guarded, "min_value": spec.min_value},
        )
    if spec.max_value is not None and guarded > spec.max_value:
        raise BridgeError(
            ERR_VALUE_OUT_OF_RANGE,
            "Value is above the configured maximum",
            {"symbol": symbol, "value": guarded, "max_value": spec.max_value},
        )
    return guarded
