"""通用自定义控件：卡片、徽章、额度进度条、开关、流式布局等。"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QPainter, QPainterPath
from PySide6.QtWidgets import (
    QAbstractButton,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLayout,
    QPushButton,
    QSizePolicy,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import icons
from . import theme as theme_mod


def repolish(widget: QWidget) -> None:
    style = widget.style()
    style.unpolish(widget)
    style.polish(widget)
    widget.update()


def set_prop(widget: QWidget, name: str, value: str) -> None:
    widget.setProperty(name, value)
    repolish(widget)


def make_label(text: str = "", role: str | None = None, wrap: bool = False) -> QLabel:
    lbl = QLabel(text)
    if role:
        lbl.setProperty("role", role)
    lbl.setWordWrap(wrap)
    if wrap:
        # 中文长文本没有空格，若使用默认最小宽度会撑破布局；允许在可用宽度内换行
        lbl.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        lbl.setMinimumWidth(0)
    lbl.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
    return lbl


class ElidedLabel(QLabel):
    """单行省略标签：宽度不足时自动显示省略号，完整内容放入 tooltip。"""

    def __init__(
        self,
        text: str = "",
        role: str | None = None,
        mode: Qt.TextElideMode = Qt.TextElideMode.ElideRight,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self._full_text = text or ""
        self._mode = mode
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)
        self.setToolTip(self._full_text)
        super().setText(self._full_text)

    def set_full_text(self, text: str) -> None:
        self._full_text = text or ""
        self.setToolTip(self._full_text)
        self._apply_elide()

    def full_text(self) -> str:
        return self._full_text

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._apply_elide()

    def changeEvent(self, event) -> None:  # noqa: N802
        from PySide6.QtCore import QEvent

        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange:
            self._apply_elide()

    def _apply_elide(self) -> None:
        width = max(0, self.width() - 1)
        if width <= 0:
            elided = self._full_text
        else:
            elided = self.fontMetrics().elidedText(self._full_text, self._mode, width)
        if super().text() != elided:
            super().setText(elided)


def make_title(text: str) -> QLabel:
    return make_label(text, "pageTitle")


def make_subtitle(text: str) -> QLabel:
    return make_label(text, "pageSubtitle", wrap=True)


class Card(QFrame):
    def __init__(self, parent: QWidget | None = None, active: bool = False, padding: int = 16, spacing: int = 10):
        super().__init__(parent)
        self.setObjectName("card")
        self.setProperty("active", "true" if active else "false")
        self.vbox = QVBoxLayout(self)
        self.vbox.setContentsMargins(padding, padding, padding, padding)
        self.vbox.setSpacing(spacing)

    def set_active(self, active: bool) -> None:
        set_prop(self, "active", "true" if active else "false")


class Badge(QLabel):
    def __init__(self, text: str = "", tone: str = "default", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setProperty("badge", "true")
        self.setProperty("tone", tone)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)

    def set_tone(self, tone: str) -> None:
        set_prop(self, "tone", tone)


class Separator(QFrame):
    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("separator")
        self.setFixedHeight(1)


class Avatar(QWidget):
    def __init__(self, text: str = "?", size: int = 38, parent: QWidget | None = None):
        super().__init__(parent)
        self._size = size
        self._initial = "?"
        self.set_text(text)
        self.setFixedSize(size, size)

    def set_text(self, text: str) -> None:
        name = (text or "?").strip()
        self._initial = name[:1].upper() if name else "?"
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        c = theme_mod.current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(1, 1, self._size - 2, self._size - 2)
        painter.setPen(QColor(c.border_strong))
        painter.setBrush(QColor(c.card_hover))
        painter.drawEllipse(rect)
        font = QFont(self.font())
        font.setPixelSize(int(self._size * 0.42))
        font.setWeight(QFont.Weight.DemiBold)
        painter.setFont(font)
        painter.setPen(QColor(c.text))
        painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, self._initial)
        painter.end()


class Dot(QWidget):
    """小圆点状态指示。"""

    def __init__(self, tone: str = "muted", size: int = 8, parent: QWidget | None = None):
        super().__init__(parent)
        self._tone = tone
        self._dot_size = size
        self.setFixedSize(size + 2, size + 2)

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        c = theme_mod.current_colors()
        color = {
            "success": c.good,
            "warning": c.low,
            "danger": c.critical,
            "accent": c.accent,
            "muted": c.text_muted,
        }.get(self._tone, c.text_muted)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(color))
        offset = 1
        painter.drawEllipse(offset, offset, self._dot_size, self._dot_size)
        painter.end()


class QuotaBar(QWidget):
    """额度进度条：绿色充足 / 橙色较低 / 红色即将用尽 / 灰色未知或过期。"""

    def __init__(self, parent: QWidget | None = None, height: int = 8):
        super().__init__(parent)
        self._height = height
        self._remaining: float | None = None
        self._level = "unknown"
        self._stale = False
        self.setFixedHeight(height + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_state(self, remaining: float | None, level: str | None = None, stale: bool = False) -> None:
        from ..core.models import quota_level

        self._remaining = remaining
        self._stale = stale
        self._level = level or quota_level(remaining)
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        c = theme_mod.current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        top = (self.height() - self._height) / 2
        track_rect = QRectF(0, top, self.width(), self._height)
        radius = self._height / 2
        track = QPainterPath()
        track.addRoundedRect(track_rect, radius, radius)
        painter.fillPath(track, QColor(c.border))
        if self._remaining is not None:
            if self._stale:
                color = c.unknown
            else:
                color = {"good": c.good, "low": c.low, "critical": c.critical}.get(self._level, c.good)
            fraction = max(0.0, min(100.0, self._remaining)) / 100.0
            if fraction > 0:
                width = max(self._height, track_rect.width() * fraction)
                width = min(width, track_rect.width())
                fill_rect = QRectF(track_rect.x(), track_rect.y(), width, self._height)
                fill = QPainterPath()
                fill.addRoundedRect(fill_rect, radius, radius)
                painter.fillPath(fill, QColor(color))
        painter.end()


class LinearProgress(QWidget):
    """通用进度条（备份/恢复进度），使用强调色。"""

    def __init__(self, parent: QWidget | None = None, height: int = 8):
        super().__init__(parent)
        self._height = height
        self._percent: float | None = None
        self.setFixedHeight(height + 2)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set_percent(self, percent: float | None) -> None:
        self._percent = None if percent is None else max(0.0, min(100.0, float(percent)))
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        c = theme_mod.current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        top = (self.height() - self._height) / 2
        track_rect = QRectF(0, top, self.width(), self._height)
        radius = self._height / 2
        track = QPainterPath()
        track.addRoundedRect(track_rect, radius, radius)
        painter.fillPath(track, QColor(c.border))
        if self._percent is not None and self._percent > 0:
            width = max(self._height, track_rect.width() * self._percent / 100.0)
            width = min(width, track_rect.width())
            fill = QPainterPath()
            fill.addRoundedRect(QRectF(track_rect.x(), track_rect.y(), width, self._height), radius, radius)
            painter.fillPath(fill, QColor(c.accent))
        painter.end()


class ToggleSwitch(QAbstractButton):
    """Windows 11 风格开关。"""

    def __init__(self, checked: bool = False, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCheckable(True)
        self.setChecked(checked)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(42, 22)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(42, 22)

    def paintEvent(self, event) -> None:  # noqa: N802
        c = theme_mod.current_colors()
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        track = QRectF(1, 3, 38, 16)
        radius = 8.0
        if not self.isEnabled():
            track_color, knob_color = c.border, c.text_muted
        elif self.isChecked():
            track_color, knob_color = c.accent, c.accent_text
        else:
            track_color = c.border_strong
            knob_color = c.text_secondary if c.mode == "dark" else c.card
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(track_color))
        painter.drawRoundedRect(track, radius, radius)
        diameter = 12.0
        x = 26.0 if self.isChecked() else 3.0
        painter.setBrush(QColor(knob_color))
        painter.drawEllipse(QRectF(x, 5, diameter, diameter))
        painter.end()


class IconButton(QToolButton):
    def __init__(
        self,
        icon_name: str,
        tooltip: str = "",
        tone: str = "secondary",
        icon_size: int = 16,
        variant: str | None = None,
        on_click=None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        if tooltip:
            self.setToolTip(tooltip)
        if variant:
            self.setProperty("variant", variant)
        self._icon_name = icon_name
        self._tone = tone
        self._icon_size = icon_size
        icons.bind_icon(self, icon_name, tone, icon_size)
        if on_click is not None:
            self.clicked.connect(on_click)

    def set_tone(self, tone: str) -> None:
        self._tone = tone
        icons.bind_icon(self, self._icon_name, tone, self._icon_size)


def make_button(
    text: str,
    icon_name: str | None = None,
    variant: str | None = None,
    size: str | None = None,
    tone: str | None = None,
    tooltip: str | None = None,
    on_click=None,
    checkable: bool = False,
) -> QPushButton:
    button = QPushButton(text)
    if variant:
        button.setProperty("variant", variant)
    if size:
        button.setProperty("size", size)
    button.setCheckable(checkable)
    button.setCursor(Qt.CursorShape.PointingHandCursor)
    if tooltip:
        button.setToolTip(tooltip)
    if icon_name:
        if tone is None:
            tone = "on-accent" if variant == "primary" else ("danger" if variant == "danger" else "secondary")
        icons.bind_icon(button, icon_name, tone, 15)
    if on_click is not None:
        button.clicked.connect(on_click)
    return button


class Banner(QFrame):
    """提示条：info / warning / danger / success。"""

    def __init__(
        self,
        text: str = "",
        tone: str = "info",
        icon_name: str | None = None,
        action_text: str | None = None,
        on_action=None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        self.setObjectName("banner")
        self._tone = tone
        self.setProperty("tone", tone)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(14, 10, 12, 10)
        layout.setSpacing(10)
        self._icon = QLabel()
        icon_tone = {"warning": "warning", "danger": "danger", "success": "success"}.get(tone, "secondary")
        icons.bind_icon(self._icon, icon_name or ("alert" if tone in ("warning", "danger") else "info"), icon_tone, 16)
        layout.addWidget(self._icon, 0, Qt.AlignmentFlag.AlignTop)
        self.label = QLabel(text)
        self.label.setWordWrap(True)
        self.label.setProperty("role", "secondary")
        layout.addWidget(self.label, 1)
        self.action_button: QPushButton | None = None
        if action_text:
            self.action_button = make_button(action_text, variant="ghost", size="sm", on_click=on_action)
            layout.addWidget(self.action_button, 0, Qt.AlignmentFlag.AlignVCenter)

    def set_text(self, text: str) -> None:
        self.label.setText(text)


class EmptyState(QWidget):
    def __init__(
        self,
        icon_name: str,
        title: str,
        description: str,
        button_text: str | None = None,
        on_button=None,
        parent: QWidget | None = None,
    ):
        super().__init__(parent)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 40, 24, 40)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_label = QLabel()
        icons.bind_icon(icon_label, icon_name, "muted", 40)
        layout.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignHCenter)
        title_label = make_label(title, "cardTitle")
        title_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title_label)
        desc = make_label(description, "secondary", wrap=True)
        desc.setAlignment(Qt.AlignmentFlag.AlignCenter)
        desc.setMaximumWidth(420)
        layout.addWidget(desc, 0, Qt.AlignmentFlag.AlignHCenter)
        if button_text and on_button:
            btn = make_button(button_text, icon_name="plus", variant="primary", on_click=on_button)
            layout.addSpacing(6)
            layout.addWidget(btn, 0, Qt.AlignmentFlag.AlignHCenter)


class ClickableFrame(QFrame):
    clicked = Signal()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        super().mouseReleaseEvent(event)


class FlowLayout(QLayout):
    """自动换行的流式布局（用于账号额度卡片）。"""

    def __init__(self, parent: QWidget | None = None, h_spacing: int = 14, v_spacing: int = 14):
        super().__init__(parent)
        self._items: list = []
        self._h_spacing = h_spacing
        self._v_spacing = v_spacing
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items[index]
        return None

    def takeAt(self, index: int):  # noqa: N802
        if 0 <= index < len(self._items):
            return self._items.pop(index)
        return None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._do_layout(QRect(0, 0, width, 0), True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._do_layout(rect, False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        size = QSize()
        for item in self._items:
            size = size.expandedTo(item.minimumSize())
        margins = self.contentsMargins()
        size += QSize(margins.left() + margins.right(), margins.top() + margins.bottom())
        return size

    def _do_layout(self, rect: QRect, test_only: bool) -> int:
        margins = self.contentsMargins()
        effective = rect.adjusted(margins.left(), margins.top(), -margins.right(), -margins.bottom())
        x = effective.x()
        y = effective.y()
        line_height = 0
        for item in self._items:
            item_size = item.sizeHint()
            next_x = x + item_size.width() + self._h_spacing
            if next_x - self._h_spacing > effective.right() + 1 and line_height > 0:
                x = effective.x()
                y = y + line_height + self._v_spacing
                next_x = x + item_size.width() + self._h_spacing
                line_height = 0
            if not test_only:
                item.setGeometry(QRect(QPoint(x, y), item_size))
            x = next_x
            line_height = max(line_height, item_size.height())
        return y + line_height - rect.y() + margins.bottom()
