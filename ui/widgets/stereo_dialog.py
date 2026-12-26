"""Use matched recording frames or local pairs for calibration and metric depth."""

import io
import json
from pathlib import Path

import numpy as np
from PIL import Image
from PySide6.QtCore import QIODevice, QSaveFile
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QFileDialog, QFrame, QLabel, QPushButton, QVBoxLayout,
)

from core.algorithms.camera import board_points
from core.algorithms.stereo import calibrate_stereo, reconstruct_stereo, solve_stereo
from core.calibration import StereoRig
from core.cancellation import check_cancel
from core.io.auto_ingest import tier_by_points
from core.model.entities import CloudEntity, ScalarField
from ui.widgets.analysis_dialog import (
    AnalysisDialog, frame_matcher, label, number, row, save_path, save_text, selected_range, series_reader,
)
from ui.widgets.calibration_solver import CalibrationDialog, read_photo
from ui.widgets.data_view import ImageView
from ui.widgets.fit_dialog import fit_dialog


def _recording_pairs(browser, sequence):
    if browser is None or not browser.compare.isChecked():
        return
    a, b = (browser.entry(combo.currentData()) for combo in (browser.primary, browser.secondary))
    if any(not e or not e.frames or e.stream.kind != "image" or e.stream.metadata.get("role") == "depth"
           for e in (a, b)) or a.key == b.key:
        return
    if sequence:
        start, end = selected_range(browser, a)
        positions = np.linspace(start, end, min(40, end-start+1), dtype=int)
    else:
        positions = [browser.position.value()-1]
    match = frame_matcher(browser, b)
    chosen = {}
    for pos in positions:
        ref = a.frames[pos]
        hit = match(ref)
        if hit is not None:
            index, delta = hit
            if index not in chosen or abs(delta) < abs(chosen[index][2]):
                chosen[index] = (ref.index, index, delta)
    return a, b, sorted(chosen.values())


