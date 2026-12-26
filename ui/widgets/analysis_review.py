"""Inspect geometric results without committing them to the workspace."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QPushButton, QSlider, QTreeWidget,
    QTreeWidgetItem, QVBoxLayout, QWidget,
)

from core.geometry.lod import select_lod_indices
from core.model.entities import CloudEntity, ScalarField
from ui.theme import get_theme
from ui.widgets.analysis_dialog import label, row
from ui.widgets.fit_dialog import fit_dialog


class _PixelPlot(QWidget):
    def __init__(self, solution, theme):
        super().__init__()
        self.data = solution
        self.colors = get_theme(theme)
        self.index = None
        self.boards = solution.observed.ndim == 3
        self.context = QPolygonF([QPointF(x, y) for x, y in solution.observed.reshape(-1, 2)])
        self.rejected = set() if self.boards else set(range(len(solution.errors))).difference(solution.used)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        camera = self.data.camera
        scale = min(self.width()/camera.width, self.height()/camera.height)
        w, h = camera.width * scale, camera.height * scale
        painter.translate((self.width()-w)/2, (self.height()-h)/2)
        frame = QRectF(0, 0, w, h)
        painter.setClipRect(frame)
        painter.fillRect(frame, QColor(self.colors["panel"]))
        painter.setPen(QPen(QColor(self.colors["panel3"]), 1))
        for i in range(1, 4):
            painter.drawLine(QPointF(0, i*h/4), QPointF(w, i*h/4))
            painter.drawLine(QPointF(i*w/4, 0), QPointF(i*w/4, h))
        painter.scale(scale, scale)

        def pen(name, size):
            pen = QPen(QColor(self.colors[name]), size, Qt.SolidLine, Qt.RoundCap)
            pen.setCosmetic(True)
            painter.setPen(pen)

        pen("text3", 3 if self.boards else 8)
        painter.drawPoints(self.context)
        if not self.boards:
            pen("danger", 15)
            for index in self.rejected:
                painter.drawPoint(self.context.at(index))
        if self.index is not None:
            observed = self.data.observed[self.index].reshape(-1, 2)
            expected = self.data.reprojected[self.index].reshape(-1, 2)
            pen("link", 5 if self.boards else 10)
            painter.drawPoints(QPolygonF([QPointF(x, y) for x, y in observed]))
            pen("warning", 1.6)
            for pt, projected in zip(observed, expected):
                if np.isfinite(projected).all():
                    p = QPointF(*projected)
                    painter.drawLine(QPointF(*pt), p)
                    painter.drawEllipse(p, 4/scale, 4/scale)
        painter.end()


class CalibrationReview(QDialog):
    def __init__(self, parent, result, names, theme, *, stereo=False):
        super().__init__(parent)
        self.setWindowTitle("重投影误差")
        fit_dialog(self, 940, 570)
        root = QVBoxLayout(self)
        root.setContentsMargins(18, 16, 18, 16)
        root.setSpacing(12)
        self.plot = _PixelPlot(result.left if stereo else result, theme)
        self.right = _PixelPlot(result.right, theme) if stereo else None
        self.table = QTreeWidget()
        self.table.setRootIsDecorated(False)
        self.table.setFixedWidth(248)
        name = "同步图像对" if stereo else ("有效图像" if self.plot.boards else "点对")
        self.table.setHeaderLabels([name, "误差 / px"])
        self.table.header().setStretchLastSection(False)
        self.table.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.table.setTextElideMode(Qt.ElideMiddle)
        for i in np.argsort(-result.errors):
            error = result.errors[i]
            text = f"{error:.3f}" if np.isfinite(error) else "不可见"
            item = QTreeWidgetItem([names[i], text])
            item.setData(0, Qt.UserRole, int(i))
            tooltip = names[i]
            if stereo:
                tooltip += (f"\n左 {result.left.errors[i]:.3f} px · 右 {result.right.errors[i]:.3f} px"
                            f"\n校正后垂直偏差 {result.vertical_px[i]:.3f} px")
            item.setToolTip(0, tooltip)
            if self.plot.boards:
                item.setCheckState(0, Qt.Checked)
            if i in self.plot.rejected:
                item.setText(0, names[i] + " · 排除")
                item.setForeground(0, QColor(self.plot.colors["danger"]))
            self.table.addTopLevelItem(item)
        self.table.currentItemChanged.connect(self._select)
        self.table.setCurrentItem(self.table.topLevelItem(0))
        title = "棋盘覆盖范围" if self.plot.boards else "点对分布"
        if stereo:
            title = "左相机和右相机的棋盘覆盖范围"
        root.addWidget(label(f"{title}    ·    RMS {result.rms:.3f} px", "bigTitle"))
        caption = "灰点表示所有检测角点" if self.plot.boards else "红点表示被排除的点对"
        root.addWidget(label(f"{caption}。蓝点是选中项的观测坐标，橙圈是重投影位置。右侧按误差从大到小排列。"))
        panes = QHBoxLayout()
        panes.addWidget(self.plot, 1)
        if self.right:
            panes.addWidget(self.right, 1)
        panes.addWidget(self.table)
        root.addLayout(panes, 1)
        self.keep = None
        self.restore = None
        controls = QHBoxLayout()
        if self.plot.boards:
            self.refit = QPushButton("按勾选重算")
            self.refit.setObjectName("primary")
            self.refit.clicked.connect(self._refit)
            self.refit.setEnabled(False)
            controls.addWidget(self.refit)
            self.restore = QPushButton("恢复全部图像")
            self.restore.setVisible(result is not parent.detected)
            self.restore.clicked.connect(self._restore)
            controls.addWidget(self.restore)
            self.minimum, self.unit = (4, "对") if stereo else (3, "张")
            self.count = label(f"取消勾选可排除误差大的图像，至少保留 {self.minimum} {self.unit}。")
            self.table.itemChanged.connect(self._count)
            controls.addWidget(self.count, 1)
        else:
            controls.addStretch()
        close = QPushButton("返回标定")
        close.clicked.connect(self.accept)
        controls.addWidget(close)
        root.addLayout(controls)

    def _checked(self):
        items = (self.table.topLevelItem(i) for i in range(self.table.topLevelItemCount()))
        return sorted(item.data(0, Qt.UserRole) for item in items if item.checkState(0) == Qt.Checked)

    def _count(self):
        count = len(self._checked())
        self.count.setText(f"保留 {count} {self.unit}" if count >= self.minimum
                           else f"至少保留 {self.minimum} {self.unit}不同角度的图像。")
        self.refit.setEnabled(self.minimum <= count < self.table.topLevelItemCount())

    def _refit(self):
        self.keep = self._checked()
        self.accept()

    def _restore(self):
        self.keep = "all"
        self.accept()

    def _select(self, item):
        if item:
            for plot in (self.plot, self.right):
                if plot:
                    plot.index = item.data(0, Qt.UserRole)
                    plot.update()


class MapReview(QDialog):
    def __init__(self, parent, result, theme):
        import pygfx as gfx
        from ui.viewport import PointCloudViewport

        super().__init__(parent)
        self.setWindowTitle("地图与轨迹")
        fit_dialog(self, 1024, 690)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 12, 16, 12)
        self.view = PointCloudViewport(theme=theme, parent=self)
        self.view.set_grid_visible(False)
        sample = select_lod_indices(len(result.xyz), 600_000)
        points = result.xyz if sample is None else result.xyz[sample]
        trajectory = np.ascontiguousarray(result.poses[:, :3, 3], dtype=np.float32)
        positions_cloud = CloudEntity("传感器位置", xyz=trajectory, color_mode="none")
        take = slice(None) if sample is None else sample
        fields = {"observations": ScalarField("observations", result.observations[take])}
        self.colors = QComboBox()
        self.colors.setAccessibleName("预览地图着色")
        if result.rgb is not None and result.color_counts.any():
            fields["rgb"] = ScalarField("rgb", result.rgb[take], "color")
            self.colors.addItem("融合原色", "rgb")
        self.colors.addItem("高度", "height")
        self.colors.addItem("观测帧数", "field")
        cloud = CloudEntity("地图预览", xyz=points, fields=fields,
                            color_mode=self.colors.currentData(), color_field="observations")
        self.view.set_entities([cloud, positions_cloud])

        def recolor():
            cloud.color_mode = self.colors.currentData()
            self.view.refresh()

        self.colors.currentIndexChanged.connect(recolor)
        route = gfx.Line(gfx.Geometry(positions=trajectory),
                         gfx.LineMaterial(thickness=3, color="#FF8240", depth_test=False))
        route.render_order = 15
        self.view.scene.add(route)
        self.marker = self.view._point_marker(trajectory[0].copy())
        self.marker.material.size = 14
        self.marker.material.color = "#F43F85"
        self.view.reset_view()
        distance = np.linalg.norm(np.diff(trajectory, axis=0), axis=1).sum()
        count = (f"预览 {len(points):,} / {len(result.xyz):,} 点" if sample is not None
                 else f"地图 {len(points):,} 点")
        title = label(f"{count}    ·    轨迹长度 {distance:.3f} m")
        visible = QCheckBox("显示轨迹")
        visible.setChecked(True)
        top = QHBoxLayout()
        top.addWidget(title, 1)
        top.addWidget(self.colors)
        if result.loop and result.loop.accepted:
            original = np.ascontiguousarray(result.raw_poses[:, :3, 3], dtype=np.float32)
            before = gfx.Line(gfx.Geometry(positions=original),
                              gfx.LineMaterial(thickness=2, color="#36B7FA", depth_test=False))
            before.visible = False
            before.render_order = 14
            self.view.scene.add(before)
            raw = QCheckBox("原轨迹（蓝）")

            def show_raw(checked):
                before.visible = checked
                self.view._needs_draw = True

            raw.toggled.connect(show_raw)
            top.addWidget(raw)
        top.addWidget(visible)
        root.addLayout(top)
        if result.loop:
            root.addWidget(label(f"{result.loop.detail}    ·    首尾双向重叠 {result.loop.overlap:.1%}"))
        root.addWidget(self.view, 1)
        self.position = QSlider(Qt.Horizontal)
        self.position.setRange(0, len(trajectory)-1)
        self.position.setAccessibleName("检查轨迹帧")
        root.addWidget(self.position)
        self.info = QLabel()
        close = QPushButton("返回建图")
        close.clicked.connect(self.accept)
        controls = row(self.info)
        controls.addStretch()
        controls.addWidget(close)
        root.addLayout(controls)

        def update():
            i = self.position.value()
            index = parent.indices[i]
            frame = parent.frames[index].index + 1 if parent.entry else index + 1
            route.visible = self.marker.visible = visible.isChecked()
            if positions_cloud.visible != route.visible:
                positions_cloud.visible = route.visible
                self.view.refresh()
            positions = self.marker.geometry.positions
            positions.data[0] = trajectory[i]
            positions.update_range(0, 1)
            text = f"第 {frame} 帧"
            if i == 0:
                text += "    ·    地图原点"
            else:
                text += f"    ·    RMSE {result.rmse[i]:.4f} m    ·    重叠 {result.overlap[i]:.1%}"
            self.info.setText(text)
            self.view._needs_draw = True

        self.position.valueChanged.connect(update)
        visible.toggled.connect(update)
        self.position.setValue(int(np.argmax(result.rmse)))
        update()

    def done(self, code):
        self.view.stop()
        super().done(code)
