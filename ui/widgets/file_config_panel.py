"""File import and step-response parsing configuration panel."""

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal, cast

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)

from core.errors import ErrorCode
from core.models import ChannelOrder, StepAnalysisBundle, StepParseConfig
from ui.theme import ThemePalette, get_error_ui_mapping

_SUPPORTED_EXTENSIONS: frozenset[str] = frozenset({".dat", ".txt"})


class _FileDropZone(QFrame):
    """Drag-and-drop frame for .dat/.txt step-response files."""

    files_dropped = Signal(list)
    unsupported_dropped = Signal(list)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setProperty("dropZone", True)
        self.setProperty("dragActive", False)
        self.setMinimumHeight(76)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        title = QLabel("拖入 .dat / .txt 数据文件", self)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setProperty("role", "panelTitle")
        subtitle = QLabel("支持多文件批量对比导入", self)
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        subtitle.setProperty("role", "secondary")

        layout.addWidget(title)
        layout.addWidget(subtitle)

    def _set_drag_active(self, active: bool) -> None:
        self.setProperty("dragActive", active)
        self.style().unpolish(self)
        self.style().polish(self)

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        if event.mimeData().hasUrls():
            self._set_drag_active(True)
            event.acceptProposedAction()
            return
        event.ignore()

    def dragLeaveEvent(self, event: Any) -> None:
        self._set_drag_active(False)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:
        self._set_drag_active(False)
        urls = event.mimeData().urls()
        local_paths = [url.toLocalFile() for url in urls if url.isLocalFile()]
        if not local_paths:
            event.ignore()
            return
        supported: list[str] = []
        unsupported: list[str] = []
        for path_str in local_paths:
            if Path(path_str).suffix.lower() in _SUPPORTED_EXTENSIONS:
                supported.append(path_str)
            else:
                unsupported.append(path_str)
        if unsupported:
            self.unsupported_dropped.emit(unsupported)
        if supported:
            self.files_dropped.emit(supported)
        event.acceptProposedAction()


