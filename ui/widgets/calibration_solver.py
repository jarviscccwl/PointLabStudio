"""Estimate a camera from board photographs or a set of 3D / 2D matches."""

from dataclasses import replace
import json
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QPen
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QLabel, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout,
)

from core.algorithms.camera import (
    board_points, calibrate_images, parse_pairs, solve_extrinsics, solve_intrinsics,
)
from core.calibration import calibration_to_dict, load_calibration
from core.io.recording_types import FrameData
from ui.viewport import PointCloudViewport
from ui.widgets.analysis_dialog import (
    AnalysisDialog, active_entry, label, number, read_series, row, save_text, selected_range,
)
from ui.widgets.data_view import ImageView
from ui.widgets.fit_dialog import fit_dialog


class PointPicker(PointCloudViewport):
    picked = Signal(object)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.modifiers() & Qt.ControlModifier:
            pos = event.position()
            hit = self._pick_point(pos.x(), pos.y(), radius=8)
            if hit:
                self.clear_selection()
                self._selection_marker = self._point_marker(hit[-1])
                self._needs_draw = True
                self.picked.emit(hit[-1])
            return
        super().mousePressEvent(event)


class PixelPicker(ImageView):
    picked = Signal(float, float)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton and event.modifiers() & Qt.ControlModifier:
            p = self.mapToScene(event.position().toPoint())
            if self._pixmap.boundingRect().contains(p):
                self.picked.emit(max(0, p.x()-.5), max(0, p.y()-.5))
            return
        super().mousePressEvent(event)


class CorrespondenceDialog(QDialog):
    def __init__(self, parent, cloud, image, theme):
        super().__init__(parent)
        self.setWindowTitle("选取同名点")
        fit_dialog(self, 1140, 720)
        layout = QVBoxLayout(self)
        layout.addWidget(label("按住 Ctrl 单击左侧点云，再按住 Ctrl 单击右侧原图中的同一位置。滚轮缩放，拖动调整视角。"))
        splitter = QSplitter()
        self.cloud = PointPicker(theme=theme, parent=self)
        self.image = PixelPicker()
        self.cloud.set_entities([replace(cloud, visible=True)])
        self.cloud.set_grid_visible(False)
        self.cloud.reset_view()
        self.image.set_image(image)
        splitter.addWidget(self.cloud)
        splitter.addWidget(self.image)
        splitter.setSizes([550, 550])
        layout.addWidget(splitter, 1)
        self.status = label("先选取三维点")
        undo = QPushButton("撤回上一对")
        undo.clicked.connect(self._undo)
        finish = QPushButton("加入点对")
        finish.setObjectName("primary")
        finish.clicked.connect(self.accept)
        layout.addLayout(row(self.status, undo, finish))
        self.point = None
        self.pairs = []
        self.markers = []
        self.cloud.picked.connect(self._point)
        self.image.picked.connect(self._pixel)

    def _point(self, point):
        self.point = point
        self.status.setText(f"已选三维点  ·  请在原图选取第 {len(self.pairs)+1} 个对应像素")

    def _pixel(self, u, v):
        if self.point is None:
            return
        self.pairs.append((*self.point, u, v))
        self.point = None
        self.markers.append(self.image.scene().addEllipse(
            u-5, v-5, 10, 10, QPen(QColor("#00ffd5"), 2)))
        self.status.setText(f"已选 {len(self.pairs)} 对  ·  继续选取三维点")

    def _undo(self):
        if self.point is None and self.pairs:
            self.pairs.pop()
            self.image.scene().removeItem(self.markers.pop())
        self.point = None
        self.cloud.clear_selection()
        self.status.setText(f"已选 {len(self.pairs)} 对  ·  继续选取三维点")


def read_photo(file):
    with Image.open(file) as image:
        return np.asarray(image.convert("RGB"))


class CalibrationDialog(AnalysisDialog):
    def _board_settings(self):
        self.columns = number(3, 40, 9)
        self.rows = number(3, 40, 6)
        self.square = number(.01, 10000, 25, " mm", 2)
        self.form.addRow("内角点", row(QLabel("列"), self.columns, QLabel("行"), self.rows))
        self.form.addRow("方格边长", self.square)
        for widget in (self.columns, self.rows, self.square):
            widget.valueChanged.connect(self.invalidate)

    def invalidate(self, *_):
        self.detected = None
        super().invalidate()

    def _done(self, result):
        if self.detected is None and not self._cancelled:
            self.detected = result
        super()._done(result)

    def _show_review(self):
        review = self._review()
        review.exec()
        keep = review.keep
        review.deleteLater()
        if keep == "all":
            self._done(self.detected)
        elif keep:
            self._refit(keep)


