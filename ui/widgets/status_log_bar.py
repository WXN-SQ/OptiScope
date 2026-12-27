"""Bottom status bar with clickable Bridge/MCP pills and dockable session log panel."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import (
    QModelIndex,
    QPersistentModelIndex,
    QSortFilterProxyModel,
    Qt,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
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
from ui.theme import ThemePalette, format_local_timestamp

_LEVEL_PREFIX: dict[str, str] = {
    "INFO": "ℹ INFO",
    "SUCCESS": "✓ OK",
    "WARNING": "⚠ WARN",
    "ERROR": "✕ ERROR",
}
_ROLE_RAW_LEVEL = Qt.ItemDataRole.UserRole + 1
_ROLE_FULL_LOCAL_TS = Qt.ItemDataRole.UserRole + 2


class _LogLevelFilterProxy(QSortFilterProxyModel):
    """Filter session log rows by selected level."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._level_filter = "ALL"

    def set_level_filter(self, level: str) -> None:
        begin_fn = getattr(self, "beginFilterChange", None)
        end_fn = getattr(self, "endFilterChange", None)
        if callable(begin_fn) and callable(end_fn):
            begin_fn()
            self._level_filter = level.upper()
            end_fn()
        else:
            self._level_filter = level.upper()
            self.invalidateFilter()

    def filterAcceptsRow(
        self,
        source_row: int,
        source_parent: QModelIndex | QPersistentModelIndex,
    ) -> bool:
        if self._level_filter == "ALL":
            return True
        source = self.sourceModel()
        if source is None:
            return True
        idx = source.index(source_row, 1, source_parent)
        raw_level = idx.data(_ROLE_RAW_LEVEL)
        return str(raw_level or "").upper() == self._level_filter


