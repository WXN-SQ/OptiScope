"""Application configuration loading."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml


def load_app_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load the frozen YAML configuration without mutating it."""

    path = (
        Path(config_path)
        if config_path is not None
        else Path(__file__).resolve().parents[1] / "configs" / "app_config.yaml"
    )
    with path.open("r", encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    if not isinstance(config, dict):
        raise TypeError("application configuration must be a YAML mapping")
    for section in ("features", "step_analysis_defaults", "dss", "ui"):
        if not isinstance(config.get(section), dict):
            raise TypeError(f"missing or invalid configuration section: {section}")
    return config
