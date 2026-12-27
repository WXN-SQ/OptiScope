"""FastMCP server exposing OptiScope's 7 frozen tools."""

from __future__ import annotations

import argparse
import inspect
import logging
import math
import os
import sys
import threading
from collections.abc import Mapping
from dataclasses import asdict
from pathlib import Path
from typing import Annotated, Any, Literal, Self, cast

# Unconditionally suppress FastMCP update checks and stdout banners before any fastmcp import.
os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")
os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")

from bridge.base_bridge import BaseTargetBridge, BridgeError, BridgeStatus
from bridge.factory import create_bridge
from core.config import load_app_config
from core.engine import analyze_step_files, export_step_plot, inspect_data_file
from core.errors import ErrorCode, OptiScopeError
from core.models import (
    AxisConfig,
    ChannelOrder,
    ExportFormat,
    PlotExportConfig,
    StepMetricsConfig,
    StepParseConfig,
)
from core.version import APP_VERSION

# Frozen 12-channel light curve palette (aligned with ui_spec_v1.0.md Section 3.4)
_LIGHT_CURVE_COLORS: tuple[str, ...] = (
    "#0057B8",
    "#C43C2F",
    "#007A5E",
    "#7A3DB8",
    "#A15C00",
    "#B02A7C",
    "#087E8B",
    "#4B5CC4",
    "#8A5A00",
    "#006B8F",
    "#9C2F2F",
    "#536D00",
)
_REF_CURVE_COLOR = "#092C62"
_VALID_CHANNEL_ORDERS: frozenset[str] = frozenset({"ref_then_fdk", "fdk_then_ref"})
_VALID_EXPORT_FORMATS: frozenset[str] = frozenset({"png", "svg"})


_RECOVERABLE_FALLBACK_ERRORS = (
    OSError,
    ValueError,
    TypeError,
    RuntimeError,
    LookupError,
    ArithmeticError,
)

try:
    from pydantic import Field as _Field  # noqa: F401
    from pydantic import WithJsonSchema as _WithJsonSchema
except ImportError:
    _SymbolWriteValue: Any = Any
else:
    _SymbolWriteValue = Annotated[Any, _WithJsonSchema({"type": "number"})]


