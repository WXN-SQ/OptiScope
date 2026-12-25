from pathlib import Path

import pytest

from bridge.factory import create_bridge
from core.config import load_app_config


@pytest.fixture
def app_config():
    config = load_app_config(Path(__file__).resolve().parents[2] / "configs/app_config.yaml")
    config["features"].update(enable_dss_bridge=True, bridge_mode="mock")
    config["dss"]["writable_symbols"].update(
        counter={"value_type": "int", "min_value": 0, "max_value": 10, "writable": True},
        read_only={"value_type": "float", "writable": False},
    )
    return config


@pytest.fixture
def mock_bridge(app_config):
    bridge = create_bridge(app_config)
    try:
        yield bridge
    finally:
        bridge.disconnect()
