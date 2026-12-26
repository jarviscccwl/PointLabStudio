"""Elevation section along a measured or manually entered polyline."""

import re

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPolygonF
from PySide6.QtWidgets import QComboBox, QDialog, QPlainTextEdit, QPushButton, QVBoxLayout, QWidget

from core.algorithms.profile import elevation_section
from core.io.auto_ingest import tier_by_points
from core.model.entities import CloudEntity, ScalarField
from ui.theme import get_theme
from ui.widgets.analysis_dialog import AnalysisDialog, export_rows, label, number, row, save_path
from ui.widgets.fit_dialog import fit_dialog


class _ProfilePlot(QWidget):
    hovered = Signal(str)

    def __init__(self, result, source, theme):
        super().__init__()
        self.result = result
        self.colors = get_theme(theme)
        self.setMinimumSize(300, 180)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)
        self.index = None
        sample = slice(None, None, max(1, (len(result.indices)+11999)//12000))
        self.sample = result.station[sample], source.xyz[result.indices[sample], 2]
        self.low, self.high = float(np.nanmin(result.lower)), float(np.nanmax(result.upper))
        padding = max(.05, .09*(self.high-self.low))
        self.high += padding
        self.low -= padding

    def resizeEvent(self, event):
        super().resizeEvent(event)
        r = self.result
        self.frame = QRectF(78, 24, max(1, self.width()-120), max(1, self.height()-76))
        self.xscale = self.frame.width()/r.length
        self.yscale = self.frame.height()/(self.high-self.low)
        self.dots = QPolygonF([QPointF(78+x*self.xscale, 24+(self.high-y)*self.yscale)
                              for x, y in zip(*self.sample)])
        self.curve = QPainterPath()
        self.band = QPainterPath()
        groups = min(len(r.center), int(self.frame.width()*1.5))
        starts = np.arange(groups)*len(r.center)//groups
        lows = np.fmin.reduceat(r.lower, starts)
        highs = np.fmax.reduceat(r.upper, starts)
        continuous = np.logical_and.reduceat(r.count > 0, starts)
        connected = False
        for i, first in enumerate(starts):
            x = 78 + r.center[first]*self.xscale
            if np.isfinite(lows[i]):
                self.band.moveTo(x, 24+(self.high-lows[i])*self.yscale)
                self.band.lineTo(x, 24+(self.high-highs[i])*self.yscale)
            if continuous[i]:
                y = 24 + (self.high-r.median[first])*self.yscale
                (self.curve.lineTo if connected else self.curve.moveTo)(x, y)
            connected = continuous[i]

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.colors["panel"]))
        frame = self.frame
        p.setRenderHint(QPainter.Antialiasing)
        for i in range(5):
            y = frame.top() + frame.height()*i/4
            x = frame.left() + frame.width()*i/4
            p.setPen(QColor(self.colors["panel3"]))
            p.drawLine(QPointF(frame.left(), y), QPointF(frame.right(), y))
            p.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
            p.setPen(QColor(self.colors["text2"]))
            z = self.high - (self.high-self.low)*i/4
            p.drawText(QRectF(0, y-10, 70, 20), Qt.AlignVCenter | Qt.AlignRight, f"{z:.2f}")
            p.drawText(QRectF(x-40, frame.bottom()+4, 80, 20), Qt.AlignCenter, f"{self.result.length*i/4:.2f}")
        p.drawText(QRectF(0, 0, 72, 18), Qt.AlignCenter, "Z（m）")
        p.drawText(QRectF(0, self.height()-25, self.width(), 20), Qt.AlignCenter, "沿线水平距离（m）")
        p.setClipRect(frame)
        dots = QColor(self.colors["text3"])
        dots.setAlpha(120)
        p.setPen(QPen(dots, 2, Qt.SolidLine, Qt.RoundCap))
        p.drawPoints(self.dots)
        shade = QColor(self.colors["link"])
        shade.setAlpha(70)
        p.setPen(QPen(shade, max(1., self.result.step*self.xscale), Qt.SolidLine, Qt.FlatCap))
        p.drawPath(self.band)
        p.setPen(QPen(QColor(self.colors["link"]), 2.3))
        p.drawPath(self.curve)
        if self.index is not None:
            x = frame.left()+self.result.center[self.index]*self.xscale
            p.setPen(QPen(QColor(self.colors["warning"]), 1.4))
            p.drawLine(QPointF(x, frame.top()), QPointF(x, frame.bottom()))
        p.end()

    def mouseMoveEvent(self, event):
        r = self.result
        if not self.frame.contains(event.position()):
            self.leaveEvent(event)
            return
        s = (event.position().x()-self.frame.left()) / self.xscale
        self.index = i = min(int(s/r.step), len(r.count)-1)
        text = f"里程 {r.center[i]:.3f} m    ·    {r.count[i]:,} 点"
        if r.count[i]:
            text += (f"    ·    中位高程 {r.median[i]:.3f} m"
                     f"    ·    P5 至 P95   {r.lower[i]:.3f} 至 {r.upper[i]:.3f} m")
            if np.isfinite(r.grade[i]):
                text += f"    ·    坡度 {r.grade[i]:+.1f}%"
        self.hovered.emit(text)
        self.update()

    def leaveEvent(self, event):
        self.index = None
        self.hovered.emit("")
        self.update()


