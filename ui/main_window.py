"""Main desktop shell assembling 3 top-level pages, IDE docks, and auto-updater."""

from __future__ import annotations

import os
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSettings, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence, QShortcut, QShowEvent
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QMainWindow,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bridge.base_bridge import (
    BaseTargetBridge,
    BridgeError,
    BridgeStatus,
    SymbolReadResult,
    SymbolWriteResult,
)
from bridge.factory import create_bridge
from core.config import load_app_config
from core.engine import (
    allocate_next_series_id,
    analyze_step_files,
    export_step_plot,
    parse_step_file,
    rebuild_step_bundle,
)
from core.errors import ErrorCode, OptiScopeError
from core.models import (
    AxisConfig,
    ParsedStepData,
    PlotExportConfig,
    PlotExportResult,
    StepAnalysisBundle,
    StepMetricsConfig,
    StepParseConfig,
)
from core.updater import UpdateCheckResult, check_for_update, parse_updater_config
from core.version import APP_NAME, APP_VERSION
from ui.icons import render_svg_icon
from ui.theme import (
    DARK_THEME_NAME,
    LIGHT_PALETTE,
    LIGHT_THEME_NAME,
    ThemePalette,
    build_stylesheet,
    get_error_ui_mapping,
    get_theme_palette,
    load_app_icon,
)
from ui.widgets.curve_list_panel import CurveListPanel
from ui.widgets.dock_workspace import DOCK_ORDER, StepWorkspaceWindow
from ui.widgets.dss_control_panel import DSSControlPanel
from ui.widgets.file_config_panel import FileConfigPanel
from ui.widgets.mcp_control_panel import MCPControlPanel
from ui.widgets.metrics_table_panel import MetricsTablePanel
from ui.widgets.status_log_bar import SessionLogPanel, StatusLogBar
from ui.widgets.update_dialog import AboutDialog, UpdateDialog
from ui.widgets.waveform_canvas import WaveformCanvas

PAGE_STEP = 0
PAGE_DSS = 1
PAGE_MCP = 2


class _WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(object)


