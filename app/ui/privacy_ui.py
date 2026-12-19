"""敏感信息打码的马赛克视觉效果（Qt 图形效果）。"""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QPainter, QPixmap
from PySide6.QtWidgets import QGraphicsEffect, QWidget

from ..core import privacy


class MosaicEffect(QGraphicsEffect):
    """把控件渲染结果先缩小再放大，形成马赛克遮罩。"""

    def __init__(self, block_size: int = 6, parent=None):
        super().__init__(parent)
        self._block_size = max(2, int(block_size))

    def draw(self, painter: QPainter) -> None:
        pixmap = self.sourcePixmap(
            Qt.CoordinateSystem.LogicalCoordinates,
            None,
            QGraphicsEffect.PixmapPadMode.NoPad,
        )
        if pixmap.isNull():
            return
        width, height = pixmap.width(), pixmap.height()
        if width <= 0 or height <= 0:
            return
        block = self._block_size
        small_width = max(1, width // block)
        small_height = max(1, height // block)
        small = pixmap.scaled(
            small_width,
            small_height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        big = small.scaled(
            width,
            height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.FastTransformation,
        )
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        painter.drawPixmap(0, 0, big)
        painter.restore()


def apply_mosaic(widget: QWidget, block_size: int = 6) -> QWidget:
    """在打码开启时为控件叠加马赛克；关闭时不处理。"""
    if privacy.is_enabled():
        widget.setGraphicsEffect(MosaicEffect(block_size, widget))
    return widget
