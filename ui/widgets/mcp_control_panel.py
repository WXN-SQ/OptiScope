"""Top-level MCP Service & Integration page (zero imports from agent/fastmcp/mcp)."""

from __future__ import annotations

import json
import sys
from pathlib import Path

from PySide6.QtCore import QProcess, QProcessEnvironment, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QStandardItem, QStandardItemModel
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.version import APP_VERSION
from ui.theme import ThemePalette

FROZEN_MCP_TOOLS: tuple[tuple[str, str, str], ...] = (
    ("inspect_data_file", "阶跃数据", "检查单个数据文件与解析元信息"),
    ("analyze_step_response", "阶跃数据", "批量分析阶跃响应与指标"),
    ("plot_and_export", "阶跃数据", "通过 Agg 导出 PNG/SVG"),
    ("ccs_connect", "CCS / DSS", "连接配置或指定目标"),
    ("ccs_status", "CCS / DSS", "查询连接与可写白名单"),
    ("ccs_read_symbol", "CCS / DSS", "读取合法数值符号"),
    ("ccs_write_symbol", "CCS / DSS", "经显式确认写白名单符号并读回验证"),
)


class MCPControlPanel(QWidget):
    """Top-level page displaying MCP config status, 7 tools, STDIO JSON, and self-test."""

    status_message = Signal(str)
    self_test_finished = Signal(bool, str)

    def __init__(
        self,
        *,
        mcp_enabled: bool = True,
        config_path: str | Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._mcp_enabled = mcp_enabled
        self._config_path = str(config_path) if config_path else ""
        self._process: QProcess | None = None
        self._last_diagnostics = ""

        self._build_ui()
        self._refresh_previews()

    def _detect_default_executable(self) -> tuple[str, bool]:
        if getattr(sys, "frozen", False):
            return str(Path(sys.executable).resolve()), True
        default_exe = Path(r"C:\OptiScope\OptiScope.exe")
        if default_exe.exists():
            return str(default_exe), True
        return str(default_exe), False

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(12, 10, 12, 10)
        outer.setSpacing(8)

        # Page header
        header = QHBoxLayout()
        header.setSpacing(8)

        self.title_label = QLabel("MCP 服务与接入", self)
        self.title_label.setProperty("role", "pageTitle")
        header.addWidget(self.title_label)

        self.version_badge = QLabel(f"v{APP_VERSION}", self)
        self.version_badge.setProperty("role", "badge")
        header.addWidget(self.version_badge)

        self.config_badge = QLabel(
            "配置已启用" if self._mcp_enabled else "配置关闭", self
        )
        self.config_badge.setProperty("role", "badge")
        header.addWidget(self.config_badge)

        header.addStretch(1)

        self.runtime_status_label = QLabel("运行状态：未自检", self)
        self.runtime_status_label.setProperty("role", "secondary")
        header.addWidget(self.runtime_status_label)
        outer.addLayout(header)

        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        outer.addWidget(scroll, 1)

        body = QWidget(scroll)
        scroll.setWidget(body)
        body_layout = QVBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 4, 0)
        body_layout.setSpacing(10)

        # Block 1: Local STDIO Command & Paths
        cmd_card = QFrame(body)
        cmd_card.setProperty("panelCard", True)
        cmd_layout = QVBoxLayout(cmd_card)
        cmd_layout.setContentsMargins(10, 8, 10, 8)
        cmd_layout.setSpacing(6)

        cmd_title = QLabel("1. 本机 STDIO 接入命令", cmd_card)
        cmd_title.setProperty("role", "sectionTitle")
        cmd_layout.addWidget(cmd_title)

        default_exe, detected = self._detect_default_executable()
        form = QFormLayout()
        form.setSpacing(6)

        exe_row = QHBoxLayout()
        self.exe_edit = QLineEdit(default_exe, cmd_card)
        self.exe_edit.textChanged.connect(self._refresh_previews)
        exe_row.addWidget(self.exe_edit, 1)
        browse_exe = QToolButton(cmd_card)
        browse_exe.setText("…")
        browse_exe.setToolTip("选择本机 OptiScope.exe 路径")
        browse_exe.clicked.connect(self._browse_exe)
        exe_row.addWidget(browse_exe)
        form.addRow("程序路径：", exe_row)

        cfg_row = QHBoxLayout()
        self.cfg_edit = QLineEdit(self._config_path, cmd_card)
        self.cfg_edit.setPlaceholderText("可选（留空使用安装目录默认配置）")
        self.cfg_edit.textChanged.connect(self._refresh_previews)
        cfg_row.addWidget(self.cfg_edit, 1)
        browse_cfg = QToolButton(cmd_card)
        browse_cfg.setText("…")
        browse_cfg.setToolTip("选择可选的 app_config.yaml 路径")
        browse_cfg.clicked.connect(self._browse_config)
        cfg_row.addWidget(browse_cfg)
        form.addRow("配置文件：", cfg_row)

        self.cmd_preview = QLineEdit(cmd_card)
        self.cmd_preview.setReadOnly(True)
        form.addRow("标准命令：", self.cmd_preview)
        cmd_layout.addLayout(form)

        note = QLabel(
            "规范参数：--mcp --transport stdio（豆包图形化表单逐项填写时依次输入 "
            "--mcp、--transport、stdio；CLI 同时向下兼容 --mcp --stdio 别名）。",
            cmd_card,
        )
        note.setProperty("role", "secondary")
        note.setWordWrap(True)
        cmd_layout.addWidget(note)

        self.exe_warn_label = QLabel(
            "⚠ 当前未在默认目录检测到 OptiScope.exe，已使用默认模板路径；"
            "请按本机实际安装路径调整后再复制到客户端。",
            cmd_card,
        )
        self.exe_warn_label.setProperty("role", "warningBanner")
        self.exe_warn_label.setWordWrap(True)
        self.exe_warn_label.setVisible(not detected)
        cmd_layout.addWidget(self.exe_warn_label)
        body_layout.addWidget(cmd_card)

        # Block 2: Client JSON Templates
        tpl_card = QFrame(body)
        tpl_card.setProperty("panelCard", True)
        tpl_layout = QVBoxLayout(tpl_card)
        tpl_layout.setContentsMargins(10, 8, 10, 8)
        tpl_layout.setSpacing(6)

        tpl_header = QHBoxLayout()
        tpl_title = QLabel("2. AI 客户端 STDIO JSON 配置模板", tpl_card)
        tpl_title.setProperty("role", "sectionTitle")
        tpl_header.addWidget(tpl_title)
        tpl_header.addStretch(1)

        self.copy_doubao_btn = QPushButton("复制豆包 JSON", tpl_card)
        self.copy_doubao_btn.setProperty("primary", True)
        self.copy_doubao_btn.setToolTip("复制适用于豆包 STDIO MCP 的 JSON 配置")
        self.copy_doubao_btn.clicked.connect(lambda: self._copy_client_json("doubao"))
        tpl_header.addWidget(self.copy_doubao_btn)

        self.copy_cursor_btn = QPushButton("复制 Cursor JSON", tpl_card)
        self.copy_cursor_btn.setToolTip("复制适用于 Cursor / Claude Desktop 的 STDIO JSON 配置")
        self.copy_cursor_btn.clicked.connect(lambda: self._copy_client_json("cursor"))
        tpl_header.addWidget(self.copy_cursor_btn)
        tpl_layout.addLayout(tpl_header)

        self.json_preview = QPlainTextEdit(tpl_card)
        self.json_preview.setReadOnly(True)
        self.json_preview.setMaximumHeight(130)
        tpl_layout.addWidget(self.json_preview)
        body_layout.addWidget(tpl_card)

        # Block 3: 7 Frozen Tools & Self-Test
        tools_card = QFrame(body)
        tools_card.setProperty("panelCard", True)
        tools_layout = QVBoxLayout(tools_card)
        tools_layout.setContentsMargins(10, 8, 10, 8)
        tools_layout.setSpacing(6)

        tools_bar = QHBoxLayout()
        tools_title = QLabel(
            f"3. 冻结工具清单（共 {len(FROZEN_MCP_TOOLS)} 项）与本机自检",
            tools_card,
        )
        tools_title.setProperty("role", "sectionTitle")
        tools_bar.addWidget(tools_title)
        tools_bar.addStretch(1)

        self.self_test_btn = QPushButton("运行本机 MCP 自检", tools_card)
        self.self_test_btn.setProperty("primary", True)
        self.self_test_btn.setToolTip("以子进程运行 --mcp --smoke-test 校验 7 工具、版本与懒加载")
        self.self_test_btn.clicked.connect(self.run_self_test)
        tools_bar.addWidget(self.self_test_btn)

        self.copy_diag_btn = QPushButton("复制诊断", tools_card)
        self.copy_diag_btn.setVisible(False)
        self.copy_diag_btn.clicked.connect(self._copy_diagnostics)
        tools_bar.addWidget(self.copy_diag_btn)

        self.open_cfg_dir_btn = QPushButton("打开配置目录", tools_card)
        self.open_cfg_dir_btn.setVisible(False)
        self.open_cfg_dir_btn.clicked.connect(self._open_config_dir)
        tools_bar.addWidget(self.open_cfg_dir_btn)
        tools_layout.addLayout(tools_bar)

        self.self_test_banner = QLabel("", tools_card)
        self.self_test_banner.setWordWrap(True)
        self.self_test_banner.setVisible(False)
        tools_layout.addWidget(self.self_test_banner)

        self.self_test_output = QPlainTextEdit(tools_card)
        self.self_test_output.setReadOnly(True)
        self.self_test_output.setMaximumHeight(90)
        self.self_test_output.setVisible(False)
        tools_layout.addWidget(self.self_test_output)

        self.tools_model = QStandardItemModel(self)
        self.tools_model.setHorizontalHeaderLabels(["#", "工具名称", "分类", "功能说明"])
        for idx, (tool_name, category, desc) in enumerate(FROZEN_MCP_TOOLS, start=1):
            row = [
                QStandardItem(str(idx)),
                QStandardItem(tool_name),
                QStandardItem(category),
                QStandardItem(desc),
            ]
            for cell in row:
                cell.setEditable(False)
            self.tools_model.appendRow(row)

        self.tools_table = QTableView(tools_card)
        self.tools_table.setModel(self.tools_model)
        self.tools_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        self.tools_table.setAlternatingRowColors(True)
        self.tools_table.verticalHeader().setVisible(False)
        self.tools_table.verticalHeader().setDefaultSectionSize(24)
        self.tools_table.setMinimumHeight(196)
        hdr = self.tools_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        tools_layout.addWidget(self.tools_table)

        body_layout.addWidget(tools_card)
        body_layout.addStretch(1)

    def focus_entry_widget(self) -> None:
        self.copy_doubao_btn.setFocus(Qt.FocusReason.OtherFocusReason)

    def _browse_exe(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择 OptiScope.exe",
            self.exe_edit.text().strip(),
            "可执行文件 (*.exe);;所有文件 (*)",
        )
        if selected:
            self.exe_edit.setText(selected)

    def _browse_config(self) -> None:
        selected, _ = QFileDialog.getOpenFileName(
            self,
            "选择 app_config.yaml",
            self.cfg_edit.text().strip(),
            "YAML 配置 (*.yaml *.yml);;所有文件 (*)",
        )
        if selected:
            self.cfg_edit.setText(selected)

    def build_stdio_json(self) -> str:
        exe_path = self.exe_edit.text().strip() or r"C:\OptiScope\OptiScope.exe"
        args = ["--mcp", "--transport", "stdio"]
        cfg_path = self.cfg_edit.text().strip()
        if cfg_path:
            args.extend(["--config", cfg_path])
        payload = {
            "mcpServers": {
                "optiscope": {
                    "command": exe_path,
                    "args": args,
                }
            }
        }
        return json.dumps(payload, indent=2, ensure_ascii=False)

    def _refresh_previews(self) -> None:
        exe_path = self.exe_edit.text().strip() or r"C:\OptiScope\OptiScope.exe"
        cfg_path = self.cfg_edit.text().strip()
        cmd = f'"{exe_path}" --mcp --transport stdio'
        if cfg_path:
            cmd += f' --config "{cfg_path}"'
        self.cmd_preview.setText(cmd)
        self.json_preview.setPlainText(self.build_stdio_json())
        self.exe_warn_label.setVisible(not Path(exe_path).exists())

    def _copy_client_json(self, target: str) -> None:
        payload = self.build_stdio_json()
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(payload)
        btn = self.copy_doubao_btn if target == "doubao" else self.copy_cursor_btn
        orig_text = "复制豆包 JSON" if target == "doubao" else "复制 Cursor JSON"
        btn.setText("已复制")
        QTimer.singleShot(1800, lambda b=btn, t=orig_text: b.setText(t))
        label = "豆包" if target == "doubao" else "Cursor"
        self.status_message.emit(f"✓ 已复制 {label} MCP STDIO JSON 配置")

    def _self_test_command(self) -> tuple[str, list[str]]:
        cfg_path = self.cfg_edit.text().strip()
        if getattr(sys, "frozen", False):
            args = ["--mcp", "--smoke-test"]
            if cfg_path:
                args.extend(["--config", cfg_path])
            return str(Path(sys.executable).resolve()), args
        main_py = Path(__file__).resolve().parents[2] / "main.py"
        args = ["-B", str(main_py), "--mcp", "--smoke-test"]
        if cfg_path:
            args.extend(["--config", cfg_path])
        return sys.executable, args

    def run_self_test(self) -> None:
        """Run the real `--mcp --smoke-test` subprocess without blocking the GUI."""

        if self._process is not None and self._process.state() != QProcess.ProcessState.NotRunning:
            return
        program, args = self._self_test_command()
        self.self_test_btn.setEnabled(False)
        self.self_test_btn.setText("自检中…")
        self.runtime_status_label.setText("运行状态：自检中…")
        self.self_test_banner.setProperty("role", "secondary")
        self.self_test_banner.setText("⏳ 正在执行本机 MCP 自检（校验 7 工具、版本与懒加载）…")
        self.self_test_banner.setVisible(True)
        self.self_test_output.setVisible(False)
        self.copy_diag_btn.setVisible(False)
        self.open_cfg_dir_btn.setVisible(False)

        process = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONDONTWRITEBYTECODE", "1")
        env.insert("FASTMCP_CHECK_FOR_UPDATES", "off")
        env.insert("FASTMCP_SHOW_SERVER_BANNER", "false")
        process.setProcessEnvironment(env)
        process.finished.connect(self._on_self_test_finished)
        process.errorOccurred.connect(self._on_self_test_error)
        self._process = process
        process.start(program, args)

    def _on_self_test_error(self, error: QProcess.ProcessError) -> None:
        if self._process is None:
            return
        if error == QProcess.ProcessError.FailedToStart:
            self._finish_self_test(
                False,
                -1,
                f"无法启动自检进程：{self._process.errorString()}",
            )

    def _on_self_test_finished(self, exit_code: int, _exit_status: QProcess.ExitStatus) -> None:
        if self._process is None:
            return
        raw_out = bytes(self._process.readAllStandardOutput())
        raw_err = bytes(self._process.readAllStandardError())
        stdout = raw_out.decode("utf-8", errors="replace").strip()
        stderr = raw_err.decode("utf-8", errors="replace").strip()
        detail_lines = [f"exit_code={exit_code}"]
        if stdout:
            detail_lines.append(f"stdout: {stdout}")
        if stderr:
            detail_lines.append(f"stderr: {stderr}")
        detail = "\n".join(detail_lines)
        passed = exit_code == 0 and "OK" in stdout
        self._finish_self_test(passed, exit_code, detail)

    def _finish_self_test(self, passed: bool, exit_code: int, detail: str) -> None:
        self._last_diagnostics = detail
        self.self_test_btn.setEnabled(True)
        self.self_test_btn.setText("运行本机 MCP 自检")
        self.self_test_output.setPlainText(detail)
        self.self_test_output.setVisible(True)
        self.copy_diag_btn.setVisible(True)

        if passed:
            self.runtime_status_label.setText("运行状态：自检通过")
            self.self_test_banner.setProperty("role", "successBanner")
            self.self_test_banner.setText(
                f"✓ 本机 MCP 自检通过（7 tools，v{APP_VERSION}，未加载重型模块）"
            )
            self.open_cfg_dir_btn.setVisible(False)
        else:
            self.runtime_status_label.setText("运行状态：自检失败")
            self.self_test_banner.setProperty("role", "dangerBanner")
            self.self_test_banner.setText(
                f"✕ 本机 MCP 自检失败（退出码 {exit_code}），请查看下方输出或复制诊断信息。"
            )
            self.open_cfg_dir_btn.setVisible(True)

        self.self_test_banner.style().unpolish(self.self_test_banner)
        self.self_test_banner.style().polish(self.self_test_banner)
        self.self_test_finished.emit(passed, detail)

    def _copy_diagnostics(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None and self._last_diagnostics:
            clipboard.setText(self._last_diagnostics)
            self.status_message.emit("✓ 已复制 MCP 自检诊断信息")

    def _open_config_dir(self) -> None:
        raw = self.cfg_edit.text().strip()
        path = Path(raw).parent if raw and Path(raw).exists() else Path.cwd()
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))

    def apply_theme(self, theme: ThemePalette) -> None:
        _ = theme
        self.style().unpolish(self)
        self.style().polish(self)
