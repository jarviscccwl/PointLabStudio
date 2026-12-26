"""The drop target and searchable, illustrated F1 guide."""

from pathlib import Path

from PySide6.QtCore import QEvent, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QKeySequence, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QAbstractButton, QDialog, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QPushButton, QSizePolicy, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from ui.theme import get_theme
from ui.theme.icons import make_icon
from ui.widgets.fit_dialog import fit_dialog
from ui.widgets.guide_topics import GUIDES

SHORTCUTS = (
    ("打开文件", "Ctrl+O"), ("打开文件夹", "Ctrl+Shift+O"),
    ("打开工作区", "Ctrl+P"), ("保存工作区", "Ctrl+S"), ("导出当前点云", "Ctrl+E"),
    ("撤销", "Ctrl+Z"), ("重做", "Ctrl+Shift+Z / Ctrl+Y"), ("日志", "Ctrl+L"),
    ("查找工具", "Ctrl+K"), ("专注视图", "F11"), ("导出点云视图", "Ctrl+Shift+E"),
    ("功能指南", "F1"), ("快捷键与鼠标", "H"), ("退出应用", "Ctrl+Q"),
    ("上一个 / 下一个点云", "← ↑ / → ↓"), ("显示或隐藏当前点云", "Space"),
    ("重置视角", "R"), ("循环切换着色", "C"), ("高度 / 强度 / RGB", "1 / 2 / 3"),
    ("标签 / 标量场 / 单色", "4 / 5 / 6"), ("点大小", "+ / −"), ("裁剪范围", "B"),
    ("旋转视角", "左键拖动"), ("平移视角", "右键或中键拖动"),
    ("微调视角", "Alt + 拖动或滚轮"), ("垂直 / 左右平移", "W S / A D"),
    ("后退 / 前进", "Q / E"), ("取消当前工具", "Esc"),
    ("录包播放 / 暂停", "Space"), ("录包首帧 / 末帧", "Home / End"),
    ("新建三维框", "Ctrl + 拖动"), ("三视图移动 / 旋转框", "W A S D / Q E"),
    ("三视图精调", "Shift + 拖动"), ("上一框 / 下一框", "Ctrl+PageUp / PageDown"),
)


RESOURCES = Path(__file__).resolve().parents[2] / "resources"


