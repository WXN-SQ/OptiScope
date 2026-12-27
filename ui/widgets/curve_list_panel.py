"""Curve visibility, deletion, global/per-curve style editing, and inline rename panel."""

from __future__ import annotations

import math
from collections.abc import Mapping
from typing import Literal, cast

from PySide6.QtCore import QItemSelection, QModelIndex, QPoint, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QKeyEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton,
    QToolButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from core.models import StepAnalysisBundle
from ui.icons import render_svg_icon
from ui.theme import (
    DEFAULT_FDK_LINE_WIDTH,
    DEFAULT_REF_LINE_WIDTH,
    LIGHT_PALETTE,
    LINE_STYLE_LABELS,
    VALID_LINE_STYLES,
    LineStyleName,
    ThemePalette,
    create_curve_swatch_icon,
    get_curve_style,
)

_ROLE_KIND = Qt.ItemDataRole.UserRole + 1
_ROLE_ID = Qt.ItemDataRole.UserRole + 2
_ROLE_CHANNEL_INDEX = Qt.ItemDataRole.UserRole + 3
_ROLE_PREV_NAME = Qt.ItemDataRole.UserRole + 4
_ROLE_FILE_PATH = Qt.ItemDataRole.UserRole + 5
_ROLE_PATH_KEY = Qt.ItemDataRole.UserRole + 6

_COL_NAME = 0
_COL_STYLE = 1
_COL_DELETE = 2

GlobalStyleScope = Literal["all_fdk", "all_ref", "selected"]
ColorAction = Literal["keep", "uniform", "reset"]


class CurveStyleDialog(QDialog):
    """Per-curve style dialog for editing color, line width, and line style."""

    def __init__(
        self,
        *,
        curve_label: str,
        initial_color: str,
        initial_width: float,
        initial_style: LineStyleName,
        default_color: str,
        default_width: float,
        default_style: LineStyleName,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"编辑曲线样式 — {curve_label}")
        self.setMinimumWidth(340)

        self._color = initial_color
        self._default_color = default_color
        self._default_width = default_width
        self._default_style = default_style
        self._reset_requested = False

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(6)

        color_row = QHBoxLayout()
        self.color_preview = QLabel(self._color, self)
        self.color_preview.setMinimumWidth(90)
        self.color_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._refresh_color_preview()
        color_row.addWidget(self.color_preview)

        pick_btn = QPushButton("选择颜色…", self)
        pick_btn.clicked.connect(self._pick_color)
        color_row.addWidget(pick_btn)
        form.addRow("颜色：", color_row)

        self.width_spin = QDoubleSpinBox(self)
        self.width_spin.setRange(0.2, 12.0)
        self.width_spin.setDecimals(1)
        self.width_spin.setSingleStep(0.2)
        self.width_spin.setSuffix(" px")
        self.width_spin.setValue(initial_width)
        self.width_spin.valueChanged.connect(self._validate_width)
        form.addRow("线宽：", self.width_spin)

        self.width_error = QLabel("", self)
        self.width_error.setProperty("role", "dangerBanner")
        self.width_error.setVisible(False)
        form.addRow("", self.width_error)

        self.style_combo = QComboBox(self)
        for style_key in VALID_LINE_STYLES:
            self.style_combo.addItem(LINE_STYLE_LABELS[style_key], style_key)
        idx = self.style_combo.findData(initial_style)
        if idx >= 0:
            self.style_combo.setCurrentIndex(idx)
        form.addRow("线型：", self.style_combo)

        layout.addLayout(form)

        footer = QHBoxLayout()
        reset_btn = QPushButton("恢复默认", self)
        reset_btn.clicked.connect(self._on_reset_defaults)
        footer.addWidget(reset_btn)
        footer.addStretch(1)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        self._ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if self._ok_btn is not None:
            self._ok_btn.setText("应用")
            self._ok_btn.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        footer.addWidget(buttons)
        layout.addLayout(footer)

    def _refresh_color_preview(self) -> None:
        self.color_preview.setText(self._color)
        self.color_preview.setStyleSheet(
            f"background-color: {self._color}; color: #FFFFFF; "
            "border-radius: 4px; padding: 2px 6px; font-weight: 600;"
        )

    def _pick_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._color), self, "选择曲线颜色")
        if chosen.isValid():
            self._color = chosen.name()
            self._reset_requested = False
            self._refresh_color_preview()

    def _validate_width(self, value: float) -> None:
        valid = math.isfinite(value) and value > 0.0
        self.width_error.setVisible(not valid)
        if not valid:
            self.width_error.setText("线宽必须为有限正数")
        if self._ok_btn is not None:
            self._ok_btn.setEnabled(valid)

    def _on_reset_defaults(self) -> None:
        self._color = self._default_color
        self._refresh_color_preview()
        self.width_spin.setValue(self._default_width)
        idx = self.style_combo.findData(self._default_style)
        if idx >= 0:
            self.style_combo.setCurrentIndex(idx)
        self._reset_requested = True

    @property
    def reset_requested(self) -> bool:
        return self._reset_requested

    def result_values(self) -> tuple[str, float, LineStyleName]:
        raw_style = str(self.style_combo.currentData())
        style: LineStyleName = cast(
            LineStyleName,
            raw_style if raw_style in VALID_LINE_STYLES else "solid",
        )
        return self._color, float(self.width_spin.value()), style


