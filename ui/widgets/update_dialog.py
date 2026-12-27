"""Remote update check/download/verify dialog and About OptiScope dialog."""

from __future__ import annotations

import tempfile
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import QCloseEvent, QDesktopServices
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from core.errors import ErrorCode, OptiScopeError
from core.updater import (
    DownloadVerifyResult,
    UpdateCheckResult,
    UpdateManifest,
    UpdaterConfig,
    check_for_update,
    download_and_verify_installer,
    launch_installer_and_prepare_exit,
)
from core.version import APP_NAME, APP_VERSION
from ui.theme import get_error_ui_mapping, load_app_icon

_REPO_URL = "https://github.com/WXN-SQ/OptiScope"


class _UpdateWorkerSignals(QObject):
    progress = Signal(int, object)
    finished = Signal(object)
    failed = Signal(object)


class _UpdateWorker(QRunnable):
    def __init__(self, fn: Callable[[Callable[[int, int | None], None]], Any]) -> None:
        super().__init__()
        self.setAutoDelete(False)
        self._fn = fn
        self.signals = _UpdateWorkerSignals()

    def run(self) -> None:
        try:
            result = self._fn(self.signals.progress.emit)
        except (OptiScopeError, OSError, ValueError, TypeError, RuntimeError) as exc:
            self.signals.failed.emit(exc)
        else:
            self.signals.finished.emit(result)


