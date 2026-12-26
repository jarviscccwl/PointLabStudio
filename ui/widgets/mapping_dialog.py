"""Review scan order, register a sequence, then add the fused map to the scene."""

import csv
import io
from contextlib import nullcontext

import numpy as np
from PySide6.QtWidgets import QCheckBox, QComboBox, QLabel

from core.algorithms.mapping import MapFrame, build_map
from core.cancellation import check_cancel
from core.io.auto_ingest import tier_by_points
from core.io.readers import read_cloud
from core.model.entities import CloudEntity, ScalarField
from ui.widgets.fit_dialog import fit_dialog
from ui.widgets.analysis_dialog import (
    AnalysisDialog, active_entry, frame_matcher, label, number, row, save_text, selected_range, series_reader,
)


class MappingDialog(AnalysisDialog):
    def __init__(self, parent, browser=None):
        entry = active_entry(browser, "pointcloud")
        if browser and not entry:
            raise ValueError("请先在主视图或对照窗格中选择一个点云话题。")
        if entry:
            frames = list(entry.frames)
            source = entry.label
            interval = selected_range(browser, entry)
            if interval is None:
                raise ValueError("当前区间未匹配到点云。请检查时间设置，或将点云切为主视图。")
            begin, end = interval
        else:
            selected = parent.scene_panel._selection_payload()["entities"]
            frames = selected if len(selected) >= 2 else list(parent.entities)
            source = "选中点云" if len(selected) >= 2 else "场景点云"
            begin, end = 0, len(frames)-1
        count = len(frames)
        if count < 2:
            raise ValueError("请打开包含多帧的点云录包，或在场景中添加至少两片点云。")

        super().__init__(
            parent, "多帧建图",
            "选择连续、有重叠的点云。先用较短区间检查配准误差，再扩展范围。地图坐标以第一帧为准。",
            "开始建图", "加入场景", "导出轨迹…", "预览地图与轨迹")
        fit_dialog(self, 710, 690)
        self.browser = browser
        self.entry = entry
        self.options = parent.options
        self.frames, self.source = frames, source
        self.form.addRow("数据源", label(f"{self.source} · 共 {count:,} 帧"))
        self.first = number(1, count, begin+1)
        self.last = number(1, count, end+1)
        self.step = number(1, count, 1)
        self.form.addRow("帧范围", row(self.first, QLabel("至"), self.last, QLabel("步长"), self.step))
        self.order = label("")
        self.form.addRow("", self.order)
        self.method = QComboBox()
        self.method.addItem("点到点 ICP", "point")
        self.method.addItem("点到点初配准 ＋ 点到面精配准", "plane")
        self.form.addRow("配准方式", self.method)
        depth_cloud = entry and entry.stream.metadata.get("role") == "cloud"
        self.voxel = number(.001, 100, .015 if depth_cloud else .05, " m", 3)
        self.distance = number(.001, 1000, .10 if depth_cloud else .5, " m", 3)
        self.form.addRow("体素边长", self.voxel)
        self.form.addRow("最大匹配距离", self.distance)
        self.minimum = number(1, count, 1, " 帧")
        self.minimum.setToolTip("只保留至少被这么多帧观测到的体素。增大可减少移动物体残影，也会丢失稀疏区域。")
        self.minimum.valueChanged.connect(self.invalidate)
        self.form.addRow("最少观测", self.minimum)
        self.image = active_entry(browser, "image")
        self.color = QComboBox()
        self.color.addItem("按高度显示", "height")
        self.color.addItem("融合点云原色", "rgb")
        self.color.addItem("同步图像赋色", "image")
        available = (self.image is not None and browser.calibration is not None
                     and browser.calibration.T_camera_lidar is not None
                     and not browser.camera.currentData())
        self.color.model().item(2).setEnabled(available)
        if available and browser.calibration_panel.colorize.isChecked():
            self.color.setCurrentIndex(2)
        elif not entry and any(e.field("rgb") is not None for e in frames):
            self.color.setCurrentIndex(1)
        self.form.addRow("地图颜色", self.color)
        self.color_hint = label("")
        self.form.addRow("", self.color_hint)
        self.color.currentIndexChanged.connect(self._color_hint)
        self.loop = QCheckBox("首尾闭环优化")
        self.loop.toggled.connect(self.invalidate)
        self.form.addRow("轨迹修正", self.loop)
        self.form.addRow(label("仅当采集路线回到起点附近时开启。双向匹配不足时将保留原轨迹。"))
        self._color_hint()
        for spin in (self.first, self.last, self.step, self.voxel, self.distance):
            spin.valueChanged.connect(self._range)
        self.method.currentIndexChanged.connect(self.invalidate)
        self._range()

    def _color_hint(self):
        self.invalidate()
        if self.color.currentData() == "image":
            text = f"按当前时间基准、偏移和容差匹配「{self.image.label}」，无匹配帧只融合几何。"
        elif self.color.currentData() == "rgb":
            text = "按帧平均有效 RGB。没有原色的区域以灰色显示。"
        elif self.image is None or not self.color.model().item(2).isEnabled():
            text = "同步赋色需要对照图像和固定的相机内外参。"
        else:
            text = "可选择同步图像赋色，使用当前对照流和标定参数。"
        self.color_hint.setText(text)

    def _range(self):
        self.invalidate()
        self.indices = range(self.first.value()-1, self.last.value(), self.step.value())
        self.minimum.setMaximum(max(1, len(self.indices)))
        self.loop.setEnabled(len(self.indices) >= 3)
        if not self.loop.isEnabled():
            self.loop.setChecked(False)
        text = f"将融合 {len(self.indices)} 帧"
        if not self.entry and self.indices:
            text += f"  ·  {self.frames[self.indices[0]].name} → {self.frames[self.indices[-1]].name}"
        self.order.setText(text)

    def _worker(self):
        refs = [self.frames[i] for i in self.indices]
        if len(refs) < 2:
            raise ValueError("起止帧与步长需至少选中 2 帧。")
        voxel, distance = self.voxel.value(), self.distance.value()
        method, entry, options = self.method.currentData(), self.entry, self.options

        mode = self.color.currentData()
        image = self.image if mode == "image" else None
        camera = self.browser.calibration if image else None
        match_frame = frame_matcher(self.browser, image) if image else None
        close_loop, minimum = self.loop.isChecked(), self.minimum.value()

        def frame(cloud):
            if mode == "rgb":
                valid = cloud.field("image_color_valid")
                if valid is None:
                    valid = cloud.field("color_observations")
                return MapFrame(cloud.xyz, cloud.field("rgb"), valid)
            return MapFrame(cloud.xyz)

        def points(cancel):
            if entry:
                images = series_reader(image, cancel) if image else nullcontext()
                with series_reader(entry, cancel) as read, images as read_image:
                    for ref in refs:
                        scan = frame(read(ref.index))
                        if match_frame:
                            match = match_frame(ref)
                            if match is not None:
                                scan.image = read_image(match[0])
                        yield scan
            else:
                for entity in refs:
                    check_cancel(cancel)
                    if entity.xyz is None or entity.is_preview:
                        if not entity.path:
                            raise ValueError(f"{entity.name} 缺少完整数据。")
                        entity = read_cloud(entity.path, options, cancel=cancel)
                    if entity.is_preview:
                        raise ValueError(f"{entity.name} 仅有采样预览，请先载入完整点云。")
                    yield frame(entity)

        def worker(cancel, progress):
            return build_map(points(cancel), len(refs), voxel=voxel, max_distance=distance,
                             method=method, cancel=cancel, progress=progress, color=mode != "height",
                             calibration=camera, loop_closure=close_loop, min_observations=minimum)
        return worker

    def _summary(self, result):
        text = (f"{len(result.poses)} 帧  ·  {len(result.xyz):,} 个体素  ·  "
                f"平均 RMSE {result.rmse[1:].mean():.4f} m  ·  最低重叠率 {result.overlap[1:].min():.1%}")
        if result.color_counts is not None:
            coverage = np.count_nonzero(result.color_counts) / len(result.xyz)
            text += f"  ·  有色 {coverage:.1%}" if coverage else "\n未匹配到有效颜色，已切换为高度显示。"
        loop = result.loop
        if loop:
            text += "\n" + loop.detail
            if loop.accepted:
                text += (f"  ·  闭环残差 {loop.before_m:.3f} → {loop.after_m:.3f} m"
                         f"  /  {loop.before_deg:.2f}° → {loop.after_deg:.2f}°")
        return text

    def _review(self):
        from ui.widgets.analysis_review import MapReview

        return MapReview(self, self.solution, self.parent().theme)

    def cloud(self):
        fields = {"observations": ScalarField("observations", self.solution.observations)}
        if self.solution.rgb is not None and self.solution.color_counts.any():
            fields["rgb"] = ScalarField("rgb", self.solution.rgb, "color")
            fields["color_observations"] = ScalarField("color_observations", self.solution.color_counts)
        return CloudEntity(f"地图 · {len(self.indices)} 帧", xyz=self.solution.xyz,
                           fields=fields, color_mode="rgb" if "rgb" in fields else "height",
                           tier=tier_by_points(len(self.solution.xyz)),
                           info=f"{self.source} · {self.method.currentText()}\n{self._summary(self.solution)}")

    def _save(self):
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(["frame", "record_time_ns", "rmse_m", "overlap"] +
                        [f"T_map_frame_{i}{j}" for i in range(4) for j in range(4)])
        for j, index in enumerate(self.indices):
            ref = self.frames[index]
            writer.writerow([ref.index+1 if self.entry else index+1,
                             ref.record_time_ns if self.entry else "",
                             self.solution.rmse[j], self.solution.overlap[j],
                             *self.solution.poses[j].ravel()])
        save_text(self, "导出建图轨迹", "trajectory.csv", output.getvalue())
