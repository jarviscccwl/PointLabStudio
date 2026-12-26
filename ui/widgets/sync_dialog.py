"""Inspect time alignment without decoding frames or modifying a recording."""

import numpy as np
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QCheckBox, QWidget

from core.recording_sync import diagnose_sync
from ui.theme import get_theme
from ui.widgets.analysis_dialog import AnalysisDialog, export_rows, label, save_path
from ui.widgets.fit_dialog import fit_dialog


class _ResidualPlot(QWidget):
    hovered = Signal(str)

    def __init__(self, theme):
        super().__init__()
        self.palette_tokens = get_theme(theme)
        self.report = None
        self.cursor = None
        self.setMinimumHeight(200)
        self.setMouseTracking(True)
        self.setCursor(Qt.CrossCursor)

    def show_report(self, report):
        self.report = report
        self.cursor = None
        self._envelope()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._envelope()

    def _envelope(self):
        r = self.report
        if r is None:
            return
        count = len(r.frame)
        self.bins = min(count, max(1, self.width()-82))
        block = np.arange(self.bins)*count//self.bins
        low = np.fmin.reduceat(r.delta_ms, block)
        high = np.fmax.reduceat(r.delta_ms, block)
        self.extrema = list(zip(low, high))
        self.bound = max(.001, r.p95_ms*1.25, min(r.tolerance_ns/1e6*1.15, 3*r.p95_ms))
        self.update()

    def paintEvent(self, event):
        if self.report is None:
            return
        p = QPainter(self)
        colors = self.palette_tokens
        w, h = self.width(), self.height()
        p.fillRect(self.rect(), QColor(colors["panel"]))
        top = 12
        bottom = h-28
        mid = (top+bottom)/2
        scale = (mid-top)/self.bound
        tolerance = self.report.tolerance_ns/1e6
        band = min(tolerance, self.bound)*scale
        fill = QColor(colors["success"])
        fill.setAlpha(23)
        p.fillRect(QRectF(70, mid-band, w-82, 2*band), fill)
        p.setPen(QColor(colors["text3"]))
        for value in (self.bound, 0., -self.bound):
            y = mid-value*scale
            p.drawText(QRectF(0, y-10, 63, 20), Qt.AlignRight | Qt.AlignVCenter, f"{value:.3g}")
            p.drawLine(70, int(y), w-12, int(y))
        p.setPen(QColor(colors["text3"]))
        for i in range(5):
            index = round(i*(len(self.report.frame)-1)/4)
            x = 70 + (index+.5)*(w-82)/len(self.report.frame)
            if i and index == round((i-1)*(len(self.report.frame)-1)/4):
                continue
            p.drawText(QRectF(x-44, bottom+4, 88, 19), Qt.AlignCenter, str(self.report.frame[index]+1))
        for i, (low, high) in enumerate(self.extrema):
            if np.isnan(low):
                continue
            x = 70 + (i+.5)*(w-82)/self.bins
            color = "link" if max(abs(low), abs(high)) <= tolerance else "warning"
            p.setPen(QPen(QColor(colors[color]), 5 if self.bins < 80 else 2, Qt.SolidLine, Qt.RoundCap))
            ymin = mid - max(-self.bound, min(self.bound, high))*scale
            ymax = mid - max(-self.bound, min(self.bound, low))*scale
            p.drawLine(QPointF(x, ymin), QPointF(x, ymax+.3))
        if self.cursor is not None:
            p.setPen(QColor(colors["text"]))
            p.drawLine(self.cursor, top, self.cursor, bottom)
        p.end()

    def mouseMoveEvent(self, event):
        r = self.report
        if r is None:
            return
        self.cursor = min(max(70, round(event.position().x())), self.width()-12)
        i = min(len(r.frame)-1, int((self.cursor-70)*len(r.frame)/max(1, self.width()-82)))
        text = f"主帧 {r.frame[i]+1:,}    ·    "
        if np.isnan(r.delta_ms[i]):
            text += "缺少时间戳"
        else:
            text += (f"最近对照帧 {r.counterpart[i]+1:,}    ·    时差 {r.delta_ms[i]:+.4f} ms"
                     f"    ·    {'已匹配' if r.matched[i] else '超出容差'}")
        self.hovered.emit(text)
        self.update()

    def leaveEvent(self, event):
        self.cursor = None
        self.hovered.emit("")
        self.update()