class CalibrationSolver(CalibrationDialog):
    def __init__(self, parent, browser=None, *, extrinsic=False):
        self.extrinsic = extrinsic
        title = "外参标定 · 3D → 2D" if extrinsic else "内参标定 · 棋盘格"
        hint = ("在原始图像与米制点云中选择至少 6 对同名点。尽量覆盖画面四周和不同深度。"
                if extrinsic else "选择同一相机、同一分辨率下的棋盘图像。建议拍摄 10 至 20 张，改变倾角和距离，覆盖画面边缘。")
        self.entry = active_entry(browser, "image")
        super().__init__(parent, title, hint, "求解外参" if extrinsic else "检测并标定",
                         "应用到当前图像", "保存标定…", "查看重投影误差")
        self.apply_button.setVisible(self.entry is not None)
        self.browser = browser
        self.base = browser.calibration if self.entry else None
        if self.entry:
            self.form.addRow("当前图像", label(self.entry.label))
        if extrinsic:
            self._build_pairs()
        else:
            self._build_board()

    def _build_board(self):
        self.paths = []
        self.refs = []
        self.source = label("尚未选择图像")
        files = QPushButton("选择照片…")
        files.clicked.connect(self._choose)
        self.mode = QComboBox()
        self.mode.addItem("本地照片", "files")
        interval = selected_range(self.browser, self.entry) if self.entry else None
        if interval and interval[1] - interval[0] >= 2:
            start, end = interval
            size = min(30, end-start+1)
            self.refs = [self.entry.frames[i] for i in np.linspace(start, end, size, dtype=int)]
            self.mode.addItem(f"当前序列 · 帧 {start+1} 至 {end+1}，均匀取 {size} 张", "series")
            self.mode.setCurrentIndex(1)
        elif self.entry:
            self.source.setText("当前区间未匹配到 3 张图像。可扩大区间或选择本地照片。")
        self.mode.currentIndexChanged.connect(self.invalidate)
        self.form.addRow("图像来源", row(self.mode, files))
        self.form.addRow("", self.source)
        self.source.setVisible(self.mode.currentData() == "files")
        self.mode.currentIndexChanged.connect(
            lambda: self.source.setVisible(self.mode.currentData() == "files"))
        self._board_settings()
        self.model = QComboBox()
        self.model.addItem("针孔 · 径向与切向畸变", "plumb_bob")
        self.model.addItem("鱼眼 · 等距投影", "equidistant")
        self.form.addRow("镜头模型", self.model)
        self.keep_pose = QCheckBox("保留当前点云到相机的外参")
        if self.base is not None and self.base.T_camera_lidar is not None:
            self.form.addRow("", self.keep_pose)
            self.keep_pose.setChecked(bool(self.refs))
            self.mode.currentIndexChanged.connect(
                lambda: self.keep_pose.setChecked(self.mode.currentData() == "series"))
            self.keep_pose.toggled.connect(self.invalidate)
        self.form.addRow(label("内角点是黑白方格的内部交点。例如 10 × 7 个方格应填 9 列、6 行。"))
        self.model.currentIndexChanged.connect(self.invalidate)

    def _choose(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self, "选择棋盘图像", "", "图像 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)")
        if paths:
            self.invalidate()
            self.paths = paths
            self.mode.setCurrentIndex(0)
            self.source.setText(f"已选择 {len(paths)} 张图像")

    def _build_pairs(self):
        self.camera = label("")
        self._camera_text()
        load = QPushButton("导入内参…")
        load.clicked.connect(self._load)
        self.form.addRow("内参", row(self.camera, load))
        self.pairs = QPlainTextEdit()
        self.pairs.setPlaceholderText("每行  X  Y  Z  u  v，支持粘贴表格或 CSV\n例如  1.24  -0.32  2.5  640  368")
        self.pairs.setMinimumHeight(110)
        self.pairs.textChanged.connect(self.invalidate)
        choose = QPushButton("打开点对文件…")
        choose.clicked.connect(self._load_pairs)
        self.pick = QPushButton("在双窗格中选点…")
        self.pick.clicked.connect(self._pick)
        self.pick.setEnabled(bool(self.entry and active_entry(self.browser, "pointcloud")))
        self.pick.setToolTip("先在录包浏览器里同步显示点云与原图。")
        self.form.addRow("对应坐标", row(choose, self.pick))
        self.form.addRow(self.pairs)
        self.threshold = number(.1, 100, 3, " px", 1)
        self.threshold.valueChanged.connect(self.invalidate)
        self.form.addRow("RANSAC 阈值", self.threshold)

    def _camera_text(self):
        self.camera.setText(f"{self.base.width} × {self.base.height} · {self.base.distortion_model}"
                            if self.base else "请导入相机内参")

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(
            self, "选择相机内参", "", "标定 (*.json *.yaml *.yml *.toml *.txt *.npz)")
        if path:
            try:
                self.base = load_calibration(path)
                self._camera_text()
                self.invalidate()
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))

    def _load_pairs(self):
        path, _ = QFileDialog.getOpenFileName(self, "选择点对", "", "点对 (*.txt *.csv *.tsv)")
        if path:
            try:
                self.pairs.setPlainText(Path(path).read_text(encoding="utf-8-sig"))
            except (OSError, ValueError) as exc:
                self.status.setText(str(exc))

    def _pick(self):
        frames = {f.kind: f.value for f in self.browser._source_frames if isinstance(f, FrameData)}
        if "pointcloud" not in frames or "image" not in frames or self.browser.undistort.isChecked():
            self.status.setText("请先关闭图像去畸变，并定位到点云与原图均有匹配的帧。")
            return
        if self.base is None:
            self.status.setText("请先导入当前相机的内参。")
            return
        if frames["image"].shape[:2] != (self.base.height, self.base.width):
            self.status.setText("内参分辨率与当前图像不同，请使用原图尺寸的内参。")
            return
        dlg = CorrespondenceDialog(self, frames["pointcloud"], frames["image"], self.parent().theme)
        try:
            if dlg.exec() == QDialog.Accepted and dlg.pairs:
                self.pairs.appendPlainText("\n".join(" ".join(f"{x:.9g}" for x in pair) for pair in dlg.pairs))
        finally:
            dlg.cloud.stop()
            dlg.deleteLater()

    def _worker(self):
        if self.extrinsic:
            if self.base is None:
                raise ValueError("请先导入内参。")
            camera, pairs, threshold = self.base, parse_pairs(self.pairs.toPlainText()), self.threshold.value()
            return lambda cancel, progress: solve_extrinsics(camera, pairs, threshold)
        series = self.mode.currentData() == "series"
        entry, refs, paths = self.entry, self.refs, self.paths
        self.count = len(refs) if series else len(paths)
        if self.count < 3:
            raise ValueError("请至少选择 3 张不同姿态的棋盘图像。")
        params = (self.count, self.columns.value(), self.rows.value(),
                  self.square.value(), self.model.currentData())

        pose = self.base.T_camera_lidar if self.keep_pose.isChecked() else None

        def worker(cancel, progress):
            images = read_series(entry, refs, cancel) if series else map(read_photo, paths)
            result = calibrate_images(images, *params, cancel=cancel, progress=progress)
            if pose is not None:
                result.camera = replace(result.camera, T_camera_lidar=pose)
            return result
        return worker

    def _refit(self, keep):
        previous = self.solution
        board = board_points(self.columns.value(), self.rows.value(), self.square.value())
        camera = previous.camera

        def worker(cancel, progress):
            fitted = solve_intrinsics(board, previous.observed[keep],
                                      (camera.width, camera.height), camera.distortion_model)
            fitted.camera = replace(fitted.camera, T_camera_lidar=camera.T_camera_lidar)
            fitted.used = previous.used[keep]
            return fitted

        self._launch(worker)

    def _summary(self, result):
        cam = result.camera
        if self.extrinsic:
            count = f"内点 {len(result.used)} / {len(result.errors)}"
            t = cam.T_camera_lidar[:3, 3]
            extra = "平移（m）  " + "   ".join(f"{v:.5f}" for v in t)
            rejected = np.setdiff1d(np.arange(len(result.errors)), result.used) + 1
            if rejected.size:
                extra += "\n已排除点对  " + "、".join(map(str, rejected[:8])) + ("…" if len(rejected) > 8 else "")
        else:
            if result is self.detected:
                count = f"识别 {len(result.used)} / {self.count} 张"
            else:
                count = f"保留 {len(result.used)} / {len(self.detected.used)} 张    ·    初始 RMS {self.detected.rms:.3f} px"
            extra = (f"焦距  {cam.K[0,0]:.2f} / {cam.K[1,1]:.2f} px"
                     f"     主点  {cam.K[0,2]:.2f} / {cam.K[1,2]:.2f} px")
        return f"{count}    ·    重投影 RMS {result.rms:.3f} px\n{extra}"

    def _review(self):
        from ui.widgets.analysis_review import CalibrationReview

        if self.extrinsic:
            names = [f"点对 {i+1}" for i in range(len(self.solution.errors))]
        elif self.mode.currentData() == "series":
            names = [f"第 {self.refs[i].index+1} 帧" for i in self.solution.used]
        else:
            names = [Path(self.paths[i]).name for i in self.solution.used]
        return CalibrationReview(self, self.solution, names, self.parent().theme)

    def _save(self):
        data = calibration_to_dict(self.solution.camera)
        data["rms_px"] = self.solution.rms
        if self.extrinsic:
            data["inlier_rows"] = (self.solution.used + 1).tolist()
        elif self.mode.currentData() == "series":
            data["detected_frames"] = [self.refs[i].index + 1 for i in self.solution.used]
        else:
            data["detected_images"] = (self.solution.used + 1).tolist()
        data["reprojection_errors_px"] = [
            float(v) if np.isfinite(v) else None for v in self.solution.errors]
        save_text(self, "保存标定", "calibration.json", json.dumps(data, indent=2, allow_nan=False))
