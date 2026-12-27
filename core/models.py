"""Frozen data models from the OptiScope v1.0 contract."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ChannelOrder = Literal["ref_then_fdk", "fdk_then_ref"]
ExportFormat = Literal["png", "svg"]


@dataclass
class CurveStyleSpec:
    color: str | None = None
    line_width: float | None = None
    line_style: str | None = None


@dataclass(frozen=True)
class StepParseConfig:
    skip_header: bool = True
    total_samples: int | None = None
    channel_order: ChannelOrder = "ref_then_fdk"
    parser_name: str = "ti_step_dat"


@dataclass(frozen=True)
class StepMetricsConfig:
    rise_low_ratio: float = 0.10
    rise_high_ratio: float = 0.90
    settling_band_ratio: float = 0.02
    steady_window_ratio: float = 0.10
    ref_match_atol: float = 1e-6


@dataclass(frozen=True)
class AxisConfig:
    x_label: str = "周期"
    x_unit: str = ""
    y_label: str = "幅值"
    y_unit: str = ""


@dataclass(frozen=True)
class ParsedStepData:
    series_id: str
    file_path: str
    default_name: str
    header_raw: str | None
    header_declared_samples: int | None
    sample_count_total: int
    sample_count_per_channel: int
    x_axis: list[float]
    ref: list[float]
    fdk: list[float]
    warnings: list[str]


@dataclass(frozen=True)
class MergedRefGroup:
    ref_group_id: str
    label: str
    values: list[float]
    x_axis: list[float]
    member_series_ids: list[str]


@dataclass(frozen=True)
class StepMetricsResult:
    series_id: str
    display_name: str
    initial_value: float
    ref_final: float
    steady_state_value: float
    steady_state_error: float
    peak_value: float
    peak_time: float
    overshoot_percent: float | None
    rise_time: float | None
    settling_time: float | None
    warnings: list[str]


@dataclass(frozen=True)
class StepAnalysisBundle:
    series: list[ParsedStepData]
    merged_refs: list[MergedRefGroup]
    metrics: list[StepMetricsResult]
    parse_config: StepParseConfig
    metrics_config: StepMetricsConfig
    warnings: list[str]


@dataclass(frozen=True)
class PlotExportConfig:
    output_path: str
    format: ExportFormat = "png"
    dpi: int = 300
    width_in: float = 10.0
    height_in: float = 6.0
    title: str | None = None
    axis: AxisConfig = field(default_factory=AxisConfig)
    show_grid: bool = True
    show_legend: bool = True
    default_line_width: float = 2.2
    ref_line_width: float = 2.4
    collapse_legend_to_ref: bool = False


@dataclass(frozen=True)
class PlotExportResult:
    output_path: str
    format: ExportFormat
    width_px: int
    height_px: int
    visible_series_ids: list[str]
    visible_ref_group_ids: list[str]
