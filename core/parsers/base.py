"""Parser interface."""

from __future__ import annotations

from abc import ABC, abstractmethod

from core.models import ParsedStepData, StepParseConfig


class BaseParser(ABC):
    name: str
    extensions: tuple[str, ...]

    @abstractmethod
    def parse(
        self, file_path: str, config: StepParseConfig, series_id: str
    ) -> ParsedStepData: ...
