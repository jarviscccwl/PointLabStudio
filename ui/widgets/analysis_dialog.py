"""Shared, cancellable analysis workflow. A result is applied only after review."""

from contextlib import contextmanager
from pathlib import Path

from PySide6.QtCore import QIODevice, QSaveFile, Qt
from PySide6.QtWidgets import (
    QDialog, QDoubleSpinBox, QFileDialog, QFormLayout, QHBoxLayout, QLabel, QMessageBox,
    QPushButton, QScrollArea, QSpinBox, QVBoxLayout, QWidget,
)

from core.cancellation import check_cancel
from core.io.recording import open_source
from ui.recording_tasks import RecordingTask
from ui.widgets.smooth_progress import SmoothProgressBar
from ui.widgets.fit_dialog import fit_dialog


def label(text, name="dim"):
    widget = QLabel(text)
    widget.setTextFormat(Qt.PlainText)
    widget.setWordWrap(True)
    widget.setObjectName(name)
    return widget


def number(low, high, value, suffix="", decimals=0):
    widget = QDoubleSpinBox() if decimals else QSpinBox()
    if decimals:
        widget.setDecimals(decimals)
        widget.setSingleStep(10**(1-decimals))
    widget.lineEdit().setTextMargins(6, 0, 2, 0)
    widget.setKeyboardTracking(False)
    widget.setRange(low, high)
    widget.setValue(value)
    widget.setSuffix(suffix)
    return widget


def row(*widgets):
    layout = QHBoxLayout()
    layout.setSpacing(8)
    for item in widgets:
        expand = isinstance(item, (QSpinBox, QDoubleSpinBox)) or (
            isinstance(item, QLabel) and item.wordWrap())
        layout.addWidget(item, int(expand))
    return layout


def active_entry(browser, kind):
    if browser is not None:
        for combo in (browser.primary, browser.secondary if browser.compare.isChecked() else None):
            if combo is not None:
                entry = browser.entry(combo.currentData())
                if entry and entry.stream.kind == kind and entry.frames:
                    return entry
    return None


@contextmanager
def series_reader(entry, cancel):
    # The playback worker owns its reader and file cursor.
    source = open_source(entry.source.path, cancel=cancel)
    try:
        source.inspect(cancel)
        if source.cache_token() != entry.cache_identity:
            raise ValueError("数据源已变化，请重新索引。")
        source.build_index([entry.stream.id], cancel=cancel)

        def read(index):
            check_cancel(cancel)
            frame = source.read_frame(entry.stream.id, index, cancel)
            if frame.kind != entry.stream.kind:
                raise ValueError(f"第 {index+1} 帧无法解码。")
            return frame.value

        yield read
    finally:
        source.close()


def read_series(entry, refs, cancel):
    with series_reader(entry, cancel) as read:
        for ref in refs:
            yield read(ref.index)


def frame_matcher(browser, target):
    """Freeze the browser clock settings before starting an analysis worker."""
    basis = browser.basis.currentData()
    matcher = browser._matcher(target, basis)
    offset = round(browser.offset.value() * 1e6)
    if target.key == browser.primary.currentData():
        offset = -offset
    tolerance = round(browser.tolerance.value() * 1e6)

    def match(ref):
        stamp = ref.record_time_ns if basis == "record" else ref.timestamp_ns
        if stamp is not None:
            return matcher.closest(stamp - offset, tolerance)
    return match


def selected_range(browser, entry):
    if not browser.slider.selectionEnabled():
        return 0, len(entry.frames)-1
    first, last = browser.slider.selection()
    primary = browser.entry(browser.primary.currentData())
    if entry.key == primary.key:
        return first, last

    match = frame_matcher(browser, entry)

    def edge(positions):
        for position in positions:
            found = match(primary.frames[position])
            if found is not None:
                return entry.frame_position(found[0])
        return None

    start = edge(range(first, last+1))
    if start is None:
        return None
    end = edge(range(last, first-1, -1))
    return min(start, end), max(start, end)


def save_path(parent, title, name):
    path, _ = QFileDialog.getSaveFileName(parent, title, name, f"文件 (*{Path(name).suffix})")
    if not path:
        return
    if not Path(path).suffix:
        path += Path(name).suffix
        if Path(path).exists() and QMessageBox.question(
                parent, title, f"覆盖已有文件 {path}？") != QMessageBox.Yes:
            return
    return path


def save_text(parent, title, name, data):
    path = save_path(parent, title, name)
    if not path:
        return
    file = QSaveFile(path)
    payload = data.encode("utf-8")
    if not file.open(QIODevice.WriteOnly) or file.write(payload) != len(payload) or not file.commit():
        file.cancelWriting()
        QMessageBox.warning(parent, title, file.errorString())
        return
    parent.status.setText(f"已保存到 {path}")


