"""主题配色与全局 QSS（深色默认 / 浅色 / 跟随系统）。"""

from __future__ import annotations

from dataclasses import dataclass
from string import Template

from PySide6.QtCore import QObject, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QPalette
from PySide6.QtWidgets import QApplication

from ..paths import resource_url


@dataclass(frozen=True)
class ThemeColors:
    mode: str
    bg: str
    bg_elevated: str
    sidebar: str
    card: str
    card_hover: str
    card_active: str
    input_bg: str
    border: str
    border_strong: str
    text: str
    text_secondary: str
    text_muted: str
    accent: str
    accent_hover: str
    accent_text: str
    good: str
    low: str
    critical: str
    unknown: str
    scrollbar: str
    selection: str

    def rgba(self, hex_color: str, alpha: float) -> str:
        color = QColor(hex_color)
        return f"rgba({color.red()}, {color.green()}, {color.blue()}, {alpha:.2f})"


DARK = ThemeColors(
    mode="dark",
    bg="#0e0f11",
    bg_elevated="#131417",
    sidebar="#121316",
    card="#17181c",
    card_hover="#1d1f24",
    card_active="#202329",
    input_bg="#121316",
    border="#262930",
    border_strong="#3a3e48",
    text="#f3f4f6",
    text_secondary="#a1a7b3",
    text_muted="#6f7684",
    accent="#f3f4f6",
    accent_hover="#ffffff",
    accent_text="#121316",
    good="#46c46e",
    low="#e3a13b",
    critical="#f0614f",
    unknown="#5c6372",
    scrollbar="#33373f",
    selection="#22252b",
)

LIGHT = ThemeColors(
    mode="light",
    bg="#f5f5f6",
    bg_elevated="#efeff1",
    sidebar="#ededf0",
    card="#ffffff",
    card_hover="#f4f4f6",
    card_active="#ececef",
    input_bg="#ffffff",
    border="#e2e3e8",
    border_strong="#c9ccd4",
    text="#16171a",
    text_secondary="#5d6370",
    text_muted="#8a909c",
    accent="#17181b",
    accent_hover="#2b2d33",
    accent_text="#ffffff",
    good="#1d9a55",
    low="#c07d16",
    critical="#d63d30",
    unknown="#a3a9b4",
    scrollbar="#c7cad1",
    selection="#f0f0f3",
)

_CURRENT: ThemeColors = DARK


def current_colors() -> ThemeColors:
    return _CURRENT