class SessionLogPanel(QWidget):
    """Dock content panel hosting the filterable local-timezone session event log."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._build_ui()

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)
        layout.setSpacing(4)

        bar = QHBoxLayout()
        bar.setSpacing(6)

        filter_lbl = QLabel("级别：", self)
        filter_lbl.setProperty("role", "secondary")
        bar.addWidget(filter_lbl)

        self.level_combo = QComboBox(self)
        self.level_combo.addItem("全部", "ALL")
        self.level_combo.addItem("INFO", "INFO")
        self.level_combo.addItem("SUCCESS", "SUCCESS")
        self.level_combo.addItem("WARNING", "WARNING")
        self.level_combo.addItem("ERROR", "ERROR")
        self.level_combo.currentIndexChanged.connect(self._on_filter_changed)
        bar.addWidget(self.level_combo)

        bar.addStretch(1)

        self.copy_log_btn = QToolButton(self)
        self.copy_log_btn.setText("复制日志")
        self.copy_log_btn.setToolTip("复制全部会话日志（含完整本地时间戳）")
        self.copy_log_btn.clicked.connect(self.copy_logs_to_clipboard)
        bar.addWidget(self.copy_log_btn)

        self.clear_log_btn = QToolButton(self)
        self.clear_log_btn.setText("清空日志")
        self.clear_log_btn.setToolTip("清空当前 UI 会话日志")
        self.clear_log_btn.clicked.connect(self._confirm_clear_logs)
        bar.addWidget(self.clear_log_btn)

        layout.addLayout(bar)

        self.log_model = QStandardItemModel(self)
        self.log_model.setHorizontalHeaderLabels(
            ["时间", "级别", "来源", "动作", "结果 / 详情"]
        )

        self.proxy_model = _LogLevelFilterProxy(self)
        self.proxy_model.setSourceModel(self.log_model)

        self.log_view = QTableView(self)
        self.log_view.setModel(self.proxy_model)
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
        self.setMinimumSize(300, 96)

    def _on_filter_changed(self) -> None:
        self.proxy_model.set_level_filter(str(self.level_combo.currentData() or "ALL"))

    def append_log(
        self,
        level: str,
        source: str,
        action: str,
        detail: str,
    ) -> None:
        short_ts, full_iso = format_local_timestamp()
        normalized = level.upper()
        level_display = _LEVEL_PREFIX.get(normalized, normalized)

        ts_item = QStandardItem(short_ts)
        ts_item.setEditable(False)
        ts_item.setToolTip(full_iso)
        ts_item.setData(full_iso, _ROLE_FULL_LOCAL_TS)

        level_item = QStandardItem(level_display)
        level_item.setEditable(False)
        level_item.setData(normalized, _ROLE_RAW_LEVEL)
        level_item.setToolTip(detail)

        src_item = QStandardItem(source)
        src_item.setEditable(False)
        src_item.setToolTip(detail)

        act_item = QStandardItem(action)
        act_item.setEditable(False)
        act_item.setToolTip(detail)

        detail_item = QStandardItem(detail)
        detail_item.setEditable(False)
        detail_item.setToolTip(detail)

        self.log_model.appendRow([ts_item, level_item, src_item, act_item, detail_item])
        self.log_view.scrollToBottom()

    def _confirm_clear_logs(self) -> None:
        if self.log_model.rowCount() == 0:
            return
        answer = QMessageBox.question(
            self,
            "清空会话日志",
            "确认清空当前界面中的会话日志吗？（不影响底层协议日志）",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            self.clear_logs()

    def clear_logs(self) -> None:
        self.log_model.removeRows(0, self.log_model.rowCount())

    def copy_logs_to_clipboard(self) -> None:
        lines: list[str] = []
        for row_idx in range(self.log_model.rowCount()):
            ts_cell = self.log_model.item(row_idx, 0)
            full_ts = str(ts_cell.data(_ROLE_FULL_LOCAL_TS) or ts_cell.text())
            cols = [full_ts] + [
                self.log_model.item(row_idx, col_idx).text()
                for col_idx in range(1, self.log_model.columnCount())
            ]
            lines.append("\t".join(cols))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(lines))

    def log_row_count(self) -> int:
        return self.log_model.rowCount()

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)


class StatusLogBar(QFrame):
    """Compact 28px bottom bar with clickable Bridge/MCP pills and shared log API."""

    bridge_clicked = Signal()
    mcp_clicked = Signal()
    log_panel_requested = Signal()
    collapse_toggled = Signal(bool)

    def __init__(
        self,
        *,
        bridge_enabled: bool = False,
        bridge_mode: str = "mock",
        mcp_enabled: bool = True,
        session_log_panel: SessionLogPanel | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setProperty("role", "statusBar")
        self.setFixedHeight(28)
        self._warnings: list[str] = []
        self._last_error_code = ""
        self._last_error_detail = ""
        self._last_export_path = ""
        self._session_log_panel = session_log_panel or SessionLogPanel(self)
        if session_log_panel is None:
            self._session_log_panel.hide()

        self._build_ui()
        self.set_bridge_status(
            enabled=bridge_enabled,
            connected=False,
            mode=bridge_mode,
            target_cpu=None,
        )
        self.set_mcp_status(enabled=mcp_enabled, running=False)

    @property
    def session_log_panel(self) -> SessionLogPanel:
        return self._session_log_panel

    @property
    def log_model(self) -> QStandardItemModel:
        return self._session_log_panel.log_model

    @property
    def log_view(self) -> QTableView:
        return self._session_log_panel.log_view

    def _build_ui(self) -> None:
        top_bar = QHBoxLayout(self)
        top_bar.setContentsMargins(8, 2, 8, 2)
        top_bar.setSpacing(8)

        self.bridge_label = QToolButton(self)
        self.bridge_label.setProperty("role", "statusPill")
        self.bridge_label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.bridge_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.bridge_label.setAccessibleName("Bridge 状态胶囊，点击前往 CCS / DSS 在线调试页")
        self.bridge_label.clicked.connect(self.bridge_clicked.emit)
        top_bar.addWidget(self.bridge_label)

        self.mcp_label = QToolButton(self)
        self.mcp_label.setProperty("role", "statusPill")
        self.mcp_label.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.mcp_label.setCursor(Qt.CursorShape.PointingHandCursor)
        self.mcp_label.setAccessibleName("MCP 状态胶囊，点击前往 MCP 服务与接入页")
        self.mcp_label.clicked.connect(self.mcp_clicked.emit)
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
        self.open_export_btn.setText("打开位置")
        self.open_export_btn.setVisible(False)
        self.open_export_btn.clicked.connect(self._open_last_export_location)
        top_bar.addWidget(self.open_export_btn)

        self.copy_err_btn = QToolButton(self)
        self.copy_err_btn.setText("复制错误")
        self.copy_err_btn.setVisible(False)
        self.copy_err_btn.clicked.connect(self._copy_last_error)
        top_bar.addWidget(self.copy_err_btn)

        self.open_log_btn = QToolButton(self)
        self.open_log_btn.setText("会话日志")
        self.open_log_btn.setToolTip("打开并聚焦会话日志面板（Ctrl+Shift+5）")
        self.open_log_btn.clicked.connect(self.log_panel_requested.emit)
        top_bar.addWidget(self.open_log_btn)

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
            self.bridge_label.setToolTip(
                "Bridge 当前在配置中关闭；点击前往 CCS / DSS 在线调试页查看配置路径与说明"
            )
            return
        if connected:
            cpu_part = f" / {target_cpu}" if target_cpu else ""
            self.bridge_label.setText(f"● Bridge：已连接（{mode_tag}{cpu_part}）")
            self.bridge_label.setToolTip(
                f"当前已连接目标（{mode_tag}）；点击前往 CCS / DSS 在线调试页"
            )
        else:
            self.bridge_label.setText(f"○ Bridge：已断开（{mode_tag}）")
            self.bridge_label.setToolTip(
                f"Bridge 已启用但未连接（{mode_tag}）；点击前往 CCS / DSS 在线调试页"
            )

    def set_mcp_status(
        self,
        *,
        enabled: bool,
        running: bool = False,
        self_test_passed: bool | None = None,
    ) -> None:
        if not enabled:
            self.mcp_label.setText("□ MCP：配置关闭")
            self.mcp_label.setToolTip(
                "configs/app_config.yaml 中 enable_mcp_server=false；点击前往 MCP 服务与接入页"
            )
        elif running:
            self.mcp_label.setText("■ MCP：运行中")
            self.mcp_label.setToolTip("已确认 MCP 服务运行中；点击前往 MCP 服务与接入页")
        elif self_test_passed is True:
            self.mcp_label.setText("✓ MCP：自检通过")
            self.mcp_label.setToolTip("本机 MCP 自检已通过；点击前往 MCP 服务与接入页")
        elif self_test_passed is False:
            self.mcp_label.setText("✕ MCP：自检失败")
            self.mcp_label.setToolTip("本机 MCP 自检失败；点击前往 MCP 服务与接入页查看详情")
        else:
            self.mcp_label.setText("■ MCP：已启用")
            self.mcp_label.setToolTip(
                "配置已启用 MCP（--mcp --transport stdio）；点击前往 MCP 服务与接入页"
            )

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
        self._session_log_panel.append_log(level, source, action, detail)

    def clear_logs(self) -> None:
        self._session_log_panel.clear_logs()

    def copy_logs_to_clipboard(self) -> None:
        self._session_log_panel.copy_logs_to_clipboard()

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
        return self._session_log_panel.log_row_count()

    def apply_theme(self, theme: ThemePalette) -> None:
        self._session_log_panel.apply_theme(theme)
        self.style().unpolish(self)
        self.style().polish(self)
