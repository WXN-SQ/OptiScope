"""REQ-20261224-001: exercise the public Core facade, not parser internals."""

import struct
import xml.etree.ElementTree as ET
from dataclasses import asdict, replace
from pathlib import Path

import pytest

from core.engine import (
    allocate_next_series_id,
    analyze_step_files,
    compute_step_metrics,
    deduplicate_refs,
    export_step_plot,
    parse_step_file,
    rebuild_step_bundle,
)
from core.errors import OptiScopeError
from core.models import PlotExportConfig, StepMetricsConfig, StepParseConfig
from tests.fixtures.step_waveforms import INITIAL, REF, STANDARD_HEADER, STANDARD_NAME


def test_ac01_default_ccs_capture_metrics_and_plot(captures):
    source = str(captures["standard"])
    bundle = analyze_step_files([source])
    (data,) = bundle.series
    (group,) = bundle.merged_refs
    (metrics,) = bundle.metrics
    assert bundle.parse_config == StepParseConfig()
    assert bundle.metrics_config == StepMetricsConfig()
    assert Path(data.file_path).name == STANDARD_NAME
    assert data.series_id == "series_1"
    assert data.default_name == Path(STANDARD_NAME).stem
    assert data.header_raw == STANDARD_HEADER
    assert data.header_declared_samples == 2000
    assert data.sample_count_total == 2000
    assert data.sample_count_per_channel == 1000
    assert len(data.x_axis) == 1000
    assert [b - a for a, b in zip(data.x_axis, data.x_axis[1:])] == [1.0] * 999
    assert data.ref == [REF] * 1000
    assert data.fdk[0] == INITIAL
    assert data.fdk[40] == pytest.approx((INITIAL + REF) / 2)
    assert data.fdk[69:] == [REF] * 931
    assert not data.warnings
    assert group.values == data.ref and group.x_axis == data.x_axis
    assert group.member_series_ids == [data.series_id]
    assert metrics.series_id == data.series_id and metrics.display_name == data.default_name
    assert metrics.initial_value == INITIAL and metrics.ref_final == REF
    assert metrics.steady_state_value == REF and metrics.steady_state_error == 0
    assert metrics.peak_value == REF and metrics.overshoot_percent == 0
    assert metrics.rise_time == pytest.approx(60.0 + 1 / 3)
    assert metrics.settling_time == data.x_axis[69]
    result = export_step_plot(bundle, PlotExportConfig("default.png"))
    assert result.visible_series_ids == [data.series_id]
    assert result.visible_ref_group_ids == [group.ref_group_id]
    assert Path(result.output_path).read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_ac02_honors_channel_order_and_custom_x(captures):
    swapped = parse_step_file(
        str(captures["fdk_first"]), StepParseConfig(channel_order="fdk_then_ref")
    )
    assert swapped.sample_count_per_channel == 2
    assert swapped.ref == [5.0, 5.0] and swapped.fdk == [1.0, 5.0]
    truncated = parse_step_file(str(captures["custom_x"]), StepParseConfig(total_samples=4))
    assert truncated.sample_count_total == 4 and truncated.sample_count_per_channel == 2
    assert truncated.header_declared_samples == 6
    assert truncated.ref == swapped.ref and truncated.fdk == swapped.fdk
    assert truncated.x_axis == swapped.x_axis