def _sanitize_json_value(value: Any) -> Any:
    """Recursively sanitize nested values into strict JSON-safe primitives."""

    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, (Path, os.PathLike)):
        raw = os.fspath(value)
        return raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else str(raw)
    if isinstance(value, Mapping):
        return {str(key): _sanitize_json_value(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_sanitize_json_value(item) for item in value]
    if isinstance(value, (set, frozenset)):
        return [_sanitize_json_value(item) for item in sorted(value, key=str)]
    return str(value)


def _ok_envelope(
    data: dict[str, Any],
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "ok": True,
        "data": _sanitize_json_value(data),
        "error": None,
        "warnings": [str(item) for item in (warnings or [])],
    }


def _error_envelope(
    code: str,
    message: str,
    details: Mapping[str, Any] | None = None,
    warnings: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "ok": False,
        "data": None,
        "error": {
            "code": str(code),
            "message": str(message),
            "details": _sanitize_json_value(dict(details or {})),
        },
        "warnings": [str(item) for item in (warnings or [])],
    }


def _map_unexpected_error(
    exc: Exception,
    *,
    default_code: ErrorCode,
    context: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    if isinstance(exc, OptiScopeError):
        return _error_envelope(exc.code, exc.message, exc.details)
    if isinstance(exc, BridgeError):
        return _error_envelope(exc.code, exc.message, exc.details)
    if isinstance(exc, (FileNotFoundError, PermissionError)):
        code = (
            ErrorCode.ERR_EXPORT_FAILED
            if default_code == ErrorCode.ERR_EXPORT_FAILED
            else ErrorCode.ERR_FILE_NOT_FOUND
        )
        details = dict(context or {})
        details["reason"] = str(exc)
        return _error_envelope(code.value, str(exc), details)
    details = dict(context or {})
    details["exception_type"] = type(exc).__name__
    details["reason"] = str(exc)
    return _error_envelope(default_code.value, str(exc), details)


def _validate_channel_order(channel_order: str) -> ChannelOrder:
    if channel_order not in _VALID_CHANNEL_ORDERS:
        raise OptiScopeError(
            ErrorCode.ERR_INVALID_CHANNEL_ORDER,
            f"Invalid channel_order: {channel_order!r}",
            {
                "channel_order": channel_order,
                "allowed": sorted(_VALID_CHANNEL_ORDERS),
            },
        )
    return cast(ChannelOrder, channel_order)


def _validate_export_format(export_format: str) -> ExportFormat:
    if export_format not in _VALID_EXPORT_FORMATS:
        raise OptiScopeError(
            ErrorCode.ERR_EXPORT_FAILED,
            f"Unsupported export format: {export_format!r}",
            {"format": export_format, "allowed": sorted(_VALID_EXPORT_FORMATS)},
        )
    return cast(ExportFormat, export_format)


def _int_from_mapping(mapping: Mapping[str, Any], key: str, default: int) -> int:
    value = mapping.get(key)
    if value is None:
        return default
    return int(value)


def _optional_str(value: Any) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text or None


class OptiScopeMCPService:
    """Testable service implementing all 7 frozen OptiScope MCP tools."""

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        bridge: BaseTargetBridge | None = None,
    ) -> None:
        self._config: dict[str, Any] = (
            dict(config) if config is not None else load_app_config()
        )
        self._bridge_lock = threading.RLock()
        self._owns_bridge: bool = bridge is None
        self._closed = False
        self._bridge: BaseTargetBridge = (
            bridge if bridge is not None else create_bridge(self._config)
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc_info: object) -> None:
        self.close()

    @property
    def config(self) -> Mapping[str, Any]:
        return self._config

    @property
    def bridge(self) -> BaseTargetBridge:
        with self._bridge_lock:
            return self._bridge

    @property
    def owns_bridge(self) -> bool:
        return self._owns_bridge

    def close(self) -> None:
        """Gracefully release an owned bridge without raising unhandled exceptions."""

        with self._bridge_lock:
            if self._closed:
                return
            self._closed = True
            if not self._owns_bridge:
                return
            try:
                close_fn = getattr(self._bridge, "close", None)
                if callable(close_fn):
                    close_fn()
                else:
                    self._bridge.disconnect()
            except (BridgeError, OSError, RuntimeError, ValueError, TypeError) as exc:
                print(
                    f"Warning: failed to close OptiScope bridge cleanly: {exc}",
                    file=sys.stderr,
                )

    @property
    def mcp_enabled(self) -> bool:
        features = self._config.get("features", {})
        if not isinstance(features, Mapping):
            return True
        return bool(features.get("enable_mcp_server", True))

    @property
    def bridge_enabled(self) -> bool:
        features = self._config.get("features", {})
        if not isinstance(features, Mapping):
            return False
        return bool(features.get("enable_dss_bridge", False))

    def _dss_config(self) -> Mapping[str, Any]:
        raw = self._config.get("dss", {})
        return raw if isinstance(raw, Mapping) else {}

    def _step_defaults(self) -> Mapping[str, Any]:
        raw = self._config.get("step_analysis_defaults", {})
        return raw if isinstance(raw, Mapping) else {}

    def inspect_data_file(
        self,
        file_path: str,
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
    ) -> dict[str, Any]:
        try:
            validated_order = _validate_channel_order(channel_order)
            parse_config = StepParseConfig(
                skip_header=skip_header,
                total_samples=total_samples,
                channel_order=validated_order,
            )
            inspected = inspect_data_file(file_path, parse_config=parse_config)
            warnings = [str(item) for item in inspected.get("warnings", [])]
            return _ok_envelope(inspected, warnings=warnings)
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_INVALID_NUMERIC,
                context={"file_path": file_path},
            )

    def analyze_step_response(
        self,
        file_paths: list[str],
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
        rise_low_ratio: float = 0.10,
        rise_high_ratio: float = 0.90,
        settling_band_ratio: float = 0.02,
        steady_window_ratio: float = 0.10,
        ref_match_atol: float = 1e-6,
    ) -> dict[str, Any]:
        try:
            validated_order = _validate_channel_order(channel_order)
            parse_config = StepParseConfig(
                skip_header=skip_header,
                total_samples=total_samples,
                channel_order=validated_order,
            )
            metrics_config = StepMetricsConfig(
                rise_low_ratio=rise_low_ratio,
                rise_high_ratio=rise_high_ratio,
                settling_band_ratio=settling_band_ratio,
                steady_window_ratio=steady_window_ratio,
                ref_match_atol=ref_match_atol,
            )
            bundle = analyze_step_files(
                file_paths,
                parse_config=parse_config,
                metrics_config=metrics_config,
            )
            return _ok_envelope(asdict(bundle), warnings=list(bundle.warnings))
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_INVALID_NUMERIC,
                context={"file_paths": list(file_paths)},
            )

    def plot_and_export(
        self,
        file_paths: list[str],
        output_path: str,
        format: str = "png",
        dpi: int = 300,
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
        display_names: dict[str, str] | None = None,
        hidden_series: list[str] | None = None,
        x_label: str = "周期",
        x_unit: str = "",
        y_label: str = "幅值",
        y_unit: str = "",
        title: str | None = None,
    ) -> dict[str, Any]:
        try:
            validated_order = _validate_channel_order(channel_order)
            validated_format = _validate_export_format(format)
            defaults = self._step_defaults()
            parse_config = StepParseConfig(
                skip_header=skip_header,
                total_samples=total_samples,
                channel_order=validated_order,
            )
            metrics_config = StepMetricsConfig(
                rise_low_ratio=float(defaults.get("rise_low_ratio", 0.10)),
                rise_high_ratio=float(defaults.get("rise_high_ratio", 0.90)),
                settling_band_ratio=float(defaults.get("settling_band_ratio", 0.02)),
                steady_window_ratio=float(defaults.get("steady_window_ratio", 0.10)),
                ref_match_atol=float(defaults.get("ref_match_atol", 1e-6)),
            )
            bundle = analyze_step_files(
                file_paths,
                parse_config=parse_config,
                metrics_config=metrics_config,
                display_names=display_names,
            )

            hidden_raw = {str(item) for item in (hidden_series or [])}
            hidden_posix = {item.replace("\\", "/") for item in hidden_raw}

            canonical_display_names: dict[str, str] = {}
            visibility_map: dict[str, bool] = {}
            ref_visibility_map: dict[str, bool] = {}
            color_map: dict[str, str] = {}

            metric_names = {metric.series_id: metric.display_name for metric in bundle.metrics}
            for index, (orig_path, series) in enumerate(
                zip(file_paths, bundle.series, strict=True)
            ):
                resolved_name = metric_names.get(series.series_id, series.default_name)
                if display_names:
                    for key in (
                        series.series_id,
                        orig_path,
                        series.file_path,
                        series.default_name,
                    ):
                        if key in display_names:
                            resolved_name = display_names[key]
                            break
                canonical_display_names[series.series_id] = resolved_name
                color_map[series.series_id] = _LIGHT_CURVE_COLORS[
                    index % len(_LIGHT_CURVE_COLORS)
                ]

                series_candidates = {
                    series.series_id,
                    orig_path,
                    orig_path.replace("\\", "/"),
                    series.file_path,
                    series.file_path.replace("\\", "/"),
                    series.default_name,
                    resolved_name,
                }
                is_hidden = bool(
                    (series_candidates & hidden_raw) or (series_candidates & hidden_posix)
                )
                visibility_map[series.series_id] = not is_hidden

            for group in bundle.merged_refs:
                color_map[group.ref_group_id] = _REF_CURVE_COLOR
                ref_candidates = {group.ref_group_id, group.label}
                ref_visibility_map[group.ref_group_id] = not bool(ref_candidates & hidden_raw)

            export_config = PlotExportConfig(
                output_path=output_path,
                format=validated_format,
                dpi=dpi,
                title=title,
                axis=AxisConfig(
                    x_label=x_label,
                    x_unit=x_unit,
                    y_label=y_label,
                    y_unit=y_unit,
                ),
            )
            result = export_step_plot(
                bundle,
                export_config,
                visibility_map=visibility_map,
                ref_visibility_map=ref_visibility_map,
                display_names=canonical_display_names,
                color_map=color_map,
            )
            return _ok_envelope(asdict(result), warnings=list(bundle.warnings))
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_EXPORT_FAILED,
                context={"output_path": output_path, "format": format},
            )

    def ccs_connect(
        self,
        ccxml_path: str | None = None,
        target_cpu: str | None = None,
    ) -> dict[str, Any]:
        if not self.bridge_enabled:
            return _error_envelope(
                ErrorCode.ERR_BRIDGE_DISABLED.value,
                "DSS bridge is disabled by configuration",
                {"ccxml_path": ccxml_path, "target_cpu": target_cpu},
            )
        try:
            dss_cfg = self._dss_config()
            timeout_ms = _int_from_mapping(dss_cfg, "connect_timeout_ms", 15000)
            resolved_ccxml = _optional_str(ccxml_path) or _optional_str(dss_cfg.get("ccxml_path"))
            resolved_cpu = _optional_str(target_cpu) or _optional_str(dss_cfg.get("target_cpu"))
            with self._bridge_lock:
                status = self._bridge.connect(
                    ccxml_path=resolved_ccxml,
                    target_cpu=resolved_cpu,
                    timeout_ms=timeout_ms,
                )
            return _ok_envelope(asdict(status))
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_BRIDGE_CONNECT_FAILED,
                context={"ccxml_path": ccxml_path, "target_cpu": target_cpu},
            )

    def ccs_status(self) -> dict[str, Any]:
        if not self.bridge_enabled:
            payload = asdict(BridgeStatus(connected=False, mode="mock"))
            payload["enabled"] = False
            payload["writable_symbols"] = []
            return _ok_envelope(payload)
        try:
            with self._bridge_lock:
                status = self._bridge.status()
                symbols = [asdict(spec) for spec in self._bridge.list_writable_symbols()]
            payload = asdict(status)
            payload["enabled"] = self.bridge_enabled
            payload["writable_symbols"] = symbols
            return _ok_envelope(payload)
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR,
            )

    def ccs_read_symbol(self, symbol: str) -> dict[str, Any]:
        if not self.bridge_enabled:
            return _error_envelope(
                ErrorCode.ERR_BRIDGE_DISABLED.value,
                "DSS bridge is disabled by configuration",
                {"symbol": symbol},
            )
        try:
            timeout_ms = _int_from_mapping(self._dss_config(), "timeout_ms", 5000)
            with self._bridge_lock:
                result = self._bridge.read_symbol(symbol, timeout_ms=timeout_ms)
            return _ok_envelope(asdict(result))
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR,
                context={"symbol": symbol},
            )

    def ccs_write_symbol(
        self,
        symbol: str,
        value: Any,
        confirm_write: bool = False,
    ) -> dict[str, Any]:
        if confirm_write is not True:
            return _error_envelope(
                ErrorCode.ERR_WRITE_CONFIRMATION_REQUIRED.value,
                "Writing DSP symbol requires explicit confirm_write=True",
                {"symbol": symbol, "confirm_write": confirm_write},
            )
        if not self.bridge_enabled:
            return _error_envelope(
                ErrorCode.ERR_BRIDGE_DISABLED.value,
                "DSS bridge is disabled by configuration",
                {"symbol": symbol},
            )
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(float(value))
        ):
            return _error_envelope(
                ErrorCode.ERR_TYPE_MISMATCH.value,
                "Value must be a finite int or float",
                {
                    "symbol": symbol,
                    "value": value,
                    "value_type": type(value).__name__,
                },
            )
        try:
            timeout_ms = _int_from_mapping(self._dss_config(), "timeout_ms", 5000)
            with self._bridge_lock:
                result = self._bridge.write_symbol(
                    symbol,
                    value,
                    verify_readback=True,
                    timeout_ms=timeout_ms,
                )
            return _ok_envelope(asdict(result))
        except (OptiScopeError, BridgeError, *_RECOVERABLE_FALLBACK_ERRORS) as exc:
            return _map_unexpected_error(
                exc,
                default_code=ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR,
                context={"symbol": symbol, "value": value},
            )


