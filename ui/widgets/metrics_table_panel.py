"""Step-response metrics table with frozen first column and numeric sorting."""

from __future__ import annotations

from collections.abc import Mapping, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QFont, QKeyEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from core.models import AxisConfig, StepMetricsConfig, StepMetricsResult
from ui.theme import (
    LIGHT_PALETTE,
    LineStyleName,
    ThemePalette,
    create_curve_swatch_icon,
    format_metric_value,
)

_SORT_ROLE = Qt.ItemDataRole.UserRole + 1
_SERIES_ID_ROLE = Qt.ItemDataRole.UserRole + 2

_COLUMN_SPECS: tuple[tuple[str, str, str], ...] = (
    ("曲线名", "display_name", ""),
    ("初始值", "initial_value", "y"),
    ("参考稳态值", "ref_final", "y"),
    ("稳态值", "steady_state_value", "y"),
    ("稳态误差", "steady_state_error", "y"),
    ("峰值", "peak_value", "y"),
    ("峰值时间", "peak_time", "x"),
    ("超调量", "overshoot_percent", "%"),
    ("上升时间", "rise_time", "x"),
    ("调节时间", "settling_time", "x"),
)


class _NumericSortProxy(QSortFilterProxyModel):
    """Sort numeric columns by raw float value while keeping None entries last."""

    def lessThan(self, source_left: QModelIndex, source_right: QModelIndex) -> bool:
        left_val = source_left.data(_SORT_ROLE)
        right_val = source_right.data(_SORT_ROLE)
        if left_val is None and right_val is None:
            return False
        if left_val is None:
            return self.sortOrder() == Qt.SortOrder.DescendingOrder
        if right_val is None:
            return self.sortOrder() == Qt.SortOrder.AscendingOrder
        if isinstance(left_val, (int, float)) and isinstance(right_val, (int, float)):
            return float(left_val) < float(right_val)
        return str(left_val).lower() < str(right_val).lower()