class WelcomePage(QWidget):
    """The whole unoccupied scene accepts the same drops as the viewport."""

    def __init__(self):
        super().__init__()
        self.art = QPixmap(str(RESOURCES / "startup-art.png"))
        self.stacked = False
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        self.body = QVBoxLayout(self)
        self.body.setSpacing(8)
        self.body.addStretch(1)
        title = QLabel("PointLab Studio")
        title.setObjectName("heroTitle")
        self.body.addWidget(title)
        hint = QLabel("拖入点云、图像或录包即可浏览")
        hint.setObjectName("heroHint")
        self.body.addWidget(hint)
        self.body.addSpacing(12)
        actions = QHBoxLayout()
        actions.setSpacing(10)
        self.open_file = QPushButton("打开文件")
        self.open_folder = QPushButton("打开文件夹")
        for button, name, icon, keys in (
            (self.open_file, "primary", "file", "Ctrl+O"),
            (self.open_folder, "heroProject", "folder", "Ctrl+Shift+O"),
        ):
            button.setObjectName(name)
            button.setMinimumHeight(38)
            button.setCursor(Qt.PointingHandCursor)
            button.setIcon(make_icon(icon, "#F7FAFF", 17))
            button.setToolTip(f"{button.text()}（{keys}）")
            actions.addWidget(button)
        actions.addStretch()
        self.body.addLayout(actions)
        self.body.addStretch()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        # A narrow pane places the title below the artwork.
        self.stacked = self.height() >= 360 and (self.width() < 670 or self.height() > self.width())
        left = max(16, min(64, self.width() // 15))
        self.body.setContentsMargins(left, 16, 12, max(24, self.height() // 9) if self.stacked else 16)
        self.body.setStretch(self.body.count() - 1, 0 if self.stacked else 1)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), 16, 16)
        painter.setClipPath(shape)
        w, h = self.width(), self.height()
        painter.fillRect(self.rect(), QColor("#06162C"))
        width = w * (1.45 if self.stacked else 1.08)
        height = width * self.art.height() / max(1, self.art.width())
        top = ((h - 150) / 2 if self.stacked else h / 2) - height / 2
        painter.drawPixmap(QRectF(w-width, top, width, height), self.art, QRectF(self.art.rect()))
        if top > 0:
            edges = QLinearGradient(0, top, 0, top + height)
            edges.setColorAt(0, QColor("#06162C"))
            edges.setColorAt(.2, QColor(6, 22, 44, 0))
            edges.setColorAt(.8, QColor(6, 22, 44, 0))
            edges.setColorAt(1, QColor("#06162C"))
            painter.fillRect(self.rect(), edges)
        if self.stacked:
            fade = QLinearGradient(0, 0, 0, h)
            fade.setColorAt(.30, QColor(6, 22, 44, 0))
            fade.setColorAt(.65, QColor("#0C2544"))
        else:
            fade = QLinearGradient(0, 0, w, 0)
            fade.setColorAt(0, QColor("#0C2544"))
            fade.setColorAt(.32, QColor(7, 24, 47, 237))
            fade.setColorAt(.66, QColor(4, 15, 36, 0))
        painter.fillRect(self.rect(), fade)
        painter.end()


class GuideImage(QAbstractButton):
    """Show a real 2× screen capture with a focus ring that survives scaling."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(240, 125)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("点击放大")
        self.picture = QPixmap()
        self.step = None

    def display(self, step):
        if not self.step or self.step.image != step.image:
            self.picture = QPixmap(str(RESOURCES / "guides" / f"{step.image}.png"))
        self.step = step
        self.setAccessibleName(step.text)
        self.setEnabled(not self.picture.isNull())
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform)
        shape = QPainterPath()
        shape.addRoundedRect(QRectF(self.rect()), 10, 10)
        painter.setClipPath(shape)
        painter.fillPath(shape, QColor("#080F19"))
        if self.picture.isNull():
            painter.setPen(QColor("#D1E3F5"))
            painter.drawText(self.rect(), Qt.AlignCenter, "图示未加载，请参考下方步骤")
            return
        scale = min(self.width()/self.picture.width(), self.height()/self.picture.height())
        w, h = self.picture.width()*scale, self.picture.height()*scale
        x, y = (self.width()-w)/2, (self.height()-h)/2
        painter.drawPixmap(QRectF(x, y, w, h), self.picture, QRectF(self.picture.rect()))
        rect = QRectF(*(v * scale * 2 for v in self.step.focus)).translated(x, y)
        painter.setBrush(Qt.NoBrush)
        for color, width in (("#061525", 5), ("#56DCFF", 2)):
            painter.setPen(QPen(QColor(color), width))
            painter.drawRoundedRect(rect, 6, 6)


class GuideDialog(QDialog):
    SHORTCUTS_INDEX = len(GUIDES)
    CALIBRATION_INDEX = next(i for i, topic in enumerate(GUIDES) if topic.title == "内参标定")

    def __init__(self, parent, index):
        super().__init__(parent)
        self.setWindowTitle("功能指南")
        self.setWindowFlag(Qt.WindowMaximizeButtonHint)
        fit_dialog(self, 896, 613)
        root = QHBoxLayout(self)
        root.setContentsMargins(14, 14, 16, 14)
        root.setSpacing(16)
        sidebar = QVBoxLayout()
        sidebar.setSpacing(8)
        self.topic_filter = QLineEdit()
        self.topic_filter.setPlaceholderText("搜索功能或步骤")
        self.topic_filter.setClearButtonEnabled(True)
        self.topic_filter.setFixedWidth(180)
        sidebar.addWidget(self.topic_filter)
        self.menu = QListWidget()
        self.menu.setObjectName("guideMenu")
        self.menu.setFixedWidth(180)
        self.menu.setIconSize(QSize(16, 16))
        self.menu.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        color = get_theme(parent.theme)["link"]
        for topic in GUIDES:
            QListWidgetItem(make_icon(topic.icon, color), topic.title, self.menu)
        QListWidgetItem(make_icon("help", color), "快捷键与鼠标", self.menu)
        sidebar.addWidget(self.menu, 1)
        root.addLayout(sidebar)
        self.empty = QLabel("没有匹配的指南，请换个关键词。")
        self.empty.setObjectName("dim")
        self.empty.setAlignment(Qt.AlignCenter)
        self.empty.hide()
        root.addWidget(self.empty, 1)
        self.page = QWidget()
        root.addWidget(self.page, 1)
        page = QVBoxLayout(self.page)
        page.setContentsMargins(0, 0, 0, 0)
        page.setSpacing(10)
        header = QHBoxLayout()
        self.heading = QLabel()
        self.heading.setObjectName("bigTitle")
        header.addWidget(self.heading, 1)
        self.zoom = QPushButton("放大图示")
        self.zoom.setIcon(make_icon("focus", color, 16))
        self.zoom.clicked.connect(self._zoom)
        self.next = QPushButton("下一步")
        self.next.clicked.connect(self._next)
        self.go = QPushButton()
        self.go.setObjectName("primary")
        self.go.clicked.connect(self.accept)
        for button in (self.zoom, self.next, self.go):
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
            header.addWidget(button)
        page.addLayout(header)
        self.topic = QWidget()
        body = QVBoxLayout(self.topic)
        body.setContentsMargins(0, 0, 0, 0)
        body.setSpacing(5)
        self.picture = GuideImage()
        self.picture.clicked.connect(self._zoom)
        body.addWidget(self.picture, 1)
        body.addSpacing(3)
        self.steps = []
        for i in range(3):
            button = QPushButton()
            button.setObjectName("guideStep")
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setAutoDefault(False)
            button.setCursor(Qt.PointingHandCursor)
            button.setToolTip("点击查看这一步")
            button.clicked.connect(lambda checked=False, n=i: self.show_step(n))
            body.addWidget(button)
            self.steps.append(button)
        page.addWidget(self.topic, 1)
        self.search = QLineEdit()
        self.search.setPlaceholderText("搜索操作或按键")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        page.addWidget(self.search)
        self.keys = QTreeWidget()
        self.keys.setColumnCount(2)
        self.keys.setHeaderHidden(True)
        self.keys.setRootIsDecorated(False)
        self.keys.setUniformRowHeights(True)
        self.keys.setColumnWidth(0, 225)
        for title, key in SHORTCUTS:
            item = QTreeWidgetItem(self.keys, [title, key])
            item.setForeground(1, QColor(color))
        page.addWidget(self.keys, 1)
        self.hint = QLabel("单键操作在对应视图获得焦点时生效。")
        self.hint.setObjectName("dim")
        page.addWidget(self.hint)
        self.menu.currentRowChanged.connect(self.show_topic)
        self.topic_filter.textChanged.connect(self._filter_topics)
        self.topic_filter.returnPressed.connect(self.menu.setFocus)
        QShortcut(QKeySequence.Find, self, self._focus_search)
        self.choose(index)

    def _focus_search(self):
        field = self.search if self.search.isVisible() else self.topic_filter
        field.setFocus()
        field.selectAll()

    def choose(self, index):
        self.topic_filter.clear()
        self.menu.setCurrentRow(index)
        self.menu.scrollToItem(self.menu.currentItem())
        if index == self.SHORTCUTS_INDEX:
            self.search.setFocus()
            self.search.selectAll()
        else:
            self.topic_filter.setFocus()

    def _next(self):
        if self.menu.currentRow() != self.SHORTCUTS_INDEX and self._step < 2:
            self.show_step(self._step + 1)
            return
        for offset in range(1, self.menu.count() + 1):
            row = (self.menu.currentRow() + offset) % self.menu.count()
            if not self.menu.item(row).isHidden():
                if row == self.menu.currentRow():
                    self.show_topic(row)
                else:
                    self.menu.setCurrentRow(row)
                break

    def _query(self):
        text = self.topic_filter.text().casefold().strip()
        return text.replace("平面网格", "地面网格").replace("点云大小", "点大小")

    def _filter_topics(self):
        query = self._query()
        results = []
        title_match = None
        for i in range(self.menu.count()):
            item = self.menu.item(i)
            matched = query in item.text().casefold()
            if matched and title_match is None:
                title_match = i
            if not matched and i < len(GUIDES):
                matched = any(query in step.text.casefold() for step in GUIDES[i].steps)
            item.setHidden(not matched)
            if matched:
                results.append(i)
        self.empty.setVisible(not results)
        self.page.setVisible(bool(results))
        if results:
            row = title_match if title_match is not None else results[0]
            if not query:
                row = self.menu.currentRow()
            if row != self.menu.currentRow():
                self.menu.setCurrentRow(row)
            else:
                self.show_topic(row)
            self.menu.scrollToItem(self.menu.item(row))

    def _filter(self, text):
        query = text.casefold().strip()
        matches = 0
        for i, (action, keys) in enumerate(SHORTCUTS):
            match = query in f"{action} {keys}".casefold()
            self.keys.topLevelItem(i).setHidden(not match)
            matches += match
        self.hint.setText("单键操作在对应视图获得焦点时生效。" if matches else "没有匹配项，试试更短的关键词。")
        self.keys.scrollToTop()

    def show_topic(self, index):
        shortcuts = index == self.SHORTCUTS_INDEX
        self.topic.setVisible(not shortcuts)
        self.zoom.setVisible(not shortcuts)
        for widget in (self.search, self.keys, self.hint):
            widget.setVisible(shortcuts)
        self.heading.setText(self.menu.item(index).text())
        self.refresh_action()
        if shortcuts:
            self.next.setText("下一项")
            return
        steps = GUIDES[index].steps
        for n, (button, step) in enumerate(zip(self.steps, steps), 1):
            button.setText(f"{n}    {step.text}")
        query = self._query()
        self.show_step(next((i for i, s in enumerate(steps) if query in s.text.casefold()), 0))

    def show_step(self, index):
        self._step = index
        self.next.setText("下一步" if index < 2 else "下一项")
        step = GUIDES[self.menu.currentRow()].steps[index]
        self.steps[index].setChecked(True)
        self.picture.display(step)
        self.zoom.setEnabled(self.picture.isEnabled())

    def _zoom(self):
        dialog = QDialog(self)
        dialog.setWindowTitle(self.picture.step.text)
        dialog.setWindowFlag(Qt.WindowMaximizeButtonHint)
        fit_dialog(dialog, self.picture.picture.width(), self.picture.picture.height())
        layout = QVBoxLayout(dialog)
        layout.setContentsMargins(0, 0, 0, 0)
        image = GuideImage()
        image.display(self.picture.step)
        image.setToolTip("点击返回，或按 Esc")
        image.clicked.connect(dialog.accept)
        layout.addWidget(image)
        dialog.exec()
        dialog.deleteLater()

    def refresh_action(self):
        index = self.menu.currentRow()
        action = GUIDES[index].action if 0 <= index < len(GUIDES) else None
        window = self.parentWidget()
        if action:
            key = action[0]
            browser = (window.recording_browser
                       if window.content_stack.currentWidget() is window.recording_browser else None)
            if key == "sync" and not (browser and browser.sync_diagnostics.isEnabled()):
                action = None
            elif key in ("terrain", "profile", "features", "pipeline") and (
                    browser or not window.scene_panel.current_entity()):
                action = ("demo", "打开地形示例") if window.act_demo.isEnabled() else None
            elif key == "map" and not browser and len(window.entities) < 2:
                action = ("open", "打开点云目录")
            elif key == "camera" and not window._active_views():
                action = ("files", "打开文件")
            elif key == "project" and not (browser or window.entities or window.meshes):
                action = None
        self._action = action[0] if action else None
        self.go.setVisible(bool(action))
        if action:
            self.go.setText(action[1])

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.ActivationChange and self.isActiveWindow():
            self.refresh_action()

    def action(self):
        return self._action