class _AsyncWorker(QRunnable):
    """QRunnable executing blocking core/bridge/updater operations off the Qt UI thread."""

    def __init__(self, fn: Callable[[], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._fn = fn
        self.signals = _WorkerSignals()

    def run(self) -> None:
        try:
            result = self._fn()
        except (
            OptiScopeError,
            BridgeError,
            OSError,
            ValueError,
            TypeError,
            RuntimeError,
            LookupError,
            ArithmeticError,
        ) as exc:
            self.signals.failed.emit(exc)
        else:
            self.signals.finished.emit(result)


def _extract_error_info(exc: Exception, default_code: str) -> tuple[str, str, dict[str, Any]]:
    if isinstance(exc, OptiScopeError):
        return exc.code, exc.message, dict(exc.details)
    if isinstance(exc, BridgeError):
        return exc.code, exc.message, dict(exc.details)
    return default_code, str(exc), {"exception_type": type(exc).__name__}


class MainWindow(QMainWindow):
    """OptiScope v0.2 desktop application shell with 3 top-level pages and IDE docks."""

    theme_changed = Signal(str)
    page_changed = Signal(int)

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        bridge: BaseTargetBridge | None = None,
        parent: QWidget | None = None,
        *,
        config_path: str | Path | None = None,
        check_updates_on_startup: bool = True,
        persist_settings: bool = True,
    ) -> None:
        super().__init__(parent)
        self._config: dict[str, Any] = (
            dict(config) if config is not None else load_app_config(config_path)
        )
        self._config_path = config_path
        self._bridge: BaseTargetBridge = (
            bridge if bridge is not None else create_bridge(self._config)
        )
        self._settings: QSettings | None = self._create_settings(
            persist_settings=persist_settings
        )
        self._thread_pool = QThreadPool(self)
        self._active_workers: set[_AsyncWorker] = set()
        self._import_generation = 0
        self._loaded_series: list[ParsedStepData] = []
        self._bundle: StepAnalysisBundle | None = None
        self._last_deleted_snapshot: tuple[int, ParsedStepData, dict[str, object]] | None = None
        self._closing = False
        self._nav_expanded = False
        self._constrained_screen = False
        self._constrained_log_emitted = False
        self._configured_min_size: tuple[int, int] = (960, 600)
        self._configured_target_size: tuple[int, int] = (1920, 1080)
        self._initial_frame_clamped = False
        self._clamping_window = False
        self._update_dialog: UpdateDialog | None = None

        features = self._section("features")
        ui_cfg = self._section("ui")
        step_defaults = self._section("step_analysis_defaults")
        dss_cfg = self._section("dss")

        self._dss_enabled = bool(features.get("enable_dss_bridge", False))
        self._mcp_enabled = bool(features.get("enable_mcp_server", True))
        self._bridge_mode = str(features.get("bridge_mode", "mock"))
        self._timeout_ms = int(dss_cfg.get("timeout_ms", 5000) or 5000)
        self._connect_timeout_ms = int(dss_cfg.get("connect_timeout_ms", 15000) or 15000)
        self._updater_config = parse_updater_config(self._config)

        self._theme: ThemePalette = get_theme_palette(str(ui_cfg.get("theme", LIGHT_THEME_NAME)))
        self._metrics_config = StepMetricsConfig(
            rise_low_ratio=float(step_defaults.get("rise_low_ratio", 0.10)),
            rise_high_ratio=float(step_defaults.get("rise_high_ratio", 0.90)),
            settling_band_ratio=float(step_defaults.get("settling_band_ratio", 0.02)),
            steady_window_ratio=float(step_defaults.get("steady_window_ratio", 0.10)),
            ref_match_atol=float(step_defaults.get("ref_match_atol", 1e-6)),
        )
        self._axis_config = AxisConfig(
            x_label=str(step_defaults.get("x_label", "周期")),
            x_unit=str(step_defaults.get("x_unit", "")),
            y_label=str(step_defaults.get("y_label", "幅值")),
            y_unit=str(step_defaults.get("y_unit", "")),
        )

        # Frozen v0.2 contract: window title is strictly "OptiScope".
        self.setWindowTitle(APP_NAME)
        icon = load_app_icon(self._config)
        if not icon.isNull():
            self.setWindowIcon(icon)

        self._build_layout(step_defaults, ui_cfg, dss_cfg)
        self._build_menus()
        self._register_navigation_shortcuts()
        self._wire_signals()
        self._configure_tab_order()
        self._apply_window_constraints(ui_cfg)
        self.apply_theme(self._theme.name)
        if self._settings is not None:
            self.step_workspace.restore_layout_v2(self._settings)

        self.status_log_bar.append_log(
            "INFO",
            "App",
            "启动完成",
            f"version={APP_VERSION}, 主题={self._theme.name}, "
            f"DSS={'启用' if self._dss_enabled else '关闭'} ({self._bridge_mode}), "
            f"MCP={'启用' if self._mcp_enabled else '关闭'}",
        )
        if self._constrained_screen:
            self._emit_constrained_screen_log()

        self._startup_update_timer = QTimer(self)
        self._startup_update_timer.setSingleShot(True)
        self._startup_update_timer.timeout.connect(self._check_updates_silently)
        if (
            check_updates_on_startup
            and self._updater_config.enabled
            and self._updater_config.check_on_startup
        ):
            self._startup_update_timer.start(300)

    def cancel_startup_update_check(self) -> None:
        self._startup_update_timer.stop()

    def set_active_config_path(self, config_path: str | Path) -> None:
        self._config_path = config_path
        self.mcp_panel.cfg_edit.setText(str(config_path))

    def _section(self, key: str) -> Mapping[str, Any]:
        raw = self._config.get(key, {})
        return raw if isinstance(raw, Mapping) else {}

    @property
    def config(self) -> Mapping[str, Any]:
        return self._config

    @property
    def bridge(self) -> BaseTargetBridge:
        return self._bridge

    @property
    def current_theme_name(self) -> str:
        return self._theme.name

    @property
    def bundle(self) -> StepAnalysisBundle | None:
        return self._bundle

    @property
    def current_page_index(self) -> int:
        return self.page_stack.currentIndex()

    @property
    def is_constrained_screen(self) -> bool:
        return self._constrained_screen

    @staticmethod
    def _create_settings(*, persist_settings: bool) -> QSettings | None:
        ini_path = os.environ.get("OPTISCOPE_SETTINGS_INI", "").strip()
        if ini_path:
            return QSettings(ini_path, QSettings.Format.IniFormat)
        if persist_settings:
            return QSettings("OptiScope", "OptiScopeDesktop")
        return None

    def _emit_constrained_screen_log(self) -> None:
        if self._constrained_log_emitted:
            return
        self._constrained_log_emitted = True
        self.status_log_bar.append_log(
            "WARNING",
            "Display",
            "受限屏幕降级态",
            "当前屏幕可用区小于标准最小窗口 960x600，已自动夹紧外框并启用面板折叠/滚动降级",
        )

    def _apply_window_constraints(self, ui_cfg: Mapping[str, Any]) -> None:
        raw_min = ui_cfg.get("min_window_size", [960, 600])
        raw_target = ui_cfg.get("target_resolution", [1920, 1080])
        self._configured_min_size = (int(raw_min[0]), int(raw_min[1]))
        self._configured_target_size = (int(raw_target[0]), int(raw_target[1]))
        self._clamp_window_to_screen()

    def _clamp_window_to_screen(self) -> None:
        if self._clamping_window:
            return
        min_w, min_h = self._configured_min_size
        target_w, target_h = self._configured_target_size

        screen = QApplication.primaryScreen()
        if screen is None:
            self.setMinimumSize(min_w, min_h)
            self.resize(max(min_w, target_w), max(min_h, target_h))
            return

        avail = screen.availableGeometry()
        frame_geom = self.frameGeometry()
        client_geom = self.geometry()
        frame_w = max(0, frame_geom.width() - client_geom.width())
        frame_h = max(0, frame_geom.height() - client_geom.height())

        avail_client_w = max(1, avail.width() - frame_w)
        avail_client_h = max(1, avail.height() - frame_h)

        if avail_client_w < min_w or avail_client_h < min_h:
            self._constrained_screen = True
            clamped_min_w = max(1, min(min_w, avail_client_w))
            clamped_min_h = max(1, min(min_h, avail_client_h))
            self.setMinimumSize(clamped_min_w, clamped_min_h)
            width = max(clamped_min_w, min(target_w, avail_client_w))
            height = max(clamped_min_h, min(target_h, avail_client_h))
        else:
            self._constrained_screen = False
            self.setMinimumSize(min_w, min_h)
            width = max(min_w, min(target_w, avail_client_w))
            height = max(min_h, min(target_h, avail_client_h))

        frame_total_w = width + frame_w
        frame_total_h = height + frame_h
        x = avail.x() + max(0, (avail.width() - frame_total_w) // 2)
        y = avail.y() + max(0, (avail.height() - frame_total_h) // 2)

        self._clamping_window = True
        try:
            if self.width() != width or self.height() != height:
                self.resize(width, height)
            if (
                self.x() != x
                or self.y() != y
                or frame_geom.x() != x
                or frame_geom.y() != y
            ):
                self.move(x, y)
        finally:
            self._clamping_window = False

        if self._constrained_screen and hasattr(self, "status_log_bar"):
            self._emit_constrained_screen_log()

    def showEvent(self, event: QShowEvent) -> None:
        super().showEvent(event)
        if not self._initial_frame_clamped and not event.spontaneous():
            self._initial_frame_clamped = True
            self._clamp_window_to_screen()

    def _build_layout(
        self,
        step_defaults: Mapping[str, Any],
        ui_cfg: Mapping[str, Any],
        dss_cfg: Mapping[str, Any],
    ) -> None:
        # Step workspace panels
        self.file_config_panel = FileConfigPanel(
            defaults=step_defaults,
            theme=self._theme,
            parent=self,
        )
        max_curves = int(ui_cfg.get("max_recommended_curves", 12) or 12)
        self.curve_list_panel = CurveListPanel(
            max_recommended_curves=max_curves,
            theme=self._theme,
            parent=self,
        )
        self.waveform_canvas = WaveformCanvas(
            axis_config=self._axis_config,
            theme=self._theme,
            parent=self,
        )
        self.metrics_table_panel = MetricsTablePanel(theme=self._theme, parent=self)
        self.session_log_panel = SessionLogPanel(parent=self)

        self.step_workspace = StepWorkspaceWindow(
            file_config_panel=self.file_config_panel,
            curve_list_panel=self.curve_list_panel,
            waveform_canvas=self.waveform_canvas,
            metrics_table_panel=self.metrics_table_panel,
            session_log_panel=self.session_log_panel,
            theme=self._theme,
            parent=self,
        )

        # Page 1: CCS / DSS (always instantiated so page can be entered even when disabled)
        self.dss_panel = DSSControlPanel(
            dss_config=dss_cfg,
            bridge_mode=self._bridge_mode,
            writable_symbols=self._bridge.list_writable_symbols(),
            enabled=self._dss_enabled,
            config_path=self._config_path,
            parent=self,
        )

        # Page 2: MCP Service & Integration
        self.mcp_panel = MCPControlPanel(
            mcp_enabled=self._mcp_enabled,
            config_path=self._config_path,
            parent=self,
        )

        # Bottom compact 28px status bar sharing log model with sessionLogDock
        self.status_log_bar = StatusLogBar(
            bridge_enabled=self._dss_enabled,
            bridge_mode=self._bridge_mode,
            mcp_enabled=self._mcp_enabled,
            session_log_panel=self.session_log_panel,
            parent=self,
        )

        # Outer shell: vertical (body + status bar)
        shell = QWidget(self)
        shell_layout = QVBoxLayout(shell)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        body_row = QHBoxLayout()
        body_row.setContentsMargins(0, 0, 0, 0)
        body_row.setSpacing(0)

        # Compact left navigation rail (44px collapsed / 164px expanded)
        self.nav_rail = QFrame(shell)
        self.nav_rail.setProperty("role", "navRail")
        self.nav_rail.setFixedWidth(44)
        nav_layout = QVBoxLayout(self.nav_rail)
        nav_layout.setContentsMargins(0, 6, 0, 6)
        nav_layout.setSpacing(4)

        self._nav_group = QButtonGroup(self)
        self._nav_group.setExclusive(True)

        self.step_nav_btn = self._make_nav_button(
            "阶跃响应分析",
            "阶跃响应分析（Ctrl+1）",
            PAGE_STEP,
        )
        self.dss_nav_btn = self._make_nav_button(
            "CCS / DSS 调试",
            "CCS / DSS 在线调试（Ctrl+2）",
            PAGE_DSS,
        )
        self.mcp_nav_btn = self._make_nav_button(
            "MCP 服务接入",
            "MCP 服务与接入（Ctrl+3）",
            PAGE_MCP,
        )
        self.step_nav_btn.setChecked(True)

        nav_layout.addWidget(self.step_nav_btn)
        nav_layout.addWidget(self.dss_nav_btn)
        nav_layout.addWidget(self.mcp_nav_btn)
        nav_layout.addStretch(1)

        self.nav_theme_btn = QToolButton(self.nav_rail)
        self.nav_theme_btn.setProperty("role", "navButton")
        self.nav_theme_btn.setIconSize(QSize(18, 18))
        self.nav_theme_btn.setToolTip("切换浅色 / 深色主题（Ctrl+T）")
        self.nav_theme_btn.setAccessibleName("切换主题")
        self.nav_theme_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.nav_theme_btn.clicked.connect(self.toggle_theme)
        nav_layout.addWidget(self.nav_theme_btn)

        self.nav_expand_btn = QToolButton(self.nav_rail)
        self.nav_expand_btn.setProperty("role", "navButton")
        self.nav_expand_btn.setIconSize(QSize(18, 18))
        self.nav_expand_btn.setToolTip("展开或收起左侧导航栏")
        self.nav_expand_btn.setAccessibleName("展开导航栏")
        self.nav_expand_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self.nav_expand_btn.clicked.connect(self.toggle_nav_expanded)
        nav_layout.addWidget(self.nav_expand_btn)

        body_row.addWidget(self.nav_rail)

        # Page stack
        self.page_stack = QStackedWidget(shell)
        self.page_stack.addWidget(self.step_workspace)
        self.page_stack.addWidget(self.dss_panel)
        self.page_stack.addWidget(self.mcp_panel)
        self.page_stack.setCurrentIndex(PAGE_STEP)
        body_row.addWidget(self.page_stack, 1)

        shell_layout.addLayout(body_row, 1)
        shell_layout.addWidget(self.status_log_bar)
        self.setCentralWidget(shell)

    def _make_nav_button(self, label: str, tooltip: str, page_index: int) -> QToolButton:
        btn = QToolButton(self.nav_rail)
        btn.setProperty("role", "navButton")
        btn.setText(label)
        btn.setToolTip(tooltip)
        btn.setAccessibleName(tooltip)
        btn.setCheckable(True)
        btn.setIconSize(QSize(18, 18))
        btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        btn.setFixedHeight(36)
        btn.clicked.connect(lambda _checked=False, idx=page_index: self.switch_page(idx))
        self._nav_group.addButton(btn, page_index)
        return btn

    def toggle_nav_expanded(self) -> None:
        self._nav_expanded = not self._nav_expanded
        self.nav_rail.setFixedWidth(164 if self._nav_expanded else 44)
        style = (
            Qt.ToolButtonStyle.ToolButtonTextBesideIcon
            if self._nav_expanded
            else Qt.ToolButtonStyle.ToolButtonIconOnly
        )
        for btn in (
            self.step_nav_btn,
            self.dss_nav_btn,
            self.mcp_nav_btn,
            self.nav_theme_btn,
            self.nav_expand_btn,
        ):
            btn.setToolButtonStyle(style)
        self.nav_expand_btn.setText("收起导航" if self._nav_expanded else "展开导航")
        self._refresh_nav_icons()

    def _refresh_nav_icons(self) -> None:
        self.step_nav_btn.setIcon(render_svg_icon("nav-step", theme=self._theme, size=18))
        self.dss_nav_btn.setIcon(render_svg_icon("nav-dss", theme=self._theme, size=18))
        self.mcp_nav_btn.setIcon(render_svg_icon("nav-mcp", theme=self._theme, size=18))
        theme_icon = (
            "theme-dark" if self._theme.name == LIGHT_THEME_NAME else "theme-light"
        )
        self.nav_theme_btn.setIcon(render_svg_icon(theme_icon, theme=self._theme, size=18))
        self.nav_theme_btn.setText(
            "深色主题" if self._theme.name == LIGHT_THEME_NAME else "浅色主题"
        )
        expand_icon = "nav-collapse" if self._nav_expanded else "nav-expand"
        self.nav_expand_btn.setIcon(render_svg_icon(expand_icon, theme=self._theme, size=18))

    def _build_menus(self) -> None:
        # Actions kept as public attributes for shortcuts & test compatibility
        self.import_action = QAction("添加文件…", self)
        self.import_action.setShortcut(QKeySequence("Ctrl+O"))
        self.import_action.setToolTip("选择一个或多个 .dat / .txt 阶跃数据文件（默认追加）")
        self.import_action.triggered.connect(self._trigger_import_dialog)

        self.replace_files_action = QAction("替换全部文件…", self)
        self.replace_files_action.triggered.connect(self._trigger_replace_dialog)

        self.clear_all_action = QAction("清空全部曲线", self)
        self.clear_all_action.triggered.connect(self._confirm_clear_all)

        self.export_action = QAction("导出图表…", self)
        self.export_action.setShortcut(QKeySequence("Ctrl+Shift+E"))
        self.export_action.setEnabled(False)
        self.export_action.setToolTip("打开高清 PNG/SVG 无头导出对话框")
        self.export_action.triggered.connect(self._trigger_export_dialog)

        self.quit_action = QAction("退出", self)
        self.quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.quit_action.triggered.connect(self.close)

        file_menu = self.menuBar().addMenu("文件(&F)")
        file_menu.addAction(self.import_action)
        file_menu.addAction(self.replace_files_action)
        file_menu.addAction(self.clear_all_action)
        file_menu.addSeparator()
        file_menu.addAction(self.export_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        # View menu: all 5 dock toggleViewActions + single-panel focus + reset layout + theme
        view_menu = self.menuBar().addMenu("视图(&V)")
        for action in self.step_workspace.dock_toggle_actions():
            view_menu.addAction(action)
        view_menu.addSeparator()

        single_menu = view_menu.addMenu("恢复单面板")
        for dock_id, title, _ in DOCK_ORDER:
            single_act = single_menu.addAction(title)
            single_act.triggered.connect(
                lambda _checked=False, did=dock_id: self._focus_single_dock(did)
            )
        self.restore_prev_layout_action = QAction("还原先前布局", self)
        self.restore_prev_layout_action.setEnabled(False)
        self.restore_prev_layout_action.triggered.connect(self._restore_previous_layout)
        view_menu.addAction(self.restore_prev_layout_action)

        self.reset_layout_action = QAction("重置默认布局", self)
        self.reset_layout_action.triggered.connect(self._confirm_reset_layout)
        view_menu.addAction(self.reset_layout_action)

        view_menu.addSeparator()
        self.reset_view_action = QAction("重置波形视图", self)
        self.reset_view_action.setShortcut(QKeySequence("Ctrl+0"))
        self.reset_view_action.triggered.connect(self._trigger_reset_view)
        view_menu.addAction(self.reset_view_action)

        self.theme_action = QAction("切换主题", self)
        self.theme_action.setShortcut(QKeySequence("Ctrl+T"))
        self.theme_action.setToolTip("在浅色蓝白与深色蓝夜主题间切换")
        self.theme_action.triggered.connect(self.toggle_theme)
        view_menu.addAction(self.theme_action)

        # Tools menu
        tools_menu = self.menuBar().addMenu("工具(&T)")
        step_page_act = tools_menu.addAction("阶跃响应分析")
        step_page_act.setShortcut(QKeySequence("Ctrl+1"))
        step_page_act.triggered.connect(lambda: self.switch_page(PAGE_STEP))

        dss_page_act = tools_menu.addAction("CCS / DSS 在线调试")
        dss_page_act.setShortcut(QKeySequence("Ctrl+2"))
        dss_page_act.triggered.connect(lambda: self.switch_page(PAGE_DSS))

        mcp_page_act = tools_menu.addAction("MCP 服务与接入")
        mcp_page_act.setShortcut(QKeySequence("Ctrl+3"))
        mcp_page_act.triggered.connect(lambda: self.switch_page(PAGE_MCP))

        tools_menu.addSeparator()
        global_style_act = tools_menu.addAction("全局曲线样式…")
        global_style_act.triggered.connect(self.curve_list_panel.open_global_style_dialog)

        chart_settings_act = tools_menu.addAction("图表坐标与标题设置…")
        chart_settings_act.setShortcut(QKeySequence("Ctrl+,"))
        chart_settings_act.triggered.connect(self.waveform_canvas.open_chart_settings)

        # Help menu
        help_menu = self.menuBar().addMenu("帮助(&H)")
        self.check_update_action = QAction("检查更新…", self)
        self.check_update_action.setShortcut(QKeySequence("Ctrl+Shift+U"))
        self.check_update_action.triggered.connect(self.open_update_dialog)
        help_menu.addAction(self.check_update_action)

        self.about_action = QAction("关于 OptiScope…", self)
        self.about_action.triggered.connect(self.open_about_dialog)
        help_menu.addAction(self.about_action)

    def _register_navigation_shortcuts(self) -> None:
        next_page = QShortcut(QKeySequence("Ctrl+Tab"), self)
        next_page.activated.connect(
            lambda: self.switch_page((self.current_page_index + 1) % self.page_stack.count())
        )
        prev_page = QShortcut(QKeySequence("Ctrl+Shift+Tab"), self)
        prev_page.activated.connect(
            lambda: self.switch_page((self.current_page_index - 1) % self.page_stack.count())
        )

    def _wire_signals(self) -> None:
        self.step_workspace.layout_warning.connect(
            lambda msg: self.status_log_bar.append_log("WARNING", "Layout", "布局回退", msg)
        )
        self.step_workspace.add_files_requested.connect(self._trigger_import_dialog)
        self.step_workspace.reset_view_requested.connect(self._trigger_reset_view)
        self.step_workspace.global_style_requested.connect(
            self.curve_list_panel.open_global_style_dialog
        )
        self.step_workspace.quick_export_requested.connect(
            self.waveform_canvas.trigger_quick_export
        )
        self.step_workspace.export_dialog_requested.connect(self._trigger_export_dialog)
        self.step_workspace.reset_layout_requested.connect(self._confirm_reset_layout)

        self.file_config_panel.files_import_requested.connect(self._on_files_import_requested)
        self.file_config_panel.reimport_requested.connect(self._on_reimport_requested)
        self.file_config_panel.clear_all_requested.connect(self.clear_all_curves)
        self.file_config_panel.cancel_requested.connect(self._on_cancel_import)
        self.file_config_panel.validation_error.connect(self._on_file_validation_error)

        self.curve_list_panel.visibility_changed.connect(self._on_visibility_changed)
        self.curve_list_panel.display_name_changed.connect(self._on_display_name_changed)
        self.curve_list_panel.curve_selected.connect(self.waveform_canvas.set_selected_curve)
        self.curve_list_panel.notice_emitted.connect(self._on_curve_notice)
        self.curve_list_panel.style_changed.connect(self._on_curve_style_changed)
        self.curve_list_panel.delete_curves_requested.connect(
            lambda ids: self.delete_series(ids, interactive=True)
        )
        self.curve_list_panel.undo_delete_requested.connect(self.undo_last_delete)

        self.waveform_canvas.export_requested.connect(self.export_plot_async)
        self.waveform_canvas.axis_config_changed.connect(self._on_axis_config_changed)
        self.waveform_canvas.global_style_requested.connect(
            self.curve_list_panel.open_global_style_dialog
        )
        self.waveform_canvas.status_message.connect(
            lambda msg: self.status_log_bar.set_task_status(msg)
        )

        self.dss_panel.connect_requested.connect(self.connect_bridge_async)
        self.dss_panel.disconnect_requested.connect(self.disconnect_bridge_async)
        self.dss_panel.read_symbol_requested.connect(self.read_symbol_async)
        self.dss_panel.write_symbol_requested.connect(self.write_symbol_async)

        self.mcp_panel.status_message.connect(
            lambda msg: self.status_log_bar.set_task_status(msg)
        )
        self.mcp_panel.self_test_finished.connect(self._on_mcp_self_test_finished)

        self.status_log_bar.bridge_clicked.connect(lambda: self.switch_page(PAGE_DSS))
        self.status_log_bar.mcp_clicked.connect(lambda: self.switch_page(PAGE_MCP))
        self.status_log_bar.log_panel_requested.connect(self._focus_session_log)

    def _configure_tab_order(self) -> None:
        fc = self.file_config_panel
        QWidget.setTabOrder(fc.select_btn, fc.reimport_btn)
        QWidget.setTabOrder(fc.reimport_btn, fc.skip_header_check)
        QWidget.setTabOrder(fc.skip_header_check, fc.auto_x_check)
        QWidget.setTabOrder(fc.auto_x_check, fc.total_samples_spin)
        QWidget.setTabOrder(fc.total_samples_spin, fc.channel_order_combo)
        QWidget.setTabOrder(fc.channel_order_combo, self.curve_list_panel.tree)
        QWidget.setTabOrder(self.curve_list_panel.tree, self.waveform_canvas.plot_widget)
        QWidget.setTabOrder(self.waveform_canvas.plot_widget, self.metrics_table_panel.table)
        QWidget.setTabOrder(self.metrics_table_panel.table, self.status_log_bar.bridge_label)
        QWidget.setTabOrder(self.status_log_bar.bridge_label, self.status_log_bar.mcp_label)

    def switch_page(self, page_index: int) -> None:
        """Switch between Step Analysis (0), CCS/DSS (1), and MCP (2) top-level pages."""

        if page_index < 0 or page_index >= self.page_stack.count():
            self.status_log_bar.set_task_status("✕ 无法切换到目标页面")
            return
        self.page_stack.setCurrentIndex(page_index)
        btn = self._nav_group.button(page_index)
        if btn is not None:
            btn.setChecked(True)
        if page_index == PAGE_STEP:
            if self.file_config_panel.select_btn.isVisible():
                self.file_config_panel.select_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        elif page_index == PAGE_DSS:
            self.dss_panel.focus_entry_widget()
        elif page_index == PAGE_MCP:
            self.mcp_panel.focus_entry_widget()
        self.page_changed.emit(page_index)

    def _focus_session_log(self) -> None:
        self.switch_page(PAGE_STEP)
        self.step_workspace.focus_dock("sessionLogDock")

    def _focus_single_dock(self, dock_id: str) -> None:
        self.switch_page(PAGE_STEP)
        self.step_workspace.focus_single_dock(dock_id)
        self.restore_prev_layout_action.setEnabled(self.step_workspace.has_previous_layout())

    def _restore_previous_layout(self) -> None:
        if self.step_workspace.restore_previous_layout():
            self.restore_prev_layout_action.setEnabled(False)
            self.status_log_bar.append_log("INFO", "Layout", "还原先前布局", "已恢复单面板前布局")

    def reset_default_layout(self) -> None:
        """Reset 5-dock step workspace layout directly (preserves all loaded data)."""

        self.step_workspace.reset_default_layout()
        self.restore_prev_layout_action.setEnabled(False)
        self.status_log_bar.append_log(
            "INFO", "Layout", "重置默认布局", "5 个停靠面板已恢复默认布局"
        )

    def _confirm_reset_layout(self) -> None:
        answer = QMessageBox.question(
            self,
            "重置默认布局",
            "确认将阶跃响应分析页的 5 个停靠面板恢复为默认布局吗？\n"
            "（不会清空已加载数据、曲线样式或日志）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.reset_default_layout()

    def _submit_worker(
        self,
        fn: Callable[[], Any],
        on_success: Callable[[Any], None],
        on_error: Callable[[Exception], None],
    ) -> _AsyncWorker:
        worker = _AsyncWorker(fn)
        self._active_workers.add(worker)

        def _handle_finished(result: Any) -> None:
            self._active_workers.discard(worker)
            if not self._closing:
                on_success(result)

        def _handle_failed(exc: Exception) -> None:
            self._active_workers.discard(worker)
            if not self._closing:
                on_error(exc)

        worker.signals.finished.connect(_handle_finished)
        worker.signals.failed.connect(_handle_failed)
        self._thread_pool.start(worker)
        return worker

    def _trigger_import_dialog(self) -> None:
        self.switch_page(PAGE_STEP)
        self.file_config_panel.open_file_dialog()

    def _trigger_replace_dialog(self) -> None:
        self.switch_page(PAGE_STEP)
        self.file_config_panel.open_replace_dialog()

    def _confirm_clear_all(self) -> None:
        if not self._loaded_series:
            return
        answer = QMessageBox.question(
            self,
            "清空全部曲线",
            f"确认清空当前已加载的 {len(self._loaded_series)} 条曲线吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.clear_all_curves()

    def _trigger_reset_view(self) -> None:
        self.waveform_canvas.reset_view()
        self.status_log_bar.append_log("INFO", "Canvas", "重置视图", "坐标轴已自动复位")

    def _trigger_export_dialog(self) -> None:
        self.waveform_canvas.open_export_dialog()

    def toggle_theme(self) -> None:
        target = (
            DARK_THEME_NAME
            if self._theme.name == LIGHT_THEME_NAME
            else LIGHT_THEME_NAME
        )
        self.apply_theme(target)

    def apply_theme(self, theme_name: str) -> None:
        """Apply light or dark theme without altering loaded data, visibility, or styles."""

        self._theme = get_theme_palette(theme_name)
        qss = build_stylesheet(self._theme)
        self.setStyleSheet(qss)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(qss)

        next_label = "深色主题" if self._theme.name == LIGHT_THEME_NAME else "浅色主题"
        self.theme_action.setText(f"切换至{next_label}")
        self._refresh_nav_icons()

        self.step_workspace.apply_theme(self._theme)
        self.file_config_panel.apply_theme(self._theme)
        self.curve_list_panel.apply_theme(self._theme)
        self.waveform_canvas.apply_theme(self._theme)
        self.metrics_table_panel.apply_theme(
            self._theme,
            color_map=self.curve_list_panel.color_map(self._theme),
            line_style_map=self.curve_list_panel.line_style_map(),
        )
        self.dss_panel.apply_theme(self._theme)
        self.mcp_panel.apply_theme(self._theme)
        self.status_log_bar.apply_theme(self._theme)

        if self._bundle is not None:
            self.waveform_canvas.update_display(
                visibility_map=self.curve_list_panel.visibility_map(),
                ref_visibility_map=self.curve_list_panel.ref_visibility_map(),
                display_names=self.curve_list_panel.display_names(),
                color_map=self.curve_list_panel.color_map(self._theme),
                line_style_map=self.curve_list_panel.line_style_map(),
                line_width_map=self.curve_list_panel.line_width_map(),
            )
        self.theme_changed.emit(self._theme.name)

    def _on_file_validation_error(self, code: str, message: str) -> None:
        self.status_log_bar.set_task_status(
            f"✕ {get_error_ui_mapping(code).short_text}",
            error_code=code,
            error_detail=message,
        )
        self.status_log_bar.append_log("ERROR", "FileConfig", "校验失败", f"[{code}] {message}")

    def _on_files_import_requested(
        self,
        file_paths: list[str],
        parse_config: StepParseConfig,
        append: bool,
    ) -> None:
        self.load_step_files(file_paths, parse_config, append=append)

    def _on_reimport_requested(self, parse_config: StepParseConfig) -> None:
        files = self.file_config_panel.selected_files()
        if files:
            self.load_step_files(files, parse_config, append=False)

    def _on_cancel_import(self) -> None:
        self._import_generation += 1
        self.file_config_panel.set_loading(False)
        self.status_log_bar.set_task_status("已取消本次导入等待")
        self.status_log_bar.append_log("WARNING", "Import", "取消等待", "用户取消当前 UI 等待")

    def load_step_files(
        self,
        file_paths: list[str],
        parse_config: StepParseConfig | None = None,
        *,
        append: bool = True,
    ) -> None:
        """Asynchronously parse and analyze step-response files (append=True by default)."""

        if not file_paths:
            return
        cfg = parse_config or self.file_config_panel.current_parse_config()
        self._import_generation += 1
        generation = self._import_generation
        existing_series = list(self._loaded_series) if append else []
        existing_names = self.curve_list_panel.display_names() if append else None

        action_label = "追加导入" if append and existing_series else "导入文件"
        self.file_config_panel.set_loading(True, f"正在解析 {len(file_paths)} 个文件…")
        self.status_log_bar.set_task_status(f"⏳ 正在解析 {len(file_paths)} 个文件…")
        self.status_log_bar.append_log(
            "INFO",
            "Import",
            action_label,
            f"files={len(file_paths)}, append={append}, skip_header={cfg.skip_header}, "
            f"X={cfg.total_samples}, order={cfg.channel_order}",
        )

        def _task() -> StepAnalysisBundle:
            if not append or not existing_series:
                return analyze_step_files(
                    file_paths,
                    parse_config=cfg,
                    metrics_config=self._metrics_config,
                )
            used_ids = [item.series_id for item in existing_series]
            parsed_new: list[ParsedStepData] = []
            for path in file_paths:
                next_id = allocate_next_series_id(used_ids)
                used_ids.append(next_id)
                parsed_new.append(parse_step_file(path, cfg, series_id=next_id))
            combined = [*existing_series, *parsed_new]
            return rebuild_step_bundle(
                combined,
                parse_config=cfg,
                metrics_config=self._metrics_config,
                display_names=existing_names,
            )

        def _done(bundle: StepAnalysisBundle) -> None:
            if generation != self._import_generation:
                return
            self.file_config_panel.set_loading(False)
            self._loaded_series = list(bundle.series)
            self.file_config_panel.set_selected_files(
                [series.file_path for series in self._loaded_series]
            )
            self.curve_list_panel.hide_undo_banner()
            self._last_deleted_snapshot = None
            self._apply_analysis_bundle(
                bundle,
                preserve_overrides=True,
                preserve_by_series_id=append and bool(existing_series),
            )

        def _err(exc: Exception) -> None:
            if generation != self._import_generation:
                return
            self.file_config_panel.set_loading(False)
            code, msg, details = _extract_error_info(exc, ErrorCode.ERR_INVALID_NUMERIC.value)
            mapping = get_error_ui_mapping(code)
            self.file_config_panel.set_error(code, msg)
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.set_task_status(
                f"✕ {mapping.short_text}",
                error_code=code,
                error_detail=detail_text,
            )
            self.status_log_bar.append_log("ERROR", "Import", "解析失败", f"[{code}] {detail_text}")

        self._submit_worker(_task, _done, _err)

    def delete_series(
        self,
        series_ids: list[str],
        *,
        interactive: bool = False,
    ) -> None:
        """Delete one or more fdk series and rebuild ref groups and metrics."""

        target_set = set(series_ids)
        if not target_set or not self._loaded_series:
            return
        matching = [
            (idx, item)
            for idx, item in enumerate(self._loaded_series)
            if item.series_id in target_set
        ]
        if not matching:
            return

        if interactive and len(matching) > 1:
            answer = QMessageBox.question(
                self,
                "批量删除曲线",
                f"确认删除选中的 {len(matching)} 条响应曲线吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return

        if len(matching) == 1:
            del_idx, del_series = matching[0]
            self._last_deleted_snapshot = (
                del_idx,
                del_series,
                self.curve_list_panel.snapshot_series_state(del_series.series_id),
            )
            self.curve_list_panel.show_undo_banner("撤销删除")
        else:
            self._last_deleted_snapshot = None
            self.curve_list_panel.hide_undo_banner()

        remaining = [
            item for item in self._loaded_series if item.series_id not in target_set
        ]
        self._loaded_series = remaining
        self.file_config_panel.set_selected_files([item.file_path for item in remaining])

        if not remaining:
            self._apply_empty_state()
            self.status_log_bar.set_task_status("已清空全部曲线")
            self.status_log_bar.append_log(
                "INFO",
                "CurveList",
                "删除曲线",
                f"已删除 {sorted(target_set)}，当前无剩余曲线",
            )
            return

        cfg = self.file_config_panel.current_parse_config()
        existing_names = self.curve_list_panel.display_names()
        bundle = rebuild_step_bundle(
            remaining,
            parse_config=cfg,
            metrics_config=self._metrics_config,
            display_names=existing_names,
        )
        self._apply_analysis_bundle(
            bundle,
            preserve_overrides=True,
            preserve_by_series_id=True,
        )
        self.status_log_bar.append_log(
            "INFO",
            "CurveList",
            "删除曲线",
            f"已删除 {sorted(target_set)}，剩余 {len(remaining)} 条",
        )

    def undo_last_delete(self) -> None:
        """Undo the most recent single-curve deletion."""

        if self._last_deleted_snapshot is None:
            return
        idx, series, ui_snapshot = self._last_deleted_snapshot
        self._last_deleted_snapshot = None
        self.curve_list_panel.hide_undo_banner()

        insert_pos = max(0, min(idx, len(self._loaded_series)))
        self._loaded_series.insert(insert_pos, series)
        self.curve_list_panel.restore_series_state(series.series_id, ui_snapshot)
        self.file_config_panel.set_selected_files(
            [item.file_path for item in self._loaded_series]
        )

        cfg = self.file_config_panel.current_parse_config()
        names = self.curve_list_panel.display_names()
        restored_name = ui_snapshot.get("display_name")
        if isinstance(restored_name, str) and restored_name:
            names[series.series_id] = restored_name

        bundle = rebuild_step_bundle(
            self._loaded_series,
            parse_config=cfg,
            metrics_config=self._metrics_config,
            display_names=names,
        )
        self._apply_analysis_bundle(
            bundle,
            preserve_overrides=True,
            preserve_by_series_id=True,
        )
        self.status_log_bar.append_log(
            "INFO",
            "CurveList",
            "撤销删除",
            f"已恢复曲线 {series.series_id}",
        )

    def clear_all_curves(self) -> None:
        """Clear all loaded curves without modifying parse config or dock layout."""

        self._loaded_series.clear()
        self._last_deleted_snapshot = None
        self.curve_list_panel.hide_undo_banner()
        self.file_config_panel.set_selected_files([])
        self._apply_empty_state()
        self.status_log_bar.set_task_status("已清空全部曲线")
        self.status_log_bar.append_log("INFO", "CurveList", "清空全部", "已清空全部已加载曲线")

    def _apply_empty_state(self) -> None:
        self._bundle = None
        self.file_config_panel.set_result_summary(None)
        self.curve_list_panel.set_bundle(
            None,
            preserve_overrides=False,
            preserve_by_series_id=False,
        )
        self.waveform_canvas.set_bundle(None, {}, {}, {}, {}, {}, {})
        self.metrics_table_panel.set_metrics(
            metrics=[],
            metrics_config=self._metrics_config,
            axis_config=self._axis_config,
            display_names={},
            color_map={},
            line_style_map={},
            visibility_map={},
        )
        self._set_export_enabled(False)
        self.status_log_bar.set_warnings([])

    def _set_export_enabled(self, enabled: bool) -> None:
        self.export_action.setEnabled(enabled)
        self.step_workspace.set_export_enabled(enabled)

    def _apply_analysis_bundle(
        self,
        bundle: StepAnalysisBundle,
        *,
        preserve_overrides: bool = True,
        preserve_by_series_id: bool = False,
    ) -> None:
        self._bundle = bundle
        self.file_config_panel.set_result_summary(bundle)
        self.curve_list_panel.set_bundle(
            bundle,
            preserve_overrides=preserve_overrides,
            preserve_by_series_id=preserve_by_series_id,
        )

        vis = self.curve_list_panel.visibility_map()
        ref_vis = self.curve_list_panel.ref_visibility_map()
        names = self.curve_list_panel.display_names()
        colors = self.curve_list_panel.color_map(self._theme)
        styles = self.curve_list_panel.line_style_map()
        widths = self.curve_list_panel.line_width_map()

        self.waveform_canvas.set_bundle(
            bundle=bundle,
            visibility_map=vis,
            ref_visibility_map=ref_vis,
            display_names=names,
            color_map=colors,
            line_style_map=styles,
            line_width_map=widths,
        )
        self.metrics_table_panel.set_metrics(
            metrics=bundle.metrics,
            metrics_config=bundle.metrics_config,
            axis_config=self._axis_config,
            display_names=names,
            color_map=colors,
            line_style_map=styles,
            visibility_map=vis,
        )
        self._set_export_enabled(self.curve_list_panel.has_visible_curves())
        self.status_log_bar.set_warnings(list(bundle.warnings))
        level = "WARNING" if bundle.warnings else "SUCCESS"
        self.status_log_bar.set_task_status(
            f"✓ 已加载 {len(bundle.series)} 条曲线（警告 {len(bundle.warnings)}）"
        )
        self.status_log_bar.append_log(
            level,
            "Analyze",
            "解析与分析完成",
            f"series={len(bundle.series)}, refs={len(bundle.merged_refs)}, "
            f"warnings={len(bundle.warnings)}",
        )

    def _on_visibility_changed(
        self,
        visibility_map: dict[str, bool],
        ref_visibility_map: dict[str, bool],
    ) -> None:
        if self._bundle is None:
            return
        self.waveform_canvas.update_display(
            visibility_map=visibility_map,
            ref_visibility_map=ref_visibility_map,
            display_names=self.curve_list_panel.display_names(),
            color_map=self.curve_list_panel.color_map(self._theme),
            line_style_map=self.curve_list_panel.line_style_map(),
            line_width_map=self.curve_list_panel.line_width_map(),
        )
        self.metrics_table_panel.set_visibility_filter(visibility_map)
        has_vis = self.curve_list_panel.has_visible_curves()
        self._set_export_enabled(has_vis)
        vis_fdk = sum(1 for val in visibility_map.values() if val)
        vis_ref = sum(1 for val in ref_visibility_map.values() if val)
        self.status_log_bar.append_log(
            "INFO",
            "CurveList",
            "切换显隐",
            f"可见 fdk={vis_fdk}, ref={vis_ref}",
        )

    def _on_curve_style_changed(self) -> None:
        if self._bundle is None:
            return
        colors = self.curve_list_panel.color_map(self._theme)
        styles = self.curve_list_panel.line_style_map()
        widths = self.curve_list_panel.line_width_map()
        self.waveform_canvas.update_display(
            visibility_map=self.curve_list_panel.visibility_map(),
            ref_visibility_map=self.curve_list_panel.ref_visibility_map(),
            display_names=self.curve_list_panel.display_names(),
            color_map=colors,
            line_style_map=styles,
            line_width_map=widths,
        )
        self.metrics_table_panel.update_styles(colors, styles)
        self.status_log_bar.append_log("INFO", "Style", "更新曲线样式", "已同步画布与导出样式")

    def _on_display_name_changed(self, series_id: str, new_name: str) -> None:
        if self._bundle is None:
            return
        self.metrics_table_panel.update_display_name(series_id, new_name)
        self.waveform_canvas.update_display(
            visibility_map=self.curve_list_panel.visibility_map(),
            ref_visibility_map=self.curve_list_panel.ref_visibility_map(),
            display_names=self.curve_list_panel.display_names(),
            color_map=self.curve_list_panel.color_map(self._theme),
            line_style_map=self.curve_list_panel.line_style_map(),
            line_width_map=self.curve_list_panel.line_width_map(),
        )
        self.status_log_bar.append_log(
            "INFO",
            "CurveList",
            "重命名图例",
            f"{series_id} -> {new_name}",
        )

    def _on_curve_notice(self, level: str, message: str) -> None:
        self.status_log_bar.append_log(level, "CurveList", "曲线数量提示", message)

    def _on_axis_config_changed(self, axis_config: AxisConfig, title: str) -> None:
        self._axis_config = axis_config
        self.metrics_table_panel.update_axis_units(axis_config)
        self.status_log_bar.append_log(
            "INFO",
            "Canvas",
            "更新图表设置",
            f"title={title!r}, x={axis_config.x_label}({axis_config.x_unit}), "
            f"y={axis_config.y_label}({axis_config.y_unit})",
        )

    def export_plot_async(self, export_config: PlotExportConfig) -> None:
        """Export current visible curves asynchronously via Agg with WYSIWYG styles."""

        if self._bundle is None:
            return
        bundle = self._bundle
        vis_map = self.curve_list_panel.visibility_map()
        ref_vis_map = self.curve_list_panel.ref_visibility_map()
        names = self.curve_list_panel.display_names()
        colors = self.curve_list_panel.color_map(LIGHT_PALETTE)
        styles = self.curve_list_panel.line_style_map()
        widths = self.curve_list_panel.line_width_map()

        target_name = Path(export_config.output_path).name
        self.waveform_canvas.set_exporting(True, target_name)
        self._set_export_enabled(False)
        self.status_log_bar.append_log(
            "INFO",
            "Export",
            "开始导出",
            f"path={export_config.output_path}, format={export_config.format}, "
            f"dpi={export_config.dpi}, collapse_ref={export_config.collapse_legend_to_ref}",
        )

        def _task() -> PlotExportResult:
            return export_step_plot(
                bundle=bundle,
                export_config=export_config,
                visibility_map=vis_map,
                ref_visibility_map=ref_vis_map,
                display_names=names,
                color_map=colors,
                line_style_map=styles,
                line_width_map=widths,
            )

        def _done(result: PlotExportResult) -> None:
            self.waveform_canvas.set_exporting(False)
            self._set_export_enabled(self.curve_list_panel.has_visible_curves())
            self.status_log_bar.show_export_success(result)
            self.status_log_bar.append_log(
                "SUCCESS",
                "Export",
                "导出完成",
                f"{result.output_path} | {result.width_px}x{result.height_px} | "
                f"series={result.visible_series_ids} | refs={result.visible_ref_group_ids}",
            )

        def _err(exc: Exception) -> None:
            self.waveform_canvas.set_exporting(False)
            self._set_export_enabled(self.curve_list_panel.has_visible_curves())
            code, msg, details = _extract_error_info(exc, ErrorCode.ERR_EXPORT_FAILED.value)
            mapping = get_error_ui_mapping(code)
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.show_export_error(
                code=code,
                short_text=mapping.short_text,
                recovery_action=mapping.recovery_action,
                detail_text=detail_text,
            )
            self.status_log_bar.append_log("ERROR", "Export", "导出失败", f"[{code}] {detail_text}")

        self._submit_worker(_task, _done, _err)

    def connect_bridge_async(self, ccxml_path: str, target_cpu: str) -> None:
        self.dss_panel.set_connecting(True)
        self.status_log_bar.set_task_status("⏳ 正在连接目标…")
        self.status_log_bar.append_log(
            "INFO",
            "DSS",
            "发起连接",
            f"mode={self._bridge_mode}, ccxml={ccxml_path or '<default>'}, "
            f"cpu={target_cpu or '<default>'}",
        )

        def _task() -> BridgeStatus:
            return self._bridge.connect(
                ccxml_path=ccxml_path or None,
                target_cpu=target_cpu or None,
                timeout_ms=self._connect_timeout_ms,
            )

        def _done(status: BridgeStatus) -> None:
            self.dss_panel.set_bridge_status(status)
            self.status_log_bar.set_bridge_status(
                enabled=self._dss_enabled,
                connected=status.connected,
                mode=status.mode,
                target_cpu=status.target_cpu,
            )
            self.status_log_bar.set_task_status(
                f"✓ Bridge 已连接（{status.mode.upper()}）"
            )
            self.status_log_bar.append_log(
                "SUCCESS",
                "DSS",
                "连接成功",
                f"mode={status.mode}, cpu={status.target_cpu}, ccxml={status.ccxml_path}",
            )
            for spec in self._bridge.list_writable_symbols():
                self.read_symbol_async(spec.symbol)

        def _err(exc: Exception) -> None:
            code, msg, details = _extract_error_info(
                exc, ErrorCode.ERR_BRIDGE_CONNECT_FAILED.value
            )
            mapping = get_error_ui_mapping(code)
            self.dss_panel.set_connecting(False)
            self.dss_panel.record_operation_error(
                symbol=None,
                requested_value=None,
                code=code,
                message=msg,
            )
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.set_task_status(
                f"✕ {mapping.short_text}",
                error_code=code,
                error_detail=detail_text,
            )
            self.status_log_bar.append_log("ERROR", "DSS", "连接失败", f"[{code}] {detail_text}")

        self._submit_worker(_task, _done, _err)

    def disconnect_bridge_async(self) -> None:
        self.status_log_bar.append_log("INFO", "DSS", "断开连接", "请求断开目标连接")

        def _task() -> BridgeStatus:
            return self._bridge.disconnect()

        def _done(status: BridgeStatus) -> None:
            self.dss_panel.set_bridge_status(status)
            self.status_log_bar.set_bridge_status(
                enabled=self._dss_enabled,
                connected=status.connected,
                mode=status.mode,
                target_cpu=status.target_cpu,
            )
            self.status_log_bar.set_task_status("Bridge 已断开")
            self.status_log_bar.append_log("INFO", "DSS", "已断开", f"mode={status.mode}")

        def _err(exc: Exception) -> None:
            code, msg, details = _extract_error_info(
                exc, ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value
            )
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.append_log("ERROR", "DSS", "断开异常", f"[{code}] {detail_text}")

        self._submit_worker(_task, _done, _err)

    def read_symbol_async(self, symbol: str) -> None:
        def _task() -> SymbolReadResult:
            return self._bridge.read_symbol(symbol, timeout_ms=self._timeout_ms)

        def _done(result: SymbolReadResult) -> None:
            self.dss_panel.set_symbol_read_result(result)
            self.status_log_bar.append_log(
                "SUCCESS",
                "DSS",
                "读取符号",
                f"{result.symbol} = {result.value} ({result.value_type})",
            )

        def _err(exc: Exception) -> None:
            code, msg, details = _extract_error_info(
                exc, ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value
            )
            mapping = get_error_ui_mapping(code)
            self.dss_panel.record_operation_error(
                symbol=symbol,
                requested_value=None,
                code=code,
                message=msg,
            )
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.set_task_status(
                f"✕ {mapping.short_text}",
                error_code=code,
                error_detail=detail_text,
            )
            self.status_log_bar.append_log(
                "ERROR",
                "DSS",
                f"读取 {symbol} 失败",
                f"[{code}] {detail_text}",
            )

        self._submit_worker(_task, _done, _err)

    def write_symbol_async(self, symbol: str, value: float) -> None:
        self.status_log_bar.set_task_status(f"⏳ 正在写入 {symbol} = {value:g}…")

        def _task() -> SymbolWriteResult:
            return self._bridge.write_symbol(
                symbol,
                value,
                verify_readback=True,
                timeout_ms=self._timeout_ms,
            )

        def _done(result: SymbolWriteResult) -> None:
            self.dss_panel.record_write_success(result)
            self.status_log_bar.set_task_status(
                f"✓ 已写入 {result.symbol} = {result.written_value:g}"
            )
            self.status_log_bar.append_log(
                "SUCCESS",
                "DSS",
                "写入符号",
                f"{result.symbol}: {result.previous_value} -> {result.written_value} "
                f"(readback={result.readback_value}, verified={result.verified})",
            )

        def _err(exc: Exception) -> None:
            code, msg, details = _extract_error_info(
                exc, ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value
            )
            mapping = get_error_ui_mapping(code)
            self.dss_panel.record_operation_error(
                symbol=symbol,
                requested_value=value,
                code=code,
                message=msg,
            )
            detail_text = f"{msg} | details={details}" if details else msg
            self.status_log_bar.set_task_status(
                f"✕ {mapping.short_text}",
                error_code=code,
                error_detail=detail_text,
            )
            self.status_log_bar.append_log(
                "ERROR",
                "DSS",
                f"写入 {symbol} 失败",
                f"[{code}] {detail_text}",
            )

        self._submit_worker(_task, _done, _err)

    def _on_mcp_self_test_finished(self, passed: bool, detail: str) -> None:
        self.status_log_bar.set_mcp_status(
            enabled=self._mcp_enabled,
            running=False,
            self_test_passed=passed,
        )
        level = "SUCCESS" if passed else "ERROR"
        self.status_log_bar.append_log(level, "MCP", "本机自检", detail.replace("\n", " | "))

    def _check_updates_silently(self) -> None:
        if self._closing:
            return
        cfg = self._updater_config

        def _task() -> UpdateCheckResult:
            return check_for_update(cfg, APP_VERSION)

        def _done(result: UpdateCheckResult) -> None:
            if self._closing:
                return
            if result.status == "update_available" and result.manifest is not None:
                self.status_log_bar.append_log(
                    "INFO",
                    "Updater",
                    "发现新版本",
                    f"v{result.manifest.version}（当前 v{APP_VERSION}）",
                )
                self._present_update_dialog(initial_manifest=result.manifest)
            elif result.status == "up_to_date":
                self.status_log_bar.append_log(
                    "INFO",
                    "Updater",
                    "启动检查更新",
                    f"当前已是最新版本 v{APP_VERSION}",
                )
            elif result.status == "error":
                self.status_log_bar.append_log(
                    "WARNING",
                    "Updater",
                    "启动静默检查失败",
                    f"[{result.error_code}] {result.error_message}",
                )

        def _err(exc: Exception) -> None:
            self.status_log_bar.append_log(
                "WARNING",
                "Updater",
                "启动静默检查异常",
                str(exc),
            )

        self._submit_worker(_task, _done, _err)

    def _present_update_dialog(self, *, initial_manifest: Any = None) -> UpdateDialog:
        dialog = UpdateDialog(
            self._updater_config,
            initial_manifest=initial_manifest,
            current_version=APP_VERSION,
            parent=self,
        )
        dialog.log_event.connect(
            lambda level, action, detail: self.status_log_bar.append_log(
                level, "Updater", action, detail
            )
        )
        dialog.exit_for_update_requested.connect(self._exit_for_update)
        self._update_dialog = dialog
        dialog.show()
        dialog.raise_()
        return dialog

    def open_update_dialog(self) -> UpdateDialog:
        """Open the interactive Check for Updates dialog from Help menu."""

        return self._present_update_dialog(initial_manifest=None)

    def open_about_dialog(self) -> None:
        dialog = AboutDialog(config=self._config, parent=self)
        dialog.exec()

    def _exit_for_update(self) -> None:
        self.close()
        app = QApplication.instance()
        if app is not None:
            app.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._update_dialog is not None and self._update_dialog.is_downloading:
            answer = QMessageBox.question(
                self,
                "更新正在下载",
                "安装包正在下载中，退出将取消下载并清理临时文件。确认退出吗？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                event.ignore()
                return
            self._update_dialog.cancel_download()

        self._closing = True
        self._startup_update_timer.stop()
        if self._settings is not None:
            self.step_workspace.save_layout_v2(self._settings)
            self._settings.sync()
        self._thread_pool.waitForDone(1500)
        try:
            status = self._bridge.status()
            if status.connected:
                self._bridge.disconnect()
        except (BridgeError, OSError, RuntimeError) as exc:
            code = exc.code if isinstance(exc, BridgeError) else type(exc).__name__
            self.status_log_bar.append_log(
                "WARNING",
                "App",
                "关闭时断开 Bridge",
                f"[{code}] {exc}",
            )
        super().closeEvent(event)