def test_ac03_merge_and_toggle_references_and_feedback_independently(captures):
    bundle = analyze_step_files([str(captures[k]) for k in ("standard", "same_ref", "other_ref")])
    standard, same, other = bundle.series
    assert len(bundle.merged_refs) == 2
    groups = {frozenset(group.member_series_ids): group for group in bundle.merged_refs}
    shared = groups[frozenset((standard.series_id, same.series_id))]
    distinct = groups[frozenset((other.series_id,))]
    assert shared.values == [REF] * 1000 and distinct.values == [REF + 100] * 1000
    noisy = bundle.metrics[1]
    assert noisy.peak_value == REF + 300
    assert noisy.peak_time == same.x_axis[101]
    assert noisy.overshoot_percent == pytest.approx(100 * 300 / (REF - INITIAL))
    assert noisy.steady_state_value == pytest.approx(REF - 43)
    assert noisy.steady_state_error == pytest.approx(43)

    feedback_only = export_step_plot(
        bundle,
        PlotExportConfig("feedback.svg", format="svg"),
        visibility_map={standard.series_id: False, same.series_id: True, other.series_id: False},
        ref_visibility_map={shared.ref_group_id: False, distinct.ref_group_id: False},
        display_names={same.series_id: "Tuned PID feedback"},
    )
    assert feedback_only.visible_series_ids == [same.series_id]
    assert feedback_only.visible_ref_group_ids == []
    assert "Tuned PID feedback" in Path(feedback_only.output_path).read_text(encoding="utf-8")
    refs_only = export_step_plot(
        bundle,
        PlotExportConfig("refs.svg", format="svg"),
        visibility_map={item.series_id: False for item in bundle.series},
        ref_visibility_map={shared.ref_group_id: True, distinct.ref_group_id: False},
    )
    assert refs_only.visible_series_ids == []
    assert refs_only.visible_ref_group_ids == [shared.ref_group_id]


def test_ac03_analysis_rename_id_precedes_path_fallback(captures):
    paths = [str(captures[key]) for key in ("standard", "same_ref")]
    bundle = analyze_step_files(
        paths,
        display_names={
            "series_1": "PID renamed by ID",
            paths[0]: "ignored",
            paths[1]: "PID renamed by path",
        },
    )
    assert [data.series_id for data in bundle.series] == ["series_1", "series_2"]
    assert [item.display_name for item in bundle.metrics] == [
        "PID renamed by ID",
        "PID renamed by path",
    ]


def test_ref_matching_is_pointwise_absolute_and_requires_matching_lengths(captures):
    baseline = parse_step_file(str(captures["standard"]), series_id="baseline")
    within = replace(baseline, series_id="close", ref=[REF + 0.5e-6] * 1000)
    outside = replace(baseline, series_id="far", ref=[REF + 2e-6, *baseline.ref[1:]])
    shorter = replace(
        baseline,
        series_id="short",
        ref=baseline.ref[:-1],
        fdk=baseline.fdk[:-1],
        x_axis=baseline.x_axis[:-1],
        sample_count_total=1998,
        sample_count_per_channel=999,
    )
    groups = deduplicate_refs([baseline, within, outside, shorter])
    assert {frozenset(g.member_series_ids) for g in groups} == {
        frozenset(("baseline", "close")),
        frozenset(("far",)),
        frozenset(("short",)),
    }


def test_same_filename_in_one_batch_gets_numbered_defaults(captures):
    original = captures["standard"]
    inputs = [original]
    for index in range(2):
        folder = Path(f"another-{index}")
        folder.mkdir()
        copy = folder / original.name
        copy.write_bytes(original.read_bytes())
        inputs.append(copy)
    bundle = analyze_step_files([str(path) for path in inputs])
    assert [metric.display_name for metric in bundle.metrics] == [
        original.stem,
        f"{original.stem}#2",
        f"{original.stem}#3",
    ]
    assert len({data.series_id for data in bundle.series}) == 3


def test_metrics_for_negative_step_and_zero_amplitude(captures):
    negative = parse_step_file(str(captures["negative"]))
    result = compute_step_metrics(negative, display_name="Falling step")
    assert result.display_name == "Falling step"
    assert result.initial_value == 12.0 and result.ref_final == 2.0
    assert result.peak_value == 1.0 and result.peak_time == negative.x_axis[3]
    assert result.overshoot_percent == pytest.approx(10.0)
    assert result.rise_time == pytest.approx(2.1)
    assert result.settling_time == negative.x_axis[4]
    assert result.steady_state_value == 2.0 and result.steady_state_error == 0.0

    zero = compute_step_metrics(parse_step_file(str(captures["zero"])))
    assert zero.overshoot_percent is None
    assert any(isinstance(w, str) and w.strip() for w in zero.warnings)
    assert zero.initial_value == zero.ref_final == zero.steady_state_value == 5.0


