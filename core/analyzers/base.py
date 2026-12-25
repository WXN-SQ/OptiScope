"""Analyzer interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.models import ParsedStepData, StepMetricsConfig, StepMetricsResult


class BaseAnalyzer(ABC):
    name: str

    @abstractmethod
    def analyze(
        self,
        data: ParsedStepData,
        config: StepMetricsConfig,
        display_name: str | None = None,
    ) -> StepMetricsResult: ...
