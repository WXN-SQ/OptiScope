"""Curve visibility, palette swatch, and inline legend rename panel."""

from __future__ import annotations

from collections.abc import Mapping

from PySide6.QtCore import QItemSelection, QModelIndex, Qt, Signal
from PySide6.QtGui import QKeyEvent, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QAbstractItemView,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from core.models import StepAnalysisBundle
from ui.theme import (
    LIGHT_PALETTE,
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


class _CurveTreeView(QTreeView):
    """TreeView supporting Space check toggle and F2 inline rename."""

    def keyPressEvent(self, event: QKeyEvent) -> None:
        index = self.currentIndex()
        if event.key() == Qt.Key.Key_Space and index.isValid():
            model = self.model()
            if isinstance(model, QStandardItemModel):
                item = model.itemFromIndex(index)
                if item is not None and item.isCheckable():
                    new_state = (
                        Qt.CheckState.Unchecked
                        if item.checkState() == Qt.CheckState.Checked
                        else Qt.CheckState.Checked
                    )
                    item.setCheckState(new_state)
                    event.accept()
                    return
        super().keyPressEvent(event)


class CurveListPanel(QWidget):
    """Left-bottom panel managing ref groups and fdk curves."""

    visibility_changed = Signal(dict, dict)
    display_name_changed = Signal(str, str)
    curve_selected = Signal(str)
    notice_emitted = Signal(str, str)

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
        self._custom_names_by_path: dict[tuple[str, int], str] = {}
        self._custom_visibility_by_path: dict[tuple[str, int], bool] = {}
        self._custom_color_index_by_path: dict[tuple[str, int], int] = {}
        self._series_path_keys: dict[str, tuple[str, int]] = {}
        self._series_index_map: dict[str, int] = {}
        self._visibility_map: dict[str, bool] = {}
        self._ref_visibility_map: dict[str, bool] = {}
        self._updating_model = False

        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 6, 12, 12)
        layout.setSpacing(8)

        group = QGroupBox("曲线列表与图例", self)
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(8)

        action_row = QHBoxLayout()
        action_row.setSpacing(6)
        self.select_all_btn = QPushButton("全选前12条", group)
        self.select_all_btn.setEnabled(False)
        self.select_all_btn.clicked.connect(self._on_select_recommended)
        action_row.addWidget(self.select_all_btn)

        self.clear_vis_btn = QPushButton("全部隐藏", group)
        self.clear_vis_btn.setEnabled(False)
        self.clear_vis_btn.clicked.connect(self._on_hide_all)
        action_row.addWidget(self.clear_vis_btn)
        group_layout.addLayout(action_row)

        self.limit_banner = QLabel("", group)
        self.limit_banner.setProperty("role", "warningBanner")
        self.limit_banner.setWordWrap(True)
        self.limit_banner.setVisible(False)
        group_layout.addWidget(self.limit_banner)

        self.model = QStandardItemModel(self)
        self.model.setHorizontalHeaderLabels(["曲线 / 图例名称"])
        self.model.itemChanged.connect(self._on_item_changed)

        self.tree = _CurveTreeView(group)
        self.tree.setModel(self.model)
        self.tree.setHeaderHidden(True)
        self.tree.setUniformRowHeights(True)
        self.tree.setAlternatingRowColors(True)
        self.tree.setEditTriggers(
            QAbstractItemView.EditTrigger.EditKeyPressed
            | QAbstractItemView.EditTrigger.SelectedClicked
        )
        self.tree.selectionModel().selectionChanged.connect(self._on_selection_changed)
        group_layout.addWidget(self.tree, 1)

        self.rename_error_label = QLabel("", group)
        self.rename_error_label.setProperty("role", "dangerBanner")
        self.rename_error_label.setWordWrap(True)
        self.rename_error_label.setVisible(False)
        group_layout.addWidget(self.rename_error_label)

        hint = QLabel("提示：空格切换显隐，F2 或慢双击重命名图例", group)
        hint.setProperty("role", "secondary")
        group_layout.addWidget(hint)

        layout.addWidget(group)

    def set_bundle(
        self,
        bundle: StepAnalysisBundle,
        *,
        preserve_overrides: bool = True,
    ) -> None:
        """Populate ref groups and fdk curves from a StepAnalysisBundle.

        When ``preserve_overrides`` is True, user renames, visibility toggles, and
        palette channel assignments are carried over strictly by exact
        ``(series.file_path, occurrence_index)`` match and never by ``series_id``.
        """

        prev_names_by_path = dict(self._custom_names_by_path) if preserve_overrides else {}
        prev_vis_by_path = dict(self._custom_visibility_by_path) if preserve_overrides else {}
        prev_color_by_path = (
            dict(self._custom_color_index_by_path) if preserve_overrides else {}
        )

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
            self.model.setHorizontalHeaderLabels(["曲线 / 图例名称"])

            ref_root = QStandardItem("参考曲线 (ref)")
            ref_root.setEditable(False)
            ref_root.setSelectable(False)
            ref_root.setData("section", _ROLE_KIND)
            for group in bundle.merged_refs:
                member_count = len(group.member_series_ids)
                item = QStandardItem(f"{group.label} ({member_count} 成员)")
                item.setCheckable(True)
                item.setCheckState(Qt.CheckState.Checked)
                item.setEditable(False)
                item.setIcon(
                    create_curve_swatch_icon(self._theme.ref_color, "dash", is_ref=True)
                )
                item.setToolTip(
                    f"参考组 {group.ref_group_id} | 合并成员：{', '.join(group.member_series_ids)}"
                )
                item.setData("ref", _ROLE_KIND)
                item.setData(group.ref_group_id, _ROLE_ID)
                self._ref_visibility_map[group.ref_group_id] = True
                ref_root.appendRow(item)
            self.model.appendRow(ref_root)

            fdk_root = QStandardItem("响应曲线 (fdk)")
            fdk_root.setEditable(False)
            fdk_root.setSelectable(False)
            fdk_root.setData("section", _ROLE_KIND)

            metric_names = {metric.series_id: metric.display_name for metric in bundle.metrics}
            used_names: set[str] = set()
            used_color_indices: set[int] = set()
            path_counts: dict[str, int] = {}

            for index, series in enumerate(bundle.series):
                occ = path_counts.get(series.file_path, 0)
                path_counts[series.file_path] = occ + 1
                path_key = (series.file_path, occ)
                self._series_path_keys[series.series_id] = path_key

                default_name = metric_names.get(series.series_id, series.default_name)
                resolved_name = default_name
                if preserve_overrides:
                    candidate = prev_names_by_path.get(path_key)
                    if candidate and candidate not in used_names:
                        resolved_name = candidate
                used_names.add(resolved_name)

                color_index = index
                if preserve_overrides and path_key in prev_color_by_path:
                    preserved_idx = prev_color_by_path[path_key]
                    if preserved_idx not in used_color_indices:
                        color_index = preserved_idx
                while color_index in used_color_indices:
                    color_index += 1
                used_color_indices.add(color_index)
                self._custom_color_index_by_path[path_key] = color_index

                if preserve_overrides and path_key in prev_vis_by_path:
                    visible = prev_vis_by_path[path_key]
                else:
                    visible = index < self._max_recommended

                self._display_names[series.series_id] = resolved_name
                self._series_index_map[series.series_id] = color_index
                self._visibility_map[series.series_id] = visible

                color_hex, line_style = get_curve_style(color_index, self._theme)
                item = QStandardItem(resolved_name)
                item.setCheckable(True)
                item.setCheckState(
                    Qt.CheckState.Checked if visible else Qt.CheckState.Unchecked
                )
                item.setEditable(True)
                item.setIcon(create_curve_swatch_icon(color_hex, line_style, is_ref=False))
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
                fdk_root.appendRow(item)
            self.model.appendRow(fdk_root)
            self.tree.expandAll()
        finally:
            self._updating_model = False

        has_data = bool(bundle.series or bundle.merged_refs)
        self.select_all_btn.setEnabled(has_data)
        self.clear_vis_btn.setEnabled(has_data)
        self._update_limit_banner()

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
        if self._updating_model:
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

    def _on_selection_changed(
        self,
        selected: QItemSelection,
        _deselected: QItemSelection,
    ) -> None:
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

    def _on_select_recommended(self) -> None:
        self._updating_model = True
        try:
            fdk_shown = 0
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    child = root.child(child_row)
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
                    child = root.child(child_row)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    item_id = child.data(_ROLE_ID)
                    child.setCheckState(Qt.CheckState.Unchecked)
                    if kind == "ref" and isinstance(item_id, str):
                        self._ref_visibility_map[item_id] = False
                    elif kind == "fdk" and isinstance(item_id, str):
                        self._visibility_map[item_id] = False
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
            color_hex, _ = get_curve_style(index, active)
            colors[series_id] = color_hex
        for ref_id in self._ref_visibility_map:
            colors[ref_id] = active.ref_color
        return colors

    def line_style_map(self) -> dict[str, LineStyleName]:
        styles: dict[str, LineStyleName] = {}
        for series_id, index in self._series_index_map.items():
            _, line_style = get_curve_style(index, self._theme)
            styles[series_id] = line_style
        return styles

    def has_visible_curves(self) -> bool:
        return any(self._visibility_map.values()) or any(self._ref_visibility_map.values())

    def apply_theme(self, theme: ThemePalette) -> None:
        self._theme = theme
        self._updating_model = True
        try:
            for row in range(self.model.rowCount()):
                root = self.model.item(row)
                if root is None:
                    continue
                for child_row in range(root.rowCount()):
                    child = root.child(child_row)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    if kind == "ref":
                        child.setIcon(
                            create_curve_swatch_icon(theme.ref_color, "dash", is_ref=True)
                        )
                    elif kind == "fdk":
                        idx = int(child.data(_ROLE_CHANNEL_INDEX) or 0)
                        color_hex, line_style = get_curve_style(idx, theme)
                        child.setIcon(
                            create_curve_swatch_icon(color_hex, line_style, is_ref=False)
                        )
        finally:
            self._updating_model = False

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
                    child = root.child(child_row)
                    if child is None:
                        continue
                    kind = child.data(_ROLE_KIND)
                    item_id = child.data(_ROLE_ID)
                    if kind == "fdk" and isinstance(item_id, str) and item_id in visibility_map:
                        val = bool(visibility_map[item_id])
                        self._visibility_map[item_id] = val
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
