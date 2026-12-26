"""Interactive, north-up inspection of measured terrain cells."""

import math

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QImage, QLinearGradient, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QPushButton, QVBoxLayout, QWidget

from ui.theme import get_theme
from ui.widgets.analysis_dialog import label, row
from ui.widgets.fit_dialog import fit_dialog

CHANGE = ("#1962B4", "#33B5E5", "#DBE6EC", "#FFAA56", "#CC4227")
HEIGHT = ("#204980", "#208F9A", "#82C694", "#E7CA86", "#F9EFDD")
LAYERS = (("高程变化", "delta"), ("本期高程", "elevation"), ("参考高程", "reference"))


def raster_colors(data, layer):
    valid = np.isfinite(data)
    if layer == "delta":
        bound = max(.001, float(np.nanmax(np.abs(data))))
        low, high, palette = -bound, bound, CHANGE
    else:
        low, high, palette = float(np.nanmin(data)), float(np.nanmax(data)), HEIGHT
        if low == high:
            low, high = low - .5, high + .5
    stops = np.linspace(0, 256, len(palette))
    values = np.array([QColor(c).getRgb()[:3] for c in palette])
    lut = np.column_stack([np.interp(np.arange(257), stops, c) for c in values.T]).astype(np.uint8)
    image = np.zeros((*data.shape, 4), np.uint8)
    indices = np.rint((data[valid] - low) * (256 / (high - low))).astype(np.int32)
    image[valid, :3] = lut[indices]
    image[valid, 3] = 255
    return image, (low, high, palette)


class _Raster(QWidget):
    hovered = Signal(str)

    def __init__(self, result, theme):
        super().__init__()
        self.result = result
        self.theme = get_theme(theme)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.setMinimumHeight(170)
        self.drag = None
        self.zoom = 1.
        self.offset = QPointF()
        self.shaded = True
        self.set_layer("delta")

    def set_layer(self, layer):
        data, self.scale = raster_colors(getattr(self.result, layer), layer)
        if self.shaded and min(data.shape[:2]) > 1:
            heights = self.result.elevation if layer == "delta" else getattr(self.result, layer)
            gy, gx = np.gradient(heights.astype(np.float32), self.result.grid.step)
            light = (.7 - .55*gx + .45*gy) / np.sqrt(1 + gx*gx + gy*gy)
            gain = .82 + .26*np.nan_to_num(light, nan=.7)
            data[:, :, :3] = np.clip(data[:, :, :3]*gain[:, :, None], 0, 255)
        rgba = np.ascontiguousarray(data[::-1])
        self.image = QImage(rgba.data, rgba.shape[1], rgba.shape[0], rgba.strides[0],
                            QImage.Format_RGBA8888).copy()
        self.update()

    def reset(self):
        self.zoom, self.offset = 1., QPointF()
        self.update()

    def frame(self):
        width, height = self.image.width(), self.image.height()
        fit = min((self.width()-24) / width, (self.height()-56) / height)
        pixel = max(.0001, fit) * self.zoom
        rect = QRectF(0, 0, pixel * width, pixel * height)
        rect.moveCenter(QPointF(self.width()/2, self.height()/2-16) + self.offset)
        return rect

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.theme["bg"]))
        p.save()
        p.setClipRect(0, 0, self.width(), self.height()-38)
        p.drawImage(self.frame(), self.image)
        p.restore()
        low, high, palette = self.scale
        y, w = self.height()-23, min(320., self.width()*.44)
        left = (self.width()-w)/2
        ramp = QLinearGradient(left, 0, left+w, 0)
        for i, color in enumerate(palette):
            ramp.setColorAt(i/(len(palette)-1), QColor(color))
        p.fillRect(QRectF(left, y-3, w, 8), ramp)
        p.setPen(QColor(self.theme["text2"]))
        p.drawText(QRectF(0, y-12, left-10, 24), Qt.AlignRight | Qt.AlignVCenter, f"{low:.4g} m")
        p.drawText(QRectF(left+w+10, y-12, left-10, 24), Qt.AlignLeft | Qt.AlignVCenter, f"{high:.4g} m")
        p.setPen(QPen(QColor(self.theme["text3"]), 1))
        p.drawLine(QPointF(self.width()/2, y-6), QPointF(self.width()/2, y+8))
        p.end()

    def wheelEvent(self, event):
        anchor = event.position()
        zoom = np.clip(self.zoom * 1.25**(event.angleDelta().y()/120), 1., 48.)
        self.offset += (anchor - self.frame().center()) * float(1 - zoom/self.zoom)
        self.zoom = float(zoom)
        if self.zoom == 1:
            self.offset = QPointF()
        self.update()
        event.accept()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.drag = event.position()
            self.setCursor(Qt.ClosedHandCursor)

    def mouseReleaseEvent(self, event):
        self.drag = None
        self.setCursor(Qt.CrossCursor)

    def mouseDoubleClickEvent(self, event):
        self.reset()

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.drag is not None:
            self.offset += pos - self.drag
            self.drag = pos
            self.update()
        frame = self.frame()
        g = self.result.grid
        col = math.floor((pos.x()-frame.left()) * g.width / frame.width())
        r = g.height - 1 - math.floor((pos.y()-frame.top()) * g.height / frame.height())
        if not (0 <= r < g.height and 0 <= col < g.width) or pos.y() > self.height()-38:
            self.hovered.emit("")
            return
        text = f"X {(g.ix + col + .5)*g.step:.3f}    Y {(g.iy + r + .5)*g.step:.3f}"
        if np.isfinite(self.result.delta[r, col]):
            text += (f"    参考 {self.result.reference[r, col]:.3f} m"
                     f"    本期 {self.result.elevation[r, col]:.3f} m"
                     f"    高差 {self.result.delta[r, col]:+.3f} m"
                     f"    本期 {self.result.samples[r, col]} 点")
        else:
            text += "    无有效数据"
        self.hovered.emit(text)

    def leaveEvent(self, event):
        self.hovered.emit("")