class SyncDialog(AnalysisDialog):
    def __init__(self, browser):
        primary = browser.entry(browser.primary.currentData())
        secondary = browser.entry(browser.secondary.currentData()) if browser.compare.isChecked() else None
        if not primary or not secondary:
            raise ValueError("请开启同步查看，选择主视图和对照数据流。")
        first, last = (browser.slider.selection() if browser.slider.selectionEnabled()
                       else (0, len(primary.frames)-1))
        self.start_index = first
        self.frames = primary.frames[first:last+1]
        self.targets = secondary.frames
        self.offset = round(browser.offset.value()*1e6)
        self.tolerance = round(browser.tolerance.value()*1e6)
        self.basis = browser.basis.currentData()
        self.jump_index = None
        super().__init__(browser, "时间匹配诊断",
                         "时差为校正后的对照时间减去主帧时间。只检查时间戳，整帧错位需结合图像或运动目标确认。",
                         "重新诊断", "应用建议偏移", "导出明细…", "定位最大时差")
        fit_dialog(self, 730, 590)
        self.form.addRow(label(f"{primary.label}  →  {secondary.label}"))
        self.form.addRow(label(f"{browser.basis.currentText()}    ·    主帧 {first+1:,} 至 {last+1:,}"
                               f"    ·    偏移 {self.offset/1e6:+g} ms    ·    容差 {self.tolerance/1e6:g} ms"))
        self.plot = _ResidualPlot(browser.calibration_panel._theme)
        self.form.addRow(self.plot)
        self.hint = "时差（ms）按主帧排列。蓝色已匹配，橙色超出容差，极值截到图边。悬停查看原值。"
        self.detail = label(self.hint)
        self.plot.hovered.connect(lambda text: self.detail.setText(text or self.hint))
        self.form.addRow(self.detail)
        self.use_proposal = QCheckBox()
        self.use_proposal.toggled.connect(self._select)
        self.form.addRow(self.use_proposal)
        self.use_proposal.hide()

    def _worker(self):
        self.use_proposal.hide()
        self.plot.report = None
        self.plot.update()
        return lambda cancel, progress: diagnose_sync(
            self.frames, self.targets, self.basis, self.offset, self.tolerance, cancel=cancel, progress=progress)

    def _summary(self, result):
        current, alternative = result
        self.use_proposal.setChecked(False)
        self.use_proposal.setVisible(alternative is not None)
        if alternative:
            self.use_proposal.setText(f"预览建议偏移 {alternative.offset_ns/1e6:+.3f} ms"
                                      f"    ·    匹配率 {current.ratio:.1%} → {alternative.ratio:.1%}"
                                      f"    ·    中位绝对时差 {current.median_ms:.3f} → {alternative.median_ms:.3f} ms")
        self.plot.show_report(current)
        return self._statistics(current)

    def _statistics(self, report):
        return (f"匹配 {report.matched.sum():,} / {len(report.frame):,} 帧（{report.ratio:.1%}）"
                f"    ·    缺时间戳 {report.missing:,} 帧    ·    绝对时差 P95 {report.p95_ms:.3f} ms\n"
                f"主帧间隔中位数 {report.cadence_ms:.3f} ms    ·    超过 1.8 倍间隔 {report.gaps:,} 处"
                f"    ·    时间回退 {report.reversed:,} 处")

    def _select(self, proposed):
        if self.solution:
            report = self.solution[int(proposed)]
            self.status.setText(self._statistics(report))
            self.plot.show_report(report)

    def _finished(self):
        super()._finished()
        self.apply_button.setEnabled(bool(self.solution and self.solution[1]))

    def _show_review(self):
        self.jump_index = self.start_index + int(np.nanargmax(np.abs(self.plot.report.delta_ms)))
        self.accept()

    def _save(self):
        path = save_path(self, "导出时间匹配明细", "synchronization.csv")
        report = self.plot.report
        if path:
            self._launch(lambda cancel, progress: export_rows(
                report.csv_rows(), len(report.frame), path, cancel, progress), saving=True)