class SectionReview(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("高程剖面")
        fit_dialog(self, 980, 610)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.addWidget(label(parent._summary(parent.solution), "title"))
        root.addWidget(label("蓝线表示中位高程，色带为第 5 至 95 百分位。灰点为采样点，横纵轴独立缩放。"))
        self.plot = _ProfilePlot(parent.solution, parent.source, parent.parent().theme)
        root.addWidget(self.plot, 1)
        hint = "沿剖面移动鼠标，查看每段高程和相邻分段的坡度。"
        detail = label(hint)
        self.plot.hovered.connect(lambda text: detail.setText(text or hint))
        close = QPushButton("返回分析")
        close.clicked.connect(self.accept)
        controls = row(detail, close)
        controls.setStretch(0, 1)
        root.addLayout(controls)


class ProfileDialog(AnalysisDialog):
    def __init__(self, parent):
        self.source = parent.scene_panel.current_entity()
        if not self.source or not self.source.point_count or self.source.is_preview:
            raise ValueError("请先在场景中选中一片完整点云。")
        super().__init__(parent, "沿线高程剖面",
                         "沿 XY 路线提取一定宽度内的点。可先用测量工具点击两个或更多点，也可直接输入坐标。",
                         "生成剖面", "提取带内点", "导出 CSV…", "查看剖面图")
        self.form.addRow("点云", label(self.source.name))
        lower, upper = self.source.bounds()
        x, y = (lower[:2]+upper[:2])/2
        measured = parent.viewport.measurement_summary()["points"]
        self.paths = []
        self.presets = QComboBox()
        if len(measured) >= 2:
            self.presets.addItem("当前测量折线")
            self.paths.append(measured[:, :2])
        self.presets.addItems(["沿 X 轴穿过中心", "沿 Y 轴穿过中心"])
        self.paths.extend([[(lower[0], y), (upper[0], y)], [(x, lower[1]), (x, upper[1])]])
        self.form.addRow("路线预设", self.presets)
        self.path = QPlainTextEdit()
        self.path.setMinimumHeight(74)
        self.path.setMaximumHeight(112)
        self.path.setPlaceholderText("每行一组 X Y 坐标，单位为米")
        self.form.addRow("路径点 X Y", self.path)
        self.width_m = number(.001, 100000, 1., " m", 3)
        self.step = number(.001, 100000, .5, " m", 3)
        self.width_m.setSingleStep(.1)
        self.step.setSingleStep(.1)
        self.form.addRow("总带宽", self.width_m)
        self.form.addRow("分段间距", self.step)
        self.form.addRow(label("每个点归入最近的线段，左侧偏距为正。空段不插值，坡度按相邻段中位高程计算。"))
        self.presets.currentIndexChanged.connect(self._set_path)
        self.path.textChanged.connect(self.invalidate)
        self.width_m.valueChanged.connect(self.invalidate)
        self.step.valueChanged.connect(self.invalidate)
        self._set_path(0)

    def _set_path(self, index):
        self.path.setPlainText("\n".join(f"{float(x):.15g}  {float(y):.15g}" for x, y in self.paths[index]))

    def _worker(self):
        points = []
        for i, line in enumerate(self.path.toPlainText().splitlines()):
            if not line.strip():
                continue
            try:
                x, y = map(float, re.split(r"[,，\s]+", line.strip()))
            except ValueError as exc:
                raise ValueError(f"第 {i+1} 行请填写 X、Y 两个坐标。") from exc
            points.append((x, y))
        xyz = self.source.xyz
        width, step = self.width_m.value(), self.step.value()
        return lambda cancel, progress: elevation_section(xyz, points, width, step, progress, cancel)

    def _review(self):
        return SectionReview(self)

    def _summary(self, result):
        return (f"路线 {result.length:,.3f} m    ·    带内 {len(result.indices):,} 点"
                f"    ·    有效分段 {np.count_nonzero(result.count):,} / {len(result.count):,}"
                f"    ·    中位高程差 {np.nanmax(result.median)-np.nanmin(result.median):,.3f} m")

    def _save(self):
        path = save_path(self, "导出高程剖面", "profile.csv")
        result = self.solution
        if path:
            self._launch(lambda cancel, progress: export_rows(
                result.csv_rows(), len(result.center), path, cancel, progress), saving=True)

    def cloud(self):
        result = self.solution
        fields = self.source.subset_fields(result.indices)
        fields["station_m"] = ScalarField("station_m", result.station)
        fields["offset_m"] = ScalarField("offset_m", result.offset)
        return CloudEntity(f"剖面带 · {self.source.name}", xyz=self.source.xyz[result.indices],
                           fields=fields, color_mode="field", color_field="station_m",
                           tier=tier_by_points(len(result.indices)), point_size=self.source.point_size,
                           info=self._summary(result))