def test_ac04_skip_header_can_be_disabled_and_hex_length_mismatch_warns(captures, assert_error):
    data = parse_step_file(str(captures["headerless"]), StepParseConfig(skip_header=False))
    assert data.header_raw is None and data.header_declared_samples is None
    assert data.sample_count_total == 4 and data.ref == [5.0, 5.0] and data.fdk == [1.0, 5.0]
    with pytest.raises(OptiScopeError) as exc:
        parse_step_file(str(captures["standard"]), StepParseConfig(skip_header=False))
    assert_error(exc.value, "ERR_INVALID_NUMERIC")

    mismatch = parse_step_file(str(captures["header_mismatch"]))
    assert mismatch.header_declared_samples == 10 and mismatch.sample_count_total == 4
    assert any(isinstance(w, str) and w.strip() for w in mismatch.warnings)
    assert mismatch.ref == [5.0, 5.0] and mismatch.fdk == [1.0, 5.0]


@pytest.mark.parametrize(
    ("fixture", "config", "code"),
    [
        ("missing", None, "ERR_FILE_NOT_FOUND"),
        ("empty", None, "ERR_FILE_EMPTY"),
        ("header_only", None, "ERR_FILE_EMPTY"),
        ("nonnumeric", None, "ERR_INVALID_NUMERIC"),
        ("nan", None, "ERR_INVALID_NUMERIC"),
        ("inf", None, "ERR_INVALID_NUMERIC"),
        ("odd", None, "ERR_ODD_SAMPLE_COUNT"),
        ("standard", StepParseConfig(total_samples=0), "ERR_SAMPLE_COUNT_MISMATCH"),
        ("standard", StepParseConfig(total_samples=-2), "ERR_SAMPLE_COUNT_MISMATCH"),
        ("standard", StepParseConfig(total_samples=3), "ERR_SAMPLE_COUNT_MISMATCH"),
        ("standard", StepParseConfig(total_samples=2002), "ERR_SAMPLE_COUNT_MISMATCH"),
        ("standard", StepParseConfig(channel_order="invalid"), "ERR_INVALID_CHANNEL_ORDER"),
        ("standard", StepParseConfig(parser_name="not_registered"), "ERR_UNSUPPORTED_FORMAT"),
    ],
)
def test_ac04_rejects_invalid_files_and_parser_options(
    captures, assert_error, fixture, config, code
):
    with pytest.raises(OptiScopeError) as exc:
        parse_step_file(str(captures.get(fixture, Path("missing.dat"))), config)
    assert_error(exc.value, code)


def test_ac04_rejects_unsupported_extension_and_insufficient_samples(captures, assert_error):
    path = Path("unsupported.unknown")
    path.write_bytes(captures["standard"].read_bytes())
    with pytest.raises(OptiScopeError) as exc:
        parse_step_file(str(path))
    assert_error(exc.value, "ERR_UNSUPPORTED_FORMAT")
    with pytest.raises(OptiScopeError) as exc:
        analyze_step_files([str(captures["insufficient"])])
    assert_error(exc.value, "ERR_INSUFFICIENT_SAMPLES")


def test_ac05_headless_agg_export_preserves_structured_metrics(captures, monkeypatch):
    import matplotlib

    for var in ("DISPLAY", "WAYLAND_DISPLAY", "MPLBACKEND"):
        monkeypatch.delenv(var, raising=False)
    bundle = analyze_step_files([str(captures["standard"])])
    before = [asdict(item) for item in bundle.metrics]
    for fmt in ("png", "svg"):
        result = export_step_plot(
            bundle, PlotExportConfig(f"step.{fmt}", format=fmt, width_in=4, height_in=3, dpi=100)
        )
        assert str(matplotlib.get_backend()).lower() == "agg"
        assert result.format == fmt
        assert (result.width_px, result.height_px) == (400, 300)
        assert result.visible_series_ids == [bundle.series[0].series_id]
        assert result.visible_ref_group_ids == [bundle.merged_refs[0].ref_group_id]
        output = Path(result.output_path)
        if fmt == "png":
            png = output.read_bytes()
            assert png[:8] == b"\x89PNG\r\n\x1a\n" and png[12:16] == b"IHDR"
            assert struct.unpack(">II", png[16:24]) == (400, 300)
        else:
            assert ET.parse(output).getroot().tag == "{http://www.w3.org/2000/svg}svg"
        assert [asdict(item) for item in bundle.metrics] == before
        recomputed = compute_step_metrics(
            bundle.series[0], display_name=bundle.metrics[0].display_name
        )
        assert asdict(recomputed) == before[0]


