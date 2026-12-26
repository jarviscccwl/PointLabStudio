"""宽度不足时将视图工具换到第二行，保留控件的正常尺寸。"""

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QHBoxLayout, QLayout, QSizePolicy, QVBoxLayout, QWidget


class ResponsiveHeader(QWidget):
    def __init__(self):
        super().__init__()
        self.setObjectName("appHeader")
        self.setAttribute(Qt.WA_StyledBackground, True)
        root = QVBoxLayout(self)
        root.setContentsMargins(16, 8, 12, 8)
        root.setSpacing(6)
        self.primary = QWidget()
        self.primary.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.row = QHBoxLayout(self.primary)
        self.row.setContentsMargins(0, 0, 0, 0)
        self.row.setSpacing(4)
        self.row.setSizeConstraint(QLayout.SetNoConstraint)
        root.addWidget(self.primary)
        self.secondary = QWidget()
        self.tools_row = QHBoxLayout(self.secondary)
        self.tools_row.setContentsMargins(0, 0, 0, 0)
        self.tools_row.addStretch(1)
        root.addWidget(self.secondary)
        self.secondary.hide()
        self._tools = None
        self._compact = False
        self._enabled = True

    def set_tools(self, tools, separator):
        self._tools = tools
        self._separator = separator
        self._tools_index = self.row.indexOf(tools)
        self.ensurePolished()
        tools.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
        tools.installEventFilter(self)
        self.primary.installEventFilter(self)
        self._adapt()

    def set_tools_visible(self, visible):
        if self._enabled == visible:
            return
        self._enabled = visible
        self._tools.setVisible(visible)
        self._separator.setVisible(visible and not self._compact)
        self.secondary.setVisible(visible and self._compact)
        self._adapt()

    def eventFilter(self, watched, event):
        if event.type() == QEvent.LayoutRequest:
            self._adapt()
        return super().eventFilter(watched, event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._adapt()

    def _adapt(self):
        if self._tools is None or not self._enabled:
            return
        margins = self.layout().contentsMargins()
        width = self.row.sizeHint().width() + margins.left() + margins.right()
        if self._compact:
            width += (self._tools.sizeHint().width() + self._separator.sizeHint().width()
                      + 2 * self.row.spacing())
        compact = self.width() < width
        if compact == self._compact:
            return
        self._compact = compact
        if compact:
            self.row.removeWidget(self._tools)
            self.tools_row.addWidget(self._tools)
        else:
            self.tools_row.removeWidget(self._tools)
            self.row.insertWidget(self._tools_index, self._tools)
        self._separator.setVisible(not compact)
        self.secondary.setVisible(compact)
        self._tools.show()
        self.updateGeometry()
