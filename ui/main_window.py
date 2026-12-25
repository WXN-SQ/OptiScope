"""Main desktop window assembling the 6 OptiScope panels, splitters, and workers."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, QSettings, Qt, QThreadPool, Signal
from PySide6.QtGui import QAction, QCloseEvent, QKeySequence
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QSplitter,
    QToolBar,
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
from core.engine import analyze_step_files, export_step_plot
from core.errors import ErrorCode, OptiScopeError
from core.models import (
    AxisConfig,
    PlotExportConfig,
    PlotExportResult,
    StepAnalysisBundle,
    StepMetricsConfig,
    StepParseConfig,
)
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
from ui.widgets.dss_control_panel import DSSControlPanel
from ui.widgets.file_config_panel import FileConfigPanel
from ui.widgets.metrics_table_panel import MetricsTablePanel
from ui.widgets.status_log_bar import StatusLogBar
from ui.widgets.waveform_canvas import WaveformCanvas


class _WorkerSignals(QObject):
    finished = Signal(object)
    failed = Signal(object)


class _AsyncWorker(QRunnable):
    """QRunnable executing blocking core/bridge operations off the Qt main thread."""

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


def _clamp_sizes(sizes: list[int], minimums: list[int], total: int) -> list[int]:
    """Clamp restored splitter sizes so no pane drops below its minimum."""

    if len(sizes) != len(minimums) or any(size <= 0 for size in sizes):
        return []
    clamped = [max(size, minimum) for size, minimum in zip(sizes, minimums, strict=True)]
    if total > 0 and sum(clamped) > total:
        scale = total / sum(clamped)
        clamped = [
            max(minimum, int(size * scale))
            for size, minimum in zip(clamped, minimums, strict=True)
        ]
    return clamped


def _extract_error_info(exc: Exception, default_code: str) -> tuple[str, str, dict[str, Any]]:
    if isinstance(exc, OptiScopeError):
        return exc.code, exc.message, dict(exc.details)
    if isinstance(exc, BridgeError):
        return exc.code, exc.message, dict(exc.details)
    return default_code, str(exc), {"exception_type": type(exc).__name__}


class MainWindow(QMainWindow):
    """OptiScope v1.0 desktop QMainWindow with injectable config and bridge."""

    theme_changed = Signal(str)

    def __init__(
        self,
        config: Mapping[str, Any] | None = None,
        bridge: BaseTargetBridge | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config: dict[str, Any] = (
            dict(config) if config is not None else load_app_config()
        )
        self._bridge: BaseTargetBridge = (
            bridge if bridge is not None else create_bridge(self._config)
        )
        self._settings = QSettings("OptiScope", "OptiScopeDesktop")
        self._thread_pool = QThreadPool(self)
        self._active_workers: set[_AsyncWorker] = set()
        self._import_generation = 0
        self._bundle: StepAnalysisBundle | None = None
        self._closing = False
        self._expanded_dss_width = 320

        features = self._section("features")
        ui_cfg = self._section("ui")
        step_defaults = self._section("step_analysis_defaults")
        dss_cfg = self._section("dss")

        self._dss_enabled = bool(features.get("enable_dss_bridge", False))
        self._mcp_enabled = bool(features.get("enable_mcp_server", True))
        self._bridge_mode = str(features.get("bridge_mode", "mock"))
        self._timeout_ms = int(dss_cfg.get("timeout_ms", 5000) or 5000)
        self._connect_timeout_ms = int(dss_cfg.get("connect_timeout_ms", 15000) or 15000)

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

        self.setWindowTitle("OptiScope — 阶跃响应分析与在线调试平台")
        icon = load_app_icon(self._config)
        if not icon.isNull():
            self.setWindowIcon(icon)

        min_size = ui_cfg.get("min_window_size", [1280, 720])
        target_size = ui_cfg.get("target_resolution", [1920, 1080])
        self.setMinimumSize(int(min_size[0]), int(min_size[1]))
        self._apply_initial_geometry(int(target_size[0]), int(target_size[1]))

        self._build_menus_and_toolbar()
        self._build_layout(step_defaults, ui_cfg, dss_cfg)
        self._wire_signals()
        self._configure_tab_order()
        self.apply_theme(self._theme.name)
        self._restore_splitter_state()

        self.status_log_bar.append_log(
            "INFO",
            "App",
            "启动完成",
            f"主题={self._theme.name}, DSS={'启用' if self._dss_enabled else '关闭'} "
            f"({self._bridge_mode}), MCP={'启用' if self._mcp_enabled else '关闭'}",
        )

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

    def _apply_initial_geometry(self, target_w: int, target_h: int) -> None:
        screen = QApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            width = max(self.minimumWidth(), min(target_w, avail.width()))
            height = max(self.minimumHeight(), min(target_h, avail.height()))
            self.resize(width, height)
        else:
            self.resize(target_w, target_h)

    def _build_menus_and_toolbar(self) -> None:
        self.import_action = QAction("导入文件", self)
        self.import_action.setShortcut(QKeySequence("Ctrl+O"))
        self.import_action.setToolTip("选择一个或多个 .dat / .txt 阶跃响应数据文件")
        self.import_action.triggered.connect(self._trigger_import_dialog)

        self.reset_view_action = QAction("重置视图", self)
        self.reset_view_action.setShortcut(QKeySequence("Ctrl+0"))
        self.reset_view_action.setToolTip("重置波形显示范围（不改变曲线显隐与名称）")
        self.reset_view_action.triggered.connect(self._trigger_reset_view)

        self.export_action = QAction("导出图表", self)
        self.export_action.setShortcut(QKeySequence("Ctrl+E"))
        self.export_action.setEnabled(False)
        self.export_action.setToolTip("打开高清 PNG/SVG 无头导出对话框")
        self.export_action.triggered.connect(self._trigger_export_dialog)

        self.theme_action = QAction("切换主题", self)
        self.theme_action.setShortcut(QKeySequence("Ctrl+T"))
        self.theme_action.setToolTip("在浅色蓝白与深色蓝夜主题间切换")
        self.theme_action.triggered.connect(self.toggle_theme)

        self.quit_action = QAction("退出", self)
        self.quit_action.setShortcut(QKeySequence("Ctrl+Q"))
        self.quit_action.triggered.connect(self.close)

        file_menu = self.menuBar().addMenu("文件(&F)")
        file_menu.addAction(self.import_action)
        file_menu.addAction(self.export_action)
        file_menu.addSeparator()
        file_menu.addAction(self.quit_action)

        view_menu = self.menuBar().addMenu("视图(&V)")
        view_menu.addAction(self.reset_view_action)
        view_menu.addAction(self.theme_action)

        self.main_toolbar = QToolBar("主工具栏", self)
        self.main_toolbar.setMovable(False)
        self.main_toolbar.setFixedHeight(44)
        self.main_toolbar.addAction(self.import_action)
        self.main_toolbar.addAction(self.reset_view_action)
        self.main_toolbar.addAction(self.export_action)
        self.main_toolbar.addSeparator()
        self.main_toolbar.addAction(self.theme_action)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, self.main_toolbar)

    def _build_layout(
        self,
        step_defaults: Mapping[str, Any],
        ui_cfg: Mapping[str, Any],
        dss_cfg: Mapping[str, Any],
    ) -> None:
        self.file_config_panel = FileConfigPanel(defaults=step_defaults, parent=self)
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
        self.status_log_bar = StatusLogBar(
            bridge_enabled=self._dss_enabled,
            bridge_mode=self._bridge_mode,
            mcp_enabled=self._mcp_enabled,
            parent=self,
        )

        self.left_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.left_splitter.setChildrenCollapsible(False)
        self.left_splitter.addWidget(self.file_config_panel)
        self.left_splitter.addWidget(self.curve_list_panel)
        self.left_splitter.setMinimumSize(240, 520)
        self.left_splitter.setStretchFactor(0, 44)
        self.left_splitter.setStretchFactor(1, 56)

        self.center_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.center_splitter.setChildrenCollapsible(False)
        self.center_splitter.addWidget(self.waveform_canvas)
        self.center_splitter.addWidget(self.metrics_table_panel)
        self.center_splitter.setMinimumSize(560, 520)
        self.center_splitter.setStretchFactor(0, 65)
        self.center_splitter.setStretchFactor(1, 35)

        self.main_splitter = QSplitter(Qt.Orientation.Horizontal, self)
        self.main_splitter.setChildrenCollapsible(False)
        self.main_splitter.addWidget(self.left_splitter)
        self.main_splitter.addWidget(self.center_splitter)

        self.dss_panel: DSSControlPanel | None = None
        if self._dss_enabled:
            self.dss_panel = DSSControlPanel(
                dss_config=dss_cfg,
                bridge_mode=self._bridge_mode,
                writable_symbols=self._bridge.list_writable_symbols(),
                parent=self,
            )
            self.main_splitter.addWidget(self.dss_panel)
            self.main_splitter.setStretchFactor(0, 20)
            self.main_splitter.setStretchFactor(1, 58)
            self.main_splitter.setStretchFactor(2, 22)
            if self.width() <= 1360:
                self.dss_panel.set_collapsed(True)
        else:
            self.main_splitter.setStretchFactor(0, 24)
            self.main_splitter.setStretchFactor(1, 76)

        self.outer_splitter = QSplitter(Qt.Orientation.Vertical, self)
        self.outer_splitter.setChildrenCollapsible(False)
        self.outer_splitter.addWidget(self.main_splitter)
        self.outer_splitter.addWidget(self.status_log_bar)
        self.outer_splitter.setStretchFactor(0, 88)
        self.outer_splitter.setStretchFactor(1, 12)

        self.setCentralWidget(self.outer_splitter)

    def _wire_signals(self) -> None:
        self.file_config_panel.files_import_requested.connect(self.load_step_files)
        self.file_config_panel.reimport_requested.connect(self._on_reimport_requested)
        self.file_config_panel.cancel_requested.connect(self._on_cancel_import)
        self.file_config_panel.validation_error.connect(self._on_file_validation_error)

        self.curve_list_panel.visibility_changed.connect(self._on_visibility_changed)
        self.curve_list_panel.display_name_changed.connect(self._on_display_name_changed)
        self.curve_list_panel.curve_selected.connect(self.waveform_canvas.set_selected_curve)
        self.curve_list_panel.notice_emitted.connect(self._on_curve_notice)

        self.waveform_canvas.export_requested.connect(self.export_plot_async)
        self.waveform_canvas.axis_config_changed.connect(self._on_axis_config_changed)
        self.waveform_canvas.status_message.connect(
            lambda msg: self.status_log_bar.set_task_status(msg)
        )

        if self.dss_panel is not None:
            self.dss_panel.connect_requested.connect(self.connect_bridge_async)
            self.dss_panel.disconnect_requested.connect(self.disconnect_bridge_async)
            self.dss_panel.read_symbol_requested.connect(self.read_symbol_async)
            self.dss_panel.write_symbol_requested.connect(self.write_symbol_async)
            self.dss_panel.collapse_toggled.connect(self._on_dss_collapse_toggled)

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
        if self.dss_panel is not None:
            QWidget.setTabOrder(self.metrics_table_panel.table, self.dss_panel.ccxml_edit)
            QWidget.setTabOrder(self.dss_panel.connect_btn, self.status_log_bar.log_view)
        else:
            QWidget.setTabOrder(self.metrics_table_panel.table, self.status_log_bar.log_view)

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
        self.file_config_panel.open_file_dialog()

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
        """Apply light or dark theme without altering loaded data or visibility."""

        self._theme = get_theme_palette(theme_name)
        qss = build_stylesheet(self._theme)
        self.setStyleSheet(qss)
        app = QApplication.instance()
        if isinstance(app, QApplication):
            app.setStyleSheet(qss)

        next_label = "深色主题" if self._theme.name == LIGHT_THEME_NAME else "浅色主题"
        self.theme_action.setText(f"切换至{next_label}")

        self.file_config_panel.apply_theme(self._theme)
        self.curve_list_panel.apply_theme(self._theme)
        self.waveform_canvas.apply_theme(self._theme)
        self.metrics_table_panel.apply_theme(
            self._theme,
            color_map=self.curve_list_panel.color_map(self._theme),
        )
        if self.dss_panel is not None:
            self.dss_panel.apply_theme(self._theme)
        self.status_log_bar.apply_theme(self._theme)

        if self._bundle is not None:
            self.waveform_canvas.update_display(
                visibility_map=self.curve_list_panel.visibility_map(),
                ref_visibility_map=self.curve_list_panel.ref_visibility_map(),
                display_names=self.curve_list_panel.display_names(),
                color_map=self.curve_list_panel.color_map(self._theme),
                line_style_map=self.curve_list_panel.line_style_map(),
            )
        self.theme_changed.emit(self._theme.name)

    def _on_file_validation_error(self, code: str, message: str) -> None:
        self.status_log_bar.set_task_status(
            f"✕ {get_error_ui_mapping(code).short_text}",
            error_code=code,
            error_detail=message,
        )
        self.status_log_bar.append_log("ERROR", "FileConfig", "校验失败", f"[{code}] {message}")

    def _on_reimport_requested(self, parse_config: StepParseConfig) -> None:
        files = self.file_config_panel.selected_files()
        if files:
            self.load_step_files(files, parse_config)

    def _on_cancel_import(self) -> None:
        self._import_generation += 1
        self.file_config_panel.set_loading(False)
        self.status_log_bar.set_task_status("已取消本次导入等待")
        self.status_log_bar.append_log("WARNING", "Import", "取消等待", "用户取消当前 UI 等待")

    def load_step_files(
        self,
        file_paths: list[str],
        parse_config: StepParseConfig | None = None,
    ) -> None:
        """Asynchronously parse and analyze step-response files."""

        if not file_paths:
            return
        self.file_config_panel.set_selected_files(file_paths)
        cfg = parse_config or self.file_config_panel.current_parse_config()
        self._import_generation += 1
        generation = self._import_generation

        self.file_config_panel.set_loading(True, f"正在解析 {len(file_paths)} 个文件…")
        self.status_log_bar.set_task_status(f"⏳ 正在解析 {len(file_paths)} 个文件…")
        self.status_log_bar.append_log(
            "INFO",
            "Import",
            "开始导入",
            f"files={len(file_paths)}, skip_header={cfg.skip_header}, "
            f"X={cfg.total_samples}, order={cfg.channel_order}",
        )

        def _task() -> StepAnalysisBundle:
            return analyze_step_files(
                file_paths,
                parse_config=cfg,
                metrics_config=self._metrics_config,
            )

        def _done(bundle: StepAnalysisBundle) -> None:
            if generation != self._import_generation:
                return
            self.file_config_panel.set_loading(False)
            self._apply_analysis_bundle(bundle)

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

    def _apply_analysis_bundle(self, bundle: StepAnalysisBundle) -> None:
        self._bundle = bundle
        self.file_config_panel.set_result_summary(bundle)
        self.curve_list_panel.set_bundle(bundle, preserve_overrides=True)

        vis = self.curve_list_panel.visibility_map()
        ref_vis = self.curve_list_panel.ref_visibility_map()
        names = self.curve_list_panel.display_names()
        colors = self.curve_list_panel.color_map(self._theme)
        styles = self.curve_list_panel.line_style_map()

        self.waveform_canvas.set_bundle(
            bundle=bundle,
            visibility_map=vis,
            ref_visibility_map=ref_vis,
            display_names=names,
            color_map=colors,
            line_style_map=styles,
        )
        self.metrics_table_panel.set_metrics(
            metrics=bundle.metrics,
            metrics_config=bundle.metrics_config,
            axis_config=self._axis_config,
            display_names=names,
            color_map=colors,
            line_style_map=styles,
        )
        self.export_action.setEnabled(self.curve_list_panel.has_visible_curves())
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
        )
        has_vis = self.curve_list_panel.has_visible_curves()
        self.export_action.setEnabled(has_vis)
        vis_fdk = sum(1 for val in visibility_map.values() if val)
        vis_ref = sum(1 for val in ref_visibility_map.values() if val)
        self.status_log_bar.append_log(
            "INFO",
            "CurveList",
            "切换显隐",
            f"可见 fdk={vis_fdk}, ref={vis_ref}",
        )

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
        """Export current visible curves asynchronously via frozen Agg exporter."""

        if self._bundle is None:
            return
        bundle = self._bundle
        vis_map = self.curve_list_panel.visibility_map()
        ref_vis_map = self.curve_list_panel.ref_visibility_map()
        names = self.curve_list_panel.display_names()
        # Publication export uses the frozen light-theme curve colors (white background).
        colors = self.curve_list_panel.color_map(LIGHT_PALETTE)

        target_name = Path(export_config.output_path).name
        self.waveform_canvas.set_exporting(True, target_name)
        self.export_action.setEnabled(False)
        self.status_log_bar.append_log(
            "INFO",
            "Export",
            "开始导出",
            f"path={export_config.output_path}, format={export_config.format}, "
            f"dpi={export_config.dpi}",
        )

        def _task() -> PlotExportResult:
            return export_step_plot(
                bundle=bundle,
                export_config=export_config,
                visibility_map=vis_map,
                ref_visibility_map=ref_vis_map,
                display_names=names,
                color_map=colors,
            )

        def _done(result: PlotExportResult) -> None:
            self.waveform_canvas.set_exporting(False)
            self.export_action.setEnabled(self.curve_list_panel.has_visible_curves())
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
            self.export_action.setEnabled(self.curve_list_panel.has_visible_curves())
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
        if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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
            if self.dss_panel is not None:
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

    def _on_dss_collapse_toggled(self, collapsed: bool) -> None:
        """Reclaim or restore horizontal splitter space when DSS panel toggles."""

        if self.dss_panel is None or self.main_splitter.count() < 3:
            return
        sizes = self.main_splitter.sizes()
        total = sum(sizes) or max(self.width(), 1280)
        left_w = sizes[0] if sizes[0] > 0 else max(240, int(total * 0.20))
        right_w = sizes[2] if sizes[2] > 0 else max(280, int(total * 0.22))
        if collapsed:
            if right_w >= 280:
                self._expanded_dss_width = right_w
            collapsed_w = 116
            center_w = max(560, total - left_w - collapsed_w)
            self.main_splitter.setSizes([left_w, center_w, collapsed_w])
        else:
            target_dss = max(280, self._expanded_dss_width)
            center_w = total - left_w - target_dss
            if center_w < 560:
                deficit = 560 - center_w
                left_w = max(240, left_w - deficit)
                center_w = max(560, total - left_w - target_dss)
            self.main_splitter.setSizes([left_w, center_w, target_dss])

    def _save_splitter_state(self) -> None:
        key_suffix = "dss_on" if self._dss_enabled else "dss_off"
        self._settings.setValue(f"splitters/outer/{key_suffix}", self.outer_splitter.sizes())
        if self.dss_panel is None or not self.dss_panel.is_collapsed():
            self._settings.setValue(f"splitters/main/{key_suffix}", self.main_splitter.sizes())
        self._settings.setValue("splitters/left", self.left_splitter.sizes())
        self._settings.setValue("splitters/center", self.center_splitter.sizes())

    def _restore_splitter_state(self) -> None:
        key_suffix = "dss_on" if self._dss_enabled else "dss_off"

        def _read_int_list(key: str) -> list[int]:
            raw = self._settings.value(key)
            if not isinstance(raw, list):
                return []
            result: list[int] = []
            for item in raw:
                try:
                    result.append(int(item))
                except (TypeError, ValueError):
                    return []
            return result

        outer = _clamp_sizes(
            _read_int_list(f"splitters/outer/{key_suffix}"),
            [520, 96],
            self.height(),
        )
        if outer:
            self.outer_splitter.setSizes(outer)
        else:
            self.outer_splitter.setSizes([int(self.height() * 0.88), int(self.height() * 0.12)])

        dss_collapsed = self.dss_panel is not None and self.dss_panel.is_collapsed()
        if self._dss_enabled:
            main_mins = [240, 560, 110] if dss_collapsed else [240, 560, 280]
        else:
            main_mins = [240, 560]
        main_sizes = _clamp_sizes(
            _read_int_list(f"splitters/main/{key_suffix}"),
            main_mins,
            self.width(),
        )
        if main_sizes:
            self.main_splitter.setSizes(main_sizes)
            if self._dss_enabled and len(main_sizes) == 3 and main_sizes[2] >= 280:
                self._expanded_dss_width = main_sizes[2]
        elif self._dss_enabled:
            self._expanded_dss_width = max(280, int(self.width() * 0.22))
            self.main_splitter.setSizes(
                [int(self.width() * 0.20), int(self.width() * 0.58), self._expanded_dss_width]
            )
        else:
            self.main_splitter.setSizes([int(self.width() * 0.24), int(self.width() * 0.76)])

        if dss_collapsed:
            self._on_dss_collapse_toggled(True)

        left = _clamp_sizes(_read_int_list("splitters/left"), [220, 220], self.height())
        if left:
            self.left_splitter.setSizes(left)
        else:
            self.left_splitter.setSizes([440, 560])

        center = _clamp_sizes(_read_int_list("splitters/center"), [300, 200], self.height())
        if center:
            self.center_splitter.setSizes(center)
        else:
            self.center_splitter.setSizes([650, 350])

    def closeEvent(self, event: QCloseEvent) -> None:
        self._closing = True
        self._save_splitter_state()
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
