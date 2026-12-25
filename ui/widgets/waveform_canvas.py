"""Interactive pyqtgraph waveform canvas and headless Agg export dialogs."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, cast

import pyqtgraph as pg
from PySide6.QtCore import QEvent, QObject, Qt, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.models import AxisConfig, ExportFormat, PlotExportConfig, StepAnalysisBundle
from ui.theme import (
    LIGHT_PALETTE,
    QT_PEN_STYLE_MAP,
    LineStyleName,
    ThemePalette,
    format_axis_title,
    format_crosshair_value,
)


class ChartSettingsDialog(QDialog):
    """Dialog for editing chart title and X/Y axis labels and units."""

    def __init__(
        self,
        axis_config: AxisConfig,
        title: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("图表坐标与标题设置")
        self.setMinimumWidth(380)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.title_edit = QLineEdit(title, self)
        self.title_edit.setPlaceholderText("可选，留空不显示标题")
        form.addRow("图表标题：", self.title_edit)

        self.x_label_edit = QLineEdit(axis_config.x_label, self)
        form.addRow("X 轴标签：", self.x_label_edit)

        self.x_unit_edit = QLineEdit(axis_config.x_unit, self)
        self.x_unit_edit.setPlaceholderText("可选（为空不显示括号）")
        form.addRow("X 轴单位：", self.x_unit_edit)

        self.y_label_edit = QLineEdit(axis_config.y_label, self)
        form.addRow("Y 轴标签：", self.y_label_edit)

        self.y_unit_edit = QLineEdit(axis_config.y_unit, self)
        self.y_unit_edit.setPlaceholderText("可选（为空不显示括号）")
        form.addRow("Y 轴单位：", self.y_unit_edit)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def result_values(self) -> tuple[AxisConfig, str]:
        axis = AxisConfig(
            x_label=self.x_label_edit.text().strip() or "周期",
            x_unit=self.x_unit_edit.text().strip(),
            y_label=self.y_label_edit.text().strip() or "幅值",
            y_unit=self.y_unit_edit.text().strip(),
        )
        return axis, self.title_edit.text().strip()


class ExportPlotDialog(QDialog):
    """Custom PNG/SVG export dialog producing a frozen PlotExportConfig."""

    def __init__(
        self,
        initial_config: PlotExportConfig,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("导出高清图表（matplotlib Agg）")
        self.setMinimumWidth(460)

        layout = QVBoxLayout(self)
        form = QFormLayout()
        form.setSpacing(8)

        self.format_combo = QComboBox(self)
        self.format_combo.addItem("PNG 光栅图 (*.png)", "png")
        self.format_combo.addItem("SVG 矢量图 (*.svg)", "svg")
        idx = self.format_combo.findData(initial_config.format)
        if idx >= 0:
            self.format_combo.setCurrentIndex(idx)
        self.format_combo.currentIndexChanged.connect(self._on_format_changed)
        form.addRow("导出格式：", self.format_combo)

        path_row = QHBoxLayout()
        self.path_edit = QLineEdit(initial_config.output_path, self)
        self.path_edit.setPlaceholderText("请选择输出路径…")
        path_row.addWidget(self.path_edit, 1)
        browse_btn = QPushButton("浏览…", self)
        browse_btn.clicked.connect(self._on_browse)
        path_row.addWidget(browse_btn)
        form.addRow("输出路径：", path_row)

        self.title_edit = QLineEdit(initial_config.title or "", self)
        self.title_edit.setPlaceholderText("可选")
        form.addRow("图表标题：", self.title_edit)

        self.x_label_edit = QLineEdit(initial_config.axis.x_label, self)
        self.x_unit_edit = QLineEdit(initial_config.axis.x_unit, self)
        x_row = QHBoxLayout()
        x_row.addWidget(self.x_label_edit, 2)
        x_row.addWidget(QLabel("单位:", self))
        x_row.addWidget(self.x_unit_edit, 1)
        form.addRow("X 轴：", x_row)

        self.y_label_edit = QLineEdit(initial_config.axis.y_label, self)
        self.y_unit_edit = QLineEdit(initial_config.axis.y_unit, self)
        y_row = QHBoxLayout()
        y_row.addWidget(self.y_label_edit, 2)
        y_row.addWidget(QLabel("单位:", self))
        y_row.addWidget(self.y_unit_edit, 1)
        form.addRow("Y 轴：", y_row)

        size_row = QHBoxLayout()
        self.width_spin = QDoubleSpinBox(self)
        self.width_spin.setRange(2.0, 40.0)
        self.width_spin.setDecimals(1)
        self.width_spin.setValue(initial_config.width_in)
        self.height_spin = QDoubleSpinBox(self)
        self.height_spin.setRange(2.0, 40.0)
        self.height_spin.setDecimals(1)
        self.height_spin.setValue(initial_config.height_in)
        size_row.addWidget(QLabel("宽(in):", self))
        size_row.addWidget(self.width_spin)
        size_row.addWidget(QLabel("高(in):", self))
        size_row.addWidget(self.height_spin)
        form.addRow("图幅尺寸：", size_row)

        self.dpi_spin = QSpinBox(self)
        self.dpi_spin.setRange(72, 1200)
        self.dpi_spin.setSingleStep(50)
        self.dpi_spin.setValue(initial_config.dpi)
        form.addRow("DPI（PNG）：", self.dpi_spin)

        opts_row = QHBoxLayout()
        self.grid_check = QCheckBox("显示网格", self)
        self.grid_check.setChecked(initial_config.show_grid)
        self.legend_check = QCheckBox("显示图例", self)
        self.legend_check.setChecked(initial_config.show_legend)
        opts_row.addWidget(self.grid_check)
        opts_row.addWidget(self.legend_check)
        opts_row.addStretch(1)
        form.addRow("显示选项：", opts_row)

        bg_note = QLabel(
            "背景风格：v1.0 固定导出白底科研出版风格（深色导出计划于 v1.1 支持）",
            self,
        )
        bg_note.setProperty("role", "secondary")
        bg_note.setWordWrap(True)
        form.addRow("", bg_note)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("开始导出")
            ok_btn.setProperty("primary", True)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._on_format_changed()

    def _on_format_changed(self) -> None:
        fmt = str(self.format_combo.currentData())
        self.dpi_spin.setToolTip(
            "PNG 输出分辨率（默认 300 dpi）"
            if fmt == "png"
            else "SVG 为矢量格式，DPI 仅影响其中栅格内容"
        )
        current = self.path_edit.text().strip()
        if current:
            path = Path(current)
            if path.suffix.lower() in {".png", ".svg"}:
                self.path_edit.setText(str(path.with_suffix(f".{fmt}")))

    def _on_browse(self) -> None:
        fmt = str(self.format_combo.currentData())
        file_filter = "PNG 图像 (*.png)" if fmt == "png" else "SVG 矢量图 (*.svg)"
        selected, _ = QFileDialog.getSaveFileName(
            self,
            "选择图表导出路径",
            self.path_edit.text().strip() or f"optiscope_step.{fmt}",
            file_filter,
        )
        if selected:
            self.path_edit.setText(selected)

    def _on_accept(self) -> None:
        raw_path = self.path_edit.text().strip()
        if not raw_path:
            QMessageBox.warning(self, "缺少输出路径", "请先指定导出文件路径。")
            return
        fmt = str(self.format_combo.currentData())
        path = Path(raw_path)
        if path.suffix.lower() != f".{fmt}":
            path = path.with_suffix(f".{fmt}")
            self.path_edit.setText(str(path))
        if path.exists():
            answer = QMessageBox.question(
                self,
                "确认覆盖文件",
                f"文件已存在：\n{path}\n\n是否覆盖？",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
        self.accept()

    def build_config(self) -> PlotExportConfig:
        raw_fmt = str(self.format_combo.currentData())
        fmt: ExportFormat = cast(
            Literal["png", "svg"],
            raw_fmt if raw_fmt in ("png", "svg") else "png",
        )
        title_text = self.title_edit.text().strip() or None
        return PlotExportConfig(
            output_path=self.path_edit.text().strip(),
            format=fmt,
            dpi=int(self.dpi_spin.value()),
            width_in=float(self.width_spin.value()),
            height_in=float(self.height_spin.value()),
            title=title_text,
            axis=AxisConfig(
                x_label=self.x_label_edit.text().strip() or "周期",
                x_unit=self.x_unit_edit.text().strip(),
                y_label=self.y_label_edit.text().strip() or "幅值",
                y_unit=self.y_unit_edit.text().strip(),
            ),
            show_grid=self.grid_check.isChecked(),
            show_legend=self.legend_check.isChecked(),
        )


class WaveformCanvas(QWidget):
    """Center-top interactive waveform plot using pyqtgraph."""

    export_requested = Signal(object)
    axis_config_changed = Signal(object, str)
    status_message = Signal(str)

    def __init__(
        self,
        axis_config: AxisConfig | None = None,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._axis_config = axis_config or AxisConfig()
        self._title = ""
        self._theme = theme or LIGHT_PALETTE
        self._bundle: StepAnalysisBundle | None = None
        self._visibility_map: dict[str, bool] = {}
        self._ref_visibility_map: dict[str, bool] = {}
        self._display_names: dict[str, str] = {}
        self._color_map: dict[str, str] = {}
        self._line_style_map: dict[str, LineStyleName] = {}
        self._selected_id = ""
        self._has_visible_curves = False
        self._exporting = False
        self._space_panning = False
        self._crosshair_enabled = True
        self._last_export_config = PlotExportConfig(
            output_path="",
            format="png",
            dpi=300,
            width_in=10.0,
            height_in=6.0,
            axis=self._axis_config,
            show_grid=True,
            show_legend=True,
        )
        self._fdk_items: dict[str, pg.PlotDataItem] = {}
        self._ref_items: dict[str, pg.PlotDataItem] = {}

        self._build_ui()
        self.apply_theme(self._theme)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 12, 6, 6)
        layout.setSpacing(6)

        toolbar = QHBoxLayout()
        toolbar.setSpacing(6)

        self.zoom_btn = QToolButton(self)
        self.zoom_btn.setText("框选缩放")
        self.zoom_btn.setCheckable(True)
        self.zoom_btn.setChecked(True)
        self.zoom_btn.setToolTip("左键框选区域缩放（按住 Space+左键可临时平移）")
        self.zoom_btn.clicked.connect(lambda: self._set_interaction_mode("zoom"))
        toolbar.addWidget(self.zoom_btn)

        self.pan_btn = QToolButton(self)
        self.pan_btn.setText("平移")
        self.pan_btn.setCheckable(True)
        self.pan_btn.setToolTip("左键拖动平移视图，滚轮以指针为中心缩放")
        self.pan_btn.clicked.connect(lambda: self._set_interaction_mode("pan"))
        toolbar.addWidget(self.pan_btn)

        self.reset_btn = QToolButton(self)
        self.reset_btn.setText("重置视图")
        self.reset_btn.setToolTip("重置坐标范围（或在绘图区双击）")
        self.reset_btn.clicked.connect(self.reset_view)
        toolbar.addWidget(self.reset_btn)

        self.crosshair_btn = QToolButton(self)
        self.crosshair_btn.setText("十字光标")
        self.crosshair_btn.setCheckable(True)
        self.crosshair_btn.setChecked(True)
        self.crosshair_btn.setToolTip("显示/隐藏十字光标（按 Esc 快速隐藏）")
        self.crosshair_btn.toggled.connect(self._on_crosshair_toggled)
        toolbar.addWidget(self.crosshair_btn)

        self.grid_btn = QToolButton(self)
        self.grid_btn.setText("网格")
        self.grid_btn.setCheckable(True)
        self.grid_btn.setChecked(True)
        self.grid_btn.setToolTip("显示/隐藏主网格线")
        self.grid_btn.toggled.connect(self._on_grid_toggled)
        toolbar.addWidget(self.grid_btn)

        self.legend_btn = QToolButton(self)
        self.legend_btn.setText("图例")
        self.legend_btn.setCheckable(True)
        self.legend_btn.setChecked(True)
        self.legend_btn.setToolTip("显示/隐藏右上角可拖动图例")
        self.legend_btn.toggled.connect(self._on_legend_toggled)
        toolbar.addWidget(self.legend_btn)

        self.settings_btn = QToolButton(self)
        self.settings_btn.setText("图表设置")
        self.settings_btn.setToolTip("编辑标题及 X/Y 轴标签与单位")
        self.settings_btn.clicked.connect(self._open_chart_settings)
        toolbar.addWidget(self.settings_btn)

        toolbar.addStretch(1)

        self.coord_label = QLabel("光标：—", self)
        self.coord_label.setProperty("role", "secondary")
        self.coord_label.setMinimumWidth(160)
        self.coord_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        toolbar.addWidget(self.coord_label)

        self.quick_export_btn = QToolButton(self)
        self.quick_export_btn.setText("快速导出")
        self.quick_export_btn.setEnabled(False)
        self.quick_export_btn.setToolTip("需至少显示一条曲线后可导出")
        self.quick_export_btn.clicked.connect(self.trigger_quick_export)
        toolbar.addWidget(self.quick_export_btn)

        self.custom_export_btn = QToolButton(self)
        self.custom_export_btn.setText("导出…")
        self.custom_export_btn.setEnabled(False)
        self.custom_export_btn.setToolTip("打开自定义 PNG/SVG 导出对话框")
        self.custom_export_btn.clicked.connect(self.open_export_dialog)
        toolbar.addWidget(self.custom_export_btn)

        layout.addLayout(toolbar)

        self.stack = QStackedWidget(self)
        layout.addWidget(self.stack, 1)

        empty_frame = QFrame(self)
        empty_frame.setProperty("workspaceBox", True)
        empty_layout = QVBoxLayout(empty_frame)
        self.empty_label = QLabel("拖入 .dat / .txt 或点击左上角“选择文件”导入数据", empty_frame)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_label.setProperty("role", "panelTitle")
        self.empty_sub_label = QLabel(
            "支持批量阶跃响应对比、缩放/平移/十字光标与高清 PNG/SVG 导出",
            empty_frame,
        )
        self.empty_sub_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.empty_sub_label.setProperty("role", "secondary")
        empty_layout.addStretch(1)
        empty_layout.addWidget(self.empty_label)
        empty_layout.addWidget(self.empty_sub_label)
        empty_layout.addStretch(1)
        self.stack.addWidget(empty_frame)

        plot_frame = QFrame(self)
        plot_frame.setProperty("workspaceBox", True)
        plot_layout = QVBoxLayout(plot_frame)
        plot_layout.setContentsMargins(2, 2, 2, 2)

        self.plot_widget = pg.PlotWidget(parent=plot_frame)
        self.plot_widget.setAntialiasing(True)
        self.plot_widget.setMenuEnabled(True)
        self.plot_widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.plot_widget.installEventFilter(self)
        self.plot_widget.viewport().installEventFilter(self)

        self.plot_item = self.plot_widget.getPlotItem()
        self.view_box = self.plot_item.getViewBox()
        self.view_box.setMouseMode(pg.ViewBox.RectMode)
        self.legend = self.plot_item.addLegend(offset=(-16, 16))
        self.legend.setVisible(True)

        self.vline = pg.InfiniteLine(angle=90, movable=False)
        self.hline = pg.InfiniteLine(angle=0, movable=False)
        self.vline.setVisible(False)
        self.hline.setVisible(False)
        self.plot_item.addItem(self.vline, ignoreBounds=True)
        self.plot_item.addItem(self.hline, ignoreBounds=True)

        self.plot_widget.scene().sigMouseMoved.connect(self._on_mouse_moved)

        plot_layout.addWidget(self.plot_widget)
        self.stack.addWidget(plot_frame)
        self.stack.setCurrentIndex(0)

        self._update_axis_labels()
        self.setMinimumSize(560, 300)

    def eventFilter(self, watched: QObject, event: QEvent) -> bool:
        if watched in (self.plot_widget, self.plot_widget.viewport()):
            event_type = event.type()
            if event_type == QEvent.Type.MouseButtonDblClick:
                mouse_event = cast(QMouseEvent, event)
                if mouse_event.button() == Qt.MouseButton.LeftButton:
                    self.reset_view()
                    return True
            elif event_type == QEvent.Type.Leave:
                self.vline.setVisible(False)
                self.hline.setVisible(False)
                self.coord_label.setToolTip("鼠标已离开绘图区，保留最后一次坐标")
            elif event_type == QEvent.Type.KeyPress:
                key_event = cast(QKeyEvent, event)
                if key_event.key() == Qt.Key.Key_Escape:
                    self.crosshair_btn.setChecked(False)
                    return True
                if key_event.key() == Qt.Key.Key_Space and not key_event.isAutoRepeat():
                    self._space_panning = True
                    self.view_box.setMouseMode(pg.ViewBox.PanMode)
                    return True
            elif event_type == QEvent.Type.KeyRelease:
                key_event = cast(QKeyEvent, event)
                if (
                    key_event.key() == Qt.Key.Key_Space
                    and not key_event.isAutoRepeat()
                    and self._space_panning
                ):
                    self._space_panning = False
                    mode = pg.ViewBox.RectMode if self.zoom_btn.isChecked() else pg.ViewBox.PanMode
                    self.view_box.setMouseMode(mode)
                    return True
        return super().eventFilter(watched, event)

    def _set_interaction_mode(self, mode: str) -> None:
        if mode == "zoom":
            self.zoom_btn.setChecked(True)
            self.pan_btn.setChecked(False)
            self.view_box.setMouseMode(pg.ViewBox.RectMode)
        else:
            self.zoom_btn.setChecked(False)
            self.pan_btn.setChecked(True)
            self.view_box.setMouseMode(pg.ViewBox.PanMode)

    def _on_crosshair_toggled(self, checked: bool) -> None:
        self._crosshair_enabled = checked
        if not checked:
            self.vline.setVisible(False)
            self.hline.setVisible(False)
            self.coord_label.setText("光标：已隐藏")

    def _on_grid_toggled(self, checked: bool) -> None:
        self.plot_item.showGrid(
            x=checked,
            y=checked,
            alpha=self._theme.grid_alpha if checked else 0.0,
        )

    def _on_legend_toggled(self, checked: bool) -> None:
        self.legend.setVisible(checked)

    def _on_mouse_moved(self, scene_pos: Any) -> None:
        if not self._crosshair_enabled or self.stack.currentIndex() != 1:
            return
        if self.plot_item.sceneBoundingRect().contains(scene_pos):
            point = self.view_box.mapSceneToView(scene_pos)
            self.vline.setPos(point.x())
            self.hline.setPos(point.y())
            self.vline.setVisible(True)
            self.hline.setVisible(True)
            x_txt = format_crosshair_value(float(point.x()))
            y_txt = format_crosshair_value(float(point.y()))
            self.coord_label.setText(f"X: {x_txt} | Y: {y_txt}")
        else:
            self.vline.setVisible(False)
            self.hline.setVisible(False)

    def _open_chart_settings(self) -> None:
        dialog = ChartSettingsDialog(self._axis_config, self._title, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            axis_cfg, title = dialog.result_values()
            self._axis_config = axis_cfg
            self._title = title
            self._update_axis_labels()
            self.axis_config_changed.emit(self._axis_config, self._title)

    def _update_axis_labels(self) -> None:
        color = self._theme.text_secondary
        self.plot_item.setLabel(
            "bottom",
            format_axis_title(self._axis_config.x_label, self._axis_config.x_unit),
            color=color,
        )
        self.plot_item.setLabel(
            "left",
            format_axis_title(self._axis_config.y_label, self._axis_config.y_unit),
            color=color,
        )
        self.plot_item.setTitle(self._title, color=self._theme.title_strong)

    def _update_export_buttons(self) -> None:
        can_export = (
            self._bundle is not None
            and self._has_visible_curves
            and not self._exporting
        )
        self.quick_export_btn.setEnabled(can_export)
        self.custom_export_btn.setEnabled(can_export)
        if self._exporting:
            tip = "正在导出图表…"
        elif self._bundle is None:
            tip = "请先导入数据文件"
        elif not self._has_visible_curves:
            tip = "请至少勾选一条参考曲线或响应曲线后再导出"
        else:
            tip = "调用 matplotlib Agg 无头导出高清 PNG/SVG"
        self.quick_export_btn.setToolTip(tip)
        self.custom_export_btn.setToolTip(tip)

    def set_bundle(
        self,
        bundle: StepAnalysisBundle | None,
        visibility_map: Mapping[str, bool],
        ref_visibility_map: Mapping[str, bool],
        display_names: Mapping[str, str],
        color_map: Mapping[str, str],
        line_style_map: Mapping[str, LineStyleName],
    ) -> None:
        """Render or refresh curves according to visibility, names, and theme styles."""

        self._bundle = bundle
        self._visibility_map = dict(visibility_map)
        self._ref_visibility_map = dict(ref_visibility_map)
        self._display_names = dict(display_names)
        self._color_map = dict(color_map)
        self._line_style_map = dict(line_style_map)
        self._redraw_curves(auto_range=True)

    def update_display(
        self,
        visibility_map: Mapping[str, bool],
        ref_visibility_map: Mapping[str, bool],
        display_names: Mapping[str, str],
        color_map: Mapping[str, str],
        line_style_map: Mapping[str, LineStyleName],
    ) -> None:
        """Update curves without resetting the user's current zoom/pan view."""

        self._visibility_map = dict(visibility_map)
        self._ref_visibility_map = dict(ref_visibility_map)
        self._display_names = dict(display_names)
        self._color_map = dict(color_map)
        self._line_style_map = dict(line_style_map)
        self._redraw_curves(auto_range=False)

    def _redraw_curves(self, *, auto_range: bool) -> None:
        for item in list(self._fdk_items.values()) + list(self._ref_items.values()):
            self.plot_item.removeItem(item)
        self._fdk_items.clear()
        self._ref_items.clear()
        self.legend.clear()

        if self._bundle is None or (
            not self._bundle.series and not self._bundle.merged_refs
        ):
            self._has_visible_curves = False
            self.empty_label.setText("拖入 .dat / .txt 或点击左上角“选择文件”导入数据")
            self.empty_sub_label.setText(
                "支持批量阶跃响应对比、缩放/平移/十字光标与高清 PNG/SVG 导出"
            )
            self.stack.setCurrentIndex(0)
            self._update_export_buttons()
            return

        visible_count = 0
        for group in self._bundle.merged_refs:
            if not self._ref_visibility_map.get(group.ref_group_id, True):
                continue
            ref_color = self._color_map.get(group.ref_group_id, self._theme.ref_color)
            pen = QPen(QColor(ref_color))
            pen.setWidthF(2.0)
            pen.setStyle(Qt.PenStyle.DashLine)
            pen.setCosmetic(True)
            curve = self.plot_item.plot(
                group.x_axis,
                group.values,
                pen=pen,
                name=f"◆ {group.label}",
            )
            self._ref_items[group.ref_group_id] = curve
            visible_count += 1

        for series in self._bundle.series:
            if not self._visibility_map.get(series.series_id, True):
                continue
            color_hex = self._color_map.get(series.series_id, self._theme.action_primary)
            style_name = self._line_style_map.get(series.series_id, "solid")
            width = 2.4 if series.series_id == self._selected_id else 1.6
            pen = QPen(QColor(color_hex))
            pen.setWidthF(width)
            pen.setStyle(QT_PEN_STYLE_MAP[style_name])
            pen.setCosmetic(True)
            label = self._display_names.get(series.series_id, series.default_name)
            curve = self.plot_item.plot(
                series.x_axis,
                series.fdk,
                pen=pen,
                name=label,
            )
            self._fdk_items[series.series_id] = curve
            visible_count += 1

        self._has_visible_curves = visible_count > 0
        if not self._has_visible_curves:
            self.empty_label.setText("至少选择一条曲线")
            self.empty_sub_label.setText("请在左侧曲线列表勾选至少一条 ref 或 fdk 曲线")
            self.stack.setCurrentIndex(0)
        else:
            self.stack.setCurrentIndex(1)
            if auto_range:
                self.reset_view()
        self._update_export_buttons()

    def set_selected_curve(self, curve_id: str) -> None:
        """Temporarily thicken selected fdk curve from 1.6px to 2.4px."""

        if self._selected_id == curve_id:
            return
        self._selected_id = curve_id
        for series_id, item in self._fdk_items.items():
            color_hex = self._color_map.get(series_id, self._theme.action_primary)
            style_name = self._line_style_map.get(series_id, "solid")
            pen = QPen(QColor(color_hex))
            pen.setWidthF(2.4 if series_id == self._selected_id else 1.6)
            pen.setStyle(QT_PEN_STYLE_MAP[style_name])
            pen.setCosmetic(True)
            item.setPen(pen)

    def reset_view(self) -> None:
        self.plot_item.autoRange()

    def open_export_dialog(self) -> None:
        if not self._has_visible_curves or self._bundle is None:
            return
        seed = PlotExportConfig(
            output_path=self._last_export_config.output_path,
            format=self._last_export_config.format,
            dpi=self._last_export_config.dpi,
            width_in=self._last_export_config.width_in,
            height_in=self._last_export_config.height_in,
            title=self._title or self._last_export_config.title,
            axis=self._axis_config,
            show_grid=self.grid_btn.isChecked(),
            show_legend=self.legend_btn.isChecked(),
        )
        dialog = ExportPlotDialog(seed, self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            export_cfg = dialog.build_config()
            self._last_export_config = export_cfg
            self.export_requested.emit(export_cfg)

    def trigger_quick_export(self) -> None:
        if not self._has_visible_curves or self._bundle is None:
            return
        if not self._last_export_config.output_path:
            self.open_export_dialog()
            return
        cfg = PlotExportConfig(
            output_path=self._last_export_config.output_path,
            format=self._last_export_config.format,
            dpi=self._last_export_config.dpi,
            width_in=self._last_export_config.width_in,
            height_in=self._last_export_config.height_in,
            title=self._title or self._last_export_config.title,
            axis=self._axis_config,
            show_grid=self.grid_btn.isChecked(),
            show_legend=self.legend_btn.isChecked(),
        )
        self._last_export_config = cfg
        self.export_requested.emit(cfg)

    def set_exporting(self, exporting: bool, target_name: str = "") -> None:
        self._exporting = exporting
        self._update_export_buttons()
        if exporting and target_name:
            self.quick_export_btn.setText("⏳ 导出中…")
            self.status_message.emit(f"正在导出：{target_name}")
        else:
            self.quick_export_btn.setText("快速导出")

    def current_axis_config(self) -> AxisConfig:
        return self._axis_config

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.plot_widget.setBackground(theme.workspace)
        axis_pen = pg.mkPen(color=theme.border, width=1)
        text_pen = pg.mkPen(color=theme.text_secondary)
        for name in ("bottom", "left"):
            axis = self.plot_item.getAxis(name)
            axis.setPen(axis_pen)
            axis.setTextPen(text_pen)
        cross_pen = pg.mkPen(
            color=theme.action_primary,
            width=1,
            style=Qt.PenStyle.DashLine,
        )
        self.vline.setPen(cross_pen)
        self.hline.setPen(cross_pen)
        self.legend.setBrush(pg.mkBrush(theme.panel))
        self.legend.setPen(pg.mkPen(theme.border))
        self.legend.setLabelTextColor(theme.text_primary)
        self.plot_item.showGrid(
            x=self.grid_btn.isChecked(),
            y=self.grid_btn.isChecked(),
            alpha=theme.grid_alpha if self.grid_btn.isChecked() else 0.0,
        )
        self._update_axis_labels()