def export_rows(rows, count, path, cancel, progress):
    file = QSaveFile(path)
    if not file.open(QIODevice.WriteOnly):
        raise OSError(file.errorString())
    try:
        for i, row_text in enumerate(rows):
            check_cancel(cancel)
            data = row_text.encode("utf-8")
            if file.write(data) != len(data):
                raise OSError(file.errorString())
            if i % 128 == 0:
                progress(min(1., i/max(1, count)))
        check_cancel(cancel)
        if not file.commit():
            raise OSError(file.errorString())
    except Exception:
        file.cancelWriting()
        raise
    return path


class AnalysisDialog(QDialog):
    def __init__(self, parent, title, hint, run_text, apply_text, save_text, review_text):
        super().__init__(parent)
        self.setWindowTitle(title)
        fit_dialog(self, 660, 540)
        self.job = None
        self.solution = None
        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        self.review_button = QPushButton(review_text)
        self.review_button.clicked.connect(self._show_review)
        heading = row(label(title, "bigTitle"))
        heading.addStretch()
        heading.addWidget(self.review_button)
        root.addLayout(heading)
        root.addWidget(label(hint))
        scroll = QScrollArea()
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setWidgetResizable(True)
        self.inputs = QWidget()
        self.inputs.setObjectName("analysisForm")
        self.form = QFormLayout(self.inputs)
        self.form.setContentsMargins(0, 0, 8, 0)
        self.form.setHorizontalSpacing(16)
        self.form.setVerticalSpacing(12)
        self.form.setRowWrapPolicy(QFormLayout.WrapLongRows)
        self.form.setFieldGrowthPolicy(QFormLayout.AllNonFixedFieldsGrow)
        scroll.setWidget(self.inputs)
        root.addWidget(scroll, 1)
        self.progress = SmoothProgressBar()
        self.progress.setRange(0, 100)
        self.progress.hide()
        root.addWidget(self.progress)
        self.status = label("", "analysisResult")
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        root.addWidget(self.status)
        self.run_button = QPushButton(run_text)
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self._start)
        self.save_button = QPushButton(save_text)
        self.save_button.clicked.connect(self._save)
        self.apply_button = QPushButton(apply_text)
        self.apply_button.clicked.connect(self.accept)
        self.dismiss = QPushButton("关闭")
        self.dismiss.clicked.connect(self.reject)
        actions = row(self.run_button, self.save_button)
        actions.addStretch()
        actions.addWidget(self.dismiss)
        actions.addWidget(self.apply_button)
        root.addLayout(actions)
        self.invalidate()

    def _show_review(self):
        dialog = self._review()
        try:
            dialog.exec()
        finally:
            dialog.deleteLater()

    def invalidate(self, *_):
        self.review_button.hide()
        self.solution = None
        self.apply_button.setEnabled(False)
        self.save_button.setEnabled(False)
        self.status.clear()

    def _start(self):
        if self.job:
            return
        self.invalidate()
        try:
            worker = self._worker()
        except (ValueError, OSError) as error:
            self.status.setText(str(error))
            return
        self._launch(worker)

    def _launch(self, worker, *, saving=False):
        self._saving = saving
        self._previous_solution = self.solution
        self.inputs.setEnabled(False)
        self.save_button.setEnabled(False)
        self.apply_button.setEnabled(False)
        self.review_button.setEnabled(False)
        self.dismiss.setText("取消导出" if saving else "取消计算")
        self.run_button.setEnabled(False)
        self.progress.setValue(0)
        self.progress.show()
        self.status.setText("正在导出…" if saving else "正在计算…")
        self._cancelled = False
        self.job = RecordingTask(worker, self)
        self.job.progress.connect(self._progress)
        self.job.done.connect(self._done)
        self.job.failed.connect(self._failed)
        self.job.finished.connect(self._finished)
        self.job.start()

    def _progress(self, value):
        self.progress.setValue(round(100 * value))

    def _failed(self, error):
        self.status.setText(error[:240])

    def _done(self, result):
        if self._cancelled:
            return
        if self._saving:
            self.status.setText(f"已保存到 {result}")
        else:
            self.solution = result
            self.status.setText(self._summary(result))

    def _finished(self):
        self.job.deleteLater()
        self.job = None
        self.progress.hide()
        self.inputs.setEnabled(True)
        if self._cancelled:
            self.solution = self._previous_solution
            self.status.setText("已取消导出" if self._saving else "已取消计算")
        self._previous_solution = None
        self.dismiss.setEnabled(True)
        self.dismiss.setText("关闭")
        self.run_button.setEnabled(True)
        self.apply_button.setEnabled(self.solution is not None)
        self.save_button.setEnabled(self.solution is not None)
        self.review_button.setEnabled(True)
        self.review_button.setVisible(self.solution is not None)

    def reject(self):
        if self.job:
            self._cancelled = True
            self.job.requestInterruption()
            self.status.setText("正在停止导出…" if self._saving else "正在停止计算…")
            self.dismiss.setEnabled(False)
            return
        super().reject()

    def closeEvent(self, event):
        if self.job:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