class PairInput:
    def __init__(self, parent, browser, sequence):
        self.parent = parent
        self.sequence = sequence
        self.files = [[], []]
        self.recording = _recording_pairs(browser, sequence)
        self.mode = QComboBox()
        self.mode.addItem("本地照片", None)
        if self.recording:
            self.mode.addItem("同步图像 · 主视图为左相机", 0)
            self.mode.addItem("同步图像 · 对照流为左相机", 1)
            if len(self.recording[2]) >= (4 if sequence else 1):
                self.mode.setCurrentIndex(1)
        parent.form.addRow("图像来源", self.mode)
        self.buttons = []
        self.labels = []
        for i, name in enumerate(("左相机", "右相机")):
            choose = QPushButton("选择照片…" if sequence else "选择图像…")
            choose.clicked.connect(lambda checked=False, side=i: self._choose(side))
            self.buttons.append(choose)
            self.labels.append(label(""))
            parent.form.addRow(name, row(choose, self.labels[-1]))
        self.hint = label("")
        parent.form.addRow("", self.hint)
        self.mode.currentIndexChanged.connect(self._update)
        self._update()

    def _choose(self, side):
        title = "选择左相机图像" if side == 0 else "选择右相机图像"
        args = (self.parent, title, "", "图像 (*.png *.jpg *.jpeg *.bmp *.tif *.tiff *.webp)")
        if self.sequence:
            paths, _ = QFileDialog.getOpenFileNames(*args)
        else:
            path, _ = QFileDialog.getOpenFileName(*args)
            paths = [path] if path else []
        if paths:
            self.files[side] = [Path(p) for p in paths]
            self._update()

    def _update(self):
        self.parent.invalidate()
        order = self.mode.currentData()
        self.pairs = []
        for i, (button, name) in enumerate(zip(self.buttons, self.labels)):
            button.setVisible(order is None)
            if order is not None:
                entry = self.recording[i ^ order]
                same_name = self.recording[0].stream.name == self.recording[1].stream.name
                name.setText(entry.label if same_name else entry.stream.name)
                name.setToolTip(str(entry.source.path))
            else:
                files = self.files[i]
                text = f"{len(files)} 张 · {files[0].parent.name}" if self.sequence and files else ""
                name.setText(text or (files[0].name if files else "尚未选择"))
                name.setToolTip(str(files[0]) if files else "")
        if order is not None:
            hits = self.recording[2]
            self.pairs = [(pair[order], pair[1-order]) for pair in hits]
            if hits:
                delta = max(abs(hit[2]) for hit in hits)/1e6
                text = f"匹配 {len(hits)} 对，最大时差 {delta:.2f} ms。"
            else:
                text = "当前没有同步匹配，请检查时间基准、容差或选区。"
        elif self.sequence:
            sides = [{p.stem: p for p in files} for files in self.files]
            if any(len(mapping) != len(files) for mapping, files in zip(sides, self.files)):
                text = "同一相机中存在重名照片，请去除同名项。"
            else:
                keys = sorted(sides[0].keys() & sides[1].keys())
                self.pairs = [(sides[0][k], sides[1][k]) for k in keys]
                text = f"同名配对 {len(keys)} 组。左右照片名应一致，扩展名可以不同。"
        else:
            if all(self.files):
                self.pairs = [(self.files[0][0], self.files[1][0])]
            text = "左右各选一张同一时刻的原图。"
        if order is None and any(a == b for a, b in self.pairs):
            self.pairs = []
            text = "左右相机不能使用同一张照片。"
        if not self.recording:
            text += " 也可在双窗格同步查看两路相机。"
        self.hint.setText(text)

    def names(self, used):
        if self.mode.currentData() is None:
            return [self.pairs[i][0].name for i in used]
        return [f"帧 {self.pairs[i][0]+1} / {self.pairs[i][1]+1}" for i in used]

    def reader(self):
        order, pairs = self.mode.currentData(), self.pairs
        if len(pairs) < (4 if self.sequence else 1):
            raise ValueError("至少需要 4 对同步棋盘照片。" if self.sequence else "请先选择一对同步原图。")
        if order is not None:
            left, right = self.recording[order], self.recording[1-order]

        def read(cancel):
            if order is None:
                for a, b in pairs:
                    check_cancel(cancel)
                    yield read_photo(a), read_photo(b)
            else:
                with series_reader(left, cancel) as a, series_reader(right, cancel) as b:
                    for i, j in pairs:
                        yield a(i), b(j)
        return read


class StereoCalibration(CalibrationDialog):
    def __init__(self, parent, browser=None):
        super().__init__(
            parent, "双目相机标定",
            "用横向安装的针孔相机，同步拍摄 10 至 20 组不同倾角的矩形棋盘。两路原图分辨率应一致。",
            "检测并标定", "转到重建", "保存双目标定…", "查看左右误差")
        fit_dialog(self, 686, 528)
        self.input = PairInput(self, browser, True)
        self._board_settings()
        self.form.addRow(label("填写内部交点数。录包按当前时间设置从选区均匀抽取最多 40 帧，重复匹配只取时差较小的一对。"))

    def _worker(self):
        reader = self.input.reader()
        params = len(self.input.pairs), self.columns.value(), self.rows.value(), self.square.value()
        return lambda cancel, progress: calibrate_stereo(
            reader(cancel), *params, cancel=cancel, progress=progress)

    def _summary(self, result):
        error = np.median(result.vertical_px)
        text = (f"有效 {len(result.used)} / {len(self.input.pairs)} 对    ·    基线 {result.rig.baseline*1000:.2f} mm"
                f"    ·    RMS {result.rms:.3f} px\n校正后每对垂直偏差的中位数 {error:.3f} px")
        if error > 1 or result.rms > 1:
            text += "    ·    误差偏大，建议检查同步并排除异常图像对。"
        return text

    def _refit(self, keep):
        previous = self.solution
        board = board_points(self.columns.value(), self.rows.value(), self.square.value())
        size = previous.rig.left.width, previous.rig.left.height
        self._launch(lambda cancel, progress: solve_stereo(
            board, previous.left.observed[keep], previous.right.observed[keep],
            size, previous.used[keep], cancel=cancel))

    def _review(self):
        from ui.widgets.analysis_review import CalibrationReview

        return CalibrationReview(self, self.solution, self.input.names(self.solution.used),
                                 self.parent().theme, stereo=True)

    def _save(self):
        fit = self.solution
        data = dict(fit.rig.to_dict(), rms_px=fit.rms, pairs=self.input.names(fit.used),
                    errors_px=fit.errors.tolist(), vertical_rms_px=fit.vertical_px.tolist())
        save_text(self, "保存双目标定", "stereo.json", json.dumps(data, indent=2, ensure_ascii=False,
                                                           allow_nan=False))


