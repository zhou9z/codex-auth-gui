"""内联 SVG 线性图标与主题色绑定（无需外部图标库）。"""

from __future__ import annotations

import weakref
from typing import Callable

from PySide6.QtCore import QByteArray, QRectF, QSize, Qt
from PySide6.QtGui import QIcon, QPainter, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QAbstractButton, QLabel, QWidget

from . import theme as theme_mod

_SVG_TEMPLATE = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" '
    'fill="none" stroke="{color}" stroke-width="1.8" stroke-linecap="round" '
    'stroke-linejoin="round">{body}</svg>'
)

ICON_BODIES: dict[str, str] = {
    "overview": (
        '<rect x="3" y="3" width="7" height="9" rx="1.5"/><rect x="14" y="3" width="7" height="5" rx="1.5"/>'
        '<rect x="14" y="12" width="7" height="9" rx="1.5"/><rect x="3" y="16" width="7" height="5" rx="1.5"/>'
    ),
    "accounts": (
        '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/>'
        '<path d="M22 21v-2a4 4 0 0 0-3-3.87"/><path d="M16 3.13a4 4 0 0 1 0 7.75"/>'
    ),
    "backup": (
        '<ellipse cx="12" cy="5" rx="9" ry="3"/><path d="M3 5v14c0 1.66 4.03 3 9 3s9-1.34 9-3V5"/>'
        '<path d="M3 12c0 1.66 4.03 3 9 3s9-1.34 9-3"/>'
    ),
    "settings": (
        '<circle cx="12" cy="12" r="3"/>'
        '<path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 '
        '1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1 '
        '-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 '
        '1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 '
        '1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51h.01a1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 '
        '2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0 '
        '-1.51 1z"/>'
    ),
    "about": '<circle cx="12" cy="12" r="10"/><path d="M12 16v-4"/><path d="M12 8h.01"/>',
    "refresh": '<path d="M21 12a9 9 0 1 1-2.64-6.36"/><polyline points="21 3 21 9 15 9"/>',
    "play": '<polygon points="6 4 20 12 6 20 6 4"/>',
    "plus": '<path d="M12 5v14"/><path d="M5 12h14"/>',
    "edit": '<path d="M12 20h9"/><path d="M16.5 3.5a2.12 2.12 0 0 1 3 3L7 19l-4 1 1-4Z"/>',
    "trash": (
        '<polyline points="3 6 5 6 21 6"/><path d="M19 6l-1 14a2 2 0 0 1-2 2H8a2 2 0 0 1-2-2L5 6"/>'
        '<path d="M10 11v6"/><path d="M14 11v6"/><path d="M9 6V4a1 1 0 0 1 1-1h4a1 1 0 0 1 1 1v2"/>'
    ),
    "switch": (
        '<polyline points="17 1 21 5 17 9"/><path d="M3 11V9a4 4 0 0 1 4-4h14"/>'
        '<polyline points="7 23 3 19 7 15"/><path d="M21 13v2a4 4 0 0 1-4 4H3"/>'
    ),
    "undo": '<polyline points="9 14 4 9 9 4"/><path d="M20 20v-7a4 4 0 0 0-4-4H4"/>',
    "check": '<polyline points="20 6 9 17 4 12"/>',
    "alert": (
        '<path d="M10.29 3.86 1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0Z"/>'
        '<line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>'
    ),
    "folder": '<path d="M22 19a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h5l2 3h9a2 2 0 0 1 2 2z"/>',
    "clock": '<circle cx="12" cy="12" r="10"/><polyline points="12 6 12 12 16 14"/>',
    "shield": '<path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>',
    "info": '<circle cx="12" cy="12" r="10"/><line x1="12" y1="16" x2="12" y2="12"/><line x1="12" y1="8" x2="12.01" y2="8"/>',
    "x": '<line x1="18" y1="6" x2="6" y2="18"/><line x1="6" y1="6" x2="18" y2="18"/>',
    "external": (
        '<path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>'
        '<polyline points="15 3 21 3 21 9"/><line x1="10" y1="14" x2="21" y2="3"/>'
    ),
    "archive": (
        '<rect x="2" y="3" width="20" height="5" rx="1"/><path d="M4 8v11a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8"/>'
        '<path d="M10 12h4"/>'
    ),
    "history": (
        '<path d="M3 3v5h5"/><path d="M3.05 13A9 9 0 1 0 6 5.3L3 8"/>'
        '<polyline points="12 7 12 12 15 14"/>'
    ),
    "activity": '<polyline points="22 12 18 12 15 21 9 3 6 12 2 12"/>',
    "lock": '<rect x="3" y="11" width="18" height="11" rx="2"/><path d="M7 11V7a5 5 0 0 1 10 0v4"/>',
    "terminal": '<polyline points="4 17 10 11 4 5"/><line x1="12" y1="19" x2="20" y2="19"/>',
    "chevron_right": '<polyline points="9 18 15 12 9 6"/>',
    "chevron_down": '<polyline points="6 9 12 15 18 9"/>',
    "restore": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><polyline points="3 3 3 8 8 8"/>',
    "tag": (
        '<path d="M20.59 13.41 12 22 2 12V2h10l8.59 8.59a2 2 0 0 1 0 2.82Z"/>'
        '<circle cx="7" cy="7" r="1.5"/>'
    ),
    "eye_off": (
        '<path d="M17.94 17.94A10.07 10.07 0 0 1 12 20c-7 0-11-8-11-8a18.45 18.45 0 0 1 5.06-5.94'
        'M9.9 4.24A9.12 9.12 0 0 1 12 4c7 0 11 8 11 8a18.5 18.5 0 0 1-2.16 3.19'
        'm-6.72-1.07a3 3 0 1 1-4.24-4.24"/><line x1="1" y1="1" x2="23" y2="23"/>'
    ),
    "reset": (
        '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><polyline points="3 3 3 8 8 8"/>'
        '<path d="M12 8v4l3 2"/>'
    ),
    "dot": '<circle cx="12" cy="12" r="4" fill="{color}" stroke="none"/>',
}