class _FrozenColumnTableView(QTableView):
    """QTableView keeping column 0 frozen during horizontal scrolling."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._frozen_view = QTableView(self)
        self._frozen_view.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._frozen_view.verticalHeader().hide()
        self._frozen_view.horizontalHeader().setSectionResizeMode(
            QHeaderView.ResizeMode.Fixed
        )
        self._frozen_view.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._frozen_view.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._frozen_view.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self._frozen_view.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self._frozen_view.setSortingEnabled(False)
        self._frozen_view.setAlternatingRowColors(True)

        self.viewport().stackUnder(self._frozen_view)
        self.horizontalHeader().sectionResized.connect(self._on_section_resized)
        self.verticalHeader().sectionResized.connect(self._on_row_resized)
        self.verticalScrollBar().valueChanged.connect(
            self._frozen_view.verticalScrollBar().setValue
        )
        self._frozen_view.verticalScrollBar().valueChanged.connect(
            self.verticalScrollBar().setValue
        )
        self._frozen_view.horizontalHeader().sectionClicked.connect(self._on_frozen_header_click)

    def setModel(self, model: QSortFilterProxyModel | None) -> None:
        super().setModel(model)
        self._frozen_view.setModel(model)
        if self.selectionModel() is not None:
            self._frozen_view.setSelectionModel(self.selectionModel())
        self._sync_frozen_columns()

    def _on_frozen_header_click(self, logical_index: int) -> None:
        if logical_index == 0:
            order = (
                Qt.SortOrder.DescendingOrder
                if self.horizontalHeader().sortIndicatorSection() == 0
                and self.horizontalHeader().sortIndicatorOrder() == Qt.SortOrder.AscendingOrder
                else Qt.SortOrder.AscendingOrder
            )
            self.sortByColumn(0, order)

    def _sync_frozen_columns(self) -> None:
        model = self.model()
        if model is None:
            return
        col_count = model.columnCount()
        for col in range(1, col_count):
            self._frozen_view.setColumnHidden(col, True)
        if col_count > 0:
            self._frozen_view.setColumnHidden(0, False)
            width = max(140, self.columnWidth(0))
            self.setColumnWidth(0, width)
            self._frozen_view.setColumnWidth(0, width)
        self._update_frozen_geometry()

    def _on_section_resized(self, logical_index: int, _old_size: int, new_size: int) -> None:
        if logical_index == 0:
            self._frozen_view.setColumnWidth(0, new_size)
            self._update_frozen_geometry()

    def _on_row_resized(self, logical_index: int, _old_size: int, new_size: int) -> None:
        self._frozen_view.setRowHeight(logical_index, new_size)

    def _update_frozen_geometry(self) -> None:
        self._frozen_view.setGeometry(
            self.verticalHeader().width() + self.frameWidth(),
            self.frameWidth(),
            self.columnWidth(0),
            self.viewport().height() + self.horizontalHeader().height(),
        )

    def resizeEvent(self, event: object) -> None:
        super().resizeEvent(event)  # type: ignore[arg-type]
        self._update_frozen_geometry()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key.Key_C and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.copy_selected_to_clipboard()
            event.accept()
            return
        super().keyPressEvent(event)

    def copy_selected_to_clipboard(self) -> None:
        model = self.model()
        selection = self.selectionModel()
        if model is None or selection is None:
            return
        indexes = selection.selectedIndexes()
        if not indexes:
            return
        rows: dict[int, dict[int, str]] = {}
        for idx in indexes:
            rows.setdefault(idx.row(), {})[idx.column()] = str(idx.data() or "")
        lines: list[str] = []
        for row_idx in sorted(rows):
            cols = rows[row_idx]
            lines.append("\t".join(cols[col_idx] for col_idx in sorted(cols)))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(lines))

    def refresh_frozen(self) -> None:
        self._sync_frozen_columns()


class MetricsTablePanel(QWidget):
    """Center-bottom panel displaying frozen v1.0 step-response metrics."""

    def __init__(
        self,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._theme = theme or LIGHT_PALETTE
        self._metrics_config = StepMetricsConfig()
        self._axis_config = AxisConfig()
        self._color_map: dict[str, str] = {}
        self._line_style_map: dict[str, LineStyleName] = {}
        self._metrics: list[StepMetricsResult] = []
        self._numeric_font = QFont("Consolas", 10)
        self._numeric_font.setStyleHint(QFont.StyleHint.Monospace)

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 12)
        layout.setSpacing(6)

        group = QGroupBox("阶跃响应指标对比表", self)
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(6)

        header_row = QHBoxLayout()
        header_row.setSpacing(8)
        header_row.addStretch(1)

        self.copy_btn = QPushButton("复制所选", group)
        self.copy_btn.setEnabled(False)
        self.copy_btn.clicked.connect(self._copy_selected)
        header_row.addWidget(self.copy_btn)

        self.reset_sort_btn = QPushButton("恢复原始顺序", group)
        self.reset_sort_btn.setEnabled(False)
        self.reset_sort_btn.clicked.connect(self.reset_sort_order)
        header_row.addWidget(self.reset_sort_btn)
        group_layout.addLayout(header_row)

        self.source_model = QStandardItemModel(self)
        self.proxy_model = _NumericSortProxy(self)
        self.proxy_model.setSourceModel(self.source_model)

        self.table = _FrozenColumnTableView(group)
        self.table.setModel(self.proxy_model)
        self.table.setSortingEnabled(True)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectItems)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.table.verticalHeader().setDefaultSectionSize(30)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setStretchLastSection(True)
        group_layout.addWidget(self.table, 1)

        layout.addWidget(group)
        self._configure_headers()
        self.setMinimumSize(560, 200)

    def _header_tooltips(self) -> list[str]:
        cfg = self._metrics_config
        low_pct = round(cfg.rise_low_ratio * 100.0, 1)
        high_pct = round(cfg.rise_high_ratio * 100.0, 1)
        band_pct = round(cfg.settling_band_ratio * 100.0, 2)
        steady_pct = round(cfg.steady_window_ratio * 100.0, 1)
        return [
            "display_name：曲线图例显示名（首列冻结）",
            "initial_value (y0)：响应初始值",
            "ref_final：参考信号末端稳态目标值",
            f"steady_state_value：末端 {steady_pct}% 样本均值（至少 1 点）",
            "steady_state_error = ref_final - steady_state_value（保留正负号）",
            "peak_value：阶跃方向上的极值峰值",
            "peak_time：达到峰值对应的横轴位置",
            "overshoot_percent：相对阶跃幅值 |ref_final - y0| 的超调百分比（幅值 ≤ 1e-12 时为 —）",
            f"rise_time：相对阶跃幅值 {low_pct}% → {high_pct}% 线性插值上升时间",
            f"settling_time：±{band_pct}% 稳态误差带最后一次离带后的横轴位置",
        ]

    def _configure_headers(self) -> None:
        labels: list[str] = []
        for title, _field, unit_kind in _COLUMN_SPECS:
            if unit_kind == "x" and self._axis_config.x_unit:
                labels.append(f"{title} ({self._axis_config.x_unit})")
            elif unit_kind == "y" and self._axis_config.y_unit:
                labels.append(f"{title} ({self._axis_config.y_unit})")
            elif unit_kind == "%":
                labels.append(f"{title} (%)")
            else:
                labels.append(title)
        self.source_model.setHorizontalHeaderLabels(labels)
        tooltips = self._header_tooltips()
        for col, tip in enumerate(tooltips):
            self.source_model.setHeaderData(
                col,
                Qt.Orientation.Horizontal,
                tip,
                Qt.ItemDataRole.ToolTipRole,
            )

    def _make_numeric_item(
        self,
        value: float | None,
        *,
        is_percent: bool = False,
        warnings: Sequence[str] = (),
    ) -> QStandardItem:
        text = format_metric_value(value, is_percent=is_percent)
        item = QStandardItem(text)
        item.setEditable(False)
        item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        item.setFont(self._numeric_font)
        item.setData(value, _SORT_ROLE)
        if value is None:
            tip = "不可计算/未提供"
            if warnings:
                tip += "\n" + "\n".join(warnings)
            item.setToolTip(tip)
        else:
            item.setToolTip(f"精确值：{value:.10g}")
        return item

    def set_metrics(
        self,
        metrics: Sequence[StepMetricsResult],
        metrics_config: StepMetricsConfig,
        axis_config: AxisConfig,
        display_names: Mapping[str, str],
        color_map: Mapping[str, str],
        line_style_map: Mapping[str, LineStyleName],
    ) -> None:
        self._metrics = list(metrics)
        self._metrics_config = metrics_config
        self._axis_config = axis_config
        self._color_map = dict(color_map)
        self._line_style_map = dict(line_style_map)

        self.source_model.clear()
        self._configure_headers()

        for metric in self._metrics:
            name = display_names.get(metric.series_id, metric.display_name)
            color_hex = self._color_map.get(metric.series_id, self._theme.action_primary)
            style_name = self._line_style_map.get(metric.series_id, "solid")

            name_item = QStandardItem(name)
            name_item.setEditable(False)
            name_item.setIcon(create_curve_swatch_icon(color_hex, style_name, is_ref=False))
            name_item.setData(name, _SORT_ROLE)
            name_item.setData(metric.series_id, _SERIES_ID_ROLE)
            name_item.setToolTip(
                f"{name} ({metric.series_id})"
                + (
                    "\n警告：\n" + "\n".join(metric.warnings)
                    if metric.warnings
                    else ""
                )
            )

            row = [
                name_item,
                self._make_numeric_item(metric.initial_value),
                self._make_numeric_item(metric.ref_final),
                self._make_numeric_item(metric.steady_state_value),
                self._make_numeric_item(metric.steady_state_error),
                self._make_numeric_item(metric.peak_value),
                self._make_numeric_item(metric.peak_time),
                self._make_numeric_item(
                    metric.overshoot_percent,
                    is_percent=True,
                    warnings=metric.warnings,
                ),
                self._make_numeric_item(metric.rise_time, warnings=metric.warnings),
                self._make_numeric_item(metric.settling_time, warnings=metric.warnings),
            ]
            self.source_model.appendRow(row)

        has_rows = bool(self._metrics)
        self.copy_btn.setEnabled(has_rows)
        self.reset_sort_btn.setEnabled(has_rows)
        self.table.resizeColumnsToContents()
        self.table.setColumnWidth(0, max(150, self.table.columnWidth(0)))
        self.table.refresh_frozen()

    def update_display_name(self, series_id: str, new_name: str) -> None:
        for row_idx in range(self.source_model.rowCount()):
            item = self.source_model.item(row_idx, 0)
            if item is not None and item.data(_SERIES_ID_ROLE) == series_id:
                item.setText(new_name)
                item.setData(new_name, _SORT_ROLE)
                break

    def update_axis_units(self, axis_config: AxisConfig) -> None:
        self._axis_config = axis_config
        self._configure_headers()
        self.table.refresh_frozen()

    def reset_sort_order(self) -> None:
        self.proxy_model.sort(-1)
        self.table.horizontalHeader().setSortIndicator(-1, Qt.SortOrder.AscendingOrder)

    def _copy_selected(self) -> None:
        self.table.copy_selected_to_clipboard()

    def apply_theme(
        self,
        theme: ThemePalette,
        color_map: Mapping[str, str] | None = None,
    ) -> None:
        self._theme = theme
        if color_map is not None:
            self._color_map = dict(color_map)
        for row_idx in range(self.source_model.rowCount()):
            item = self.source_model.item(row_idx, 0)
            if item is None:
                continue
            sid = item.data(_SERIES_ID_ROLE)
            if isinstance(sid, str):
                color_hex = self._color_map.get(sid, theme.action_primary)
                style_name = self._line_style_map.get(sid, "solid")
                item.setIcon(create_curve_swatch_icon(color_hex, style_name, is_ref=False))
        self.table.refresh_frozen()
