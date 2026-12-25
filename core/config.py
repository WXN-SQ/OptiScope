"""Application configuration loading."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import yaml


def load_app_config(config_path: str | Path | None = None) -> dict[str, Any]:
    """Load the frozen YAML configuration without mutating it."""

    if config_path is not None:
        path = Path(config_path)
    elif getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        candidates = (
            exe_dir / "configs" / "app_config.yaml",
            exe_dir / "app_config.yaml",
            meipass / "configs" / "app_config.yaml",
        )
        path = next((candidate for candidate in candidates if candidate.exists()), candidates[-1])
    else:
        path = Path(__file__).resolve().parents[1] / "configs" / "app_config.yaml"
    with path.open("r", encoding="utf-8") as stream:
        config = yaml.safe_load(stream)
    if not isinstance(config, dict):
        raise TypeError("application configuration must be a YAML mapping")
    for section in ("features", "step_analysis_defaults", "dss", "ui"):
        if not isinstance(config.get(section), dict):
            raise TypeError(f"missing or invalid configuration section: {section}")
    return config