_QSS_TEMPLATE = Template("""
* { outline: none; }

QWidget {
    color: $text;
    font-size: 13px;
}

QMainWindow, QDialog, QMessageBox {
    background-color: $bg;
}

QWidget#root, QWidget#pageBody, QWidget#scrollContent {
    background-color: transparent;
}

QFrame#sidebar {
    background-color: $sidebar;
    border-right: 1px solid $border;
}

QFrame#card {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 12px;
}

QFrame#card[active="true"] {
    background-color: $card_active;
    border: 1px solid $border_strong;
}

QFrame#priceCard {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 12px;
}
QFrame#priceCard:hover {
    background-color: $card_hover;
    border-color: $border_strong;
}

QFrame#innerCard {
    background-color: $bg_elevated;
    border: 1px solid $border;
    border-radius: 10px;
}

QFrame#separator {
    background-color: $border;
    border: none;
    max-height: 1px;
    min-height: 1px;
}

QFrame#statusBar {
    background-color: transparent;
    border-top: 1px solid $border;
}

QLabel#toast {
    background-color: $card;
    color: $text;
    border: 1px solid $border_strong;
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 13px;
}

QFrame#banner {
    background-color: $card;
    border: 1px solid $border;
    border-radius: 10px;
}
QFrame#banner[tone="warning"] {
    background-color: $low_bg;
    border: 1px solid $low_border;
}
QFrame#banner[tone="danger"] {
    background-color: $critical_bg;
    border: 1px solid $critical_border;
}
QFrame#banner[tone="success"] {
    background-color: $good_bg;
    border: 1px solid $good_border;
}
QFrame#banner[tone="info"] {
    background-color: $card_hover;
    border: 1px solid $border;
}

QLabel {
    background: transparent;
    color: $text;
}
QLabel[role="pageTitle"] {
    font-size: 22px;
    font-weight: 600;
    color: $text;
}
QLabel[role="pageSubtitle"] {
    font-size: 13px;
    color: $text_secondary;
}
QLabel[role="sectionTitle"] {
    font-size: 15px;
    font-weight: 600;
    color: $text;
}
QLabel[role="cardTitle"] {
    font-size: 15px;
    font-weight: 600;
    color: $text;
}
QLabel[role="secondary"] {
    color: $text_secondary;
}
QLabel[role="small"] {
    font-size: 12px;
    color: $text_secondary;
}
QLabel[role="muted"] {
    font-size: 12px;
    color: $text_muted;
}
QLabel[role="value"] {
    font-size: 13px;
    font-weight: 600;
    color: $text;
}
QLabel[role="bigValue"] {
    font-size: 26px;
    font-weight: 600;
    color: $text;
}
QLabel[role="heroName"] {
    font-size: 18px;
    font-weight: 600;
    color: $text;
}
QLabel[role="brandName"] {
    font-size: 15px;
    font-weight: 600;
    color: $text;
}
QLabel[role="brandSub"] {
    font-size: 11px;
    color: $text_muted;
}
QLabel[color="success"] {
    color: $good;
}
QLabel[color="warning"] {
    color: $low;
}
QLabel[color="danger"] {
    color: $critical;
}
QLabel[color="muted"] {
    color: $text_muted;
}
QLabel[color="secondary"] {
    color: $text_secondary;
}
QLabel[role="link"] {
    color: $text;
    text-decoration: underline;
}
QLabel[badge="true"] {
    border-radius: 9px;
    padding: 2px 9px;
    font-size: 11px;
    font-weight: 600;
    color: $text_secondary;
    background-color: $card_hover;
    border: 1px solid $border;
}
QLabel[badge="true"][tone="success"] {
    color: $good;
    background-color: $good_bg;
    border: 1px solid $good_border;
}
QLabel[badge="true"][tone="warning"] {
    color: $low;
    background-color: $low_bg;
    border: 1px solid $low_border;
}
QLabel[badge="true"][tone="danger"] {
    color: $critical;
    background-color: $critical_bg;
    border: 1px solid $critical_border;
}
QLabel[badge="true"][tone="accent"] {
    color: $accent_text;
    background-color: $accent;
    border: 1px solid $accent;
}
QLabel[badge="true"][tone="outline"] {
    color: $text_secondary;
    background-color: transparent;
    border: 1px solid $border_strong;
}

QPushButton {
    background-color: transparent;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 500;
    min-height: 20px;
}
QPushButton:hover {
    background-color: $card_hover;
    border-color: $border_strong;
}
QPushButton:pressed {
    background-color: $card_active;
}
QPushButton:focus {
    border-color: $border_strong;
}
QPushButton:disabled {
    color: $text_muted;
    border-color: $border;
    background-color: transparent;
}
QPushButton[variant="primary"] {
    background-color: $accent;
    color: $accent_text;
    border-color: $accent;
    font-weight: 600;
}
QPushButton[variant="primary"]:hover {
    background-color: $accent_hover;
    border-color: $accent_hover;
}
QPushButton[variant="primary"]:pressed {
    background-color: $accent_hover;
}
QPushButton[variant="primary"]:disabled {
    background-color: $border;
    color: $text_muted;
    border-color: $border;
}
QPushButton[variant="ghost"] {
    background-color: transparent;
    border-color: transparent;
}
QPushButton[variant="ghost"]:hover {
    background-color: $card_hover;
    border-color: transparent;
}
QPushButton[variant="ghost"]:checked {
    background-color: $selection;
    border-color: $border_strong;
    color: $text;
}
QPushButton[variant="ghost"]:disabled {
    color: $text_muted;
    background-color: transparent;
    border-color: transparent;
}
QPushButton[variant="danger"] {
    color: $critical;
}
QPushButton[variant="danger"]:hover {
    background-color: $critical_bg;
    border-color: $critical_border;
}
QPushButton[variant="danger"]:disabled {
    color: $text_muted;
}
QPushButton[variant="danger"]:checked {
    background-color: $critical_bg;
    border-color: $critical_border;
}
QPushButton[size="sm"] {
    padding: 3px 10px;
    font-size: 12px;
    border-radius: 7px;
}
QPushButton[nav="true"] {
    text-align: left;
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: 8px;
    padding: 9px 12px;
    font-size: 13px;
    font-weight: 500;
    color: $text_secondary;
}
QPushButton[nav="true"]:hover {
    background-color: $card_hover;
    color: $text;
}
QPushButton[nav="true"]:checked {
    background-color: $selection;
    border-color: $border;
    color: $text;
    font-weight: 600;
}
QPushButton[action="true"] {
    background-color: transparent;
    border-color: transparent;
    color: $text_secondary;
    padding: 5px 10px;
    font-size: 12px;
}
QPushButton[action="true"]:hover {
    background-color: $card_hover;
    color: $text;
    border-color: transparent;
}
QPushButton[action="true"]:disabled {
    color: $text_muted;
}

QToolButton {
    background-color: transparent;
    border: none;
    border-radius: 7px;
    padding: 4px;
    color: $text_secondary;
}
QToolButton:hover {
    background-color: $card_hover;
}
QToolButton:pressed {
    background-color: $card_active;
}
QToolButton:disabled {
    color: $text_muted;
}
QToolButton[variant="danger"]:hover {
    background-color: $critical_bg;
}
QToolButton#splitArrow {
    background-color: transparent;
    border: 1px solid $border;
    border-radius: 7px;
    padding: 3px;
}
QToolButton#splitArrow:hover {
    background-color: $card_hover;
    border-color: $border_strong;
}
QToolButton#splitArrow:pressed {
    background-color: $card_active;
}
QToolButton#splitArrow:disabled {
    border-color: $border;
    background-color: transparent;
}

QLineEdit, QPlainTextEdit, QTextEdit {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 13px;
    selection-background-color: $accent;
    selection-color: $accent_text;
}
QLineEdit:focus, QPlainTextEdit:focus {
    border-color: $border_strong;
}
QLineEdit:disabled {
    color: $text_muted;
}

QComboBox {
    background-color: $input_bg;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 5px 28px 5px 10px;
    font-size: 13px;
    min-height: 22px;
}
QComboBox:hover, QComboBox:focus {
    border-color: $border_strong;
}
QComboBox:disabled {
    color: $text_muted;
}
QComboBox::drop-down {
    subcontrol-origin: padding;
    subcontrol-position: center right;
    width: 26px;
    border: none;
    background: transparent;
}
QComboBox::down-arrow {
    image: url("$chevron");
    width: 12px;
    height: 12px;
}
QComboBox QAbstractItemView {
    background-color: $card;
    color: $text;
    border: 1px solid $border;
    border-radius: 8px;
    padding: 4px;
    outline: 0;
    selection-background-color: $card_hover;
    selection-color: $text;
}

QCheckBox {
    spacing: 8px;
    color: $text;
    font-size: 13px;
}
QCheckBox:disabled {
    color: $text_muted;
}
QCheckBox::indicator {
    width: 18px;
    height: 18px;
    border-radius: 5px;
    border: 1px solid $border_strong;
    background-color: $input_bg;
}
QCheckBox::indicator:hover {
    border-color: $text_muted;
}
QCheckBox::indicator:checked {
    background-color: $accent;
    border-color: $accent;
    image: url("$check");
}
QCheckBox::indicator:disabled {
    border-color: $border;
    background-color: $bg_elevated;
}

QScrollArea {
    border: none;
    background: transparent;
}
QScrollArea > QWidget > QWidget {
    background: transparent;
}
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 2px;
}
QScrollBar::handle:vertical {
    background: $scrollbar;
    border-radius: 4px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background: $border_strong;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
    width: 0px;
    background: transparent;
}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: transparent;
}
QScrollBar:horizontal {
    background: transparent;
    height: 10px;
    margin: 2px;
}
QScrollBar::handle:horizontal {
    background: $scrollbar;
    border-radius: 4px;
    min-width: 28px;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
    height: 0px;
}

QMenu {
    background-color: $card;
    color: $text;
    border: 1px solid $border;
    border-radius: 10px;
    padding: 6px;
    font-size: 13px;
}
QMenu::item {
    padding: 6px 22px 6px 12px;
    border-radius: 6px;
    color: $text;
}
QMenu::item:selected {
    background-color: $card_hover;
}
QMenu::item:disabled {
    color: $text_muted;
}
QMenu::separator {
    height: 1px;
    background-color: $border;
    margin: 5px 8px;
}

QToolTip {
    background-color: $card;
    color: $text;
    border: 1px solid $border_strong;
    padding: 5px 8px;
    font-size: 12px;
}

QProgressBar {
    background-color: $border;
    border: none;
    border-radius: 4px;
    max-height: 8px;
    min-height: 8px;
    text-align: center;
}
QProgressBar::chunk {
    background-color: $accent;
    border-radius: 4px;
}

QMessageBox QLabel {
    color: $text;
}
QDialog QLabel {
    color: $text;
}

QTableWidget {
    background-color: transparent;
    border: none;
    color: $text;
    gridline-color: transparent;
    selection-background-color: $card_hover;
    selection-color: $text;
    font-size: 13px;
}
QTableWidget::item {
    padding: 4px 8px;
    border: none;
}
QHeaderView::section {
    background-color: transparent;
    color: $text_muted;
    border: none;
    border-bottom: 1px solid $border;
    padding: 6px 8px;
    font-size: 12px;
    font-weight: 600;
}
""")