_TONE_MAP = {
    "primary": "text",
    "secondary": "text_secondary",
    "muted": "text_muted",
    "danger": "critical",
    "success": "good",
    "warning": "low",
    "on-accent": "accent_text",
    "accent": "accent",
}

_pixmap_cache: dict[tuple[str, str, int], QPixmap] = {}
_targets: list[tuple[weakref.ref, Callable[[], None]]] = []


def tone_color(tone: str) -> str:
    colors = theme_mod.current_colors()
    attr = _TONE_MAP.get(tone, tone)
    return getattr(colors, attr, colors.text_secondary)


def svg_pixmap(name: str, color: str, size: int = 18, dpr: float = 2.0) -> QPixmap:
    key = (name, color, int(size * 10))
    cached = _pixmap_cache.get(key)
    if cached is not None:
        return cached
    body = ICON_BODIES.get(name, ICON_BODIES["info"]).replace("{color}", color)
    svg = _SVG_TEMPLATE.format(color=color, body=body)
    renderer = QSvgRenderer(QByteArray(svg.encode("utf-8")))
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    renderer.render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    _pixmap_cache[key] = pixmap
    return pixmap


def icon(name: str, tone: str = "secondary", size: int = 18) -> QIcon:
    color = tone_color(tone)
    return QIcon(svg_pixmap(name, color, size))


def bind_icon(
    widget: QWidget,
    name: str,
    tone: str = "secondary",
    size: int = 18,
) -> None:
    """给按钮/标签绑定主题色图标，并在主题切换时自动刷新。"""

    def apply() -> None:
        color = tone_color(tone)
        pixmap = svg_pixmap(name, color, size)
        if isinstance(widget, QAbstractButton):
            widget.setIcon(QIcon(pixmap))
            widget.setIconSize(QSize(size, size))
        elif isinstance(widget, QLabel):
            widget.setPixmap(pixmap)
            widget.setFixedSize(size, size)
            widget.setAlignment(Qt.AlignmentFlag.AlignCenter)

    apply()
    _targets.append((weakref.ref(widget), apply))


def refresh_all() -> None:
    """主题切换后重新渲染所有已绑定图标。"""
    alive: list[tuple[weakref.ref, Callable[[], None]]] = []
    for ref, apply in _targets:
        widget = ref()
        if widget is None:
            continue
        try:
            apply()
        except RuntimeError:
            continue
        alive.append((ref, apply))
    _targets[:] = alive


def app_icon() -> QIcon:
    """加载应用图标（logo.ico / logo.svg），失败时用内联终端图标兜底。"""
    from ..paths import resource_path

    for filename in ("logo.ico", "logo.png"):
        path = resource_path(filename)
        if path.is_file():
            return QIcon(str(path))
    svg_path = resource_path("logo.svg")
    if svg_path.is_file():
        renderer = QSvgRenderer(str(svg_path))
        pixmap = QPixmap(256, 256)
        pixmap.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pixmap)
        renderer.render(painter, QRectF(0, 0, 256, 256))
        painter.end()
        return QIcon(pixmap)
    return icon("terminal", "primary", 32)


def logo_pixmap(size: int = 36, dpr: float = 2.0) -> QPixmap:
    from ..paths import resource_path

    svg_path = resource_path("logo.svg")
    pixmap = QPixmap(int(size * dpr), int(size * dpr))
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if svg_path.is_file():
        QSvgRenderer(str(svg_path)).render(painter, QRectF(0, 0, size * dpr, size * dpr))
    painter.end()
    pixmap.setDevicePixelRatio(dpr)
    return pixmap
