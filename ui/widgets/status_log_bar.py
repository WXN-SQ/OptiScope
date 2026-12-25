"""Bottom collapsible status bar and session event log panel."""

from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

from PySide6.QtCore import QUrl, Signal
from PySide6.QtGui import QDesktopServices, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.models import PlotExportResult
from ui.theme import ThemePalette

_LEVEL_PREFIX: dict[str, str] = {
    "INFO": "ℹ INFO",
    "SUCCESS": "✓ OK",
    "WARNING": "⚠ WARN",
    "ERROR": "✕ ERROR",
}


class StatusLogBar(QFrame):
    """Collapsible bottom bar displaying Bridge/MCP status, warnings, and logs."""

    collapse_toggled = Signal(bool)

    def __init__(
        self,
        *,
        bridge_enabled: bool = False,
        bridge_mode: str = "mock",
        mcp_enabled: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("panelCard", True)
        self._collapsed = False
        self._warnings: list[str] = []
        self._last_error_code = ""
        self._last_error_detail = ""
        self._last_export_path = ""
        self._build_ui()
        self.set_bridge_status(
            enabled=bridge_enabled,
            connected=False,
            mode=bridge_mode,
            target_cpu=None,
        )
        self.set_mcp_status(enabled=mcp_enabled, running=False)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        layout.setSpacing(4)

        top_bar = QHBoxLayout()
        top_bar.setSpacing(10)

        self.bridge_label = QLabel("", self)
        self.bridge_label.setProperty("role", "badge")
        top_bar.addWidget(self.bridge_label)

        self.mcp_label = QLabel("", self)
        self.mcp_label.setProperty("role", "badge")
        top_bar.addWidget(self.mcp_label)

        self.warning_label = QLabel("警告：0", self)
        self.warning_label.setProperty("role", "secondary")
        top_bar.addWidget(self.warning_label, 1)

        self.view_warnings_btn = QToolButton(self)
        self.view_warnings_btn.setText("查看警告")
        self.view_warnings_btn.setVisible(False)
        self.view_warnings_btn.clicked.connect(self._show_warnings_dialog)
        top_bar.addWidget(self.view_warnings_btn)

        self.task_label = QLabel("就绪", self)
        self.task_label.setProperty("role", "secondary")
        top_bar.addWidget(self.task_label)

        self.open_export_btn = QToolButton(self)
        self.open_export_btn.setText("打开所在位置")
        self.open_export_btn.setVisible(False)
        self.open_export_btn.clicked.connect(self._open_last_export_location)
        top_bar.addWidget(self.open_export_btn)

        self.copy_err_btn = QToolButton(self)
        self.copy_err_btn.setText("复制错误码")
        self.copy_err_btn.setVisible(False)
        self.copy_err_btn.clicked.connect(self._copy_last_error)
        top_bar.addWidget(self.copy_err_btn)

        self.copy_log_btn = QToolButton(self)
        self.copy_log_btn.setText("复制日志")
        self.copy_log_btn.clicked.connect(self.copy_logs_to_clipboard)
        top_bar.addWidget(self.copy_log_btn)

        self.clear_log_btn = QToolButton(self)
        self.clear_log_btn.setText("清空日志")
        self.clear_log_btn.clicked.connect(self.clear_logs)
        top_bar.addWidget(self.clear_log_btn)

        self.collapse_btn = QToolButton(self)
        self.collapse_btn.setText("收起日志")
        self.collapse_btn.clicked.connect(self._toggle_collapsed)
        top_bar.addWidget(self.collapse_btn)

        layout.addLayout(top_bar)

        self.log_model = QStandardItemModel(self)
        self.log_model.setHorizontalHeaderLabels(
            ["时间 (UTC)", "级别", "来源", "动作", "结果 / 详情"]
        )

        self.log_view = QTableView(self)
        self.log_view.setModel(self.log_model)
        self.log_view.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.log_view.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.log_view.verticalHeader().setVisible(False)
        self.log_view.verticalHeader().setDefaultSectionSize(24)
        self.log_view.setAlternatingRowColors(True)
        header = self.log_view.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        layout.addWidget(self.log_view, 1)

        self.setMinimumHeight(96)

    def _toggle_collapsed(self) -> None:
        self.set_collapsed(not self._collapsed)

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.log_view.setVisible(not collapsed)
        self.copy_log_btn.setVisible(not collapsed)
        self.clear_log_btn.setVisible(not collapsed)
        self.collapse_btn.setText("展开日志" if collapsed else "收起日志")
        if collapsed:
            self.setMinimumHeight(34)
            self.setMaximumHeight(42)
        else:
            self.setMinimumHeight(96)
            self.setMaximumHeight(16777215)
        self.collapse_toggled.emit(collapsed)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_bridge_status(
        self,
        *,
        enabled: bool,
        connected: bool,
        mode: str,
        target_cpu: str | None = None,
    ) -> None:
        mode_tag = mode.upper()
        if not enabled:
            self.bridge_label.setText("○ Bridge：功能关闭")
            self.bridge_label.setToolTip("configs/app_config.yaml 中 enable_dss_bridge=false")
            return
        if connected:
            cpu_part = f" / {target_cpu}" if target_cpu else ""
            self.bridge_label.setText(f"● Bridge：已连接（{mode_tag}{cpu_part}）")
            self.bridge_label.setToolTip(f"当前已连接目标，模式：{mode_tag}")
        else:
            self.bridge_label.setText(f"○ Bridge：已断开（{mode_tag}）")
            self.bridge_label.setToolTip(f"Bridge 已启用但未连接，模式：{mode_tag}")

    def set_mcp_status(self, *, enabled: bool, running: bool = False) -> None:
        if not enabled:
            self.mcp_label.setText("□ MCP：功能关闭")
            self.mcp_label.setToolTip("configs/app_config.yaml 中 enable_mcp_server=false")
        elif running:
            self.mcp_label.setText("■ MCP：运行中")
            self.mcp_label.setToolTip("已确认 MCP 服务运行中")
        else:
            self.mcp_label.setText("■ MCP：已启用")
            self.mcp_label.setToolTip("配置已启用 MCP（通过 python -m agent.mcp_server 启动）")

    def set_warnings(self, warnings: list[str]) -> None:
        self._warnings = list(warnings)
        if not self._warnings:
            self.warning_label.setText("警告：0")
            self.warning_label.setToolTip("当前无解析或分析警告")
            self.view_warnings_btn.setVisible(False)
            return
        latest = self._warnings[-1]
        self.warning_label.setText(f"⚠ 警告 ({len(self._warnings)})：{latest}")
        self.warning_label.setToolTip("\n".join(self._warnings))
        self.view_warnings_btn.setVisible(True)

    def set_task_status(
        self,
        text: str,
        *,
        error_code: str = "",
        error_detail: str = "",
    ) -> None:
        self.task_label.setText(text)
        self.task_label.setToolTip(error_detail or text)
        self._last_error_code = error_code
        self._last_error_detail = error_detail
        self._last_export_path = ""
        self.open_export_btn.setVisible(False)
        self.copy_err_btn.setVisible(bool(error_code))
        if error_code:
            self.copy_err_btn.setToolTip(f"复制错误码与详情：{error_code}")

    def show_export_success(self, result: PlotExportResult) -> None:
        """Display non-blocking export success feedback with open-folder action."""

        summary = (
            f"✓ 已导出 {result.format.upper()} ({result.width_px}×{result.height_px}px)："
            f"{Path(result.output_path).name}"
        )
        self.task_label.setText(summary)
        self.task_label.setToolTip(
            f"导出成功：{result.output_path}\n"
            f"格式：{result.format.upper()} | 像素：{result.width_px} × {result.height_px}"
        )
        self._last_error_code = ""
        self._last_error_detail = ""
        self._last_export_path = result.output_path
        self.copy_err_btn.setVisible(False)
        self.open_export_btn.setToolTip(f"打开文件夹：{Path(result.output_path).parent}")
        self.open_export_btn.setVisible(True)

    def show_export_error(
        self,
        *,
        code: str,
        short_text: str,
        recovery_action: str,
        detail_text: str,
    ) -> None:
        """Display non-blocking export error feedback without modal dialogs."""

        self.task_label.setText(f"✕ 导出失败 [{code}] {short_text}（{recovery_action}）")
        self.task_label.setToolTip(
            f"[{code}] {short_text}\n建议：{recovery_action}\n详情：{detail_text}"
        )
        self._last_export_path = ""
        self.open_export_btn.setVisible(False)
        self._last_error_code = code
        self._last_error_detail = detail_text
        self.copy_err_btn.setVisible(True)
        self.copy_err_btn.setToolTip(f"复制错误码与详情：{code}")

    def _open_last_export_location(self) -> None:
        if not self._last_export_path:
            return
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self._last_export_path).parent)))

    def append_log(
        self,
        level: str,
        source: str,
        action: str,
        detail: str,
    ) -> None:
        now_text = datetime.now(UTC).strftime("%H:%M:%S")
        normalized = level.upper()
        level_display = _LEVEL_PREFIX.get(normalized, normalized)
        row = [
            QStandardItem(now_text),
            QStandardItem(level_display),
            QStandardItem(source),
            QStandardItem(action),
            QStandardItem(detail),
        ]
        for cell in row:
            cell.setEditable(False)
            cell.setToolTip(detail)
        self.log_model.appendRow(row)
        self.log_view.scrollToBottom()

    def clear_logs(self) -> None:
        self.log_model.removeRows(0, self.log_model.rowCount())

    def copy_logs_to_clipboard(self) -> None:
        lines: list[str] = []
        for row_idx in range(self.log_model.rowCount()):
            cols = [
                self.log_model.item(row_idx, col_idx).text()
                for col_idx in range(self.log_model.columnCount())
            ]
            lines.append("\t".join(cols))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(lines))

    def _copy_last_error(self) -> None:
        if not self._last_error_code:
            return
        payload = (
            f"{self._last_error_code}: {self._last_error_detail}"
            if self._last_error_detail
            else self._last_error_code
        )
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(payload)

    def _show_warnings_dialog(self) -> None:
        QMessageBox.information(
            self,
            f"解析与分析警告 ({len(self._warnings)})",
            "\n\n".join(self._warnings) if self._warnings else "当前无警告。",
        )

    def log_row_count(self) -> int:
        return self.log_model.rowCount()

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)
