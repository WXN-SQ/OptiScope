"""Theme tokens, 12-channel palette, QSS, formatting, and error UI mapping."""

from __future__ import annotations

import math
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap, QPolygonF

from core.errors import ErrorCode

ThemeName = Literal["optiscope_light_blue", "optiscope_dark_blue"]
LineStyleName = Literal["solid", "dash", "dash_dot"]

LIGHT_THEME_NAME: ThemeName = "optiscope_light_blue"
DARK_THEME_NAME: ThemeName = "optiscope_dark_blue"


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
        target_area="文件行 + 状态日志",
        recovery_action="重新选择文件；检查路径/权限后重导入",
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
        recovery_action="检查内容；若首行为头信息则开启忽略首行",
    ),
    ErrorCode.ERR_ODD_SAMPLE_COUNT.value: ErrorUIMapping(
        code=ErrorCode.ERR_ODD_SAMPLE_COUNT.value,
        short_text="有效行数必须为偶数",
        target_area="X 字段 + 文件行",
        recovery_action="修正文件或设置有效的偶数 X 后重导入",
    ),
    ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value: ErrorUIMapping(
        code=ErrorCode.ERR_SAMPLE_COUNT_MISMATCH.value,
        short_text="X 必须为正偶数且不超过有效行数",
        target_area="X 字段行内错误",
        recovery_action="改为自动或输入合法 X",
    ),
    ErrorCode.ERR_INVALID_CHANNEL_ORDER.value: ErrorUIMapping(
        code=ErrorCode.ERR_INVALID_CHANNEL_ORDER.value,
        short_text="通道顺序无效",
        target_area="通道顺序控件",
        recovery_action="选择 ref → fdk 或 fdk → ref",
    ),
    ErrorCode.ERR_UNSUPPORTED_FORMAT.value: ErrorUIMapping(
        code=ErrorCode.ERR_UNSUPPORTED_FORMAT.value,
        short_text="不支持此文件格式",
        target_area="拖放区 + 文件行",
        recovery_action="改选已注册的 .dat/.txt 或有效解析器",
    ),
    ErrorCode.ERR_INSUFFICIENT_SAMPLES.value: ErrorUIMapping(
        code=ErrorCode.ERR_INSUFFICIENT_SAMPLES.value,
        short_text="每个通道至少需要 2 个点",
        target_area="文件行 + 指标/波形空态",
        recovery_action="提供更多有效样本后重导入",
    ),
    ErrorCode.ERR_NO_VISIBLE_CURVES.value: ErrorUIMapping(
        code=ErrorCode.ERR_NO_VISIBLE_CURVES.value,
        short_text="请至少显示一条曲线",
        target_area="曲线列表 + 导出区",
        recovery_action="勾选 ref 或 fdk 后重试导出",
    ),
    ErrorCode.ERR_EXPORT_FAILED.value: ErrorUIMapping(
        code=ErrorCode.ERR_EXPORT_FAILED.value,
        short_text="导出失败",
        target_area="导出对话框 + 状态日志",
        recovery_action="校验 PNG/SVG、路径与写权限；保留设置后重试",
    ),
    ErrorCode.ERR_BRIDGE_DISABLED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_DISABLED.value,
        short_text="Bridge 功能未启用",
        target_area="状态栏（面板隐藏）",
        recovery_action="修改外部配置并重启/重新加载；UI 不代改配置",
    ),
    ErrorCode.ERR_BRIDGE_NOT_CONNECTED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_NOT_CONNECTED.value,
        short_text="尚未连接目标",
        target_area="DSS 标题/动作区",
        recovery_action="先连接，再执行读写",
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
        recovery_action="检查连接状态后重试；必要时重新连接",
    ),
    ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_PROCESS_EXITED.value,
        short_text="DSS 进程已退出",
        target_area="DSS 面板全局错误条",
        recovery_action="禁用读写，重新连接以重启进程",
    ),
    ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value: ErrorUIMapping(
        code=ErrorCode.ERR_BRIDGE_PROTOCOL_ERROR.value,
        short_text="Bridge 响应协议异常",
        target_area="DSS 面板全局错误条 + 日志",
        recovery_action="断开并重连；复制详情供诊断",
    ),
    ErrorCode.ERR_SYMBOL_NOT_FOUND.value: ErrorUIMapping(
        code=ErrorCode.ERR_SYMBOL_NOT_FOUND.value,
        short_text="未找到目标符号",
        target_area="对应符号行",
        recovery_action="刷新可写符号/核对目标程序后重试",
    ),
    ErrorCode.ERR_TYPE_MISMATCH.value: ErrorUIMapping(
        code=ErrorCode.ERR_TYPE_MISMATCH.value,
        short_text="写入值类型不匹配",
        target_area="新值字段行内错误",
        recovery_action="输入符合 int/float 的有限数值",
    ),
    ErrorCode.ERR_VALUE_OUT_OF_RANGE.value: ErrorUIMapping(
        code=ErrorCode.ERR_VALUE_OUT_OF_RANGE.value,
        short_text="写入值超出安全范围",
        target_area="新值字段 + 上下限提示",
        recovery_action="改为 [min_value, max_value] 内的值",
    ),
    ErrorCode.ERR_SYMBOL_READ_ONLY.value: ErrorUIMapping(
        code=ErrorCode.ERR_SYMBOL_READ_ONLY.value,
        short_text="该符号不可写",
        target_area="对应符号行",
        recovery_action="取消写入；刷新白名单，不提供绕过",
    ),
    ErrorCode.ERR_WRITE_CONFIRMATION_REQUIRED.value: ErrorUIMapping(
        code=ErrorCode.ERR_WRITE_CONFIRMATION_REQUIRED.value,
        short_text="写入需要明确确认",
        target_area="写入确认区/MCP 状态日志",
        recovery_action="返回确认流程；显式确认后重新发起，不自动重试",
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
) -> QIcon:
    """Draw a redundant color + line-style (+ REF diamond) icon for lists/tables."""

    pixmap = QPixmap(28, 14)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    color = QColor(color_hex)
    pen = QPen(color)
    pen.setWidthF(2.0 if is_ref else 1.8)
    pen.setStyle(Qt.PenStyle.DashLine if is_ref else QT_PEN_STYLE_MAP[line_style])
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
    """Load the multi-size ICO icon, falling back to the master PNG if needed."""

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
    """Generate the application QSS from frozen and selected design tokens."""

    return f"""
QWidget {{
    color: {theme.text_primary};
    background-color: {theme.workspace};
    font-family: "Segoe UI Variable", "Segoe UI", "Microsoft YaHei UI", sans-serif;
    font-size: 13px;
}}

QMainWindow {{
    background-color: {theme.panel};
}}

QMenuBar {{
    background-color: {theme.panel};
    color: {theme.text_primary};
    border-bottom: 1px solid {theme.border};
    padding: 2px 6px;
}}

QMenuBar::item {{
    padding: 4px 10px;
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
    padding: 6px 16px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {theme.selection};
    color: {theme.title_strong};
}}

QToolBar {{
    background-color: {theme.panel};
    border-bottom: 1px solid {theme.border};
    spacing: 8px;
    padding: 4px 12px;
    min-height: 40px;
}}

QToolButton {{
    background-color: {theme.workspace};
    color: {theme.text_primary};
    border: 1px solid {theme.button_border};
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 28px;
}}

QToolButton:hover {{
    border-color: {theme.action_primary};
}}

QToolButton:checked {{
    background-color: {theme.selection};
    color: {theme.title_strong};
    border: 1px solid {theme.action_primary};
    font-weight: 600;
}}

QToolButton:disabled {{
    color: {theme.disabled_text};
    background-color: {theme.panel};
    border-color: {theme.border};
}}

QGroupBox {{
    background-color: {theme.panel};
    border: 1px solid {theme.border};
    border-radius: 8px;
    margin-top: 14px;
    padding: 14px 12px 12px 12px;
    font-weight: 600;
    color: {theme.title_strong};
}}

QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0 6px;
    color: {theme.title_strong};
    font-size: 14px;
    font-weight: 600;
}}

QFrame[panelCard="true"] {{
    background-color: {theme.panel};
    border: 1px solid {theme.border};
    border-radius: 8px;
}}

QFrame[workspaceBox="true"] {{
    background-color: {theme.workspace};
    border: 1px solid {theme.border};
    border-radius: 4px;
}}

QFrame[dropZone="true"] {{
    background-color: {theme.workspace};
    border: 1px dashed {theme.action_primary};
    border-radius: 8px;
}}

QFrame[dropZone="true"][dragActive="true"] {{
    background-color: {theme.selection};
    border: 2px solid {theme.action_primary};
}}

QLabel[role="panelTitle"] {{
    color: {theme.title_strong};
    font-size: 15px;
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
    padding: 6px 8px;
    font-size: 12px;
}}

QLabel[role="dangerBanner"] {{
    color: {theme.danger};
    background-color: {theme.danger_bg};
    border: 1px solid {theme.danger};
    border-radius: 6px;
    padding: 6px 8px;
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
    padding: 2px 6px;
    font-size: 11px;
    font-weight: 600;
}}

QPushButton {{
    min-height: 32px;
    padding: 0 12px;
    border: 1px solid {theme.button_border};
    border-radius: 6px;
    background-color: {theme.workspace};
    color: {theme.text_primary};
}}

QPushButton:hover {{
    border-color: {theme.action_primary};
}}

QPushButton:focus {{
    border: 2px solid {theme.action_primary};
}}

QPushButton[primary="true"] {{
    min-height: 34px;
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
    min-height: 30px;
    padding: 2px 8px;
    border: 1px solid {theme.button_border};
    border-radius: 6px;
    background-color: {theme.workspace};
    color: {theme.text_primary};
}}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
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
    spacing: 6px;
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
    padding: 5px 8px;
    font-size: 12px;
    font-weight: 600;
}}

QSplitter::handle {{
    background-color: {theme.border};
}}

QSplitter::handle:horizontal {{
    width: 5px;
    margin: 0 1px;
}}

QSplitter::handle:vertical {{
    height: 5px;
    margin: 1px 0;
}}

QSplitter::handle:hover {{
    background-color: {theme.splitter_hover};
}}

QScrollArea {{
    border: none;
    background: transparent;
}}
"""
