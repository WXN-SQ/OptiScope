"""OptiScope UI panel widgets."""

from __future__ import annotations

from ui.widgets.curve_list_panel import CurveListPanel, CurveStyleDialog, GlobalStyleDialog
from ui.widgets.dock_workspace import DockTitleBar, OptiDockWidget, StepWorkspaceWindow
from ui.widgets.dss_control_panel import ConfirmWriteDialog, DSSControlPanel
from ui.widgets.file_config_panel import FileConfigPanel
from ui.widgets.mcp_control_panel import MCPControlPanel
from ui.widgets.metrics_table_panel import MetricsTablePanel
from ui.widgets.status_log_bar import SessionLogPanel, StatusLogBar
from ui.widgets.update_dialog import AboutDialog, UpdateDialog
from ui.widgets.waveform_canvas import (
    ChartSettingsDialog,
    ExportPlotDialog,
    WaveformCanvas,
)

__all__ = [
    "AboutDialog",
    "ChartSettingsDialog",
    "ConfirmWriteDialog",
    "CurveListPanel",
    "CurveStyleDialog",
    "DSSControlPanel",
    "DockTitleBar",
    "ExportPlotDialog",
    "FileConfigPanel",
    "GlobalStyleDialog",
    "MCPControlPanel",
    "MetricsTablePanel",
    "OptiDockWidget",
    "SessionLogPanel",
    "StatusLogBar",
    "StepWorkspaceWindow",
    "UpdateDialog",
    "WaveformCanvas",
]