def build_stylesheet(c: ThemeColors) -> str:
    mapping = {
        "chevron": resource_url(f"chevron-down-{c.mode}.svg"),
        "check": resource_url(f"check-on-accent-{c.mode}.svg"),
        "good_bg": c.rgba(c.good, 0.12),
        "good_border": c.rgba(c.good, 0.35),
        "low_bg": c.rgba(c.low, 0.12),
        "low_border": c.rgba(c.low, 0.38),
        "critical_bg": c.rgba(c.critical, 0.12),
        "critical_border": c.rgba(c.critical, 0.38),
    }
    for field_name in c.__dataclass_fields__:
        if field_name not in mapping:
            mapping[field_name] = getattr(c, field_name)
    return _QSS_TEMPLATE.substitute(mapping)


def _system_prefers_dark() -> bool:
    """读取 Windows 应用深浅色偏好作为兜底。"""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
        ) as key:
            value, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
            return int(value) == 0
    except OSError:
        return True


class ThemeManager(QObject):
    changed = Signal()

    def __init__(self, app: QApplication):
        super().__init__(app)
        self.app = app
        self.setting = "dark"
        self.resolved = "dark"
        self.colors: ThemeColors = DARK
        self._connected = False
        try:
            self.app.styleHints().colorSchemeChanged.connect(self._on_system_changed)
            self._connected = True
        except Exception:  # noqa: BLE001
            self._connected = False

    def resolve(self, setting: str | None = None) -> str:
        setting = setting or self.setting
        if setting in ("dark", "light"):
            return setting
        try:
            scheme = QGuiApplication.styleHints().colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return "dark"
            if scheme == Qt.ColorScheme.Light:
                return "light"
        except Exception:  # noqa: BLE001
            pass
        return "dark" if _system_prefers_dark() else "light"

    def apply(self, setting: str) -> None:
        global _CURRENT
        self.setting = setting if setting in ("dark", "light", "system") else "dark"
        self.resolved = self.resolve()
        self.colors = DARK if self.resolved == "dark" else LIGHT
        _CURRENT = self.colors
        self.app.setPalette(self._build_palette(self.colors))
        self.app.setStyleSheet(build_stylesheet(self.colors))
        self.changed.emit()

    def _on_system_changed(self, *_args) -> None:
        if self.setting == "system":
            self.apply("system")

    @staticmethod
    def _build_palette(c: ThemeColors) -> QPalette:
        palette = QPalette()
        palette.setColor(QPalette.ColorRole.Window, QColor(c.bg))
        palette.setColor(QPalette.ColorRole.WindowText, QColor(c.text))
        palette.setColor(QPalette.ColorRole.Base, QColor(c.input_bg))
        palette.setColor(QPalette.ColorRole.AlternateBase, QColor(c.card))
        palette.setColor(QPalette.ColorRole.Text, QColor(c.text))
        palette.setColor(QPalette.ColorRole.Button, QColor(c.card))
        palette.setColor(QPalette.ColorRole.ButtonText, QColor(c.text))
        palette.setColor(QPalette.ColorRole.ToolTipBase, QColor(c.card))
        palette.setColor(QPalette.ColorRole.ToolTipText, QColor(c.text))
        palette.setColor(QPalette.ColorRole.Highlight, QColor(c.accent))
        palette.setColor(QPalette.ColorRole.HighlightedText, QColor(c.accent_text))
        palette.setColor(QPalette.ColorRole.PlaceholderText, QColor(c.text_muted))
        palette.setColor(QPalette.ColorRole.Link, QColor(c.text))
        palette.setColor(QPalette.ColorRole.LinkVisited, QColor(c.text_secondary))
        return palette