def test_v02_rebuild_keeps_ids_without_reparsing_and_merges_refs(captures):
    assert allocate_next_series_id([]) == "series_1"
    empty = rebuild_step_bundle([])
    assert not (empty.series or empty.metrics or empty.merged_refs)
    paths = [str(captures[name]) for name in ("standard", "other_ref", "same_ref")]
    before = analyze_step_files(paths)
    assert len(before.merged_refs) == 2
    first, _, last = before.series
    for path in paths:
        Path(path).unlink()
    after = rebuild_step_bundle([first, last], display_names={last.series_id: "Retained"})
    ids = [row.series_id for row in after.series]
    assert ids == ["series_1", "series_3"]
    assert after.series[0] is first and after.series[1] is last
    assert [metric.series_id for metric in after.metrics] == ids
    assert after.metrics[1].display_name == "Retained"
    assert after.merged_refs[0].member_series_ids == ids and len(after.merged_refs) == 1
    assert allocate_next_series_id([*ids, "unrelated", "series_9"]) == "series_10"


@pytest.mark.parametrize(
    ("style", "dashed"), [("solid", False), ("dash", True), ("dot", True), ("dash_dot", True)]
)
def test_v02_agg_draws_frozen_styles_width_colors_and_ref_legend(captures, style, dashed):
    bundle = analyze_step_files([str(captures["standard"])])
    (series,) = bundle.series
    (ref,) = bundle.merged_refs
    outfile = captures["standard"].parent / f"{style}.svg"
    config = PlotExportConfig(output_path=str(outfile), format="svg", collapse_legend_to_ref=True)
    kwargs = {
        "color_map": {series.series_id: "#519ade"},
        "line_style_map": {series.series_id: style},
        "line_width_map": {series.series_id: 4.7},
    }
    export_step_plot(bundle, config, **kwargs)
    svg = ET.parse(outfile)
    curve = [node.attrib["style"] for node in svg.iter() if "#519ade" in node.get("style", "")]
    assert len(curve) == 1 and "stroke-width: 4.7" in curve[0]
    assert ("stroke-dasharray" in curve[0]) == dashed
    (legend,) = [node for node in svg.iter() if node.get("id") == "legend_1"]
    labels = [node.text.strip() for node in legend.iter() if node.text and node.text.strip()]
    assert not labels or series.default_name not in labels
    svg_text = outfile.read_text(encoding="utf-8")
    assert ref.label in svg_text and series.default_name not in svg_text
    export_step_plot(bundle, config, ref_visibility_map={ref.ref_group_id: False}, **kwargs)
    assert not any(node.get("id") == "legend_1" for node in ET.parse(outfile).iter())
    with pytest.raises(OptiScopeError) as exc:
        export_step_plot(bundle, config, line_width_map={series.series_id: float("nan")})
    assert exc.value.code == "ERR_EXPORT_FAILED"


def test_plot_failures_are_structured(captures, assert_error):
    bundle = analyze_step_files([str(captures["standard"])])
    with pytest.raises(OptiScopeError) as exc:
        export_step_plot(
            bundle,
            PlotExportConfig("invisible.png"),
            visibility_map={bundle.series[0].series_id: False},
            ref_visibility_map={bundle.merged_refs[0].ref_group_id: False},
        )
    assert_error(exc.value, "ERR_NO_VISIBLE_CURVES")
    assert not Path("invisible.png").exists()
    with pytest.raises(OptiScopeError) as exc:
        export_step_plot(bundle, PlotExportConfig("bad.jpg", format="jpg"))
    assert_error(exc.value, "ERR_EXPORT_FAILED")
    Path("not-a-file.png").mkdir()
    with pytest.raises(OptiScopeError) as exc:
        export_step_plot(bundle, PlotExportConfig("not-a-file.png"))
    assert_error(exc.value, "ERR_EXPORT_FAILED")
