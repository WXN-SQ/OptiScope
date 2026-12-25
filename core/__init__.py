"""OptiScope pure core engine."""

from core import analyzers as analyzers
from core import parsers as parsers
from core.engine import (
    analyze_step_files,
    compute_step_metrics,
    deduplicate_refs,
    export_step_plot,
    inspect_data_file,
    parse_step_file,
)
from core.errors import ErrorCode, OptiScopeError
from core.models import (
    AxisConfig,
    MergedRefGroup,
    ParsedStepData,
    PlotExportConfig,
    PlotExportResult,
    StepAnalysisBundle,
    StepMetricsConfig,
    StepMetricsResult,
    StepParseConfig,
)

__all__ = [
    "AxisConfig",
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
    "analyze_step_files",
    "compute_step_metrics",
    "deduplicate_refs",
    "export_step_plot",
    "inspect_data_file",
    "parse_step_file",
]