class GlobalStyleDialog(QDialog):
    """Batch style editor for all fdk, all ref, or selected curves."""

    def __init__(
        self,
        *,
        has_selection: bool,
        initial_width: float = DEFAULT_FDK_LINE_WIDTH,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("全局曲线样式调节")
        self.setMinimumWidth(360)
        self._uniform_color = "#0057B8"

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        form = QFormLayout()
        form.setSpacing(6)

        self.scope_combo = QComboBox(self)
        self.scope_combo.addItem("全部响应曲线 (fdk)", "all_fdk")
        self.scope_combo.addItem("全部参考曲线 (ref)", "all_ref")
        if has_selection:
            self.scope_combo.addItem("当前选中曲线", "selected")
        form.addRow("作用范围：", self.scope_combo)

        width_row = QHBoxLayout()
        self.apply_width_check = QCheckBox("修改线宽", self)
        self.apply_width_check.setChecked(True)
        self.width_spin = QDoubleSpinBox(self)
        self.width_spin.setRange(0.2, 12.0)
        self.width_spin.setDecimals(1)
        self.width_spin.setSingleStep(0.2)
        self.width_spin.setSuffix(" px")
        self.width_spin.setValue(initial_width)
        self.apply_width_check.toggled.connect(self.width_spin.setEnabled)
        width_row.addWidget(self.apply_width_check)
        width_row.addWidget(self.width_spin, 1)
        form.addRow("线宽：", width_row)

        self.style_combo = QComboBox(self)
        self.style_combo.addItem("保持原线型", "")
        for style_key in VALID_LINE_STYLES:
            self.style_combo.addItem(LINE_STYLE_LABELS[style_key], style_key)
        form.addRow("线型：", self.style_combo)

        color_row = QHBoxLayout()
        self.color_action_combo = QComboBox(self)
        self.color_action_combo.addItem("保留各自颜色", "keep")
        self.color_action_combo.addItem("设为同一颜色", "uniform")
        self.color_action_combo.addItem("重置默认配色", "reset")
        self.color_action_combo.currentIndexChanged.connect(self._on_color_action_changed)
        color_row.addWidget(self.color_action_combo, 1)

        self.color_btn = QPushButton(self._uniform_color, self)
        self.color_btn.setEnabled(False)
        self.color_btn.clicked.connect(self._pick_uniform_color)
        color_row.addWidget(self.color_btn)
        form.addRow("颜色操作：", color_row)

        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        ok_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if ok_btn is not None:
            ok_btn.setText("应用到目标曲线")
            ok_btn.setProperty("primary", True)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_color_action_changed(self) -> None:
        self.color_btn.setEnabled(str(self.color_action_combo.currentData()) == "uniform")

    def _pick_uniform_color(self) -> None:
        chosen = QColorDialog.getColor(QColor(self._uniform_color), self, "选择统一曲线颜色")
        if chosen.isValid():
            self._uniform_color = chosen.name()
            self.color_btn.setText(self._uniform_color)

    def result_values(
        self,
    ) -> tuple[GlobalStyleScope, float | None, LineStyleName | None, ColorAction, str | None]:
        raw_scope = str(self.scope_combo.currentData())
        scope: GlobalStyleScope = cast(
            GlobalStyleScope,
            raw_scope if raw_scope in ("all_fdk", "all_ref", "selected") else "all_fdk",
        )
        width = float(self.width_spin.value()) if self.apply_width_check.isChecked() else None
        raw_style = str(self.style_combo.currentData())
        style: LineStyleName | None = (
            cast(LineStyleName, raw_style) if raw_style in VALID_LINE_STYLES else None
        )
        raw_color_action = str(self.color_action_combo.currentData())
        color_action: ColorAction = cast(
            ColorAction,
            raw_color_action if raw_color_action in ("keep", "uniform", "reset") else "keep",
        )
        color = self._uniform_color if color_action == "uniform" else None
        return scope, width, style, color_action, color


class _CurveTreeView(QTreeView):
    """TreeView supporting Space check toggle, Delete removal, and F2 inline rename."""

    delete_pressed = Signal()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        index = self.currentIndex()
        if event.key() == Qt.Key.Key_Space and index.isValid():
            model = self.model()
            if isinstance(model, QStandardItemModel):
                col0_idx = index.sibling(index.row(), _COL_NAME)
                item = model.itemFromIndex(col0_idx)
                if item is not None and item.isCheckable():
                    new_state = (
                        Qt.CheckState.Unchecked
                        if item.checkState() == Qt.CheckState.Checked
                        else Qt.CheckState.Checked
                    )
                    item.setCheckState(new_state)
                    event.accept()
                    return
        elif event.key() in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            self.delete_pressed.emit()
            event.accept()
            return
        super().keyPressEvent(event)


class CurveListPanel(QWidget):
    """Dock content panel managing ref groups, fdk curves, deletion, and styles."""

    visibility_changed = Signal(dict, dict)
    display_name_changed = Signal(str, str)
    curve_selected = Signal(str)
    notice_emitted = Signal(str, str)
    style_changed = Signal()
    delete_curves_requested = Signal(list)
    undo_delete_requested = Signal()

    def __init__(
        self,
        max_recommended_curves: int = 12,
        theme: ThemePalette | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._max_recommended = max(1, int(max_recommended_curves))
        self._theme = theme or LIGHT_PALETTE
        self._bundle: StepAnalysisBundle | None = None
        self._display_names: dict[str, str] = {}
        self._custom_names_by_series: dict[str, str] = {}
        self._custom_visibility_by_series: dict[str, bool] = {}
        self._custom_color_index_by_series: dict[str, int] = {}
        self._custom_names_by_path: dict[tuple[str, int], str] = {}
        self._custom_visibility_by_path: dict[tuple[str, int], bool] = {}
        self._custom_color_index_by_path: dict[tuple[str, int], int] = {}
        self._series_path_keys: dict[str, tuple[str, int]] = {}
        self._series_index_map: dict[str, int] = {}
        self._visibility_map: dict[str, bool] = {}
        self._ref_visibility_map: dict[str, bool] = {}

        # Style override state (survives incremental append/delete by curve_id)
        self._custom_colors: dict[str, str] = {}
        self._custom_line_styles: dict[str, LineStyleName] = {}
        self._custom_line_widths: dict[str, float] = {}
        self._global_fdk_width: float = DEFAULT_FDK_LINE_WIDTH
        self._global_ref_width: float = DEFAULT_REF_LINE_WIDTH
        self._updating_model = False

        self._undo_timer = QTimer(self)
        self._undo_timer.setSingleShot(True)
        self._undo_timer.timeout.connect(self.hide_undo_banner)

        self._build_ui()
        self.apply_theme(self._theme)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(6)

        action_row = QHBoxLayout()
        action_row.setSpacing(4)

        self.select_all_btn = QToolButton(self)
        self.select_all_btn.setText("前12条")
        self.select_all_btn.setEnabled(False)
        self.select_all_btn.setToolTip("显示全部参考曲线与前 12 条响应曲线")
        self.select_all_btn.clicked.connect(self._on_select_recommended)
        action_row.addWidget(self.select_all_btn)

        self.clear_vis_btn = QToolButton(self)
        self.clear_vis_btn.setText("全隐藏")
        self.clear_vis_btn.setEnabled(False)
        self.clear_vis_btn.setToolTip("隐藏全部参考与响应曲线")
        self.clear_vis_btn.clicked.connect(self._on_hide_all)
        action_row.addWidget(self.clear_vis_btn)

        self.style_btn = QToolButton(self)
        self.style_btn.setEnabled(False)
        self.style_btn.setIconSize(QSize(14, 14))
        self.style_btn.setToolTip("全局曲线样式调节（线宽 / 线型 / 配色）")
        self.style_btn.setAccessibleName("全局曲线样式")
        self.style_btn.clicked.connect(self.open_global_style_dialog)
        action_row.addWidget(self.style_btn)

        self.delete_btn = QToolButton(self)
        self.delete_btn.setEnabled(False)
        self.delete_btn.setIconSize(QSize(14, 14))
        self.delete_btn.setToolTip("删除所选响应曲线（Delete）")
        self.delete_btn.setAccessibleName("删除所选曲线")
        self.delete_btn.clicked.connect(self._request_delete_selected)
        action_row.addWidget(self.delete_btn)

        action_row.addStretch(1)

        self.undo_btn = QToolButton(self)
        self.undo_btn.setText("撤销删除")
        self.undo_btn.setVisible(False)
        self.undo_btn.setToolTip("恢复刚删除的响应曲线")
        self.undo_btn.clicked.connect(self._on_undo_clicked)
        action_row.addWidget(self.undo_btn)

        layout.addLayout(action_row)

        self.limit_banner = QLabel("", self)
        self.limit_banner.setProperty("role", "warningBanner")
        self.limit_banner.setWordWrap(True)
        self.limit_banner.setVisible(False)
        layout.addWidget(self.limit_banner)

        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(["曲线名称", "样式", ""])
        self.model.itemChanged.connect(self._on_item_changed)

        self.tree = _CurveTreeView(self)
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.tree.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.tree.setEditTriggers(
            QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._on_context_menu)
        self.tree.clicked.connect(self._on_tree_clicked)
        self.tree.doubleClicked.connect(self._on_tree_double_clicked)
        self.tree.delete_pressed.connect(self._request_delete_selected)
        self.tree.selectionModel().selectionChanged.connect(self._on_selection_changed)
        layout.addWidget(self.tree, 1)

        self.rename_error_label = QLabel("", self)
        self.rename_error_label.setProperty("role", "dangerBanner")
        self.rename_error_label.setWordWrap(True)
        self.rename_error_label.setVisible(False)
        layout.addWidget(self.rename_error_label)

        hint = QLabel("Space 显隐 · F2 重命名 · Delete 删除 · 右键编辑样式", self)
        hint.setProperty("role", "secondary")
        layout.addWidget(hint)
        self.setMinimumSize(200, 120)

    def _configure_columns(self) -> None:
        header = self.tree.header()
        if self.model.columnCount() >= 3:
            header.setStretchLastSection(False)
            header.setSectionResizeMode(_COL_NAME, QHeaderView.ResizeMode.Stretch)
            header.setSectionResizeMode(_COL_STYLE, QHeaderView.ResizeMode.ResizeToContents)
            header.setSectionResizeMode(_COL_DELETE, QHeaderView.ResizeMode.Fixed)
            self.tree.setColumnWidth(_COL_DELETE, 26)

    def set_bundle(
        self,
        bundle: StepAnalysisBundle | None,
        *,
        preserve_overrides: bool = True,
        preserve_by_series_id: bool = False,
    ) -> None:
        """Populate ref groups and fdk curves from a StepAnalysisBundle.

        When ``preserve_by_series_id`` is True (incremental append/delete), overrides are
        carried over by stable ``series_id``; otherwise exact ``(file_path, occ)`` match
        is used so a fresh batch replacing all curves does not leak old overrides.
        """

        prev_names_by_sid = dict(self._custom_names_by_series) if preserve_by_series_id else {}
        prev_vis_by_sid = (
            dict(self._custom_visibility_by_series) if preserve_by_series_id else {}
        )
        prev_color_by_sid = (
            dict(self._custom_color_index_by_series) if preserve_by_series_id else {}
        )

        prev_names_by_path = dict(self._custom_names_by_path) if preserve_overrides else {}
        prev_vis_by_path = dict(self._custom_visibility_by_path) if preserve_overrides else {}
        prev_color_by_path = (
            dict(self._custom_color_index_by_path) if preserve_overrides else {}
        )
        prev_ref_vis = dict(self._ref_visibility_map) if preserve_by_series_id else {}

        if not preserve_overrides and not preserve_by_series_id:
            self._custom_names_by_series.clear()
            self._custom_visibility_by_series.clear()
            self._custom_color_index_by_series.clear()
            self._custom_names_by_path.clear()
            self._custom_visibility_by_path.clear()
            self._custom_color_index_by_path.clear()
            self._custom_colors.clear()
            self._custom_line_styles.clear()
            self._custom_line_widths.clear()

        self._bundle = bundle
        self._display_names.clear()
        self._series_path_keys.clear()
        self._series_index_map.clear()
        self._visibility_map.clear()
        self._ref_visibility_map.clear()
        self.rename_error_label.setVisible(False)

        self._updating_model = True
        try:
            self.model.clear()
            self.model.setHorizontalHeaderLabels(["曲线名称", "样式", ""])

            if bundle is None or (not bundle.series and not bundle.merged_refs):
                self._configure_columns()
                return

            ref_root = QStandardItem("参考曲线 (ref)")
            ref_root.setEditable(False)
            ref_root.setSelectable(False)
            ref_root.setData("section", _ROLE_KIND)
            ref_style_hdr = QStandardItem("")
            ref_style_hdr.setEditable(False)
            ref_style_hdr.setSelectable(False)
            ref_del_hdr = QStandardItem("")
            ref_del_hdr.setEditable(False)
            ref_del_hdr.setSelectable(False)

            for group in bundle.merged_refs:
                member_count = len(group.member_series_ids)
                visible = prev_ref_vis.get(group.ref_group_id, True)
                ref_color = self._resolved_ref_color(group.ref_group_id, self._theme)
                ref_style = self._resolved_ref_style(group.ref_group_id)
                ref_width = self._resolved_ref_width(group.ref_group_id)

                item = QStandardItem(f"{group.label} ({member_count} 成员)")
                item.setCheckable(True)
                item.setCheckState(
                    Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked
                )
                item.setEditable(False)
                item.setIcon(
                    create_curve_swatch_icon(
                        ref_color, ref_style, is_ref=True, line_width=ref_width
                    )
                )
                item.setToolTip(
                    f"参考组 {group.ref_group_id} | 合并成员：{', '.join(group.member_series_ids)}"
                )
                item.setData("ref", _ROLE_KIND)
                item.setData(group.ref_group_id, _ROLE_ID)

                style_item = QStandardItem(
                    f"{ref_width:.1f} {LINE_STYLE_LABELS[ref_style]}"
                )
                style_item.setEditable(False)
                style_item.setToolTip("双击编辑参考曲线样式")
                style_item.setData("ref", _ROLE_KIND)
                style_item.setData(group.ref_group_id, _ROLE_ID)

                empty_del = QStandardItem("")
                empty_del.setEditable(False)
                empty_del.setSelectable(True)
                empty_del.setData("ref", _ROLE_KIND)
                empty_del.setData(group.ref_group_id, _ROLE_ID)

                self._ref_visibility_map[group.ref_group_id] = visible
                ref_root.appendRow([item, style_item, empty_del])
            self.model.appendRow([ref_root, ref_style_hdr, ref_del_hdr])

            fdk_root = QStandardItem("响应曲线 (fdk)")
            fdk_root.setEditable(False)
            fdk_root.setSelectable(False)
            fdk_root.setData("section", _ROLE_KIND)
            fdk_style_hdr = QStandardItem("")
            fdk_style_hdr.setEditable(False)
            fdk_style_hdr.setSelectable(False)
            fdk_del_hdr = QStandardItem("")
            fdk_del_hdr.setEditable(False)
            fdk_del_hdr.setSelectable(False)

            metric_names = {metric.series_id: metric.display_name for metric in bundle.metrics}
            used_names: set[str] = set()
            used_color_indices: set[int] = set()
            path_counts: dict[str, int] = {}
            trash_icon = render_svg_icon("trash", color=self._theme.text_secondary, size=13)

            for index, series in enumerate(bundle.series):
                occ = path_counts.get(series.file_path, 0)
                path_counts[series.file_path] = occ + 1
                path_key = (series.file_path, occ)
                self._series_path_keys[series.series_id] = path_key

                default_name = metric_names.get(series.series_id, series.default_name)
                resolved_name = default_name
                if preserve_by_series_id and series.series_id in prev_names_by_sid:
                    candidate = prev_names_by_sid[series.series_id]
                    if candidate and candidate not in used_names:
                        resolved_name = candidate
                elif preserve_overrides:
                    candidate = prev_names_by_path.get(path_key)
                    if candidate and candidate not in used_names:
                        resolved_name = candidate
                used_names.add(resolved_name)

                color_index = index
                if preserve_by_series_id and series.series_id in prev_color_by_sid:
                    preserved_idx = prev_color_by_sid[series.series_id]
                    if preserved_idx not in used_color_indices:
                        color_index = preserved_idx
                elif preserve_overrides and path_key in prev_color_by_path:
                    preserved_idx = prev_color_by_path[path_key]
                    if preserved_idx not in used_color_indices:
                        color_index = preserved_idx
                while color_index in used_color_indices:
                    color_index += 1
                used_color_indices.add(color_index)
                self._custom_color_index_by_series[series.series_id] = color_index
                self._custom_color_index_by_path[path_key] = color_index

                if preserve_by_series_id and series.series_id in prev_vis_by_sid:
                    visible = prev_vis_by_sid[series.series_id]
                elif preserve_overrides and path_key in prev_vis_by_path:
                    visible = prev_vis_by_path[path_key]
                else:
                    visible = index < self._max_recommended

                self._display_names[series.series_id] = resolved_name
                self._series_index_map[series.series_id] = color_index
                self._visibility_map[series.series_id] = visible

                color_hex = self._resolved_fdk_color(series.series_id, color_index, self._theme)
                line_style = self._resolved_fdk_style(series.series_id, color_index)
                line_width = self._resolved_fdk_width(series.series_id)

                item = QStandardItem(resolved_name)
                item.setCheckable(True)
                item.setCheckState(
                    Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked
                )
                item.setEditable(True)
                item.setIcon(
                    create_curve_swatch_icon(
                        color_hex, line_style, is_ref=False, line_width=line_width
                    )
                )
                item.setToolTip(
                    f"ID: {series.series_id}\n文件: {series.file_path}\n"
                    f"每通道点数: {series.sample_count_per_channel}"
                )
                item.setData("fdk", _ROLE_KIND)
                item.setData(series.series_id, _ROLE_ID)
                item.setData(color_index, _ROLE_CHANNEL_INDEX)
                item.setData(resolved_name, _ROLE_PREV_NAME)
                item.setData(series.file_path, _ROLE_FILE_PATH)
                item.setData(path_key, _ROLE_PATH_KEY)

                style_item = QStandardItem(
                    f"{line_width:.1f} {LINE_STYLE_LABELS[line_style]}"
                )
                style_item.setEditable(False)
                style_item.setToolTip("双击编辑此曲线的颜色、线宽与线型")
                style_item.setData("fdk", _ROLE_KIND)
                style_item.setData(series.series_id, _ROLE_ID)

                del_item = QStandardItem("")
                del_item.setEditable(False)
                del_item.setIcon(trash_icon)
                del_item.setToolTip(f"删除曲线“{resolved_name}”")
                del_item.setData("fdk", _ROLE_KIND)
                del_item.setData(series.series_id, _ROLE_ID)

                fdk_root.appendRow([item, style_item, del_item])
            self.model.appendRow([fdk_root, fdk_style_hdr, fdk_del_hdr])
            self._configure_columns()
            self.tree.expandAll()
        finally:
            self._updating_model = False

        # Prune stale overrides for removed series when replacing completely
        active_ids = set(self._visibility_map) | set(self._ref_visibility_map)
        if not preserve_by_series_id:
            for store in (
                self._custom_colors,
                self._custom_line_styles,
                self._custom_line_widths,
            ):
                for stale in [key for key in store if key not in active_ids]:
                    store.pop(stale, None)

        has_data = bool(bundle is not None and (bundle.series or bundle.merged_refs))
        self.select_all_btn.setEnabled(has_data)
        self.clear_vis_btn.setEnabled(has_data)
        self.style_btn.setEnabled(has_data)
        self.delete_btn.setEnabled(bool(self.selected_fdk_ids()))
        self._update_limit_banner()

    def _resolved_fdk_color(
        self, series_id: str, index: int, theme: ThemePalette
    ) -> str:
        if series_id in self._custom_colors:
            return self._custom_colors[series_id]
        color_hex, _ = get_curve_style(index, theme)
        return color_hex

    def _resolved_fdk_style(self, series_id: str, index: int) -> LineStyleName:
        if series_id in self._custom_line_styles:
            return self._custom_line_styles[series_id]
        _, style = get_curve_style(index, self._theme)
        return style

    def _resolved_fdk_width(self, series_id: str) -> float:
        return self._custom_line_widths.get(series_id, self._global_fdk_width)

    def _resolved_ref_color(self, ref_id: str, theme: ThemePalette) -> str:
        return self._custom_colors.get(ref_id, theme.ref_color)

    def _resolved_ref_style(self, ref_id: str) -> LineStyleName:
        return self._custom_line_styles.get(ref_id, "dash")

    def _resolved_ref_width(self, ref_id: str) -> float:
        return self._custom_line_widths.get(ref_id, self._global_ref_width)

    def show_undo_banner(self, label: str = "撤销删除") -> None:
        self.undo_btn.setText(label)
        self.undo_btn.setVisible(True)
        self._undo_timer.start(5000)

    def hide_undo_banner(self) -> None:
        self._undo_timer.stop()
        self.undo_btn.setVisible(False)

    def _on_undo_clicked(self) -> None:
        self.hide_undo_banner()
        self.undo_delete_requested.emit()

    def _update_limit_banner(self) -> None:
        total_fdk = len(self._visibility_map)
        visible_fdk = sum(1 for visible in self._visibility_map.values() if visible)
        if total_fdk > self._max_recommended and visible_fdk <= self._max_recommended:
            self.limit_banner.setText(
                f"⚠ 已加载 {total_fdk} 条，当前显示 {visible_fdk} 条"
                f"（推荐上限 {self._max_recommended} 条）"
            )
            self.limit_banner.setVisible(True)
        elif visible_fdk > self._max_recommended:
            self.limit_banner.setText(
                f"⚠ 当前已显示 {visible_fdk} 条响应曲线，超出单屏推荐上限"
                f"（{self._max_recommended} 条），建议取消部分勾选"
            )
            self.limit_banner.setVisible(True)
        else:
            self.limit_banner.setVisible(False)

    def _suggest_unique_name(self, base_name: str, exclude_id: str) -> str:
        existing = {
            name for sid, name in self._display_names.items() if sid != exclude_id
        }
        suffix = 2
        while f"{base_name}#{suffix}" in existing:
            suffix += 1
        return f"{base_name}#{suffix}"

    def _on_item_changed(self, item: QStandardItem) -> None:
        if self._updating_model or item.column() != _COL_NAME:
            return
        kind = item.data(_ROLE_KIND)
        item_id = item.data(_ROLE_ID)
        if not isinstance(item_id, str):
            return

        if kind == "ref":
            new_visible = item.checkState() == Qt.CheckState.Checked
            if self._ref_visibility_map.get(item_id) != new_visible:
                self._ref_visibility_map[item_id] = new_visible
                self.visibility_changed.emit(
                    dict(self._visibility_map),
                    dict(self._ref_visibility_map),
                )
            return

        if kind != "fdk":
            return

        new_visible = item.checkState() == Qt.CheckState.Checked
        if self._visibility_map.get(item_id) != new_visible:
            self._visibility_map[item_id] = new_visible
            self._custom_visibility_by_series[item_id] = new_visible
            path_key = item.data(_ROLE_PATH_KEY)
            if isinstance(path_key, tuple) and len(path_key) == 2:
                self._custom_visibility_by_path[path_key] = new_visible
            self._update_limit_banner()
            visible_count = sum(1 for v in self._visibility_map.values() if v)
            if new_visible and visible_count > self._max_recommended:
                self.notice_emitted.emit(
                    "warning",
                    f"当前显示 {visible_count} 条响应曲线，已超出单屏推荐上限 "
                    f"{self._max_recommended} 条",
                )
            self.visibility_changed.emit(
                dict(self._visibility_map),
                dict(self._ref_visibility_map),
            )

        prev_name = str(item.data(_ROLE_PREV_NAME) or "")
        proposed = item.text().strip()
        if proposed == prev_name and item.text() == prev_name:
            return

        if not proposed:
            self._revert_item_name(
                item,
                prev_name,
                "图例名称不能为空或仅含空白字符，已保留原名称。",
            )
            return

        duplicates = [
            sid
            for sid, existing in self._display_names.items()
            if sid != item_id and existing == proposed
        ]
        if duplicates:
            suggestion = self._suggest_unique_name(proposed, item_id)
            self._revert_item_name(
                item,
                prev_name,
                f"图例名称“{proposed}”与同批其他曲线冲突，建议使用“{suggestion}”。",
            )
            return

        self.rename_error_label.setVisible(False)
        self._updating_model = True
        try:
            item.setText(proposed)
            item.setData(proposed, _ROLE_PREV_NAME)
        finally:
            self._updating_model = False

        self._display_names[item_id] = proposed
        self._custom_names_by_series[item_id] = proposed
        path_key = item.data(_ROLE_PATH_KEY)
        if isinstance(path_key, tuple) and len(path_key) == 2:
            self._custom_names_by_path[path_key] = proposed
        self.display_name_changed.emit(item_id, proposed)

    def _revert_item_name(self, item: QStandardItem, prev_name: str, error_text: str) -> None:
        self._updating_model = True
        try:
            item.setText(prev_name)
        finally:
            self._updating_model = False
        self.rename_error_label.setText(f"✕ {error_text}")
        self.rename_error_label.setVisible(True)
        index: QModelIndex = self.model.indexFromItem(item)
        if index.isValid():
            self.tree.setCurrentIndex(index)
            self.tree.setFocus()

    def _on_tree_clicked(self, index: QModelIndex) -> None:
        if not index.isValid():
            return
        if index.column() == _COL_DELETE:
            item = self.model.itemFromIndex(index)
            if item is not None and item.data(_ROLE_KIND) == "fdk":
                sid = item.data(_ROLE_ID)
                if isinstance(sid, str):
                    self.delete_curves_requested.emit([sid])

    def _on_tree_double_clicked(self, index: QModelIndex) -> None:
        if not index.isValid() or index.column() != _COL_STYLE:
            return
        item = self.model.itemFromIndex(index)
        if item is None:
            return
        kind = item.data(_ROLE_KIND)
        curve_id = item.data(_ROLE_ID)
        if kind in ("fdk", "ref") and isinstance(curve_id, str):
            self.open_curve_style_dialog(curve_id, is_ref=(kind == "ref"))

    def _on_context_menu(self, pos: QPoint) -> None:
        index = self.tree.indexAt(pos)
        if not index.isValid():
            return
        col0 = self.model.itemFromIndex(index.sibling(index.row(), _COL_NAME))
        if col0 is None:
            return
        kind = col0.data(_ROLE_KIND)
        curve_id = col0.data(_ROLE_ID)
        if kind not in ("fdk", "ref") or not isinstance(curve_id, str):
            return

        menu = QMenu(self)
        edit_style_act = menu.addAction("编辑样式…")
        edit_style_act.triggered.connect(
            lambda: self.open_curve_style_dialog(curve_id, is_ref=(kind == "ref"))
        )
        toggle_act = menu.addAction(
            "隐藏曲线" if col0.checkState() == Qt.CheckState.Checked else "显示曲线"
        )
        toggle_act.triggered.connect(
            lambda: col0.setCheckState(
                Qt.CheckState.Unchecked
                if col0.checkState() == Qt.CheckState.Checked
                else Qt.CheckState.Checked
            )
        )
        if kind == "fdk":
            rename_act = menu.addAction("重命名（F2）")
            rename_act.triggered.connect(
                lambda: self.tree.edit(index.sibling(index.row(), _COL_NAME))
            )
            menu.addSeparator()
            selected_ids = self.selected_fdk_ids()
            target_ids = selected_ids if curve_id in selected_ids else [curve_id]
            del_text = (
                f"删除所选曲线（{len(target_ids)} 条）"
                if len(target_ids) > 1
                else "删除所选曲线"
            )
            del_act = menu.addAction(del_text)
            del_act.triggered.connect(
                lambda: self.delete_curves_requested.emit(target_ids)
            )
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _on_selection_changed(
        self,
        selected: QItemSelection,
        _deselected: QItemSelection,
    ) -> None:
        selected_fdk = self.selected_fdk_ids()
        self.delete_btn.setEnabled(bool(selected_fdk))
        indexes = selected.indexes()
        if not indexes:
            self.curve_selected.emit("")
            return
        item = self.model.itemFromIndex(indexes[0])
        if item is None:
            self.curve_selected.emit("")
            return
        item_id = item.data(_ROLE_ID)
        self.curve_selected.emit(item_id if isinstance(item_id, str) else "")

    def selected_fdk_ids(self) -> list[str]:
        selection = self.tree.selectionModel()
        if selection is None:
            return []
        result: list[str] = []
        seen: set[str] = set()
        for idx in selection.selectedRows(_COL_NAME):
            item = self.model.itemFromIndex(idx)
            if item is None or item.data(_ROLE_KIND) != "fdk":
                continue
            sid = item.data(_ROLE_ID)
            if isinstance(sid, str) and sid not in seen:
                seen.add(sid)
                result.append(sid)
        return result

    def selected_curve_ids(self) -> list[str]:
        selection = self.tree.selectionModel()
        if selection is None:
            return []
        result: list[str] = []
        seen: set[str] = set()
        for idx in selection.selectedRows(_COL_NAME):
            item = self.model.itemFromIndex(idx)
            if item is None or item.data(_ROLE_KIND) not in ("fdk", "ref"):
                continue
            cid = item.data(_ROLE_ID)
            if isinstance(cid, str) and cid not in seen:
                seen.add(cid)
                result.append(cid)
        return result

    def _request_delete_selected(self) -> None:
        ids = self.selected_fdk_ids()
        if ids:
            self.delete_curves_requested.emit(ids)

    def open_curve_style_dialog(self, curve_id: str, *, is_ref: bool = False) -> None:
        if is_ref:
            default_color = self._theme.ref_color
            default_width = DEFAULT_REF_LINE_WIDTH
            default_style: LineStyleName = "dash"
            cur_color = self._resolved_ref_color(curve_id, self._theme)
            cur_width = self._resolved_ref_width(curve_id)
            cur_style = self._resolved_ref_style(curve_id)
            label = curve_id
        else:
            idx = self._series_index_map.get(curve_id, 0)
            default_color, default_style = get_curve_style(idx, self._theme)
            default_width = DEFAULT_FDK_LINE_WIDTH
            cur_color = self._resolved_fdk_color(curve_id, idx, self._theme)
            cur_width = self._resolved_fdk_width(curve_id)
            cur_style = self._resolved_fdk_style(curve_id, idx)
            label = self._display_names.get(curve_id, curve_id)

        dialog = CurveStyleDialog(
            curve_label=label,
            initial_color=cur_color,
            initial_width=cur_width,
            initial_style=cur_style,
            default_color=default_color,
            default_width=default_width,
            default_style=default_style,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if dialog.reset_requested:
                self.reset_curve_style(curve_id)
            else:
                color, width, style = dialog.result_values()
                self.set_curve_style(
                    curve_id,
                    color=color,
                    line_width=width,
                    line_style=style,
                )

    def open_global_style_dialog(self) -> None:
        if self._bundle is None:
            return
        selected = self.selected_curve_ids()
        dialog = GlobalStyleDialog(
            has_selection=bool(selected),
            initial_width=self._global_fdk_width,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            scope, width, style, color_action, color = dialog.result_values()
            self.apply_global_style(
                scope,
                line_width=width,
                line_style=style,
                color_action=color_action,
                color=color,
            )

    def set_curve_style(
        self,
        curve_id: str,
        *,
        color: str | None = None,
        line_width: float | None = None,
        line_style: LineStyleName | None = None,
    ) -> None:
        if color is not None:
            self._custom_colors[curve_id] = color
        if line_width is not None and math.isfinite(line_width) and line_width > 0:
            self._custom_line_widths[curve_id] = float(line_width)
        if line_style is not None and line_style in VALID_LINE_STYLES:
            self._custom_line_styles[curve_id] = line_style
        self._refresh_row_swatches()
        self.style_changed.emit()

    def reset_curve_style(self, curve_id: str) -> None:
        self._custom_colors.pop(curve_id, None)
        self._custom_line_widths.pop(curve_id, None)
        self._custom_line_styles.pop(curve_id, None)
        self._refresh_row_swatches()
        self.style_changed.emit()

    def apply_global_style(
        self,
        scope: GlobalStyleScope,
        *,
        line_width: float | None = None,
        line_style: LineStyleName | None = None,
        color_action: ColorAction = "keep",
        color: str | None = None,
    ) -> None:
        if scope == "all_fdk":
            targets = list(self._visibility_map)
            if line_width is not None and math.isfinite(line_width) and line_width > 0:
                self._global_fdk_width = float(line_width)
        elif scope == "all_ref":
            targets = list(self._ref_visibility_map)
            if line_width is not None and math.isfinite(line_width) and line_width > 0:
                self._global_ref_width = float(line_width)
        else:
            targets = self.selected_curve_ids()

        for cid in targets:
            if line_width is not None and math.isfinite(line_width) and line_width > 0:
                self._custom_line_widths[cid] = float(line_width)
            if line_style is not None and line_style in VALID_LINE_STYLES:
                self._custom_line_styles[cid] = line_style
            if color_action == "reset":
                self._custom_colors.pop(cid, None)
            elif color_action == "uniform" and color:
                self._custom_colors[cid] = color

        self._refresh_row_swatches()
        self.style_changed.emit()

    def snapshot_series_state(self, series_id: str) -> dict[str, object]:
        """Capture per-series UI overrides so single-curve deletion can be undone."""

        return {
            "display_name": self._display_names.get(series_id),
            "visible": self._visibility_map.get(series_id, True),
            "color_index": self._series_index_map.get(series_id),
            "custom_color": self._custom_colors.get(series_id),
            "custom_style": self._custom_line_styles.get(series_id),
            "custom_width": self._custom_line_widths.get(series_id),
        }

    def restore_series_state(self, series_id: str, snapshot: Mapping[str, object]) -> None:
        """Restore per-series UI overrides prior to rebuilding the bundle."""

        name = snapshot.get("display_name")
        if isinstance(name, str) and name:
            self._custom_names_by_series[series_id] = name
        visible = snapshot.get("visible")
        if isinstance(visible, bool):
            self._custom_visibility_by_series[series_id] = visible
        color_idx = snapshot.get("color_index")
        if isinstance(color_idx, int):
            self._custom_color_index_by_series[series_id] = color_idx
        custom_color = snapshot.get("custom_color")
        if isinstance(custom_color, str):
            self._custom_colors[series_id] = custom_color
        custom_style = snapshot.get("custom_style")
        if isinstance(custom_style, str) and custom_style in VALID_LINE_STYLES:
            self._custom_line_styles[series_id] = cast(LineStyleName, custom_style)
        custom_width = snapshot.get("custom_width")
        if isinstance(custom_width, (int, float)) and float(custom_width) > 0:
            self._custom_line_widths[series_id] = float(custom_width)

    def _on_select_recommended(self) -> None:
        self._updating_model = True
        try:
            fdk_shown = 0
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    child = root.child(child_row, _COL_NAME)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    item_id = child.data(_ROLE_ID)
                    if kind == "ref" and isinstance(item_id, str):
                        child.setCheckState(Qt.CheckState.Checked)
                        self._ref_visibility_map[item_id] = True
                    elif kind == "fdk" and isinstance(item_id, str):
                        checked = fdk_shown < self._max_recommended
                        fdk_shown += 1
                        child.setCheckState(
                            Qt.CheckState.Checked if checked else Qt.CheckState.Unchecked
                        )
                        self._visibility_map[item_id] = checked
                        self._custom_visibility_by_series[item_id] = checked
        finally:
            self._updating_model = False
        self._update_limit_banner()
        self.visibility_changed.emit(
            dict(self._visibility_map),
            dict(self._ref_visibility_map),
        )

    def _on_hide_all(self) -> None:
        self._updating_model = True
        try:
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    child = root.child(child_row, _COL_NAME)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    item_id = child.data(_ROLE_ID)
                    child.setCheckState(Qt.CheckState.Unchecked)
                    if kind == "ref" and isinstance(item_id, str):
                        self._ref_visibility_map[item_id] = False
                    elif kind == "fdk" and isinstance(item_id, str):
                        self._visibility_map[item_id] = False
                        self._custom_visibility_by_series[item_id] = False
        finally:
            self._updating_model = False
        self._update_limit_banner()
        self.visibility_changed.emit(
            dict(self._visibility_map),
            dict(self._ref_visibility_map),
        )

    def visibility_map(self) -> dict[str, bool]:
        return dict(self._visibility_map)

    def ref_visibility_map(self) -> dict[str, bool]:
        return dict(self._ref_visibility_map)

    def display_names(self) -> dict[str, str]:
        return dict(self._display_names)

    def color_map(self, theme: ThemePalette | None = None) -> dict[str, str]:
        """Return canonical series_id / ref_group_id -> hex color mapping."""

        active = theme or self._theme
        colors: dict[str, str] = {}
        for series_id, index in self._series_index_map.items():
            colors[series_id] = self._resolved_fdk_color(series_id, index, active)
        for ref_id in self._ref_visibility_map:
            colors[ref_id] = self._resolved_ref_color(ref_id, active)
        return colors

    def line_style_map(self) -> dict[str, LineStyleName]:
        styles: dict[str, LineStyleName] = {}
        for series_id, index in self._series_index_map.items():
            styles[series_id] = self._resolved_fdk_style(series_id, index)
        for ref_id in self._ref_visibility_map:
            styles[ref_id] = self._resolved_ref_style(ref_id)
        return styles

    def line_width_map(self) -> dict[str, float]:
        widths: dict[str, float] = {}
        for series_id in self._series_index_map:
            widths[series_id] = self._resolved_fdk_width(series_id)
        for ref_id in self._ref_visibility_map:
            widths[ref_id] = self._resolved_ref_width(ref_id)
        return widths

    def has_visible_curves(self) -> bool:
        return any(self._visibility_map.values()) or any(self._ref_visibility_map.values())

    def _refresh_row_swatches(self) -> None:
        trash_icon = render_svg_icon("trash", color=self._theme.text_secondary, size=13)
        self._updating_model = True
        try:
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    name_item = root.child(child_row, _COL_NAME)
                    style_item = root.child(child_row, _COL_STYLE)
                    del_item = root.child(child_row, _COL_DELETE)
                    if name_item is None:
                        continue
                    kind = name_item.data(_ROLE_KIND)
                    cid = name_item.data(_ROLE_ID)
                    if not isinstance(cid, str):
                        continue
                    if kind == "ref":
                        color_hex = self._resolved_ref_color(cid, self._theme)
                        style_name = self._resolved_ref_style(cid)
                        width = self._resolved_ref_width(cid)
                        name_item.setIcon(
                            create_curve_swatch_icon(
                                color_hex, style_name, is_ref=True, line_width=width
                            )
                        )
                        if style_item is not None:
                            style_item.setText(
                                f"{width:.1f} {LINE_STYLE_LABELS[style_name]}"
                            )
                    elif kind == "fdk":
                        idx = int(name_item.data(_ROLE_CHANNEL_INDEX) or 0)
                        color_hex = self._resolved_fdk_color(cid, idx, self._theme)
                        style_name = self._resolved_fdk_style(cid, idx)
                        width = self._resolved_fdk_width(cid)
                        name_item.setIcon(
                            create_curve_swatch_icon(
                                color_hex, style_name, is_ref=False, line_width=width
                            )
                        )
                        if style_item is not None:
                            style_item.setText(
                                f"{width:.1f} {LINE_STYLE_LABELS[style_name]}"
                            )
                        if del_item is not None:
                            del_item.setIcon(trash_icon)
        finally:
            self._updating_model = False

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self.style_btn.setIcon(render_svg_icon("curve-style", theme=theme, size=14))
        self.delete_btn.setIcon(render_svg_icon("trash", theme=theme, size=14))
        self.undo_btn.setIcon(render_svg_icon("undo", theme=theme, size=14))
        self._refresh_row_swatches()

    def set_visibility_state(
        self,
        visibility_map: Mapping[str, bool],
        ref_visibility_map: Mapping[str, bool] | None = None,
    ) -> None:
        """Programmatically set visibility checkboxes (useful for tests)."""

        self._updating_model = True
        try:
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    child = root.child(child_row, _COL_NAME)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    item_id = child.data(_ROLE_ID)
                    if kind == "fdk" and isinstance(item_id, str) and item_id in visibility_map:
                        val = bool(visibility_map[item_id])
                        self._visibility_map[item_id] = val
                        self._custom_visibility_by_series[item_id] = val
                        child.setCheckState(
                            Qt.CheckState.Checked if val else Qt.CheckState.Unchecked
                        )
                    elif (
                        kind == "ref"
                        and isinstance(item_id, str)
                        and ref_visibility_map is not None
                        and item_id in ref_visibility_map
                    ):
                        val = bool(ref_visibility_map[item_id])
                        self._ref_visibility_map[item_id] = val
                        child.setCheckState(
                            Qt.CheckState.Checked if val else Qt.CheckState.Unchecked
                        )
        finally:
            self._updating_model = False
        self._update_limit_banner()
        self.visibility_changed.emit(
            dict(self._visibility_map),
            dict(self._ref_visibility_map),
        )
