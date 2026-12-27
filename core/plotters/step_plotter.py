"""Headless matplotlib exporter for step-response bundles."""

from __future__ import annotations

import math
from collections.abc import Mapping
from numbers import Real
from pathlib import Path

from core.errors import ErrorCode, OptiScopeError
from core.models import PlotExportConfig, PlotExportResult, StepAnalysisBundle

_LINE_STYLES = {
    "solid": "-",
    "dash": "--",
    "dot": ":",
    "dash_dot": "-.",
}


def _validate_styles(line_style_map: Mapping[str, str] | None) -> None:
    if line_style_map is None:
        return
    for curve_id, style in line_style_map.items():
        if style not in _LINE_STYLES:
            raise OptiScopeError(
                ErrorCode.ERR_EXPORT_FAILED,
                f"Invalid line style for {curve_id}: {style!r}",
                {"curve_id": curve_id, "line_style": style},
            )


def _validate_width(curve_id: str, width: object) -> float:
    valid_width = (
        float(width)
        if isinstance(width, Real) and not isinstance(width, bool)
        else None
    )
    if valid_width is None or not math.isfinite(valid_width) or valid_width <= 0.0:
        raise OptiScopeError(
            ErrorCode.ERR_EXPORT_FAILED,
            f"Line width for {curve_id} must be a finite positive number",
            {"curve_id": curve_id, "line_width": width},
        )
    return valid_width


def _validate_widths(
    export_config: PlotExportConfig,
    line_width_map: Mapping[str, float] | None,
) -> None:
    _validate_width("default", export_config.default_line_width)
    _validate_width("ref", export_config.ref_line_width)
    if line_width_map is not None:
        for curve_id, width in line_width_map.items():
            _validate_width(curve_id, width)


def export_plot(
    bundle: StepAnalysisBundle,
    export_config: PlotExportConfig,
    visibility_map: Mapping[str, bool] | None = None,
    ref_visibility_map: Mapping[str, bool] | None = None,
    display_names: Mapping[str, str] | None = None,
    color_map: Mapping[str, str] | None = None,
    line_style_map: Mapping[str, str] | None = None,
    line_width_map: Mapping[str, float] | None = None,
) -> PlotExportResult:
    """Export visible feedback and merged reference curves to PNG or SVG."""

    if export_config.format not in ("png", "svg"):
        raise OptiScopeError(
            ErrorCode.ERR_EXPORT_FAILED,
            f"Unsupported export format: {export_config.format}",
            {"format": export_config.format},
        )
    visible_series = [
        series
        for series in bundle.series
        if visibility_map is None or visibility_map.get(series.series_id, True)
    ]
    visible_refs = [
        group
        for group in bundle.merged_refs
        if ref_visibility_map is None
        or ref_visibility_map.get(group.ref_group_id, True)
    ]
    if not visible_series and not visible_refs:
        raise OptiScopeError(
            ErrorCode.ERR_NO_VISIBLE_CURVES,
            "No visible feedback or reference curves were selected for export",
        )
    if export_config.dpi <= 0 or export_config.width_in <= 0 or export_config.height_in <= 0:
        raise OptiScopeError(
            ErrorCode.ERR_EXPORT_FAILED,
            "DPI and figure dimensions must be positive",
            {
                "dpi": export_config.dpi,
                "width_in": export_config.width_in,
                "height_in": export_config.height_in,
            },
        )
    _validate_styles(line_style_map)
    _validate_widths(export_config, line_width_map)

    output_path = Path(export_config.output_path)
    figure = None
    try:
        import matplotlib

        matplotlib.use("Agg", force=True)
        from matplotlib import pyplot as plt

        matplotlib.rcParams["font.sans-serif"] = [
            "Microsoft YaHei",
            "SimHei",
            "Noto Sans CJK SC",
            "Arial Unicode MS",
            "DejaVu Sans",
        ]
        matplotlib.rcParams["axes.unicode_minus"] = False

        output_path.parent.mkdir(parents=True, exist_ok=True)
        figure, axis = plt.subplots(
            figsize=(export_config.width_in, export_config.height_in),
            dpi=export_config.dpi,
        )
        ref_handles = []
        for group in visible_refs:
            color = color_map.get(group.ref_group_id) if color_map else None
            style = line_style_map.get(group.ref_group_id) if line_style_map else None
            width = line_width_map.get(group.ref_group_id) if line_width_map else None
            handles = axis.plot(
                group.x_axis,
                group.values,
                linestyle=_LINE_STYLES[style] if style is not None else "--",
                linewidth=(
                    _validate_width(group.ref_group_id, width)
                    if width is not None
                    else export_config.ref_line_width
                ),
                color=color,
                label=group.label,
            )
            ref_handles.extend(handles)
        analyzed_names = {metric.series_id: metric.display_name for metric in bundle.metrics}
        for series in visible_series:
            name = analyzed_names.get(series.series_id, series.default_name)
            if display_names is not None:
                name = display_names.get(
                    series.series_id,
                    display_names.get(
                        series.file_path,
                        display_names.get(series.default_name, name),
                    ),
                )
            color = color_map.get(series.series_id) if color_map else None
            style = line_style_map.get(series.series_id) if line_style_map else None
            width = line_width_map.get(series.series_id) if line_width_map else None
            axis.plot(
                series.x_axis,
                series.fdk,
                linestyle=_LINE_STYLES[style] if style is not None else "-",
                linewidth=(
                    _validate_width(series.series_id, width)
                    if width is not None
                    else export_config.default_line_width
                ),
                color=color,
                label=name,
            )

        x_label = export_config.axis.x_label
        if export_config.axis.x_unit:
            x_label += f" ({export_config.axis.x_unit})"
        y_label = export_config.axis.y_label
        if export_config.axis.y_unit:
            y_label += f" ({export_config.axis.y_unit})"
        axis.set_xlabel(x_label)
        axis.set_ylabel(y_label)
        if export_config.title:
            axis.set_title(export_config.title)
        axis.grid(export_config.show_grid, alpha=0.3)
        if (
            export_config.show_legend
            and export_config.collapse_legend_to_ref
            and ref_handles
        ):
            axis.legend(handles=ref_handles)
        elif export_config.show_legend and not export_config.collapse_legend_to_ref:
            axis.legend()
        figure.tight_layout()
        figure.savefig(output_path, format=export_config.format, dpi=export_config.dpi)
    except OptiScopeError:
        raise
    except Exception as exc:
        raise OptiScopeError(
            ErrorCode.ERR_EXPORT_FAILED,
            f"Failed to export plot: {output_path}",
            {"output_path": str(output_path), "reason": str(exc)},
        ) from exc
    finally:
        if figure is not None:
            plt.close(figure)

    return PlotExportResult(
        output_path=str(output_path),
        format=export_config.format,
        width_px=round(export_config.width_in * export_config.dpi),
        height_px=round(export_config.height_in * export_config.dpi),
        visible_series_ids=[series.series_id for series in visible_series],
        visible_ref_group_ids=[group.ref_group_id for group in visible_refs],
    )