def create_mcp_server(
    config: Mapping[str, Any] | None = None,
    bridge: BaseTargetBridge | None = None,
) -> Any:
    """Create a FastMCP server bound to all 7 frozen OptiScope tools."""

    service = OptiScopeMCPService(config=config, bridge=bridge)
    if not service.mcp_enabled:
        raise RuntimeError(
            "OptiScope MCP server is disabled by configuration "
            "(features.enable_mcp_server=false)."
        )

    os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")
    os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")

    from fastmcp import FastMCP

    server = FastMCP("OptiScope", version=APP_VERSION)

    @server.tool(name="inspect_data_file")
    def inspect_data_file_tool(
        file_path: str,
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
    ) -> dict[str, Any]:
        """Inspect a TI step-response data file and return metadata and parsed channels."""

        return service.inspect_data_file(
            file_path=file_path,
            skip_header=skip_header,
            total_samples=total_samples,
            channel_order=channel_order,
        )

    @server.tool(name="analyze_step_response")
    def analyze_step_response_tool(
        file_paths: list[str],
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
        rise_low_ratio: float = 0.10,
        rise_high_ratio: float = 0.90,
        settling_band_ratio: float = 0.02,
        steady_window_ratio: float = 0.10,
        ref_match_atol: float = 1e-6,
    ) -> dict[str, Any]:
        """Analyze one or more step-response files and compute step metrics."""

        return service.analyze_step_response(
            file_paths=file_paths,
            skip_header=skip_header,
            total_samples=total_samples,
            channel_order=channel_order,
            rise_low_ratio=rise_low_ratio,
            rise_high_ratio=rise_high_ratio,
            settling_band_ratio=settling_band_ratio,
            steady_window_ratio=steady_window_ratio,
            ref_match_atol=ref_match_atol,
        )

    @server.tool(name="plot_and_export")
    def plot_and_export_tool(
        file_paths: list[str],
        output_path: str,
        format: str = "png",
        dpi: int = 300,
        skip_header: bool = True,
        total_samples: int | None = None,
        channel_order: str = "ref_then_fdk",
        display_names: dict[str, str] | None = None,
        hidden_series: list[str] | None = None,
        x_label: str = "周期",
        x_unit: str = "",
        y_label: str = "幅值",
        y_unit: str = "",
        title: str | None = None,
    ) -> dict[str, Any]:
        """Plot step-response curves and export to PNG or SVG via Agg."""

        return service.plot_and_export(
            file_paths=file_paths,
            output_path=output_path,
            format=format,
            dpi=dpi,
            skip_header=skip_header,
            total_samples=total_samples,
            channel_order=channel_order,
            display_names=display_names,
            hidden_series=hidden_series,
            x_label=x_label,
            x_unit=x_unit,
            y_label=y_label,
            y_unit=y_unit,
            title=title,
        )

    @server.tool(name="ccs_connect")
    def ccs_connect_tool(
        ccxml_path: str | None = None,
        target_cpu: str | None = None,
    ) -> dict[str, Any]:
        """Connect to the configured TI CCS/DSS target or mock bridge."""

        return service.ccs_connect(ccxml_path=ccxml_path, target_cpu=target_cpu)

    @server.tool(name="ccs_status")
    def ccs_status_tool() -> dict[str, Any]:
        """Query bridge connection status and writable symbols."""

        return service.ccs_status()

    @server.tool(name="ccs_read_symbol")
    def ccs_read_symbol_tool(symbol: str) -> dict[str, Any]:
        """Read a symbol value from the connected target."""

        return service.ccs_read_symbol(symbol=symbol)

    @server.tool(name="ccs_write_symbol")
    def ccs_write_symbol_tool(
        symbol: str,
        value: _SymbolWriteValue,
        confirm_write: bool = False,
    ) -> dict[str, Any]:
        """Write a whitelisted symbol on the connected target (requires confirm_write=True)."""

        return service.ccs_write_symbol(
            symbol=symbol,
            value=value,
            confirm_write=confirm_write,
        )

    server.service = service  # type: ignore[attr-defined]
    return server


