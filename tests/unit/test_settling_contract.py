"""Settling-time acceptance cases for Arthur's clarified Core contract."""

from statistics import mean

import pytest

# Deliberately not a zero-based or uniform axis: index, elapsed time, and an
# interpolated crossing are all different from the expected sample coordinate.
X_AXIS = (10.0, 10.5, 11.0, 12.0, 14.0, 15.0, 18.0, 22.0, *range(23, 35))
REF_FINAL = 1050.0
# y0 = 1000; default half-width is 1, not 2% of ref_final (~21) or y_ss (~21).
# The default tail mean is 1046, not the final sample (1047) or ref_final (1050).
REENTRY = (1000.0, 1046.0, 1044.5, 1045.0, 1047.0, 1047.5, 1045.0, 1047.0)
TRANSIENT = REENTRY + (1046.0,) * 10
REENTRY_IN_BAND = (*TRANSIENT, 1045.0, 1047.0)
ALL_IN_BAND = (1000.0, 1000.5) + (1000.0,) * 16 + (999.0, 1001.0)

CASES = [
    # feedback, optional band ratio, y_ss, strictly out-of-band indices, settling_time
    pytest.param(REENTRY_IN_BAND, None, 1046.0, (0, 2, 5), 18.0, id="last-reentry-inclusive"),
    pytest.param(
        (*TRANSIENT, 1044.0, 1048.0), None, 1046.0, (0, 2, 5, 18, 19), None,
        id="last-sample-out",
    ),
    pytest.param(ALL_IN_BAND, None, 1000.0, (), 10.0, id="all-in-with-nonzero-step"),
    pytest.param(REENTRY_IN_BAND, 0.04, 1046.0, (0,), 10.5, id="configured-half-width"),
]


@pytest.mark.parametrize(("feedback", "ratio", "center", "outside", "expected"), CASES)
def test_settling_vector_geometry(feedback, ratio, center, outside, expected):
    """Check the test vectors themselves without importing the parallel Core module."""
    assert len(feedback) == len(X_AXIS) == 20
    assert REF_FINAL - feedback[0] == 50.0  # Neither flat feedback nor a zero-sized step.
    assert mean(feedback[-2:]) == center  # 10% of 20 samples, exactly.
    half_width = (0.02 if ratio is None else ratio) * 50.0
    assert tuple(i for i, y in enumerate(feedback) if abs(y - center) > half_width) == outside
    if expected is not None:
        assert X_AXIS.index(expected) == (outside[-1] + 1 if outside else 0)
    else:
        assert outside[-1] == len(X_AXIS) - 1

    if feedback == REENTRY_IN_BAND and ratio is None:
        assert feedback[1] == center  # Early in-band before either excursion.
        assert feedback[6:8] == (center - half_width, center + half_width)
        assert abs(feedback[-1] - REF_FINAL) > half_width  # Wrong ref center: never settled.
        assert abs(feedback[6] - feedback[-1]) > half_width  # Wrong last-sample center.
        # Wrong ref/y_ss denominator: all samples after the initial sample are in-band.
        assert max(abs(y - center) for y in feedback[1:]) < 0.02 * min(center, REF_FINAL)


@pytest.mark.parametrize(("feedback", "ratio", "center", "_outside", "expected"), CASES)
def test_core_settling_time(feedback, ratio, center, _outside, expected):
    # Import here so vector geometry still runs on the isolated QA worktree.
    from core.engine import compute_step_metrics
    from core.models import ParsedStepData, StepMetricsConfig, StepMetricsResult

    count = len(feedback)
    data = ParsedStepData(
        series_id="settling",
        file_path="settling.dat",
        default_name="settling",
        header_raw=None,
        header_declared_samples=None,
        sample_count_total=2 * count,
        sample_count_per_channel=count,
        x_axis=list(map(float, X_AXIS)),
        ref=[REF_FINAL] * count,
        fdk=list(feedback),
        warnings=[],
    )
    config = None if ratio is None else StepMetricsConfig(settling_band_ratio=ratio)
    result = compute_step_metrics(data, metrics_config=config)
    assert isinstance(result, StepMetricsResult)
    assert result.initial_value == 1000.0
    assert result.ref_final == REF_FINAL
    assert result.steady_state_value == center
    assert result.steady_state_error == REF_FINAL - center
    assert result.settling_time == expected
