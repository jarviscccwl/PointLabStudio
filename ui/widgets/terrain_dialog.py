"""Compare two registered clouds or a cloud and a constant elevation."""

import numpy as np
from PySide6.QtWidgets import QComboBox

from core.algorithms.terrain import compare_terrain
from core.io.auto_ingest import tier_by_points
from core.model.entities import CloudEntity, ScalarField
from ui.widgets.analysis_dialog import AnalysisDialog, export_rows, label, number, save_path
from ui.widgets.terrain_review import LAYERS, TerrainReview, raster_colors


class TerrainDialog(AnalysisDialog):
    def __init__(self, parent):
        self.clouds = [e for e in parent.entities if e.xyz is not None and e.point_count and not e.is_preview]
        if not self.clouds:
            raise ValueError("请先在场景中载入完整点云，再进行高程与土方分析。")
        super().__init__(parent, "高程与土方分析",
                         "使用同一坐标系的米制点云，Z 轴向上。先选本期，再选参考点云或水平面。"
                         "两期对比只统计共同有效的网格。",
                         "计算变化", "加入场景", "导出栅格…", "查看变化图")
        self.current, self.baseline = QComboBox(), QComboBox()
        self.baseline.addItem("水平面", -1)
        for i, cloud in enumerate(self.clouds):
            for combo in (self.current, self.baseline):
                combo.addItem(f"{i+1}  ·  {cloud.name}", i)
        selected = parent.scene_panel.current_entity()
        self.current.setCurrentIndex(self.clouds.index(selected) if selected in self.clouds else len(self.clouds)-1)
        if len(self.clouds) > 1:
            self.baseline.setCurrentIndex(2 if self.current.currentIndex() == 0 else 1)
        self.form.addRow("本期点云", self.current)
        self.form.addRow("参考基准", self.baseline)
        self.level = number(-1e8, 1e8, 0, " m", 3)
        self.form.addRow("平面高程", self.level)
        self.step = number(.001, 1e5, .5, " m", 3)
        self.step.setSingleStep(.1)
        self.form.addRow("网格边长", self.step)
        self.statistic = QComboBox()
        for name, key in (("平均高程", "mean"), ("最低点", "min"), ("最高点", "max")):
            self.statistic.addItem(name, key)
        self.form.addRow("格内取值", self.statistic)
        self.density = number(1, 100000, 1, " 点")
        self.form.addRow("每格至少", self.density)
        self.threshold = number(0, 1e5, 0., " m", 3)
        self.form.addRow("忽略高差", self.threshold)
        self.form.addRow(label("本期高于参考计为填方，低于参考计为挖方。阈值内的高差只显示，不计入方量。"))
        self.layer = QComboBox()
        for name, key in LAYERS:
            self.layer.addItem(name, key)
        self.form.addRow("导出内容", self.layer)
        for combo in (self.current, self.baseline, self.statistic):
            combo.currentIndexChanged.connect(self._changed)
        for spin in (self.level, self.step, self.density, self.threshold):
            spin.valueChanged.connect(self.invalidate)
        self._changed()

    def _changed(self):
        self.form.setRowVisible(self.level, self.baseline.currentData() == -1)
        self.invalidate()

    def _worker(self):
        index = self.current.currentData()
        ref = self.baseline.currentData()
        if index == ref:
            raise ValueError("请选择不同的两片点云。")
        current = self.clouds[index].xyz
        baseline = self.level.value() if ref == -1 else self.clouds[ref].xyz
        params = dict(step=self.step.value(), statistic=self.statistic.currentData(),
                      threshold=self.threshold.value(), min_points=self.density.value())
        return lambda cancel, progress: compare_terrain(current, baseline, **params,
                                                         cancel=cancel, progress=progress)

    def _summary(self, result):
        return (f"有效面积 {result.area:,.3f} m²    ·    变化面积 {result.changed_area:,.3f} m²\n"
                f"填方 {result.fill:,.3f} m³    ·    挖方 {result.cut:,.3f} m³"
                f"    ·    净变化 {result.fill-result.cut:+,.3f} m³")

    def _review(self):
        return TerrainReview(self, self.solution, self.parent().theme)

    def _save(self):
        layer, result = self.layer.currentData(), self.solution
        path = save_path(self, "导出 ASCII 栅格", f"terrain_{layer}.asc")
        if path:
            self._launch(lambda cancel, progress: export_rows(
                result.ascii_rows(layer), result.grid.height, path, cancel, progress), saving=True)

    def cloud(self):
        result = self.solution
        xyz, indices = result.centers()
        rgba, _ = raster_colors(result.delta, "delta")
        fields = {"rgb": ScalarField("rgb", rgba[indices][:, :3].astype(np.float32)/255, "color")}
        for name, raster in (("delta_z", result.delta), ("reference_z", result.reference),
                             ("elevation", result.elevation), ("sample_count", result.samples)):
            fields[name] = ScalarField(name, raster[indices])
        source = self.clouds[self.current.currentData()].name
        ref = self.baseline.currentText() if self.baseline.currentData() >= 0 else self.level.text()
        return CloudEntity(f"高程变化 · {source}", xyz=xyz, fields=fields, color_mode="rgb",
                           tier=tier_by_points(len(xyz)),
                           info=f"本期 {source} · 参考 {ref} · 边长 {result.grid.step:g} m"
                                f" · {self.statistic.currentText()}\n{self._summary(result)}")