class StereoReconstruction(AnalysisDialog):
    def __init__(self, parent, browser=None, rig=None, order=None):
        super().__init__(
            parent, "双目图像转点云",
            "输入同步原图。校正后用 SGBM 查找视差，以左右一致性过滤遮挡。结果采用左相机光学坐标，单位为米。",
            "生成点云", "加入场景", "导出深度 TIFF…", "预览校正与深度")
        fit_dialog(self, 686, 528)
        self.rig = rig
        self.info = label("")
        load = QPushButton("导入 JSON…")
        load.clicked.connect(self._load)
        self.form.addRow("双目标定", row(load, self.info))
        self.input = PairInput(self, browser, False)
        if order is not None and self.input.recording:
            self.input.mode.setCurrentIndex(order+1)
        self.disparities = number(16, 1024, 128, " px")
        self.disparities.setSingleStep(16)
        self.disparities.setToolTip("以原图像素计，按 16 的倍数向上取整。近处物体视差更大。")
        self.near = number(.001, 10000, .2, " m", 3)
        self.far = number(.001, 10000, 50., " m", 3)
        self.half = QCheckBox("半分辨率处理，减少内存和计算量")
        self.form.addRow("最大视差", self.disparities)
        self.form.addRow("深度范围", row(self.near, QLabel("至"), self.far))
        self.form.addRow("", self.half)
        for spin in (self.disparities, self.near, self.far):
            spin.valueChanged.connect(self.invalidate)
        self.half.toggled.connect(self.invalidate)
        self._show_rig()

    def _show_rig(self):
        rig = self.rig
        text = (f"{rig.left.width} × {rig.left.height}    ·    基线 {rig.baseline*1000:.2f} mm"
                if rig else "导入双目参数，或先从「分析」进行双目标定。")
        self.info.setText(text)

    def _load(self):
        path, _ = QFileDialog.getOpenFileName(self, "导入双目标定", "", "双目标定 (*.json)")
        if not path:
            return
        try:
            self.rig = StereoRig.from_dict(json.loads(Path(path).read_text(encoding="utf-8-sig")))
        except (ValueError, OSError) as exc:
            self.status.setText(str(exc))
            return
        self.invalidate()
        self._show_rig()

    def _worker(self):
        if not self.rig:
            raise ValueError("请先导入双目标定。")
        read, rig = self.input.reader(), self.rig
        options = dict(disparities=self.disparities.value(), half=self.half.isChecked(),
                       near=self.near.value(), far=self.far.value())

        def worker(cancel, progress):
            pair, = read(cancel)
            return reconstruct_stereo(rig, *pair, **options, cancel=cancel, progress=progress)
        return worker

    def _summary(self, result):
        z = result.xyz[:, 2]
        return (f"有效 {len(z):,} 点    ·    覆盖 {len(z)/result.depth.size:.1%}"
                f"    ·    深度 {z.min():.3f} 至 {z.max():.3f} m")

    def cloud(self):
        result = self.solution
        fields = {"rgb": ScalarField("rgb", result.rgb, "color"),
                  "disparity_px": ScalarField("disparity_px", result.disparity),
                  "depth_m": ScalarField("depth_m", result.xyz[:, 2])}
        return CloudEntity(f"双目 · {self.input.names([0])[0]}", xyz=result.xyz, fields=fields,
                           color_mode="rgb", tier=tier_by_points(len(result.xyz)),
                           info=f"左相机坐标 · SGBM\n{self._summary(result)}")

    def _save(self):
        path = save_path(self, "保存米制深度", "depth.tiff")
        depth = self.solution.depth

        def worker(cancel, progress):
            buffer = io.BytesIO()
            Image.fromarray(depth).save(buffer, format="TIFF", compression="tiff_deflate")
            check_cancel(cancel)
            payload = buffer.getvalue()
            file = QSaveFile(path)
            if not file.open(QIODevice.WriteOnly) or file.write(payload) != len(payload) or not file.commit():
                file.cancelWriting()
                raise OSError(file.errorString())
            return path
        if path:
            self._launch(worker, saving=True)

    def _review(self):
        return DepthReview(self)


