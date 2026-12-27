"""TI CCS/DSS online parameter tuning page with write confirmation and local time."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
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
from ui.theme import ThemePalette, format_local_timestamp, get_error_ui_mapping

_ROLE_FULL_LOCAL_TS = Qt.ItemDataRole.UserRole + 1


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
        self.setMinimumWidth(400)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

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
    """Top-level page for TI CCS/DSS connection, guarded read/write, and history."""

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
        *,
        enabled: bool = True,
        config_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._dss_config = dict(dss_config or {})
        self._mode = bridge_mode
        self._enabled = enabled
        self._config_path = str(config_path) if config_path else "configs/app_config.yaml"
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
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # Page header
        header_row = QHBoxLayout()
        header_row.setSpacing(8)

        self.title_label = QLabel("CCS / DSS 在线调试", self)
        self.title_label.setProperty("role", "pageTitle")
        header_row.addWidget(self.title_label)

        self.feature_badge = QLabel(
            "功能已启用" if self._enabled else "功能关闭", self
        )
        self.feature_badge.setProperty("role", "badge")
        header_row.addWidget(self.feature_badge)

        self.mode_badge = QLabel(self._mode.upper(), self)
        self.mode_badge.setProperty("role", "badge")
        header_row.addWidget(self.mode_badge)

        header_row.addStretch(1)

        self.conn_status_label = QLabel(
            "○ 已断开" if self._enabled else "○ 功能关闭", self
        )
        self.conn_status_label.setProperty("role", "secondary")
        header_row.addWidget(self.conn_status_label)

        self.open_cfg_btn = QPushButton("查看配置位置", self)
        self.open_cfg_btn.setToolTip(f"打开生效配置目录：{self._config_path}")
        self.open_cfg_btn.clicked.connect(self._open_config_location)
        header_row.addWidget(self.open_cfg_btn)
        outer.addLayout(header_row)

        cfg_hint = QLabel(f"生效配置文件：{self._config_path}", self)
        cfg_hint.setProperty("role", "secondary")
        cfg_hint.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        outer.addWidget(cfg_hint)

        self.disabled_banner = QLabel(
            "⚠ 当前配置 features.enable_dss_bridge=false，CCS/DSS 桥接已关闭。"
            "如需启用，请在外部编辑 app_config.yaml 将 enable_dss_bridge 设为 true 并重启软件"
            "（UI 不直接修改配置文件）。",
            self,
        )
        self.disabled_banner.setProperty("role", "warningBanner")
        self.disabled_banner.setWordWrap(True)
        self.disabled_banner.setVisible(not self._enabled)
        outer.addWidget(self.disabled_banner)

        self.global_error_banner = QLabel("", self)
        self.global_error_banner.setProperty("role", "dangerBanner")
        self.global_error_banner.setWordWrap(True)
        self.global_error_banner.setVisible(False)
        outer.addWidget(self.global_error_banner)

        self.body_scroll = QScrollArea(self)
        self.body_scroll.setWidgetResizable(True)
        outer.addWidget(self.body_scroll, 1)

        body = QWidget(self.body_scroll)
        self.body_scroll.setWidget(body)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 4, 0)
        body_layout.setSpacing(10)

        # Section 1: Connection
        conn_card = QFrame(body)
        conn_card.setProperty("panelCard", True)
        conn_layout = QVBoxLayout(conn_card)
        conn_layout.setContentsMargins(10, 8, 10, 8)
        conn_layout.setSpacing(6)

        conn_title = QLabel("目标连接配置", conn_card)
        conn_title.setProperty("role", "sectionTitle")
        conn_layout.addWidget(conn_title)

        conn_form = QFormLayout()
        conn_form.setSpacing(6)

        ccxml_row = QHBoxLayout()
        self.ccxml_edit = QLineEdit(str(self._dss_config.get("ccxml_path") or ""), conn_card)
        self.ccxml_edit.setPlaceholderText("可选（留空使用桥接默认配置）")
        ccxml_row.addWidget(self.ccxml_edit, 1)
        self.browse_ccxml_btn = QToolButton(conn_card)
        self.browse_ccxml_btn.setText("…")
        self.browse_ccxml_btn.setToolTip("选择 .ccxml 目标配置文件")
        self.browse_ccxml_btn.clicked.connect(self._browse_ccxml)
        ccxml_row.addWidget(self.browse_ccxml_btn)
        conn_form.addRow(".ccxml：", ccxml_row)

        self.cpu_edit = QLineEdit(str(self._dss_config.get("target_cpu") or ""), conn_card)
        self.cpu_edit.setPlaceholderText("例如 C28xx_CPU1（可选）")
        conn_form.addRow("目标 CPU：", self.cpu_edit)
        conn_layout.addLayout(conn_form)

        conn_btns = QHBoxLayout()
        self.connect_btn = QPushButton("连接目标", conn_card)
        self.connect_btn.setProperty("primary", True)
        self.connect_btn.clicked.connect(self._on_connect_clicked)
        conn_btns.addWidget(self.connect_btn)

        self.disconnect_btn = QPushButton("断开连接", conn_card)
        self.disconnect_btn.setEnabled(False)
        self.disconnect_btn.clicked.connect(self.disconnect_requested.emit)
        conn_btns.addWidget(self.disconnect_btn)
        conn_btns.addStretch(1)
        conn_layout.addLayout(conn_btns)
        body_layout.addWidget(conn_card)

        # Section 2: Whitelisted symbols
        sym_card = QFrame(body)
        sym_card.setProperty("panelCard", True)
        self.symbols_outer_layout = QVBoxLayout(sym_card)
        self.symbols_outer_layout.setContentsMargins(10, 8, 10, 8)
        self.symbols_outer_layout.setSpacing(6)
        sym_title = QLabel("白名单参数读写（写入需人工二次确认与读回验证）", sym_card)
        sym_title.setProperty("role", "sectionTitle")
        self.symbols_outer_layout.addWidget(sym_title)

        self.symbols_container = QWidget(sym_card)
        self.symbols_layout = QVBoxLayout(self.symbols_container)
        self.symbols_layout.setContentsMargins(0, 0, 0, 0)
        self.symbols_layout.setSpacing(6)
        self.symbols_outer_layout.addWidget(self.symbols_container)
        body_layout.addWidget(sym_card)

        # Section 3: Tuning history (local timezone)
        hist_card = QFrame(body)
        hist_card.setProperty("panelCard", True)
        history_layout = QVBoxLayout(hist_card)
        history_layout.setContentsMargins(10, 8, 10, 8)
        history_layout.setSpacing(6)

        hist_bar = QHBoxLayout()
        hist_title = QLabel("本次会话改参历史", hist_card)
        hist_title.setProperty("role", "sectionTitle")
        hist_bar.addWidget(hist_title)
        hist_bar.addStretch(1)
        copy_hist_btn = QToolButton(hist_card)
        copy_hist_btn.setText("复制历史")
        copy_hist_btn.clicked.connect(self._copy_history)
        hist_bar.addWidget(copy_hist_btn)
        history_layout.addLayout(hist_bar)

        self.history_model = QStandardItemModel(self)
        self.history_model.setHorizontalHeaderLabels(
            ["时间", "模式/目标", "符号", "旧值", "请求值", "读回值", "校验", "结果/错误码"]
        )
        self.history_table = QTableView(hist_card)
        self.history_table.setModel(self.history_model)
        self.history_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.history_table.setAlternatingRowColors(True)
        self.history_table.verticalHeader().setVisible(False)
        self.history_table.verticalHeader().setDefaultSectionSize(24)
        self.history_table.setMinimumHeight(130)
        header = self.history_table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setStretchLastSection(True)
        history_layout.addWidget(self.history_table)
        body_layout.addWidget(hist_card)
        body_layout.addStretch(1)

    def focus_entry_widget(self) -> None:
        if self._enabled and self.connect_btn.isEnabled():
            self.connect_btn.setFocus(Qt.FocusReason.OtherFocusReason)
        else:
            self.open_cfg_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _open_config_location(self) -> None:
        cfg_path = Path(self._config_path)
        folder = cfg_path.parent if cfg_path.exists() else Path.cwd()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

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
        if not self._enabled:
            return
        self.clear_global_error()
        self.connect_requested.emit(
            self.ccxml_edit.text().strip(),
            self.cpu_edit.text().strip(),
        )

    def set_collapsed(self, collapsed: bool) -> None:
        """Backward-compatible state hook (DSS now lives on its own full page)."""

        self._collapsed = bool(collapsed)
        self.collapse_toggled.emit(self._collapsed)

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_writable_symbols(self, specs: Sequence[SymbolLimitSpec]) -> None:
        while self.symbols_layout.count():
            child = self.symbols_layout.takeAt(0)
            if child.widget() is not None:
                child.widget().deleteLater()
        self._symbol_rows.clear()

        if not specs:
            empty = QLabel("当前配置没有可写白名单符号", self.symbols_container)
            empty.setProperty("role", "secondary")
            self.symbols_layout.addWidget(empty)
            return

        for spec in specs:
            card = QFrame(self.symbols_container)
            card.setProperty("workspaceBox", True)
            card_layout = QVBoxLayout(card)
            card_layout.setContentsMargins(8, 6, 8, 6)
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
            input_edit.setEnabled(self._enabled and spec.writable)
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
        if row is None or not self._connected or not self._enabled:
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
        else:
            row.input_edit.setFocus(Qt.FocusReason.OtherFocusReason)

    def _sync_action_states(self) -> None:
        can_connect = self._enabled and (not self._connected) and (not self._connecting)
        can_interact = self._enabled and self._connected and (not self._connecting)
        self.connect_btn.setEnabled(can_connect)
        self.disconnect_btn.setEnabled(can_interact)
        self.ccxml_edit.setEnabled(can_connect)
        self.browse_ccxml_btn.setEnabled(can_connect)
        self.cpu_edit.setEnabled(can_connect)
        if not self._enabled:
            disabled_tip = "Bridge 功能未在 app_config.yaml 中启用"
            self.connect_btn.setToolTip(disabled_tip)
        else:
            self.connect_btn.setToolTip("连接配置的 TI CCS/DSS 或 Mock 目标")
        for row in self._symbol_rows.values():
            row.input_edit.setEnabled(self._enabled and row.spec.writable)
            row.read_btn.setEnabled(can_interact)
            if row.write_btn is not None:
                row.write_btn.setEnabled(can_interact and row.spec.writable)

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
        if not self._enabled:
            self.conn_status_label.setText("○ 功能关闭")
        elif status.connected:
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
        short_ts, full_iso = format_local_timestamp()
        target = f"{self._mode.upper()}/{self._target_cpu or '-'}"

        ts_item = QStandardItem(short_ts)
        ts_item.setEditable(False)
        ts_item.setToolTip(full_iso)
        ts_item.setData(full_iso, _ROLE_FULL_LOCAL_TS)

        other_items = [
            QStandardItem(target),
            QStandardItem(symbol),
            QStandardItem(previous),
            QStandardItem(requested),
            QStandardItem(readback),
            QStandardItem(verified),
            QStandardItem(outcome),
        ]
        for item in other_items:
            item.setEditable(False)
        self.history_model.appendRow([ts_item, *other_items])
        self.history_table.scrollToBottom()

    def _copy_history(self) -> None:
        lines: list[str] = []
        for row_idx in range(self.history_model.rowCount()):
            ts_item = self.history_model.item(row_idx, 0)
            full_ts = str(ts_item.data(_ROLE_FULL_LOCAL_TS) or ts_item.text())
            cols = [full_ts] + [
                self.history_model.item(row_idx, col_idx).text()
                for col_idx in range(1, self.history_model.columnCount())
            ]
            lines.append("\t".join(cols))
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText("\n".join(lines))

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)