def _ensure_stderr_logging() -> None:
    """Redirect any stdout logging handlers to stderr so stdio JSON-RPC stays byte-clean."""

    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
            handler.setStream(sys.stderr)
    for logger_obj in list(logging.Logger.manager.loggerDict.values()):
        if not isinstance(logger_obj, logging.Logger):
            continue
        for handler in list(logger_obj.handlers):
            if isinstance(handler, logging.StreamHandler) and handler.stream is sys.stdout:
                handler.setStream(sys.stderr)


def run_mcp_server(
    config: Mapping[str, Any] | None = None,
    bridge: BaseTargetBridge | None = None,
    transport: Literal["stdio", "sse", "streamable-http"] | None = None,
) -> int:
    """Start the FastMCP server if enabled in configuration."""

    os.environ.setdefault("FASTMCP_CHECK_FOR_UPDATES", "off")
    os.environ.setdefault("FASTMCP_SHOW_SERVER_BANNER", "false")
    _ensure_stderr_logging()

    resolved_config = dict(config) if config is not None else load_app_config()
    features = resolved_config.get("features", {})
    if isinstance(features, Mapping) and not bool(features.get("enable_mcp_server", True)):
        print(
            "OptiScope MCP server is disabled by configuration "
            "(features.enable_mcp_server=false).",
            file=sys.stderr,
        )
        return 0

    server = create_mcp_server(config=resolved_config, bridge=bridge)
    _ensure_stderr_logging()
    service = getattr(server, "service", None)
    try:
        run_kwargs: dict[str, Any] = {}
        if transport is not None:
            run_kwargs["transport"] = transport
        run_sig = inspect.signature(server.run)
        if "show_banner" in run_sig.parameters or any(
            param.kind == inspect.Parameter.VAR_KEYWORD
            for param in run_sig.parameters.values()
        ):
            run_kwargs["show_banner"] = False
        server.run(**run_kwargs)
    finally:
        if isinstance(service, OptiScopeMCPService):
            service.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="OptiScope FastMCP Server")
    parser.add_argument(
        "--config",
        default=None,
        help="Optional path to app_config.yaml",
    )
    parser.add_argument(
        "--transport",
        choices=("stdio", "sse", "streamable-http"),
        default=None,
        help="Optional FastMCP transport override",
    )
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Compatibility alias for --transport stdio",
    )
    args = parser.parse_args(argv)
    effective_transport = args.transport
    if args.stdio:
        if args.transport is not None and args.transport != "stdio":
            print(
                "Error: --stdio conflicts with --transport "
                f"{args.transport!r}.",
                file=sys.stderr,
            )
            return 2
        effective_transport = "stdio"
    config = load_app_config(args.config) if args.config else load_app_config()
    return run_mcp_server(config=config, transport=effective_transport)


if __name__ == "__main__":
    raise SystemExit(main())
