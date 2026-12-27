"""Theme tokens, 12-channel palette, compact v0.2 QSS, formatting, and 28-error UI map."""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from core.errors import ErrorCode

ThemeName = Literal["optiscope_light_blue", "optiscope_dark_blue"]
LineStyleName = Literal["solid", "dash", "dot", "dash_dot"]

LIGHT_THEME_NAME: ThemeName = "optiscope_light_blue"
DARK_THEME_NAME: ThemeName = "optiscope_dark_blue"

DEFAULT_FDK_LINE_WIDTH: float = 2.4
SELECTED_FDK_LINE_WIDTH: float = 3.2
DEFAULT_REF_LINE_WIDTH: float = 2.6

VALID_LINE_STYLES: tuple[LineStyleName, ...] = ("solid", "dash", "dot", "dash_dot")
LINE_STYLE_LABELS: dict[LineStyleName, str] = {
    "solid": "实线",
    "dash": "虚线",
    "dot": "点线",
    "dash_dot": "点划线",
}


@dataclass(frozen=True)
class ThemePalette:
    name: ThemeName
    display_label: str
    action_primary: str
    action_primary_hover: str
    title_strong: str
    selection: str
    workspace: str
    panel: str
    text_primary: str
    text_secondary: str
    border: str
    button_border: str
    success: str
    warning: str
    warning_bg: str
    danger: str
    danger_bg: str
    disabled_text: str
    splitter_hover: str
    ref_color: str
    grid_alpha: float
    curve_colors: tuple[str, ...]


LIGHT_PALETTE = ThemePalette(
    name=LIGHT_THEME_NAME,
    display_label="浅色蓝白",
    action_primary="#0753A2",
    action_primary_hover="#064587",
    title_strong="#092C62",
    selection="#DEF5FB",
    workspace="#FFFFFF",
    panel="#F5F7FA",
    text_primary="#172B4D",
    text_secondary="#52606D",
    border="#D8DEE8",
    button_border="#B8C2D1",
    success="#18794E",
    warning="#9A6700",
    warning_bg="#FFF8E6",
    danger="#B42318",
    danger_bg="#FEF3F2",
    disabled_text="#9CA3AF",
    splitter_hover="rgba(7, 83, 162, 0.35)",
    ref_color="#092C62",
    grid_alpha=0.20,
    curve_colors=(
        "#0057B8",
        "#C43C2F",
        "#007A5E",
        "#7A3DB8",
        "#A15C00",
        "#B02A7C",
        "#087E8B",
        "#4B5CC4",
        "#8A5A00",
        "#006B8F",
        "#9C2F2F",
        "#536D00",
    ),
)

DARK_PALETTE = ThemePalette(
    name=DARK_THEME_NAME,
    display_label="深色蓝夜",
    action_primary="#1F6FEB",
    action_primary_hover="#388BFD",
    title_strong="#E6EDF3",
    selection="#173B57",
    workspace="#101820",
    panel="#18232E",
    text_primary="#E6EDF3",
    text_secondary="#B7C3D0",
    border="#33404D",
    button_border="#455566",
    success="#3FB950",
    warning="#E3B341",
    warning_bg="#2D2512",
    danger="#FF7B72",
    danger_bg="#361A1D",
    disabled_text="#697887",
    splitter_hover="rgba(31, 111, 235, 0.35)",
    ref_color="#E6EDF3",
    grid_alpha=0.20,
    curve_colors=(
        "#58A6FF",
        "#FF7B72",
        "#3FB950",
        "#D2A8FF",
        "#FFA657",
        "#F778BA",
        "#39C5CF",
        "#A5B4FC",
        "#E3B341",
        "#79C0FF",
        "#FF9B8F",
        "#B6D957",
    ),
)

THEMES: dict[str, ThemePalette] = {
    LIGHT_THEME_NAME: LIGHT_PALETTE,
    DARK_THEME_NAME: DARK_PALETTE,
}

