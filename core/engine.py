"""Stable public facade for the OptiScope core engine."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from typing import Any

# Import built-ins for their registration decorators.
from core.analyzers import step_metrics as _step_metrics  # noqa: F401
from core.models import (
    MergedRefGroup,
    ParsedStepData,
    PlotExportConfig,
    PlotExportResult,
    StepAnalysisBundle,
    StepMetricsConfig,
    StepMetricsResult,
    StepParseConfig,
)
from core.parsers import ti_step_dat_parser as _ti_step_dat_parser  # noqa: F401
from core.registry import get_analyzer, get_parser

_SERIES_ID_PATTERN = re.compile(r"series_(\d+)\Z")


def inspect_data_file(
    file_path: str,
    parse_config: StepParseConfig | None = None,
) -> dict[str, Any]:
    """Parse a file and return serializable metadata and channel data."""

    config = parse_config or StepParseConfig()
    result = parse_step_file(file_path, config)
    inspected = asdict(result)
    inspected["parser_name"] = config.parser_name
    return inspected


def parse_step_file(
    file_path: str,
    parse_config: StepParseConfig | None = None,
    series_id: str | None = None,
) -> ParsedStepData:
    """Parse one supported step-response text file."""

    config = parse_config or StepParseConfig()
    parser = get_parser(config.parser_name)
    return parser.parse(file_path, config, series_id or "series_1")


def deduplicate_refs(
    series_list: Sequence[ParsedStepData],
    atol: float = 1e-6,
) -> list[MergedRefGroup]:
    """Merge equal-length references whose pointwise absolute difference is <= atol."""

    if not math.isfinite(atol) or atol < 0.0:
        raise ValueError("atol must be a finite non-negative number")
    groups: list[MergedRefGroup] = []
    for series in series_list:
        match = next(
            (
                group
                for group in groups
                if len(group.values) == len(series.ref)
                and all(abs(left - right) <= atol for left, right in zip(group.values, series.ref))
            ),
            None,
        )
        if match is not None:
            match.member_series_ids.append(series.series_id)
            continue
        index = len(groups) + 1
        groups.append(
            MergedRefGroup(
                ref_group_id=f"ref_group_{index}",
                label="Reference" if index == 1 else f"Reference #{index}",
                values=list(series.ref),
                x_axis=list(series.x_axis),
                member_series_ids=[series.series_id],
            )
        )
    return groups


def compute_step_metrics(
    data: ParsedStepData,
    metrics_config: StepMetricsConfig | None = None,
    display_name: str | None = None,
) -> StepMetricsResult:
    """Compute the frozen v1.0 step metrics for one parsed series."""

    config = metrics_config or StepMetricsConfig()
    return get_analyzer("step_metrics").analyze(data, config, display_name)


def allocate_next_series_id(existing_ids: Sequence[str]) -> str:
    """Return an ID above every existing ``series_<number>`` identifier."""

    maximum = max(
        (
            int(match.group(1))
            for series_id in existing_ids
            if (match := _SERIES_ID_PATTERN.fullmatch(series_id)) is not None
        ),
        default=0,
    )
    return f"series_{maximum + 1}"


def _resolve_display_names(
    series_list: Sequence[ParsedStepData],
    display_names: Mapping[str, str] | None,
) -> list[str]:
    name_counts: dict[str, int] = {}
    resolved_names: list[str] = []
    for series in series_list:
        explicit = None
        if display_names:
            explicit = display_names.get(
                series.series_id,
                display_names.get(series.file_path),
            )
        if explicit is not None:
            resolved_names.append(explicit)
            continue
        count = name_counts.get(series.default_name, 0) + 1
        name_counts[series.default_name] = count
        resolved_names.append(
            series.default_name if count == 1 else f"{series.default_name}#{count}"
        )
    return resolved_names


def rebuild_step_bundle(
    series_list: Sequence[ParsedStepData],
    parse_config: StepParseConfig | None = None,
    metrics_config: StepMetricsConfig | None = None,
    display_names: Mapping[str, str] | None = None,
) -> StepAnalysisBundle:
    """Recompute grouping and metrics without reparsing or renumbering series."""

    parse_settings = parse_config or StepParseConfig()
    metric_settings = metrics_config or StepMetricsConfig()
    retained_series = list(series_list)
    resolved_names = _resolve_display_names(retained_series, display_names)
    metrics = [
        compute_step_metrics(series, metric_settings, name)
        for series, name in zip(retained_series, resolved_names)
    ]
    warnings = [warning for series in retained_series for warning in series.warnings]
    warnings.extend(warning for metric in metrics for warning in metric.warnings)
    return StepAnalysisBundle(
        series=retained_series,
        merged_refs=deduplicate_refs(retained_series, metric_settings.ref_match_atol),
        metrics=metrics,
        parse_config=parse_settings,
        metrics_config=metric_settings,
        warnings=warnings,
    )


def analyze_step_files(
    file_paths: Sequence[str],
    parse_config: StepParseConfig | None = None,
    metrics_config: StepMetricsConfig | None = None,
    display_names: Mapping[str, str] | None = None,
) -> StepAnalysisBundle:
    """Parse and analyze a batch, assigning collision-free default display names."""

    parse_settings = parse_config or StepParseConfig()
    metric_settings = metrics_config or StepMetricsConfig()
    series_list = [
        parse_step_file(path, parse_settings, f"series_{index}")
        for index, path in enumerate(file_paths, start=1)
    ]

    return rebuild_step_bundle(
        series_list,
        parse_settings,
        metric_settings,
        display_names,
    )


def export_step_plot(
    bundle: StepAnalysisBundle,
    export_config: PlotExportConfig,
    visibility_map: Mapping[str, bool] | None = None,
    ref_visibility_map: Mapping[str, bool] | None = None,
    display_names: Mapping[str, str] | None = None,
    color_map: Mapping[str, str] | None = None,
    line_style_map: Mapping[str, str] | None = None,
    line_width_map: Mapping[str, float] | None = None,
) -> PlotExportResult:
    """Export a bundle using the Agg backend."""

    from core.plotters.step_plotter import export_plot

    return export_plot(
        bundle,
        export_config,
        visibility_map,
        ref_visibility_map,
        display_names,
        color_map,
        line_style_map,
        line_width_map,
    )