class AboutDialog(QDialog):
    """About OptiScope dialog displaying runtime icon and single-source APP_VERSION."""

    def __init__(
        self,
        config: dict[str, Any] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("关于 OptiScope")
        self.setMinimumWidth(360)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        top = QHBoxLayout()
        top.setSpacing(12)
        icon_lbl = QLabel(self)
        icon = load_app_icon(config)
        if not icon.isNull():
            icon_lbl.setPixmap(icon.pixmap(48, 48))
        top.addWidget(icon_lbl)

        info_col = QVBoxLayout()
        title = QLabel(f"{APP_NAME}", self)
        title.setProperty("role", "pageTitle")
        ver = QLabel(f"版本：{APP_VERSION}", self)
        ver.setProperty("role", "sectionTitle")
        desc = QLabel("激光通信终端阶跃响应分析与 TI CCS/DSS 在线调试平台", self)
        desc.setProperty("role", "secondary")
        desc.setWordWrap(True)
        info_col.addWidget(title)
        info_col.addWidget(ver)
        info_col.addWidget(desc)
        top.addLayout(info_col, 1)
        layout.addLayout(top)

        repo_lbl = QLabel(f"项目仓库：{_REPO_URL}", self)
        repo_lbl.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(repo_lbl)

        btn_row = QHBoxLayout()
        copy_btn = QPushButton("复制版本信息", self)
        copy_btn.clicked.connect(self._copy_version)
        btn_row.addWidget(copy_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("关闭", self)
        close_btn.setProperty("primary", True)
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def _copy_version(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None:
            clipboard.setText(f"{APP_NAME} v{APP_VERSION} ({_REPO_URL})")


class UpdateDialog(QDialog):
    """Interactive remote update check, download, SHA-256 verify, and install dialog."""

    exit_for_update_requested = Signal()
    log_event = Signal(str, str, str)

    def __init__(
        self,
        updater_config: UpdaterConfig,
        *,
        initial_manifest: UpdateManifest | None = None,
        current_version: str = APP_VERSION,
        download_dir: Path | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle("检查更新 — OptiScope")
        self.setMinimumWidth(460)

        self._config = updater_config
        self._current_version = current_version
        self._manifest: UpdateManifest | None = initial_manifest
        self._verified_result: DownloadVerifyResult | None = None
        self._download_dir = download_dir or (Path(tempfile.gettempdir()) / "OptiScopeUpdates")
        self._thread_pool = QThreadPool(self)
        self._active_workers: set[_UpdateWorker] = set()
        self._cancel_event = threading.Event()
        self._downloading = False
        self._last_error_detail = ""

        self._build_ui()
        if initial_manifest is not None:
            self._show_update_available(initial_manifest)
        else:
            self.start_check()

    @property
    def is_downloading(self) -> bool:
        return self._downloading

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        self.status_banner = QLabel("正在检查更新…", self)
        self.status_banner.setProperty("role", "panelTitle")
        self.status_banner.setWordWrap(True)
        layout.addWidget(self.status_banner)

        self.error_banner = QLabel("", self)
        self.error_banner.setProperty("role", "dangerBanner")
        self.error_banner.setWordWrap(True)
        self.error_banner.setVisible(False)
        layout.addWidget(self.error_banner)

        form = QFormLayout()
        form.setSpacing(4)
        self.current_ver_lbl = QLabel(f"v{self._current_version}", self)
        self.remote_ver_lbl = QLabel("—", self)
        self.published_lbl = QLabel("—", self)
        form.addRow("当前版本：", self.current_ver_lbl)
        form.addRow("最新版本：", self.remote_ver_lbl)
        form.addRow("发布时间：", self.published_lbl)
        layout.addLayout(form)

        notes_lbl = QLabel("更新日志：", self)
        notes_lbl.setProperty("role", "sectionTitle")
        layout.addWidget(notes_lbl)

        self.notes_edit = QPlainTextEdit(self)
        self.notes_edit.setReadOnly(True)
        self.notes_edit.setMinimumHeight(100)
        self.notes_edit.setMaximumHeight(160)
        layout.addWidget(self.notes_edit)

        self.progress_bar = QProgressBar(self)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

        self.progress_label = QLabel("", self)
        self.progress_label.setProperty("role", "secondary")
        self.progress_label.setVisible(False)
        layout.addWidget(self.progress_label)

        btn_row = QHBoxLayout()
        btn_row.setSpacing(6)

        self.retry_check_btn = QPushButton("重新检查", self)
        self.retry_check_btn.setVisible(False)
        self.retry_check_btn.clicked.connect(self.start_check)
        btn_row.addWidget(self.retry_check_btn)

        self.copy_err_btn = QPushButton("复制详情", self)
        self.copy_err_btn.setVisible(False)
        self.copy_err_btn.clicked.connect(self._copy_error_detail)
        btn_row.addWidget(self.copy_err_btn)

        self.open_folder_btn = QPushButton("打开所在位置", self)
        self.open_folder_btn.setVisible(False)
        self.open_folder_btn.clicked.connect(self._open_installer_folder)
        btn_row.addWidget(self.open_folder_btn)

        btn_row.addStretch(1)

        self.cancel_download_btn = QPushButton("取消下载", self)
        self.cancel_download_btn.setVisible(False)
        self.cancel_download_btn.clicked.connect(self.cancel_download)
        btn_row.addWidget(self.cancel_download_btn)

        self.download_btn = QPushButton("下载并安装", self)
        self.download_btn.setProperty("primary", True)
        self.download_btn.setVisible(False)
        self.download_btn.clicked.connect(self.start_download)
        btn_row.addWidget(self.download_btn)

        self.install_btn = QPushButton("安装并重启", self)
        self.install_btn.setProperty("primary", True)
        self.install_btn.setVisible(False)
        self.install_btn.clicked.connect(self.launch_verified_installer)
        btn_row.addWidget(self.install_btn)

        self.close_btn = QPushButton("关闭", self)
        self.close_btn.clicked.connect(self.reject)
        btn_row.addWidget(self.close_btn)

        layout.addLayout(btn_row)

    def _submit(
        self,
        fn: Callable[[Callable[[int, int | None], None]], Any],
        on_done: Callable[[Any], None],
        on_err: Callable[[Exception], None],
        on_progress: Callable[[int, int | None], None] | None = None,
    ) -> None:
        worker = _UpdateWorker(fn)
        self._active_workers.add(worker)

        if on_progress is not None:
            worker.signals.progress.connect(on_progress)

        def _done(res: Any) -> None:
            self._active_workers.discard(worker)
            on_done(res)

        def _err(exc: Exception) -> None:
            self._active_workers.discard(worker)
            on_err(exc)

        worker.signals.finished.connect(_done)
        worker.signals.failed.connect(_err)
        self._thread_pool.start(worker)

    def _clear_error(self) -> None:
        self._last_error_detail = ""
        self.error_banner.setVisible(False)
        self.error_banner.setText("")
        self.copy_err_btn.setVisible(False)

    def _show_error(self, code: str, message: str) -> None:
        mapping = get_error_ui_mapping(code)
        self._last_error_detail = f"[{code}] {message}"
        self.error_banner.setText(
            f"✕ [{code}] {mapping.short_text}\n建议：{mapping.recovery_action}\n详情：{message}"
        )
        self.error_banner.setVisible(True)
        self.copy_err_btn.setVisible(True)

    def start_check(self) -> None:
        """Asynchronously check for updates against UpdaterConfig."""

        self._clear_error()
        self._verified_result = None
        self.status_banner.setText("⏳ 正在检查远程更新…")
        self.retry_check_btn.setVisible(False)
        self.download_btn.setVisible(False)
        self.install_btn.setVisible(False)
        self.open_folder_btn.setVisible(False)
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setVisible(True)

        def _task(_progress: Callable[[int, int | None], None]) -> UpdateCheckResult:
            return check_for_update(self._config, self._current_version)

        def _done(result: UpdateCheckResult) -> None:
            self.progress_bar.setVisible(False)
            self.progress_bar.setRange(0, 100)
            if result.status == "update_available" and result.manifest is not None:
                self._show_update_available(result.manifest)
            elif result.status == "up_to_date":
                self.status_banner.setText(f"✓ 当前已是最新版本（v{self._current_version}）")
                if result.manifest is not None:
                    self.remote_ver_lbl.setText(f"v{result.manifest.version}")
                    self.published_lbl.setText(result.manifest.published_at)
                    self.notes_edit.setPlainText(result.manifest.release_notes)
                self.retry_check_btn.setVisible(True)
                self.close_btn.setText("关闭")
                self.log_event.emit("INFO", "检查更新", f"已是最新版本 v{self._current_version}")
            elif result.status == "disabled":
                self.status_banner.setText("远程自动更新在当前配置中已关闭（updater.enabled=false）")
                self.retry_check_btn.setVisible(True)
            elif result.status == "unconfigured":
                self.status_banner.setText("未配置更新清单地址（updater.manifest_url 为空）")
                self.retry_check_btn.setVisible(True)
            else:
                code = result.error_code or ErrorCode.ERR_UPDATE_CHECK_FAILED.value
                msg = result.error_message or "无法连接更新服务"
                self.status_banner.setText("无法检查更新（不影响正常使用）")
                self._show_error(code, msg)
                self.retry_check_btn.setVisible(True)
                self.log_event.emit("WARNING", "检查更新失败", f"[{code}] {msg}")

        def _err(exc: Exception) -> None:
            self.progress_bar.setVisible(False)
            self.status_banner.setText("无法检查更新（不影响正常使用）")
            self._show_error(ErrorCode.ERR_UPDATE_CHECK_FAILED.value, str(exc))
            self.retry_check_btn.setVisible(True)

        self._submit(_task, _done, _err)

    def _show_update_available(self, manifest: UpdateManifest) -> None:
        self._manifest = manifest
        self._clear_error()
        self.status_banner.setText(f"发现新版本 v{manifest.version}，可下载并验证后升级安装")
        self.remote_ver_lbl.setText(f"v{manifest.version}")
        self.published_lbl.setText(manifest.published_at)
        self.notes_edit.setPlainText(manifest.release_notes)
        self.download_btn.setText("下载并安装")
        self.download_btn.setVisible(True)
        self.download_btn.setEnabled(True)
        self.install_btn.setVisible(False)
        self.retry_check_btn.setVisible(False)
        self.close_btn.setText("稍后")

    def start_download(self) -> None:
        if self._manifest is None or self._downloading:
            return
        manifest = self._manifest
        self._clear_error()
        self._verified_result = None
        self._cancel_event.clear()
        self._downloading = True
        self.download_btn.setEnabled(False)
        self.download_btn.setVisible(False)
        self.install_btn.setVisible(False)
        self.retry_check_btn.setVisible(False)
        self.open_folder_btn.setVisible(False)
        self.cancel_download_btn.setVisible(True)
        self.cancel_download_btn.setEnabled(True)
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setVisible(True)
        self.progress_label.setText("正在下载安装包并同步计算 SHA-256…")
        self.progress_label.setVisible(True)
        self.status_banner.setText(f"⏳ 正在下载 {manifest.filename}…")
        self.log_event.emit("INFO", "下载更新", f"开始下载 {manifest.filename}")

        def _task(progress_cb: Callable[[int, int | None], None]) -> DownloadVerifyResult:
            return download_and_verify_installer(
                manifest,
                self._download_dir,
                timeout_ms=max(30000, self._config.timeout_ms),
                allow_insecure_http_localhost=self._config.allow_insecure_http_localhost,
                progress_callback=progress_cb,
                cancel_check=self._cancel_event.is_set,
            )

        def _on_progress(downloaded: int, total: int | None) -> None:
            if total and total > 0:
                pct = min(100, int(downloaded * 100 / total))
                self.progress_bar.setRange(0, 100)
                self.progress_bar.setValue(pct)
                mb_done = downloaded / (1024 * 1024)
                mb_total = total / (1024 * 1024)
                if downloaded >= total:
                    self.progress_label.setText("正在校验 SHA-256…")
                else:
                    self.progress_label.setText(
                        f"已下载 {mb_done:.2f} MB / {mb_total:.2f} MB ({pct}%)"
                    )
            else:
                self.progress_bar.setRange(0, 0)
                self.progress_label.setText(f"已下载 {downloaded} 字节…")

        def _done(result: DownloadVerifyResult) -> None:
            self._downloading = False
            self._verified_result = result
            self.cancel_download_btn.setVisible(False)
            self.progress_bar.setRange(0, 100)
            self.progress_bar.setValue(100)
            self.progress_label.setText(
                f"✓ SHA-256 校验通过：{result.sha256[:16]}…"
            )
            self.status_banner.setText("✓ 安装包校验通过，点击“安装并重启”执行静默升级")
            self.install_btn.setVisible(True)
            self.install_btn.setEnabled(True)
            self.open_folder_btn.setVisible(True)
            self.close_btn.setText("稍后安装")
            self.log_event.emit(
                "SUCCESS",
                "更新校验通过",
                f"{result.installer_path.name} ({result.size_bytes} bytes)",
            )

        def _err(exc: Exception) -> None:
            self._downloading = False
            self.cancel_download_btn.setVisible(False)
            self.progress_bar.setVisible(False)
            self.progress_label.setVisible(False)
            self.install_btn.setVisible(False)
            code = (
                exc.code
                if isinstance(exc, OptiScopeError)
                else ErrorCode.ERR_UPDATE_DOWNLOAD_FAILED.value
            )
            msg = exc.message if isinstance(exc, OptiScopeError) else str(exc)
            if code == ErrorCode.ERR_UPDATE_CANCELLED.value:
                self.status_banner.setText("已取消下载，临时文件已清理")
                self.download_btn.setText("重新下载")
                self.download_btn.setVisible(True)
                self.download_btn.setEnabled(True)
                self.log_event.emit("WARNING", "取消更新下载", msg)
            else:
                self.status_banner.setText("下载或校验失败，未启动安装器")
                self._show_error(code, msg)
                self.download_btn.setText("重新下载")
                self.download_btn.setVisible(True)
                self.download_btn.setEnabled(True)
                self.log_event.emit("ERROR", "更新失败", f"[{code}] {msg}")

        self._submit(_task, _done, _err, _on_progress)

    def cancel_download(self) -> None:
        if self._downloading:
            self._cancel_event.set()
            self.cancel_download_btn.setEnabled(False)
            self.progress_label.setText("正在取消下载并清理临时文件…")

    def launch_verified_installer(self) -> None:
        if self._verified_result is None:
            return
        try:
            pid = launch_installer_and_prepare_exit(self._verified_result.installer_path)
        except OptiScopeError as exc:
            self.status_banner.setText("无法启动安装器，已保留已验证文件")
            self._show_error(exc.code, exc.message)
            self.install_btn.setText("重试启动")
            self.open_folder_btn.setVisible(True)
            self.log_event.emit("ERROR", "启动安装器失败", f"[{exc.code}] {exc.message}")
            return
        self.log_event.emit(
            "SUCCESS",
            "启动安装器",
            f"已启动静默升级进程 PID={pid}，即将优雅退出主程序",
        )
        self.accept()
        self.exit_for_update_requested.emit()

    def _copy_error_detail(self) -> None:
        clipboard = QApplication.clipboard()
        if clipboard is not None and self._last_error_detail:
            clipboard.setText(self._last_error_detail)

    def _open_installer_folder(self) -> None:
        target = (
            self._verified_result.installer_path.parent
            if self._verified_result is not None
            else self._download_dir
        )
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(target)))

    def closeEvent(self, event: QCloseEvent) -> None:
        if self._downloading:
            self._cancel_event.set()
        self._thread_pool.waitForDone(1500)
        super().closeEvent(event)