CURVE_LINE_STYLES: tuple[LineStyleName, ...] = (
    "solid",
    "solid",
    "solid",
    "solid",
    "solid",
    "solid",
    "dash",
    "dash",
    "dash",
    "dash_dot",
    "dash_dot",
    "dash_dot",
)

QT_PEN_STYLE_MAP: dict[LineStyleName, Qt.PenStyle] = {
    "solid": Qt.PenStyle.SolidLine,
    "dash": Qt.PenStyle.DashLine,
    "dot": Qt.PenStyle.DotLine,
    "dash_dot": Qt.PenStyle.DashDotLine,
}


@dataclass(frozen=True)
class ErrorUIMapping:
    code: str
    short_text: str
    target_area: str
    recovery_action: str


ERROR_UI_MAP: dict[str, ErrorUIMapping] = {
    ErrorCode.ERR_FILE_NOT_FOUND.value: ErrorUIMapping(
        code=ErrorCode.ERR_FILE_NOT_FOUND.value,
        short_text="文件不存在或不可读",
        target_area="文件行 + 日志",
        recovery_action="重新选择；检查路径/权限后重导入",
    ),
    ErrorCode.ERR_FILE_EMPTY.value: ErrorUIMapping(
        code=ErrorCode.ERR_FILE_EMPTY.value,
        short_text="文件中没有可用数据",
        target_area="文件行 + 拖放区",
        recovery_action="检查文件；切换“忽略首行”后重导入",
    ),
    ErrorCode.ERR_INVALID_NUMERIC.value: ErrorUIMapping(
        code=ErrorCode.ERR_INVALID_NUMERIC.value,
        short_text="检测到非有限数值",
        target_area="文件行 + 配置字段",
        recovery_action="检查内容；必要时开启忽略首行",
    ),
    ErrorCode.ERR_ODD_SAMPLE_COUNT.value: ErrorUIMapping(
        code=ErrorCode.ERR_ODD_SAMPLE_COUNT.value,
        short_text="有效行数必须为偶数",
        target_area="X 字段 + 文件行",
        recovery_action="修正文件或设置有效偶数 X",
    ),
    ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value: ErrorUIMapping(
        code=ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value,
        short_text="X 必须为正偶数且不超过有效行数",
        target_area="X 字段行内",
        recovery_action="改为自动或输入合法 X",
    ),
    ErrorCode.ERR_INVALID_CHANNEL_ORDER.value: ErrorUIMapping(
        code=ErrorCode.ERR_INVALID_CHANNEL_ORDER.value,
        short_text="通道顺序无效",
        target_area="通道顺序控件",
        recovery_action="选 ref → fdk 或 fdk → ref",
    ),
    ErrorCode.ERR_UNSUPPORTED_FORMAT.value: ErrorUIMapping(
        code=ErrorCode.ERR_UNSUPPORTED_FORMAT.value,
        short_text="不支持此文件格式",
        target_area="拖放区 + 文件行",
        recovery_action="改选 .dat/.txt 或已注册解析器",
    ),
    ErrorCode.ERR_INSUFFICIENT_SAMPLES.value: ErrorUIMapping(
        code=ErrorCode.ERR_INSUFFICIENT_SAMPLES.value,
        short_text="每通道至少需要 2 个点",
        target_area="文件行 + 波形/指标空态",
        recovery_action="提供更多样本后重导入",
    ),
    ErrorCode.ERR_NO_VISIBLE_CURVES.value: ErrorUIMapping(
        code=ErrorCode.ERR_NO_VISIBLE_CURVES.value,
        short_text="请至少显示一条曲线",
        target_area="曲线列表 + 导出区",
        recovery_action="勾选 ref 或 fdk 后重试",
    ),
    ErrorCode.ERR_EXPORT_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_EXPORT_FAILED.value,
        short_text="导出失败",
        target_area="导出对话框 + 日志",
        recovery_action="校验格式、线宽、路径和权限；保留设置重试",
    ),
    ErrorCode.ERR_BRIDGE_DISABLED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_DISABLED.value,
        short_text="Bridge 功能未启用",
        target_area="DSS 页 + Bridge 胶囊",
        recovery_action="查看生效配置路径；外部启用后重启/重载",
    ),
    ErrorCode.ERR_BRIDGE_NOT_CONNECTED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_NOT_CONNECTED.value,
        short_text="尚未连接目标",
        target_area="DSS 动作区",
        recovery_action="先连接再读写",
    ),
    ErrorCode.ERR_BRIDGE_CONNECT_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_CONNECT_FAILED.value,
        short_text="目标连接失败",
        target_area="DSS 连接表单 + 日志",
        recovery_action="检查 DSS、.ccxml、目标核后重连",
    ),
    ErrorCode.ERR_BRIDGE_TIMEOUT.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_TIMEOUT.value,
        short_text="请求超时",
        target_area="当前 DSS 操作行 + 日志",
        recovery_action="检查连接后重试，必要时重连",
    ),
    ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value,
        short_text="DSS 进程已退出",
        target_area="DSS 全局错误条 + 胶囊",
        recovery_action="禁用读写并重新连接",
    ),
    ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value,
        short_text="Bridge 响应协议异常",
        target_area="DSS 全局错误条 + 日志",
        recovery_action="断开重连；复制详情诊断",
    ),
    ErrorCode.ERR_SYMBOL_NOT_FOUND.value: ErrorUIMapping(
        code=ErrorCode.ERR_SYMBOL_NOT_FOUND.value,
        short_text="未找到目标符号",
        target_area="对应符号行",
        recovery_action="刷新符号/核对目标程序后重试",
    ),
    ErrorCode.ERR_TYPE_MISMATCH.value: ErrorUIMapping(
        code=ErrorCode.ERR_TYPE_MISMATCH.value,
        short_text="写入值类型不匹配",
        target_area="新值字段行内",
        recovery_action="输入匹配 int/float 的有限数值",
    ),
    ErrorCode.ERR_VALUE_OUT_OF_RANGE.value: ErrorUIMapping(
        code=ErrorCode.ERR_VALUE_OUT_OF_RANGE.value,
        short_text="写入值超出安全范围",
        target_area="新值字段 + 范围提示",
        recovery_action="改为上下限内的值",
    ),
    ErrorCode.ERR_SYMBOL_READ_ONLY.value: ErrorUIMapping(
        code=ErrorCode.ERR_SYMBOL_READ_ONLY.value,
        short_text="该符号不可写",
        target_area="对应符号行",
        recovery_action="取消写入；核对白名单，不提供绕过",
    ),
    ErrorCode.ERR_WRITE_CONFIRMATION_REQUIRED.value: ErrorUIMapping(
        code=ErrorCode.ERR_WRITE_CONFIRMATION_REQUIRED.value,
        short_text="写入需要明确确认",
        target_area="写入确认区 / MCP 日志",
        recovery_action="返回确认流程；显式确认后重新发起",
    ),
    ErrorCode.ERR_UPDATE_INVALID_URL.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_INVALID_URL.value,
        short_text="更新地址无效",
        target_area="更新设置摘要 + 更新对话框",
        recovery_action="检查受支持的 HTTPS/本机 Mock URL；复制详情",
    ),
    ErrorCode.ERR_UPDATE_CHECK_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_CHECK_FAILED.value,
        short_text="检查更新失败",
        target_area="更新对话框 + 状态栏 + 日志",
        recovery_action="检查网络后重试；不阻塞启动",
    ),
    ErrorCode.ERR_UPDATE_MANIFEST_INVALID.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_MANIFEST_INVALID.value,
        short_text="更新清单无效",
        target_area="更新对话框 + 日志",
        recovery_action="稍后重试；复制清单诊断，不开始下载",
    ),
    ErrorCode.ERR_UPDATE_DOWNLOAD_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_DOWNLOAD_FAILED.value,
        short_text="安装包下载失败",
        target_area="下载进度对话框 + 日志",
        recovery_action="检查网络/磁盘后重新下载",
    ),
    ErrorCode.ERR_UPDATE_HASH_MISMATCH.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_HASH_MISMATCH.value,
        short_text="SHA-256 校验失败，安装已中止",
        target_area="校验结果对话框 + 日志",
        recovery_action="重新下载；复制详情；绝不启动安装器",
    ),
    ErrorCode.ERR_UPDATE_CANCELLED.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_CANCELLED.value,
        short_text="下载已取消",
        target_area="下载对话框 + 状态栏",
        recovery_action="关闭或重新下载；不当作崩溃",
    ),
    ErrorCode.ERR_UPDATE_LAUNCH_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_UPDATE_LAUNCH_FAILED.value,
        short_text="无法启动安装器",
        target_area="更新对话框 + 日志",
        recovery_action="重试启动；打开所在位置；复制详情",
    ),
}


