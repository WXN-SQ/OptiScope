"""TI CCS/DSS online parameter tuning control panel with write confirmation."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from PySide6.QtCore import Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from bridge.base_bridge import (
    BridgeStatus,
    SymbolLimitSpec,
    SymbolReadResult,
    SymbolWriteResult,
)
from core.errors import ErrorCode
from ui.theme import ThemePalette, get_error_ui_mapping


class ConfirmWriteDialog(QDialog):
    """Mandatory high-risk second-confirmation dialog before DSP symbol write."""

    def __init__(
        self,
        *,
        mode: str,
        target_cpu: str,
        spec: SymbolLimitSpec,
        previous_value_text: str,
        new_value: float,
        verify_readback: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("确认写入 DSP 参数（高危操作）")
        self.setMinimumWidth(420)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        warning = QLabel(
            "⚠ 即将向目标控制器写入在线参数，请仔细核对以下信息后确认。",
            self,
        )
        warning.setProperty("role", "dangerBanner")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        form = QFormLayout()
        form.setSpacing(6)
        bounds = (
            f"[{spec.min_value if spec.min_value is not None else '-∞'}, "
            f"{spec.max_value if spec.max_value is not None else '+∞'}]"
        )
        unit_suffix = f" {spec.unit}" if spec.unit else ""
        symbol_desc = f"{spec.symbol}（{spec.description or spec.value_type}）"
        readback_desc = "是（verify_readback=True）" if verify_readback else "否"
        form.addRow("运行模式：", QLabel(mode.upper(), self))
        form.addRow("目标 CPU：", QLabel(target_cpu or "默认目标核", self))
        form.addRow("目标符号：", QLabel(symbol_desc, self))
        form.addRow("当前值：", QLabel(f"{previous_value_text}{unit_suffix}", self))
        form.addRow("新写入值：", QLabel(f"{new_value:g}{unit_suffix}", self))
        form.addRow("安全范围：", QLabel(f"{bounds} ({spec.value_type})", self))
        form.addRow("读回验证：", QLabel(readback_desc, self))
        layout.addLayout(form)

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel,
            self,
        )
        confirm_btn = buttons.button(QDialogButtonBox.StandardButton.Ok)
        if confirm_btn is not None:
            confirm_btn.setText("确认写入")
            confirm_btn.setProperty("danger", True)
        cancel_btn = buttons.button(QDialogButtonBox.StandardButton.Cancel)
        if cancel_btn is not None:
            cancel_btn.setText("取消")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)


class _SymbolRowControls:
    def __init__(
        self,
        spec: SymbolLimitSpec,
        current_label: QLabel,
        input_edit: QLineEdit,
        error_label: QLabel,
        read_btn: QPushButton,
        write_btn: QPushButton | None,
    ) -> None:
        self.spec = spec
        self.current_label = current_label
        self.input_edit = input_edit
        self.error_label = error_label
        self.read_btn = read_btn
        self.write_btn = write_btn


class DSSControlPanel(QWidget):
    """Right panel for TI CCS/DSS connection, guarded read/write, and history."""

    connect_requested = Signal(str, str)
    disconnect_requested = Signal()
    read_symbol_requested = Signal(str)
    write_symbol_requested = Signal(str, object)
    collapse_toggled = Signal(bool)

    def __init__(
        self,
        dss_config: Mapping[str, Any] | None = None,
        bridge_mode: str = "mock",
        writable_symbols: Sequence[SymbolLimitSpec] = (),
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._dss_config = dict(dss_config or {})
        self._mode = bridge_mode
        self._connected = False
        self._connecting = False
        self._target_cpu = str(self._dss_config.get("target_cpu") or "")
        self._collapsed = False
        self._symbol_rows: dict[str, _SymbolRowControls] = {}

        self._build_ui()
        self.set_writable_symbols(writable_symbols)
        self._sync_action_states()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 12, 12, 12)
        outer.setSpacing(6)

        header_frame = QFrame(self)
        header_frame.setProperty("panelCard", True)
        header_frame.setMinimumHeight(36)
        header_layout = QHBoxLayout(header_frame)
        header_layout.setContentsMargins(10, 4, 10, 4)
        header_layout.setSpacing(6)

        self.title_label = QLabel("TI CCS / DSS 在线调参", header_frame)
        self.title_label.setProperty("role", "panelTitle")
        header_layout.addWidget(self.title_label)

        self.mode_badge = QLabel(self._mode.upper(), header_frame)
        self.mode_badge.setProperty("role", "badge")
        header_layout.addWidget(self.mode_badge)

        header_layout.addStretch(1)

        self.conn_status_label = QLabel("○ 已断开", header_frame)
        self.conn_status_label.setProperty("role", "secondary")
        header_layout.addWidget(self.conn_status_label)

        self.collapse_btn = QToolButton(header_frame)
        self.collapse_btn.setText("折叠")
        self.collapse_btn.setToolTip("折叠或展开 DSS 调参面板")
        self.collapse_btn.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        header_layout.addWidget(self.collapse_btn)
        outer.addWidget(header_frame)

        self.body_scroll = QScrollArea(self)
        self.body_scroll.setWidgetResizable(True)
        outer.addWidget(self.body_scroll, 1)

        body = QWidget(self.body_scroll)
        self.body_scroll.setWidget(body)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(10)

        self.global_error_banner = QLabel("", body)
        self.global_error_banner.setProperty("role", "dangerBanner")
        self.global_error_banner.setWordWrap(True)
        self.global_error_banner.setVisible(False)
        body_layout.addWidget(self.global_error_banner)

        conn_group = QGroupBox("目标连接", body)
        conn_layout = QVBoxLayout(conn_group)
        conn_layout.setSpacing(8)
        conn_form = QFormLayout()
        conn_form.setSpacing(6)

        ccxml_row = QHBoxLayout()
        self.ccxml_edit = QLineEdit(str(self._dss_config.get("ccxml_path") or ""), conn_group)
        self.ccxml_edit.setPlaceholderText("可选（留空使用桥接默认配置）")
        ccxml_row.addWidget(self.ccxml_edit, 1)
        browse_ccxml = QToolButton(conn_group)
        browse_ccxml.setText("…")
        browse_ccxml.setToolTip("选择 .ccxml 目标配置文件")
        browse_ccxml.clicked.connect(self._browse_ccxml)
        ccxml_row.addWidget(browse_ccxml)
        conn_form.addRow(".ccxml：", ccxml_row)

        self.cpu_edit = QLineEdit(str(self._dss_config.get("target_cpu") or ""), conn_group)
        self.cpu_edit.setPlaceholderText("例如 C28xx_CPU1（可选）")
        conn_form.addRow("目标 CPU：", self.cpu_edit)
        conn_layout.addLayout(conn_form)

        conn_btns = QHBoxLayout()
        self.connect_btn = QPushButton("连接目标", conn_group)
        self.connect_btn.setProperty("primary", True)
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        conn_btns.addWidget(self.connect_btn)

        self.disconnect_btn = QPushButton("断开连接", conn_group)
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.clicked.connect(self.disconnect_requested.emit)
        conn_btns.addWidget(self.disconnect_btn)
        conn_layout.addLayout(conn_btns)
        body_layout.addWidget(conn_group)

        self.symbols_group = QGroupBox("白名单参数读写", body)
        self.symbols_layout = QVBoxLayout(self.symbols_group)
        self.symbols_layout.setSpacing(8)
        body_layout.addWidget(self.symbols_group)

        history_group = QGroupBox("本次会话改参历史", body)
        history_layout = QVBoxLayout(history_group)
        history_layout.setSpacing(6)

        hist_bar = QHBoxLayout()
        hist_bar.addStretch(1)
        copy_hist_btn = QToolButton(history_group)
        copy_hist_btn.setText("复制历史")
        copy_hist_btn.clicked.connect(self._copy_history)
        hist_bar.addWidget(copy_hist_btn)
        history_layout.addLayout(hist_bar)

        self.history_model = QStandardItemModel(self)
        self.history_model.setHorizontalHeaderLabels(
            ["时间", "模式/目标", "符号", "旧值", "请求值", "读回值", "校验", "结果/错误码"]
        )
        self.history_table = QTableView(history_group)
        self.history_table.setModel(self.history_model)
        self.history_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(24)
        self.history_table.setMinimumHeight(140)
        header = self.history_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        history_layout.addWidget(self.history_table)
        body_layout.addWidget(history_group)
        body_layout.addStretch(1)

        self.setMinimumSize(280, 520)

    def _browse_ccxml(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择 TI CCS 目标配置文件",
            self.ccxml_edit.text().strip(),
            "TI CCXML (*.ccxml);;所有文件 (*)",
        )
        if selected:
            self.ccxml_edit.setText(selected)

    def _on_connect_clicked(self) -> None:
        self.clear_global_error()
        self.connect_requested.emit(
            self.ccxml_edit.text().strip(),
            self.cpu_edit.text().strip(),
        )

    def set_collapsed(self, collapsed: bool) -> None:
        self._collapsed = collapsed
        self.body_scroll.setVisible(not collapsed)
        self.conn_status_label.setVisible(not collapsed)
        self.title_label.setText("DSS" if collapsed else "TI CCS / DSS 在线调参")
        self.collapse_btn.setText("展开" if collapsed else "折叠")
        if collapsed:
            self.setMinimumSize(110, 36)
            self.setMaximumWidth(132)
            self.setMaximumHeight(16777215)
        else:
            self.setMinimumSize(280, 520)
            self.setMaximumWidth(16777215)
            self.setMaximumHeight(16777215)
        self.collapse_toggled.emit(collapsed)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_writable_symbols(self, specs: Sequence[SymbolLimitSpec]) -> None:
        while self.symbols_layout.count():
            child = self.symbols_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        self._symbol_rows.clear()

        if not specs:
            empty = QLabel("当前配置没有可写白名单符号", self.symbols_group)
            empty.setProperty("role", "secondary")
            self.symbols_layout.addWidget(empty)
            return

        for spec in specs:
            card = QFrame(self.symbols_group)
            card.setProperty("workspaceBox", True)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 8, 8, 8)
            card_layout.setSpacing(4)

            title_row = QHBoxLayout()
            name_lbl = QLabel(f"{spec.symbol}", card)
            name_lbl.setProperty("role", "panelTitle")
            desc_text = spec.description or spec.value_type
            desc_lbl = QLabel(desc_text, card)
            desc_lbl.setProperty("role", "secondary")
            title_row.addWidget(name_lbl)
            title_row.addWidget(desc_lbl, 1)
            card_layout.addLayout(title_row)

            bounds = (
                f"[{spec.min_value if spec.min_value is not None else '-∞'}, "
                f"{spec.max_value if spec.max_value is not None else '+∞'}]"
            )
            unit_part = f" {spec.unit}" if spec.unit else ""
            meta_row = QHBoxLayout()
            current_lbl = QLabel("当前值：—", card)
            limit_lbl = QLabel(f"范围：{bounds}{unit_part} ({spec.value_type})", card)
            limit_lbl.setProperty("role", "secondary")
            meta_row.addWidget(current_lbl)
            meta_row.addStretch(1)
            meta_row.addWidget(limit_lbl)
            card_layout.addLayout(meta_row)

            edit_row = QHBoxLayout()
            input_edit = QLineEdit(card)
            input_edit.setPlaceholderText(f"输入新 {spec.value_type} 值")
            input_edit.setEnabled(spec.writable)
            edit_row.addWidget(input_edit, 1)

            read_btn = QPushButton("读取", card)
            read_btn.clicked.connect(
                lambda _checked=False, s=spec.symbol: self.read_symbol_requested.emit(s)
            )
            edit_row.addWidget(read_btn)

            write_btn: QPushButton | None = None
            if spec.writable:
                write_btn = QPushButton("写入", card)
                write_btn.setProperty("primary", True)
                write_btn.clicked.connect(
                    lambda _checked=False, s=spec.symbol: self._on_write_clicked(s)
                )
                edit_row.addWidget(write_btn)
            card_layout.addLayout(edit_row)

            err_lbl = QLabel("", card)
            err_lbl.setProperty("role", "dangerBanner")
            err_lbl.setWordWrap(True)
            err_lbl.setVisible(False)
            card_layout.addWidget(err_lbl)

            self._symbol_rows[spec.symbol] = _SymbolRowControls(
                spec=spec,
                current_label=current_lbl,
                input_edit=input_edit,
                error_label=err_lbl,
                read_btn=read_btn,
                write_btn=write_btn,
            )
            self.symbols_layout.addWidget(card)
        self._sync_action_states()

    def _validate_symbol_input(self, row: _SymbolRowControls) -> tuple[float | None, str]:
        spec = row.spec
        raw_text = row.input_edit.text().strip()
        if not raw_text:
            return None, "请输入要写入的数值"
        if spec.value_type == "int":
            try:
                parsed_int = int(raw_text)
            except ValueError:
                mapping = get_error_ui_mapping(ErrorCode.ERR_TYPE_MISMATCH.value)
                return None, f"{mapping.short_text}（需要整数）"
            if spec.min_value is not None and parsed_int < spec.min_value:
                mapping = get_error_ui_mapping(ErrorCode.ERR_VALUE_OUT_OF_RANGE.value)
                return None, f"{mapping.short_text}（不得小于 {spec.min_value}）"
            if spec.max_value is not None and parsed_int > spec.max_value:
                mapping = get_error_ui_mapping(ErrorCode.ERR_VALUE_OUT_OF_RANGE.value)
                return None, f"{mapping.short_text}（不得大于 {spec.max_value}）"
            return parsed_int, ""

        try:
            parsed = float(raw_text)
        except ValueError:
            mapping = get_error_ui_mapping(ErrorCode.ERR_TYPE_MISMATCH.value)
            return None, f"{mapping.short_text}：{mapping.recovery_action}"
        if not math.isfinite(parsed):
            mapping = get_error_ui_mapping(ErrorCode.ERR_TYPE_MISMATCH.value)
            return None, f"{mapping.short_text}：{mapping.recovery_action}"
        if spec.min_value is not None and parsed < spec.min_value:
            mapping = get_error_ui_mapping(ErrorCode.ERR_VALUE_OUT_OF_RANGE.value)
            return None, f"{mapping.short_text}（不得小于 {spec.min_value}）"
        if spec.max_value is not None and parsed > spec.max_value:
            mapping = get_error_ui_mapping(ErrorCode.ERR_VALUE_OUT_OF_RANGE.value)
            return None, f"{mapping.short_text}（不得大于 {spec.max_value}）"
        return parsed, ""

    def _set_row_error(self, symbol: str, message: str) -> None:
        row = self._symbol_rows.get(symbol)
        if row is None:
            return
        has_err = bool(message)
        row.input_edit.setProperty("error", has_err)
        row.input_edit.style().unpolish(row.input_edit)
        row.input_edit.style().polish(row.input_edit)
        row.error_label.setText(f"✕ {message}" if has_err else "")
        row.error_label.setVisible(has_err)

    def _on_write_clicked(self, symbol: str) -> None:
        row = self._symbol_rows.get(symbol)
        if row is None or not self._connected:
            return
        value, err = self._validate_symbol_input(row)
        if err or value is None:
            self._set_row_error(symbol, err)
            return
        self._set_row_error(symbol, "")

        dialog = ConfirmWriteDialog(
            mode=self._mode,
            target_cpu=self._target_cpu or self.cpu_edit.text().strip(),
            spec=row.spec,
            previous_value_text=row.current_label.text().replace("当前值：", ""),
            new_value=value,
            verify_readback=True,
            parent=self,
        )
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.write_symbol_requested.emit(symbol, value)

    def _sync_action_states(self) -> None:
        self.connect_btn.setEnabled((not self._connected) and (not self._connecting))
        self.disconnect_btn.setEnabled(self._connected and (not self._connecting))
        self.ccxml_edit.setEnabled((not self._connected) and (not self._connecting))
        self.cpu_edit.setEnabled((not self._connected) and (not self._connecting))
        for row in self._symbol_rows.values():
            row.read_btn.setEnabled(self._connected and (not self._connecting))
            if row.write_btn is not None:
                row.write_btn.setEnabled(
                    self._connected and (not self._connecting) and row.spec.writable
                )

    def set_connecting(self, connecting: bool) -> None:
        self._connecting = connecting
        if connecting:
            self.conn_status_label.setText("⏳ 正在连接…")
        self._sync_action_states()

    def set_bridge_status(self, status: BridgeStatus) -> None:
        self._connecting = False
        self._connected = status.connected
        self._mode = status.mode
        self._target_cpu = status.target_cpu or ""
        self.mode_badge.setText(status.mode.upper())
        if status.connected:
            cpu_info = f" ({status.target_cpu})" if status.target_cpu else ""
            self.conn_status_label.setText(f"● 已连接{cpu_info}")
            self.clear_global_error()
        else:
            self.conn_status_label.setText("○ 已断开")
        self._sync_action_states()

    def set_symbol_read_result(self, result: SymbolReadResult) -> None:
        row = self._symbol_rows.get(result.symbol)
        if row is None:
            return
        self._set_row_error(result.symbol, "")
        unit_suffix = f" {row.spec.unit}" if row.spec.unit else ""
        row.current_label.setText(f"当前值：{result.value:g}{unit_suffix}")
        if not row.input_edit.text().strip():
            row.input_edit.setText(f"{result.value:g}")

    def record_write_success(self, result: SymbolWriteResult) -> None:
        row = self._symbol_rows.get(result.symbol)
        if row is not None:
            self._set_row_error(result.symbol, "")
            unit_suffix = f" {row.spec.unit}" if row.spec.unit else ""
            shown = (
                result.readback_value
                if result.readback_value is not None
                else result.written_value
            )
            row.current_label.setText(f"当前值：{shown:g}{unit_suffix}")
        self._append_history(
            symbol=result.symbol,
            previous=f"{result.previous_value:g}",
            requested=f"{result.written_value:g}",
            readback="—" if result.readback_value is None else f"{result.readback_value:g}",
            verified="是" if result.verified else "否",
            outcome="✓ 成功",
        )

    def record_operation_error(
        self,
        *,
        symbol: str | None,
        requested_value: float | None,
        code: str,
        message: str,
    ) -> None:
        mapping = get_error_ui_mapping(code)
        if code in (
            ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value,
            ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value,
            ErrorCode.ERR_BRIDGE_CONNECT_FAILED.value,
            ErrorCode.ERR_BRIDGE_NOT_CONNECTED.value,
        ):
            self.set_global_error(code, message)
            if code == ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value:
                self._connected = False
                self.conn_status_label.setText("✕ 进程已退出")
                self._sync_action_states()
        elif symbol:
            self._set_row_error(
                symbol,
                f"[{code}] {mapping.short_text}（{mapping.recovery_action}）",
            )

        if symbol is not None and requested_value is not None:
            row = self._symbol_rows.get(symbol)
            prev_text = (
                row.current_label.text().replace("当前值：", "") if row is not None else "—"
            )
            self._append_history(
                symbol=symbol,
                previous=prev_text,
                requested=f"{requested_value:g}",
                readback="—",
                verified="否",
                outcome=f"✕ {code}",
            )

    def set_global_error(self, code: str, message: str) -> None:
        mapping = get_error_ui_mapping(code)
        detail = f"\n详情：{message}" if message else ""
        self.global_error_banner.setText(
            f"✕ [{code}] {mapping.short_text}\n建议：{mapping.recovery_action}{detail}"
        )
        self.global_error_banner.setVisible(True)

    def clear_global_error(self) -> None:
        self.global_error_banner.setVisible(False)
        self.global_error_banner.setText("")

    def _append_history(
        self,
        *,
        symbol: str,
        previous: str,
        requested: str,
        readback: str,
        verified: str,
        outcome: str,
    ) -> None:
        ts = datetime.now(UTC).strftime("%H:%M:%S")
        target = f"{self._mode.upper()}/{self._target_cpu or '-'}"
        items = [
            QStandardItem(ts),
            QStandardItem(target),
            QStandardItem(symbol),
            QStandardItem(previous),
            QStandardItem(requested),
            QStandardItem(readback),
            QStandardItem(verified),
            QStandardItem(outcome),
        ]
        for item in items:
            item.setEditable(False)
        self.history_model.appendRow(items)
        self.history_table.scrollToBottom()

    def _copy_history(self) -> None:
        lines: list[str] = []
        for row_idx in range(self.history_model.rowCount()):
            cols = [
                self.history_model.item(row_idx, col_idx).text()
                for col_idx in range(self.history_model.columnCount())
            ]
            lines.append("\t".join(cols))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(lines))

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)
