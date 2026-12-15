"""页面容器基类与通用页头。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QHBoxLayout, QVBoxLayout, QWidget

from ..widgets import make_label, make_subtitle, make_title


class BasePage(QWidget):
    def __init__(self, controller, main_window, parent: QWidget | None = None):
        super().__init__(parent)
        self.controller = controller
        self.main_window = main_window
        self.setObjectName("pageBody")
        self.root_layout = QVBoxLayout(self)
        self.root_layout.setContentsMargins(28, 22, 28, 16)
        self.root_layout.setSpacing(14)

    def build_header(self, title: str, subtitle: str, actions: list[QWidget] | None = None) -> QWidget:
        header = QWidget()
        row = QHBoxLayout(header)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(10)
        text_col = QVBoxLayout()
        text_col.setSpacing(2)
        text_col.addWidget(make_title(title))
        text_col.addWidget(make_subtitle(subtitle))
        row.addLayout(text_col, 1)
        for action in actions or []:
            row.addWidget(action, 0, Qt.AlignmentFlag.AlignVCenter)
        return header

    def on_show(self) -> None:  # 页面显示时调用（子类可覆写）
        pass

    def on_theme_changed(self) -> None:  # 主题切换后调用（子类可覆写）
        pass