def get_theme_palette(theme_name: str | None) -> ThemePalette:
    """Resolve a theme palette, defaulting to optiscope_light_blue."""

    if theme_name in THEMES:
        return THEMES[theme_name]
    return LIGHT_PALETTE


def get_curve_style(index: int, theme: ThemePalette) -> tuple[str, LineStyleName]:
    """Return the (hex_color, line_style) pair for curve channel index."""

    palette_index = index % len(theme.curve_colors)
    return theme.curve_colors[palette_index], CURVE_LINE_STYLES[palette_index]


def get_error_ui_mapping(code: str) -> ErrorUIMapping:
    """Look up the frozen UI copy and recovery guidance for an error code."""

    mapping = ERROR_UI_MAP.get(code)
    if mapping is not None:
        return mapping
    return ErrorUIMapping(
        code=code,
        short_text="发生未知错误",
        target_area="状态日志",
        recovery_action="查看状态日志详情并重试",
    )


def format_local_timestamp(moment: datetime | None = None) -> tuple[str, str]:
    """Return local timezone (HH:MM:SS, 'YYYY-MM-DD HH:MM:SS +HH:MM') pair."""

    local_dt = (
        moment.astimezone() if moment is not None else datetime.now().astimezone()
    )
    short_text = local_dt.strftime("%H:%M:%S")
    offset_raw = local_dt.strftime("%z")
    if len(offset_raw) == 5:
        offset_fmt = f"{offset_raw[:3]}:{offset_raw[3:]}"
    else:
        offset_fmt = offset_raw or "+00:00"
    full_iso = f"{local_dt.strftime('%Y-%m-%d %H:%M:%S')} {offset_fmt}"
    return short_text, full_iso


