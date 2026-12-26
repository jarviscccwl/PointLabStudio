"""Standard orthographic directions for a Z-up scene."""

import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QHBoxLayout, QToolButton, QWidget


DIRECTIONS = {
    "front": ("正视", "−Y", -90, 0),
    "back": ("后视", "+Y", 90, 0),
    "left": ("左视", "−X", 180, 0),
    "right": ("右视", "+X", 0, 0),
    "top": ("俯视", "+Z", -90, 90),
    "bottom": ("仰视", "−Z", -90, -90),
}


def metric_scale(height_m, pixels):
    """Return the longest 1/2/5 length within 112 logical pixels."""
    limit = height_m * 112 / max(pixels, 1)
    unit = 10.0**math.floor(math.log10(limit))
    length = max(x*unit for x in (1, 2, 5) if x*unit <= limit*(1+1e-12))
    if length >= 1000:
        text = f"{length/1000:g} km"
    elif length >= 1:
        text = f"{length:g} m"
    elif length >= .01:
        text = f"{length*100:g} cm"
    else:
        text = f"{length*1000:g} mm"
    return length * pixels / height_m, text


class MetricScale(QWidget):
    def __init__(self, view):
        super().__init__(view)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setFixedSize(136, 46)
        self.value = None
        self.hide()

    def sync(self):
        view = self.parentWidget()
        if (view.camera.fov != 0 or not (view.entities or view.mesh_entities)
                or view.height() < 155 or view.width() < 250):
            self.hide()
            return
        value = metric_scale(view.camera.height/view.camera.zoom, view.height())
        self.move(12, view.height()-self.height()-12)
        if self.value != value:
            self.value = value
            self.update()
        self.show()

    def draw(self, painter):
        width, text = self.value
        left = (self.width()-width)/2
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(8, 22, 39, 194))
        painter.drawRoundedRect(QRectF(0, 0, self.width(), self.height()), 10, 10)
        painter.setPen(QPen(QColor("#F1F7FF"), 1.5))
        font = self.font()
        font.setPixelSize(12)
        painter.setFont(font)
        painter.drawText(QRectF(0, 3, self.width(), 22), Qt.AlignCenter, text)
        painter.drawLine(QPointF(left, 33), QPointF(left+width, 33))
        for x in (left, left + width/2, left + width):
            painter.drawLine(QPointF(x, 27), QPointF(x, 34))

    def paintEvent(self, event):
        p = QPainter(self)
        self.draw(p)
        p.end()


class ViewStrip(QWidget):
    def __init__(self, view):
        super().__init__(view)
        self.setObjectName("viewStrip")
        self.setAttribute(Qt.WA_StyledBackground)
        bar = QHBoxLayout(self)
        bar.setContentsMargins(4, 3, 4, 3)
        bar.setSpacing(1)
        self.buttons = {}
        for key, (caption, axis, *_) in DIRECTIONS.items():
            button = QToolButton()
            button.setObjectName("viewFace")
            button.setAccessibleName(caption + "图")
            button.setToolTip(f"{caption}图 · 从 {axis} 轴看向中心")
            button.setText(caption[0])
            button.setFixedSize(28, 26)
            button.setFocusPolicy(Qt.NoFocus)
            button.setCheckable(True)
            button.clicked.connect(lambda checked=False, k=key: view.set_standard_view(k, animate=True))
            bar.addWidget(button)
            self.buttons[key] = button
        reset = QToolButton()
        reset.setObjectName("viewFace")
        reset.setText("3D")
        reset.setFixedSize(34, 26)
        reset.setToolTip("恢复透视视角（R）")
        reset.clicked.connect(view.reset_view)
        bar.addWidget(reset)
        self.hide()

    def select(self, key):
        for name, button in self.buttons.items():
            button.setChecked(name == key)

    def place(self):
        view = self.parentWidget()
        self.adjustSize()
        self.move(max(0, view.width() - self.width() - 12), 12)
        self.setVisible(bool(view.entities or view.mesh_entities)
                        and view.width() >= self.width()+24 and view.height() >= 145)
        self.raise_()