class _DepthView(ImageView):
    def __init__(self, result, status):
        super().__init__()
        self.result, self.status = result, status
        self.setFrameShape(QFrame.NoFrame)
        self.setMouseTracking(True)

    def display(self, mode):
        import cv2

        depth = self.result.depth
        self._auto_fit = True
        if mode == 0:
            low, high = np.percentile(self.result.xyz[:, 2], [2, 98])
            ramps = 1 - np.clip((depth-np.float32(low))/np.float32(max(.001, high-low)), 0, 1)
            if high-low < .001:
                ramps.fill(.5)
            image = cv2.applyColorMap(np.uint8(40+185*ramps), cv2.COLORMAP_TURBO)[:, :, ::-1].copy()
            image[depth == 0] = (12, 19, 31)
            self.status.setText("暖色近，冷色远，暗色无有效深度。移动鼠标查看读数。")
        elif mode == 1:
            image = np.hstack(self.result.rectified)
            image[image.shape[0]//20::max(1, image.shape[0]//10)] = (70, 219, 255)
            self.status.setText("沿水平线核对左右画面的同名特征。滚轮缩放，按住拖动。")
        else:
            image = self.result.rectified[0]
            self.status.setText("左相机校正图。移动鼠标查看对应深度。")
        self.show_depth = mode != 1
        self.set_image(image)

    def mouseMoveEvent(self, event):
        super().mouseMoveEvent(event)
        if self.show_depth:
            point = self.mapToScene(event.position().toPoint())
            depth = self.result.depth
            if 0 <= point.x() < depth.shape[1] and 0 <= point.y() < depth.shape[0]:
                x, y = int(point.x()), int(point.y())
                value = depth[y, x]
                text = f"深度 {value:.4f} m" if value else "无有效深度"
                self.status.setText(f"校正坐标 ({x}, {y})    ·    {text}")


class DepthReview(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("双目校正与深度")
        fit_dialog(self, 1000, 650)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        self.mode = QComboBox()
        self.mode.setMinimumWidth(166)
        self.mode.addItems(["米制深度", "左右校正对照", "左相机校正图"])
        status = label("")
        self.view = _DepthView(parent.solution, status)
        self.mode.currentIndexChanged.connect(self.view.display)
        self.view.display(0)
        fit = QPushButton("适应窗口")
        fit.clicked.connect(self.view.fit_image)
        close = QPushButton("返回重建")
        close.clicked.connect(self.accept)
        root.addLayout(row(self.mode, label(parent._summary(parent.solution), "analysisResult")))
        root.addWidget(self.view, 1)
        root.addLayout(row(status, fit, close))
