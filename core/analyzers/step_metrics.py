"""Step-response metrics implementation."""

from __future__ import annotations

import math

from core.analyzers.base import BaseAnalyzer
from core.errors import ErrorCode, OptiScopeError
from core.models import ParsedStepData, StepMetricsConfig, StepMetricsResult
from core.registry import register_analyzer

_ZERO_STEP_EPSILON = 1e-12


def _crossing_time(
    x_axis: list[float], values: list[float], threshold: float, positive: bool
) -> float | None:
    reached = (lambda value: value >= threshold) if positive else (lambda value: value <= threshold)
    if reached(values[0]):
        return x_axis[0]
    for index in range(1, len(values)):
        if reached(values[index]):
            previous = values[index - 1]
            current = values[index]
            if current == previous:
                return x_axis[index]
            fraction = (threshold - previous) / (current - previous)
            fraction = min(1.0, max(0.0, fraction))
            return x_axis[index - 1] + fraction * (x_axis[index] - x_axis[index - 1])
    return None


@register_analyzer("step_metrics")
class StepMetricsAnalyzer(BaseAnalyzer):
    name = "step_metrics"

    def analyze(
        self,
        data: ParsedStepData,
        config: StepMetricsConfig,
        display_name: str | None = None,
    ) -> StepMetricsResult:
        count = len(data.fdk)
        if count < 2 or len(data.ref) < 2 or len(data.x_axis) < 2:
            raise OptiScopeError(
                ErrorCode.ERR_INSUFFICIENT_SAMPLES,
                "Step analysis requires at least two samples per channel",
                {"series_id": data.series_id, "sample_count": count},
            )
        if len(data.ref) != count or len(data.x_axis) != count:
            raise OptiScopeError(
                ErrorCode.ERR_SAMPLE_COUNT_MISMATCH,
                "ref, fdk, and x_axis must have equal lengths",
                {
                    "series_id": data.series_id,
                    "ref_count": len(data.ref),
                    "fdk_count": count,
                    "x_count": len(data.x_axis),
                },
            )
        numeric_values = [*data.x_axis, *data.ref, *data.fdk]
        if any(not math.isfinite(float(value)) for value in numeric_values):
            raise OptiScopeError(
                ErrorCode.ERR_INVALID_NUMERIC,
                "Step data contains a non-finite numeric value",
                {"series_id": data.series_id},
            )
        if not (
            0.0 <= config.rise_low_ratio < config.rise_high_ratio <= 1.0
            and config.settling_band_ratio >= 0.0
            and 0.0 < config.steady_window_ratio <= 1.0
        ):
            raise ValueError("invalid StepMetricsConfig ratios")

        initial_value = float(data.fdk[0])
        ref_final = float(data.ref[-1])
        amplitude = ref_final - initial_value
        positive = amplitude >= 0.0
        if positive:
            peak_value = max(data.fdk)
        else:
            peak_value = min(data.fdk)
        peak_index = data.fdk.index(peak_value)

        steady_count = max(1, int(count * config.steady_window_ratio))
        steady_state_value = sum(data.fdk[-steady_count:]) / steady_count
        warnings: list[str] = []

        if abs(amplitude) <= _ZERO_STEP_EPSILON:
            overshoot_percent = None
            rise_time = None
            settling_time = None
            warnings.append(
                "Step amplitude is <= 1e-12; overshoot, rise time, and settling time "
                "are undefined"
            )
        else:
            if positive:
                overshoot = float(peak_value) - ref_final
            else:
                overshoot = ref_final - float(peak_value)
            overshoot_percent = max(0.0, overshoot) / abs(amplitude) * 100.0

            low_threshold = initial_value + config.rise_low_ratio * amplitude
            high_threshold = initial_value + config.rise_high_ratio * amplitude
            low_time = _crossing_time(data.x_axis, data.fdk, low_threshold, positive)
            high_time = _crossing_time(data.x_axis, data.fdk, high_threshold, positive)
            if low_time is None or high_time is None:
                rise_time = None
                warnings.append("Feedback does not cross both configured rise-time thresholds")
            else:
                rise_time = max(0.0, high_time - low_time)

            band = config.settling_band_ratio * abs(amplitude)
            outside = [
                index
                for index, value in enumerate(data.fdk)
                if abs(float(value) - steady_state_value) > band
            ]
            if outside and outside[-1] == count - 1:
                settling_time = None
                warnings.append("Feedback has not settled inside the configured error band")
            elif outside:
                settling_time = float(data.x_axis[outside[-1] + 1])
            else:
                settling_time = float(data.x_axis[0])

        return StepMetricsResult(
            series_id=data.series_id,
            display_name=display_name or data.default_name,
            initial_value=initial_value,
            ref_final=ref_final,
            steady_state_value=float(steady_state_value),
            steady_state_error=ref_final - float(steady_state_value),
            peak_value=float(peak_value),
            peak_time=float(data.x_axis[peak_index]),
            overshoot_percent=overshoot_percent,
            rise_time=rise_time,
            settling_time=settling_time,
            warnings=warnings,
        )