class FileConfigPanel(QWidget):
    """Left-top panel for selecting files and editing StepParseConfig."""

    files_import_requested = Signal(list, object)
    reimport_requested = Signal(object)
    cancel_requested = Signal()
    validation_error = Signal(str, str)

    def __init__(
        self,
        defaults: Mapping[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._defaults = dict(defaults or {})
        self._selected_files: list[str] = []
        self._warnings: list[str] = []
        self._loading = False
        self._build_ui()
        self._apply_defaults()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll)

        container = QWidget(scroll)
        scroll.setWidget(container)
        layout = QVBoxLayout(container)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(10)

        group = QGroupBox("文件导入与解析配置", container)
        group_layout = QVBoxLayout(group)
        group_layout.setSpacing(10)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(8)
        self.select_btn = QPushButton("选择文件", group)
        self.select_btn.setProperty("primary", True)
        self.select_btn.clicked.connect(self._on_select_files)
        btn_row.addWidget(self.select_btn)

        self.reimport_btn = QPushButton("重新导入", group)
        self.reimport_btn.setEnabled(False)
        self.reimport_btn.setToolTip("选择文件后可按当前解析配置重新导入")
        self.reimport_btn.clicked.connect(self._on_reimport)
        btn_row.addWidget(self.reimport_btn)

        self.cancel_btn = QPushButton("取消等待", group)
        self.cancel_btn.setVisible(False)
        self.cancel_btn.clicked.connect(self.cancel_requested.emit)
        btn_row.addWidget(self.cancel_btn)
        group_layout.addLayout(btn_row)

        self.drop_zone = _FileDropZone(group)
        self.drop_zone.files_dropped.connect(self._handle_paths_chosen)
        self.drop_zone.unsupported_dropped.connect(self._on_unsupported_dropped)
        group_layout.addWidget(self.drop_zone)

        form = QFormLayout()
        form.setSpacing(8)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)

        self.skip_header_check = QCheckBox("忽略首行（TI CCS 头）", group)
        form.addRow("首行处理：", self.skip_header_check)

        x_row = QHBoxLayout()
        x_row.setSpacing(6)
        self.auto_x_check = QCheckBox("自动（全部有效行）", group)
        self.auto_x_check.toggled.connect(self._on_auto_x_toggled)
        x_row.addWidget(self.auto_x_check)

        self.total_samples_spin = QSpinBox(group)
        self.total_samples_spin.setRange(4, 10_000_000)
        self.total_samples_spin.setSingleStep(2)
        self.total_samples_spin.setValue(2000)
        self.total_samples_spin.setEnabled(False)
        self.total_samples_spin.valueChanged.connect(self._validate_x_inline)
        x_row.addWidget(self.total_samples_spin)
        form.addRow("有效总行数 X：", x_row)

        self.x_error_label = QLabel("", group)
        self.x_error_label.setProperty("role", "dangerBanner")
        self.x_error_label.setWordWrap(True)
        self.x_error_label.setVisible(False)
        form.addRow("", self.x_error_label)

        self.channel_order_combo = QComboBox(group)
        self.channel_order_combo.addItem("ref → fdk", "ref_then_fdk")
        self.channel_order_combo.addItem("fdk → ref", "fdk_then_ref")
        form.addRow("通道顺序：", self.channel_order_combo)

        group_layout.addLayout(form)

        self.summary_label = QLabel("未加载数据文件", group)
        self.summary_label.setProperty("role", "secondary")
        self.summary_label.setWordWrap(True)
        group_layout.addWidget(self.summary_label)

        self.error_banner = QLabel("", group)
        self.error_banner.setProperty("role", "dangerBanner")
        self.error_banner.setWordWrap(True)
        self.error_banner.setVisible(False)
        group_layout.addWidget(self.error_banner)

        warning_row = QHBoxLayout()
        warning_row.setSpacing(6)
        self.warning_banner = QLabel("", group)
        self.warning_banner.setProperty("role", "warningBanner")
        self.warning_banner.setWordWrap(True)
        self.warning_banner.setVisible(False)
        warning_row.addWidget(self.warning_banner, 1)

        self.warning_toggle_btn = QPushButton("展开警告", group)
        self.warning_toggle_btn.setVisible(False)
        self.warning_toggle_btn.clicked.connect(self._toggle_warning_detail)
        warning_row.addWidget(self.warning_toggle_btn)
        group_layout.addLayout(warning_row)

        self.warning_detail = QTextEdit(group)
        self.warning_detail.setReadOnly(True)
        self.warning_detail.setMaximumHeight(90)
        self.warning_detail.setVisible(False)
        group_layout.addWidget(self.warning_detail)

        layout.addWidget(group)
        layout.addStretch(1)

    def _apply_defaults(self) -> None:
        self.skip_header_check.setChecked(bool(self._defaults.get("skip_header", True)))
        total_samples = self._defaults.get("total_samples")
        if total_samples is None:
            self.auto_x_check.setChecked(True)
            self.total_samples_spin.setEnabled(False)
        else:
            self.auto_x_check.setChecked(False)
            self.total_samples_spin.setEnabled(True)
            self.total_samples_spin.setValue(max(4, int(total_samples)))

        order = str(self._defaults.get("channel_order", "ref_then_fdk"))
        idx = self.channel_order_combo.findData(order)
        if idx >= 0:
            self.channel_order_combo.setCurrentIndex(idx)

    def _on_auto_x_toggled(self, checked: bool) -> None:
        self.total_samples_spin.setEnabled(not checked)
        self._validate_x_inline()

    def _validate_x_inline(self) -> bool:
        if self.auto_x_check.isChecked():
            self._set_x_error("")
            return True
        value = self.total_samples_spin.value()
        if value <= 0 or value % 2 != 0:
            mapping = get_error_ui_mapping(ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value)
            self._set_x_error(f"{mapping.short_text}（{mapping.recovery_action}）")
            return False
        self._set_x_error("")
        return True

    def _set_x_error(self, message: str) -> None:
        has_err = bool(message)
        self.total_samples_spin.setProperty("error", has_err)
        self.total_samples_spin.style().unpolish(self.total_samples_spin)
        self.total_samples_spin.style().polish(self.total_samples_spin)
        self.x_error_label.setText(message)
        self.x_error_label.setVisible(has_err)

    def _on_select_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            "选择阶跃响应数据文件",
            "",
            "TI 数据文件 (*.dat *.txt);;所有文件 (*)",
        )
        if paths:
            self._handle_paths_chosen(paths)

    def _on_unsupported_dropped(self, paths: list[str]) -> None:
        mapping = get_error_ui_mapping(ErrorCode.ERR_UNSUPPORTED_FORMAT.value)
        names = ", ".join(Path(item).name for item in paths)
        msg = f"{mapping.short_text}: {names}。{mapping.recovery_action}"
        self.set_error(ErrorCode.ERR_UNSUPPORTED_FORMAT.value, msg)
        self.validation_error.emit(ErrorCode.ERR_UNSUPPORTED_FORMAT.value, msg)

    def _handle_paths_chosen(self, paths: list[str]) -> None:
        self._selected_files = list(paths)
        self.reimport_btn.setEnabled(bool(self._selected_files) and not self._loading)
        if not self._validate_x_inline():
            return
        self.clear_error()
        self.files_import_requested.emit(list(self._selected_files), self.current_parse_config())

    def _on_reimport(self) -> None:
        if not self._selected_files:
            return
        if not self._validate_x_inline():
            return
        self.clear_error()
        self.reimport_requested.emit(self.current_parse_config())

    def _toggle_warning_detail(self) -> None:
        visible = not self.warning_detail.isVisible()
        self.warning_detail.setVisible(visible)
        self.warning_toggle_btn.setText("收起警告" if visible else "展开警告")

    def open_file_dialog(self) -> None:
        """Trigger file selection dialog from toolbar/menu."""

        self._on_select_files()

    def current_parse_config(self) -> StepParseConfig:
        total_samples: int | None = (
            None if self.auto_x_check.isChecked() else int(self.total_samples_spin.value())
        )
        raw_order = str(self.channel_order_combo.currentData())
        order: ChannelOrder = cast(
            Literal["ref_then_fdk", "fdk_then_ref"],
            raw_order if raw_order in ("ref_then_fdk", "fdk_then_ref") else "ref_then_fdk",
        )
        return StepParseConfig(
            skip_header=self.skip_header_check.isChecked(),
            total_samples=total_samples,
            channel_order=order,
        )

    def selected_files(self) -> list[str]:
        return list(self._selected_files)

    def set_selected_files(self, paths: list[str]) -> None:
        self._selected_files = list(paths)
        self.reimport_btn.setEnabled(bool(self._selected_files) and not self._loading)

    def set_loading(self, loading: bool, message: str = "") -> None:
        self._loading = loading
        self.select_btn.setEnabled(not loading)
        self.reimport_btn.setEnabled((not loading) and bool(self._selected_files))
        self.cancel_btn.setVisible(loading)
        if loading and message:
            self.summary_label.setText(f"⏳ {message}")

    def set_result_summary(self, bundle: StepAnalysisBundle) -> None:
        self.clear_error()
        file_count = len(bundle.series)
        points = (
            ", ".join(str(item.sample_count_per_channel) for item in bundle.series[:3])
            if bundle.series
            else "0"
        )
        if file_count > 3:
            points += "…"
        warning_count = len(bundle.warnings)
        self.summary_label.setText(
            f"✓ 已加载 {file_count} 个文件 | 每通道点数：{points} | 警告：{warning_count}"
        )
        self._warnings = list(bundle.warnings)
        if self._warnings:
            self.warning_banner.setText(f"⚠ 存在 {len(self._warnings)} 条非阻断解析警告")
            self.warning_banner.setVisible(True)
            self.warning_toggle_btn.setVisible(True)
            self.warning_toggle_btn.setText("展开警告")
            self.warning_detail.setPlainText("\n".join(self._warnings))
            self.warning_detail.setVisible(False)
        else:
            self.warning_banner.setVisible(False)
            self.warning_toggle_btn.setVisible(False)
            self.warning_detail.setVisible(False)

    def set_error(self, code: str, message: str) -> None:
        mapping = get_error_ui_mapping(code)
        text = f"✕ [{code}] {mapping.short_text}\n建议：{mapping.recovery_action}"
        if message and message != mapping.short_text:
            text += f"\n详情：{message}"
        self.error_banner.setText(text)
        self.error_banner.setVisible(True)
        if code in (
            ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value,
            ErrorCode.ERR_ODD_SAMPLE_COUNT.value,
        ):
            self._set_x_error(f"{mapping.short_text}（{mapping.recovery_action}）")

    def clear_error(self) -> None:
        self.error_banner.setVisible(False)
        self.error_banner.setText("")
        self._set_x_error("")

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)