class TerrainReview(QDialog):
    def __init__(self, parent, result, theme):
        super().__init__(parent)
        self.setWindowTitle("高程与变化")
        fit_dialog(self, 940, 660)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        self.layer = QComboBox()
        for name, key in LAYERS:
            self.layer.addItem(name, key)
        self.layer.setAccessibleName("查看栅格")
        reset = QPushButton("复位")
        head = row(self.layer, label(f"  {result.grid.width} × {result.grid.height}  ·  "
                                     f"每格 {result.grid.step:g} m  ·  上方为 +Y"))
        head.setStretch(1, 1)
        relief = QCheckBox("地形晕渲")
        relief.setChecked(True)
        relief.setToolTip("用本期地形的明暗表现起伏，不改变高差、方量或导出数值。")
        head.addWidget(relief)
        head.addWidget(reset)
        root.addLayout(head)
        self.plot = _Raster(result, theme)
        root.addWidget(self.plot, 1)
        self.layer.currentIndexChanged.connect(lambda: self.plot.set_layer(self.layer.currentData()))
        def shade(checked):
            self.plot.shaded = checked
            self.plot.set_layer(self.layer.currentData())

        relief.toggled.connect(shade)
        reset.clicked.connect(self.plot.reset)
        hint = "悬停读数，滚轮缩放，拖动平移。变化图中蓝色表示挖方，橙色表示填方。"
        self.readout = label(hint)
        self.plot.hovered.connect(lambda text: self.readout.setText(text or hint))
        root.addWidget(self.readout)
        close = QPushButton("返回分析")
        close.clicked.connect(self.accept)
        footer = row(label(parent._summary(result), "analysisResult"), close)
        footer.setStretch(0, 1)
        root.addLayout(footer)