def format_metric_value(
    value: float | None,
    *,
    is_percent: bool = False,
    precision: int = 3,
) -> str:
    """Format numeric metrics per ui_spec_v1.0.md Section 3.3."""

    if value is None or not math.isfinite(value):
        return "—"
    if value == 0.0:
        return "0.00%" if is_percent else f"{0.0:.{precision}f}"
    abs_val = abs(value)
    if abs_val >= 1e6 or abs_val < 1e-3:
        formatted = f"{value:.3e}"
        return f"{formatted}%" if is_percent else formatted
    if is_percent:
        return f"{value:.2f}%"
    return f"{value:.{precision}f}"


def format_crosshair_value(value: float) -> str:
    """Format crosshair coordinates with up to 6 significant digits."""

    if not math.isfinite(value):
        return "—"
    if value == 0.0:
        return "0"
    return f"{value:.6g}"


def format_axis_title(label: str, unit: str) -> str:
    """Format axis label as 'label (unit)' when unit is non-empty, else 'label'."""

    clean_label = label.strip()
    clean_unit = unit.strip()
    if clean_unit:
        return f"{clean_label} ({clean_unit})"
    return clean_label


def create_curve_swatch_icon(
    color_hex: str,
    line_style: LineStyleName,
    *,
    is_ref: bool = False,
    line_width: float | None = None,
) -> QIcon:
    """Draw a redundant color + line-style (+ REF diamond) icon for lists/tables."""

    pixmap = QPixmap(28, 14)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor(color_hex)
    pen = QPen(color)
    width = (
        max(1.2, min(3.4, float(line_width)))
        if line_width is not None
        else (2.2 if is_ref else 2.0)
    )
    pen.setWidthF(width)
    pen.setStyle(QT_PEN_STYLE_MAP.get(line_style, Qt.PenStyle.SolidLine))
    painter.setPen(pen)
    painter.drawLine(2, 7, 26, 7)

    if is_ref:
        painter.setBrush(color)
        diamond = QPolygonF(
            [
                QPointF(14.0, 2.5),
                QPointF(18.5, 7.0),
                QPointF(14.0, 11.5),
                QPointF(9.5, 7.0),
            ]
        )
        painter.drawPolygon(diamond)

    painter.end()
    return QIcon(pixmap)


