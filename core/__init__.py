"""OptiScope pure core engine with lazy public exports."""

from __future__ import annotations

from importlib import import_module
from typing import Any

_EXPORTS = {
    "APP_NAME": ("core.version", "APP_NAME"),
    "APP_VERSION": ("core.version", "APP_VERSION"),
    "__version__": ("core.version", "__version__"),
    "AxisConfig": ("core.models", "AxisConfig"),
    "CurveStyleSpec": ("core.models", "CurveStyleSpec"),
    "ErrorCode": ("core.errors", "ErrorCode"),
    "MergedRefGroup": ("core.models", "MergedRefGroup"),
    "OptiScopeError": ("core.errors", "OptiScopeError"),
    "ParsedStepData": ("core.models", "ParsedStepData"),
    "PlotExportConfig": ("core.models", "PlotExportConfig"),
    "PlotExportResult": ("core.models", "PlotExportResult"),
    "StepAnalysisBundle": ("core.models", "StepAnalysisBundle"),
    "StepMetricsConfig": ("core.models", "StepMetricsConfig"),
    "StepMetricsResult": ("core.models", "StepMetricsResult"),
    "StepParseConfig": ("core.models", "StepParseConfig"),
    "allocate_next_series_id": ("core.engine", "allocate_next_series_id"),
    "analyze_step_files": ("core.engine", "analyze_step_files"),
    "compute_step_metrics": ("core.engine", "compute_step_metrics"),
    "deduplicate_refs": ("core.engine", "deduplicate_refs"),
    "export_step_plot": ("core.engine", "export_step_plot"),
    "inspect_data_file": ("core.engine", "inspect_data_file"),
    "parse_step_file": ("core.engine", "parse_step_file"),
    "rebuild_step_bundle": ("core.engine", "rebuild_step_bundle"),
}

_MODULE_EXPORTS = {
    "analyzers": "core.analyzers",
    "parsers": "core.parsers",
}

__all__ = [
    "APP_NAME",
    "APP_VERSION",
    "AxisConfig",
    "CurveStyleSpec",
    "ErrorCode",
    "MergedRefGroup",
    "OptiScopeError",
    "ParsedStepData",
    "PlotExportConfig",
    "PlotExportResult",
    "StepAnalysisBundle",
    "StepMetricsConfig",
    "StepMetricsResult",
    "StepParseConfig",
    "__version__",
    "allocate_next_series_id",
    "analyze_step_files",
    "compute_step_metrics",
    "deduplicate_refs",
    "export_step_plot",
    "inspect_data_file",
    "parse_step_file",
    "rebuild_step_bundle",
]


def __getattr__(name: str) -> Any:
    """Resolve public symbols only when callers access them."""

    if name in _MODULE_EXPORTS:
        value = import_module(_MODULE_EXPORTS[name])
    elif name in _EXPORTS:
        module_name, attribute_name = _EXPORTS[name]
        value = getattr(import_module(module_name), attribute_name)
    else:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted({*globals(), *_EXPORTS, *_MODULE_EXPORTS})
