"""Create bridge implementations from the frozen application configuration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from .base_bridge import (
    ERR_BRIDGE_DISABLED,
    BaseTargetBridge,
    BridgeError,
    BridgeStatus,
    SymbolLimitSpec,
    SymbolReadResult,
    SymbolWriteResult,
)
from .dss_client import DSSClientBridge


def _string_or_empty(value: Any) -> str:
    return "" if value is None else str(value)


def _int_or_default(value: Any, default: int) -> int:
    return default if value is None else int(value)


class _DisabledBridge(BaseTargetBridge):
    def _disabled(self) -> None:
        raise BridgeError(ERR_BRIDGE_DISABLED, "DSS bridge is disabled by configuration")

    def connect(
        self,
        ccxml_path: str | None = None,
        target_cpu: str | None = None,
        timeout_ms: int = 15000,
    ) -> BridgeStatus:
        self._disabled()
        raise AssertionError("unreachable")

    def disconnect(self) -> BridgeStatus:
        return BridgeStatus(connected=False, mode="mock")

    def status(self) -> BridgeStatus:
        return BridgeStatus(connected=False, mode="mock")

    def read_symbol(self, symbol: str, timeout_ms: int = 5000) -> SymbolReadResult:
        self._disabled()
        raise AssertionError("unreachable")

    def write_symbol(
        self,
        symbol: str,
        value: float,
        verify_readback: bool = True,
        timeout_ms: int = 5000,
    ) -> SymbolWriteResult:
        self._disabled()
        raise AssertionError("unreachable")

    def list_writable_symbols(self) -> list[SymbolLimitSpec]:
        return []


def _symbol_specs(config: Mapping[str, Any]) -> dict[str, SymbolLimitSpec]:
    raw_specs = config.get("writable_symbols", {})
    if not isinstance(raw_specs, Mapping):
        return {}
    result: dict[str, SymbolLimitSpec] = {}
    for symbol, raw in raw_specs.items():
        if not isinstance(symbol, str) or not isinstance(raw, Mapping):
            continue
        value_type = raw.get("value_type")
        if value_type not in {"int", "float"}:
            continue
        result[symbol] = SymbolLimitSpec(
            symbol=symbol,
            value_type=value_type,
            min_value=raw.get("min_value"),
            max_value=raw.get("max_value"),
            writable=bool(raw.get("writable", True)),
            unit=_string_or_empty(raw.get("unit", "")),
            description=_string_or_empty(raw.get("description", "")),
        )
    return result


def create_bridge(config: Mapping[str, Any]) -> BaseTargetBridge:
    features = config.get("features", {})
    if not isinstance(features, Mapping) or not bool(features.get("enable_dss_bridge", False)):
        return _DisabledBridge()

    mode = features.get("bridge_mode", "mock")
    dss_config = config.get("dss", {})
    if not isinstance(dss_config, Mapping):
        dss_config = {}
    specs = _symbol_specs(dss_config)

    if mode == "mock":
        from .mock_dss import MockDSSBridge

        return MockDSSBridge(symbol_specs=specs)
    if mode == "dss":
        command_value = dss_config.get("command")
        command = (
            [str(item) for item in command_value]
            if isinstance(command_value, (list, tuple))
            else None
        )
        target_value = dss_config.get("target_cpu")
        target_cpu = None if target_value is None or target_value == "" else str(target_value)
        return DSSClientBridge(
            dss_bat_path=_string_or_empty(dss_config.get("dss_bat_path", "")),
            server_script_path=dss_config.get("server_script_path"),
            ccxml_path=_string_or_empty(dss_config.get("ccxml_path", "")),
            target_cpu=target_cpu,
            symbol_specs=specs,
            timeout_ms=_int_or_default(dss_config.get("timeout_ms"), 5000),
            connect_timeout_ms=_int_or_default(
                dss_config.get("connect_timeout_ms"), 15000
            ),
            command=command,
        )
    raise ValueError("Unsupported bridge_mode: " + str(mode))
