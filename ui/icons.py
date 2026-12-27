"""Built-in SVG vector icon library rendered via PySide6.QtSvg."""

from __future__ import annotations

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer

from ui.theme import LIGHT_PALETTE, ThemePalette

_SVG_PATHS: dict[str, str] = {
    "nav-step": (
        '<path d="M3 16h3l2-8 3 10 2-6 2 4h6" fill="none" stroke="{c}" '
        'stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "nav-dss": (
        '<rect x="6" y="6" width="12" height="12" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "nav-mcp": (
        '<circle cx="6" cy="12" r="2.5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<circle cx="18" cy="6" r="2.5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<circle cx="18" cy="18" r="2.5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M8.3 10.9L15.7 7.1M8.3 13.1L15.7 16.9" stroke="{c}" stroke-width="1.8"/>'
    ),
    "nav-expand": (
        '<path d="M4 6h16M4 12h10M4 18h16M16 9l3 3-3 3" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "nav-collapse": (
        '<path d="M4 6h16M10 12h10M4 18h16M8 9l-3 3 3 3" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "theme-dark": (
        '<path d="M19 14.5A7.5 7.5 0 0 1 9.5 5a7.5 7.5 0 1 0 9.5 9.5z" fill="none" '
        'stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "theme-light": (
        '<circle cx="12" cy="12" r="4" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3'
        'M4.9 19.1L7 17M17 7l2.1-2.1" stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "add-file": (
        '<path d="M14 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V9z" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
        '<path d="M14 3v6h6M12 12v6M9 15h6" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "replace-file": (
        '<path d="M4 7h12l-3-3M20 17H8l3 3" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "clear-all": (
        '<path d="M4 7h16M9 7V4h6v3M7 7l1 13h8l1-13M10 11v6M14 11v6" fill="none" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "zoom-box": (
        '<rect x="4" y="4" width="12" height="12" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-dasharray="3 2"/>'
        '<path d="M15 15l5 5" stroke="{c}" stroke-width="2" stroke-linecap="round"/>'
    ),
    "pan-hand": (
        '<path d="M12 3v18M3 12h18M9 6l3-3 3 3M9 18l3 3 3-3M6 9l-3 3 3 3M18 9l3 3-3 3" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
    ),
    "reset-view": (
        '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "crosshair": (
        '<circle cx="12" cy="12" r="5" fill="none" stroke="{c}" stroke-width="1.8"/>'
        '<path d="M12 2v5M12 17v5M2 12h5M17 12h5" stroke="{c}" stroke-width="1.8" '
        'stroke-linecap="round"/>'
    ),
    "grid": (
        '<rect x="3" y="3" width="18" height="18" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M9 3v18M15 3v18M3 9h18M3 15h18" stroke="{c}" '
        'stroke-width="1.4"/>'
    ),
    "legend-expanded": (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M6 9h3M11 9h7M6 13h3M11 13h7M6 17h3M11 17h5" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "legend-ref": (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M6 10h3M11 10h7" stroke="{c}" stroke-width="2" '
        'stroke-linecap="round"/><path d="M7 15h10" stroke="{c}" stroke-width="1.4" '
        'stroke-dasharray="2 2" stroke-linecap="round"/>'
    ),
    "legend-hidden": (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M5 19L19 5" stroke="{c}" stroke-width="1.8" '
        'stroke-linecap="round"/>'
    ),
    "curve-style": (
        '<path d="M3 7h18" stroke="{c}" stroke-width="2.6" stroke-linecap="round"/>'
        '<path d="M3 13h18" stroke="{c}" stroke-width="1.8" stroke-dasharray="4 3" '
        'stroke-linecap="round"/>'
        '<path d="M3 18h18" stroke="{c}" stroke-width="1.8" stroke-dasharray="1.5 3" '
        'stroke-linecap="round"/>'
    ),
    "chart-settings": (
        '<path d="M4 20h16M4 20V4" fill="none" stroke="{c}" stroke-width="1.8" '
        'stroke-linecap="round"/><circle cx="15" cy="9" r="3" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M15 4v2M15 12v2M10 9h2M18 9h2" stroke="{c}" '
        'stroke-width="1.6" stroke-linecap="round"/>'
    ),
    "quick-export": (
        '<path d="M12 3v11M8 10l4 4 4-4M4 17v2a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-2" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linecap="round" '
        'stroke-linejoin="round"/>'
    ),
    "export-plot": (
        '<rect x="3" y="4" width="18" height="14" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M7 14l3-4 3 3 2-2 2 3M12 18v3M9 21h6" fill="none" '
        'stroke="{c}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "layout-reset": (
        '<rect x="3" y="4" width="18" height="16" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M9 4v16M9 13h12" stroke="{c}" stroke-width="1.6"/>'
    ),
    "dock-collapse": (
        '<path d="M5 15l7-6 7 6" fill="none" stroke="{c}" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "dock-expand": (
        '<path d="M5 9l7 6 7-6" fill="none" stroke="{c}" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "dock-maximize": (
        '<rect x="5" y="5" width="14" height="14" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="2"/>'
    ),
    "dock-restore": (
        '<rect x="4" y="8" width="12" height="12" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M8 8V5.5A1.5 1.5 0 0 1 9.5 4H18.5A1.5 1.5 0 0 1 20 5.5'
        'V14.5A1.5 1.5 0 0 1 18.5 16H16" fill="none" stroke="{c}" stroke-width="1.8"/>'
    ),
    "dock-float": (
        '<rect x="4" y="9" width="11" height="11" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M12 4h8v8M20 4l-7 7" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "dock-dock": (
        '<rect x="4" y="4" width="16" height="16" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M10 4v16" stroke="{c}" stroke-width="1.8"/>'
    ),
    "dock-close": (
        '<path d="M6 6l12 12M18 6L6 18" fill="none" stroke="{c}" stroke-width="2" '
        'stroke-linecap="round"/>'
    ),
    "dock-file": (
        '<path d="M4 6a2 2 0 0 1 2-2h4l2 2h6a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2z" '
        'fill="none" stroke="{c}" stroke-width="1.8" stroke-linejoin="round"/>'
    ),
    "dock-curves": (
        '<path d="M4 7h4M10 7h10M4 12h4M10 12h10M4 17h4M10 17h10" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round"/>'
    ),
    "dock-wave": (
        '<path d="M3 16h3l2-8 3 10 2-6 2 4h6" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "dock-metrics": (
        '<rect x="3" y="4" width="18" height="16" rx="1.5" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M3 10h18M9 10v10M15 10v10" stroke="{c}" '
        'stroke-width="1.6"/>'
    ),
    "dock-log": (
        '<rect x="4" y="4" width="16" height="16" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M7 9l3 3-3 3M12 15h5" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "trash": (
        '<path d="M5 7h14M9 7V5h6v2M7 7l1 12h8l1-12" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "copy": (
        '<rect x="9" y="9" width="11" height="11" rx="2" fill="none" stroke="{c}" '
        'stroke-width="1.8"/><path d="M5 15H4a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2h9a2 2 0 0 1 2 2v1" '
        'fill="none" stroke="{c}" stroke-width="1.8"/>'
    ),
    "undo": (
        '<path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "more": (
        '<circle cx="6" cy="12" r="1.6" fill="{c}"/>'
        '<circle cx="12" cy="12" r="1.6" fill="{c}"/>'
        '<circle cx="18" cy="12" r="1.6" fill="{c}"/>'
    ),
    "update": (
        '<path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v5h-5" fill="none" stroke="{c}" '
        'stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>'
    ),
    "check": (
        '<path d="M5 12l5 5L19 7" fill="none" stroke="{c}" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round"/>'
    ),
}

_ICON_CACHE: dict[tuple[str, str, int], QIcon] = {}


def render_svg_icon(
    name: str,
    *,
    color: str | None = None,
    theme: ThemePalette | None = None,
    size: int = 16,
) -> QIcon:
    """Render a named built-in SVG icon tinted with the theme or explicit color."""

    active_theme = theme or LIGHT_PALETTE
    stroke = color or active_theme.text_primary
    cache_key = (name, stroke, size)
    cached = _ICON_CACHE.get(cache_key)
    if cached is not None:
        return cached

    body = _SVG_PATHS.get(name, _SVG_PATHS["dock-file"])
    svg_markup = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24">'
        + body.format(c=stroke)
        + "</svg>"
    )
    renderer = QSvgRenderer(QByteArray(svg_markup.encode("utf-8")))
    dpr = 2
    pixmap = QPixmap(size * dpr, size * dpr)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pixmap.setDevicePixelRatio(float(dpr))
    icon = QIcon(pixmap)
    _ICON_CACHE[cache_key] = icon
    return icon