def _resolve_icon_path(raw_path: str, *, base_dir: Path | None) -> Path:
    candidate = Path(raw_path)
    if candidate.is_absolute():
        return candidate
    if base_dir is not None:
        return base_dir / candidate
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        external = exe_dir / candidate
        if external.is_file():
            return external
        meipass = Path(getattr(sys, "_MEIPASS", exe_dir))
        return meipass / candidate
    return Path(__file__).resolve().parents[1] / candidate


def resolve_icon_paths(
    config: Mapping[str, Any] | None = None,
    base_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Resolve ICO and PNG icon paths relative to the project root or frozen bundle."""

    ui_cfg = config.get("ui", {}) if isinstance(config, Mapping) else {}
    ico_rel = str(ui_cfg.get("icon_ico_path", "assets/icons/optiscope_icon.ico"))
    png_rel = str(ui_cfg.get("icon_png_path", "assets/icons/optiscope_icon.png"))
    ico_path = _resolve_icon_path(ico_rel, base_dir=base_dir)
    png_path = _resolve_icon_path(png_rel, base_dir=base_dir)
    return ico_path, png_path


def load_app_icon(
    config: Mapping[str, Any] | None = None,
    base_dir: Path | None = None,
) -> QIcon:
    """Load the multi-size ICO icon, falling back to the runtime PNG if needed."""

    ico_path, png_path = resolve_icon_paths(config=config, base_dir=base_dir)
    if ico_path.exists():
        icon = QIcon(str(ico_path))
        if not icon.isNull():
            return icon
    if png_path.exists():
        icon = QIcon(str(png_path))
        if not icon.isNull():
            return icon
    return QIcon()


def build_stylesheet(theme: ThemePalette) -> str:
    """Generate compact v0.2 application QSS from frozen design tokens."""

    return f"""
QWidget {{
    color: {theme.text_primary};
    background-color: {theme.workspace};
    font-family: "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 12px;
}}

QMainWindow {{
    background-color: {theme.panel};
}}

QMainWindow::separator {{
    background-color: {theme.border};
    width: 3px;
    height: 3px;
}}

QMainWindow::separator:hover {{
    background-color: {theme.splitter_hover};
}}

QMenuBar {{
    background-color: {theme.panel};
    color: {theme.text_primary};
    border-bottom: 1px solid {theme.border};
    min-height: 24px;
    max-height: 24px;
    padding: 0 4px;
}}

QMenuBar::item {{
    padding: 2px 8px;
    border-radius: 4px;
}}

QMenuBar::item:selected {{
    background-color: {theme.selection};
    color: {theme.title_strong};
}}

QMenu {{
    background-color: {theme.workspace};
    color: {theme.text_primary};
    border: 1px solid {theme.border};
    padding: 4px;
}}

QMenu::item {{
    padding: 4px 14px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {theme.selection};
    color: {theme.title_strong};
}}

QToolBar {{
    background-color: {theme.panel};
    border-bottom: 1px solid {theme.border};
    spacing: 2px;
    padding: 2px 6px;
    min-height: 30px;
    max-height: 30px;
}}

QToolButton {{
    background-color: transparent;
    color: {theme.text_primary};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 2px 6px;
    min-width: 24px;
    min-height: 24px;
}}

QToolButton:hover {{
    background-color: {theme.selection};
    border-color: {theme.border};
}}

QToolButton:checked {{
    background-color: {theme.selection};
    color: {theme.title_strong};
    border: 1px solid {theme.action_primary};
    font-weight: 600;
}}

QToolButton:focus {{
    border: 2px solid {theme.action_primary};
}}

QToolButton:disabled {{
    color: {theme.disabled_text};
    background-color: transparent;
    border-color: transparent;
}}

QFrame[role="navRail"] {{
    background-color: {theme.panel};
    border-right: 1px solid {theme.border};
}}

QToolButton[role="navButton"] {{
    background-color: transparent;
    color: {theme.text_primary};
    border: none;
    border-left: 3px solid transparent;
    border-radius: 0px;
    padding: 4px;
    min-height: 34px;
    text-align: left;
}}

QToolButton[role="navButton"]:hover {{
    background-color: {theme.selection};
}}

QToolButton[role="navButton"]:checked {{
    background-color: {theme.selection};
    color: {theme.title_strong};
    border-left: 3px solid {theme.action_primary};
    font-weight: 600;
}}

QToolButton[role="dockAction"] {{
    min-width: 22px;
    max-width: 22px;
    min-height: 22px;
    max-height: 22px;
    padding: 0px;
    border: 1px solid transparent;
    border-radius: 3px;
    background-color: transparent;
}}

QToolButton[role="dockAction"]:hover {{
    background-color: {theme.selection};
    border-color: {theme.border};
}}

QToolButton[role="statusPill"] {{
    min-height: 22px;
    max-height: 24px;
    padding: 0 8px;
    border-radius: 11px;
    border: 1px solid {theme.border};
    background-color: {theme.workspace};
    color: {theme.title_strong};
    font-size: 11px;
    font-weight: 600;
}}

QToolButton[role="statusPill"]:hover {{
    background-color: {theme.selection};
    border-color: {theme.action_primary};
}}

QDockWidget {{
    border: 1px solid {theme.border};
    background-color: {theme.workspace};
}}

QDockWidget::title {{
    padding: 0px;
}}

QWidget[role="dockTitleBar"] {{
    min-height: 26px;
    max-height: 26px;
    background-color: {theme.panel};
    border-bottom: 1px solid {theme.border};
}}

QTabBar::tab {{
    background-color: {theme.panel};
    color: {theme.text_secondary};
    border: 1px solid {theme.border};
    padding: 3px 10px;
    min-height: 20px;
    font-size: 12px;
}}

QTabBar::tab:selected {{
    background-color: {theme.workspace};
    color: {theme.title_strong};
    border-bottom: 2px solid {theme.action_primary};
    font-weight: 600;
}}

QFrame[panelCard="true"] {{
    background-color: {theme.panel};
    border: 1px solid {theme.border};
    border-radius: 6px;
}}

QFrame[role="statusBar"] {{
    background-color: {theme.panel};
    border-top: 1px solid {theme.border};
    min-height: 28px;
    max-height: 28px;
}}

QFrame[workspaceBox="true"] {{
    background-color: {theme.workspace};
    border: 1px solid {theme.border};
    border-radius: 4px;
}}

QFrame[dropZone="true"] {{
    background-color: {theme.workspace};
    border: 1px dashed {theme.action_primary};
    border-radius: 6px;
}}

QFrame[dropZone="true"][dragActive="true"] {{
    background-color: {theme.selection};
    border: 2px solid {theme.action_primary};
}}

QFrame[role="divider"] {{
    background-color: {theme.border};
    min-height: 1px;
    max-height: 1px;
}}

QLabel[role="pageTitle"] {{
    color: {theme.title_strong};
    font-size: 16px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="sectionTitle"] {{
    color: {theme.title_strong};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="panelTitle"] {{
    color: {theme.title_strong};
    font-size: 12px;
    font-weight: 600;
    background: transparent;
}}

QLabel[role="secondary"] {{
    color: {theme.text_secondary};
    font-size: 11px;
    background: transparent;
}}

QLabel[role="warningBanner"] {{
    color: {theme.warning};
    background-color: {theme.warning_bg};
    border: 1px solid {theme.warning};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
}}

QLabel[role="dangerBanner"] {{
    color: {theme.danger};
    background-color: {theme.danger_bg};
    border: 1px solid {theme.danger};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
}}

QLabel[role="successBanner"] {{
    color: {theme.success};
    background-color: {theme.panel};
    border: 1px solid {theme.success};
    border-radius: 6px;
    padding: 4px 8px;
    font-size: 12px;
}}

QLabel[role="successText"] {{
    color: {theme.success};
    font-weight: 600;
    background: transparent;
}}

QLabel[role="badge"] {{
    color: {theme.title_strong};
    background-color: {theme.selection};
    border: 1px solid {theme.action_primary};
    border-radius: 4px;
    padding: 1px 6px;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton {{
    min-height: 24px;
    max-height: 26px;
    padding: 0 8px;
    border: 1px solid {theme.button_border};
    border-radius: 4px;
    background-color: {theme.workspace};
    color: {theme.text_primary};
}}

QPushButton:hover {{
    border-color: {theme.action_primary};
    background-color: {theme.selection};
}}

QPushButton:focus {{
    border: 2px solid {theme.action_primary};
}}

QPushButton[primary="true"] {{
    min-height: 24px;
    max-height: 26px;
    color: #FFFFFF;
    background-color: {theme.action_primary};
    border-color: {theme.action_primary};
    font-weight: 600;
}}

QPushButton[primary="true"]:hover {{
    background-color: {theme.action_primary_hover};
    border-color: {theme.action_primary_hover};
}}

QPushButton[danger="true"] {{
    color: #FFFFFF;
    background-color: {theme.danger};
    border-color: {theme.danger};
    font-weight: 600;
}}

QPushButton:disabled {{
    color: {theme.disabled_text};
    background-color: {theme.panel};
    border-color: {theme.border};
}}

QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox {{
    min-height: 24px;
    max-height: 26px;
    padding: 0 6px;
    border: 1px solid {theme.button_border};
    border-radius: 4px;
    background-color: {theme.workspace};
    color: {theme.text_primary};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
QAbstractItemView:focus {{
    border: 2px solid {theme.action_primary};
}}

QLineEdit[error="true"], QSpinBox[error="true"], QDoubleSpinBox[error="true"] {{
    border: 2px solid {theme.danger};
}}

QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{
    color: {theme.disabled_text};
    background-color: {theme.panel};
    border-color: {theme.border};
}}

QCheckBox {{
    spacing: 5px;
    background: transparent;
}}

QCheckBox:disabled {{
    color: {theme.disabled_text};
}}

QAbstractItemView {{
    background-color: {theme.workspace};
    color: {theme.text_primary};
    border: 1px solid {theme.border};
    border-radius: 4px;
    gridline-color: {theme.border};
    selection-background-color: {theme.selection};
    selection-color: {theme.title_strong};
    alternate-background-color: {theme.panel};
    font-size: 12px;
}}

QAbstractItemView::item {{
    min-height: 24px;
}}

QAbstractItemView::item:selected {{
    background-color: {theme.selection};
    color: {theme.title_strong};
}}

QHeaderView::section {{
    background-color: {theme.panel};
    color: {theme.title_strong};
    border: none;
    border-right: 1px solid {theme.border};
    border-bottom: 1px solid {theme.border};
    min-height: 24px;
    max-height: 24px;
    padding: 0 6px;
    font-size: 12px;
    font-weight: 600;
}}

QPlainTextEdit, QTextEdit {{
    background-color: {theme.workspace};
    color: {theme.text_primary};
    border: 1px solid {theme.border};
    border-radius: 4px;
    font-size: 12px;
}}

QProgressBar {{
    border: 1px solid {theme.border};
    border-radius: 4px;
    background-color: {theme.panel};
    text-align: center;
    min-height: 18px;
    max-height: 20px;
}}

QProgressBar::chunk {{
    background-color: {theme.action_primary};
    border-radius: 3px;
}}

QScrollArea {{
    border: none;
    background: transparent;
}}
"""
