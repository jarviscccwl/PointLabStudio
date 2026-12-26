"""Layout-only construction for the recording workspace.

The host owns source state and callbacks. Keeping the chrome here makes the
navigation/decoding controller independent of toolbar and settings arrangement.
"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMenu, QSpinBox, QSplitter, QTabWidget, QToolButton, QVBoxLayout,
    QWidget, QSizePolicy,
)

from ui.theme import get_theme
from ui.theme.icons import make_icon
from ui.widgets.data_view import DataView, ElidedLabel
from ui.widgets.calibration_controls import CalibrationPanel
from ui.widgets.cloud_display_controls import CloudDisplayPanel
from ui.widgets.frame_range_slider import FrameRangeSlider


def tool_button(text, tooltip="", checkable=False):
    button = QToolButton()
    button.setText(text)
    button.setToolTip(tooltip or text)
    button.setCheckable(checkable)
    button.setFocusPolicy(Qt.StrongFocus)
    button.setAccessibleName(tooltip or text)
    return button


def stream_combo():
    combo = QComboBox()
    combo.setMinimumWidth(120)
    combo.setMinimumContentsLength(12)
    combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
    combo.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
    combo.view().setTextElideMode(Qt.ElideMiddle)
    return combo


class RecordingChromeMixin:
    _transport_padding = 6

    def _build_chrome(self, theme, viewport_factory):
        self.setObjectName("recordingBrowser")
        self.setAttribute(Qt.WA_StyledBackground)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)
        self.toolbar = QFrame()
        self.toolbar.setObjectName("recordingToolbar")
        toolbar_layout = QVBoxLayout(self.toolbar)
        toolbar_layout.setContentsMargins(8, 6, 8, 6)
        row = QHBoxLayout()
        self._stream_row = row
        toolbar_layout.addLayout(row)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(8)
        self.primary = stream_combo()
        self.primary.setAccessibleName("主视图数据流")
        self.primary.setToolTip("主视图 · 也可在左侧场景中选择话题")
        self.compare = tool_button("同步查看", "将另一条数据流与主视图按时间匹配", True)
        self.swap_button = tool_button("⇄", "交换主视图与对照视图")
        self.secondary = stream_combo()
        self.secondary.setAccessibleName("对照视图数据流")
        self.secondary.setToolTip("对照视图 · 按主视图的时间寻找最接近的帧")
        self.settings_button = tool_button("显示设置", "点云颜色、融合显示与时间匹配", True)
        self.tracking_button = tool_button("3D 框选", "三视图调整三维框，并关联前后帧")
        self.tracking_button.setEnabled(False)
        self.more_button = tool_button("更多", "数据源、导出和处理操作")
        menu = QMenu(self.more_button)
        self.options_action = menu.addAction("数据包概览 / 重新选择…")
        self.reload_topic_action = menu.addAction("重新加载当前话题")
        self.reload_comparison_action = menu.addAction("重新加载对照话题")
        self.reload_action = menu.addAction("重新索引整个数据源")
        menu.addSeparator()
        self.scene_button = menu.addAction("当前点云加入场景")
        self.more_button.setMenu(menu)
        self.more_button.setPopupMode(QToolButton.InstantPopup)
        primary_label = QLabel("主视图")
        self._primary_label = primary_label
        primary_label.setBuddy(self.primary)
        row.addWidget(primary_label)
        row.addWidget(self.primary, 1)
        row.addWidget(self.compare)
        row.addWidget(self.settings_button)
        row.addWidget(self.tracking_button)
        row.addWidget(self.more_button)
        self.comparison_row = QWidget()
        comparison = QHBoxLayout(self.comparison_row)
        comparison.setContentsMargins(0, 0, 0, 0)
        comparison.setSpacing(8)
        secondary_label = QLabel("对照视图")
        self._secondary_label = secondary_label
        secondary_label.setBuddy(self.secondary)
        primary_label.setMinimumWidth(secondary_label.sizeHint().width())
        comparison.addWidget(secondary_label)
        comparison.addWidget(self.secondary, 1)
        comparison.addWidget(self.swap_button)
        toolbar_layout.addWidget(self.comparison_row)
        layout.addWidget(self.toolbar)

        self.settings_panel = QDialog(self, Qt.Tool)
        self.settings_panel.setWindowTitle("显示与同步")
        self.settings_panel.resize(620, 440)
        settings_layout = QVBoxLayout(self.settings_panel)
        self.settings_tabs = QTabWidget()
        self.settings_tabs.setObjectName("recordingSettings")
        settings_layout.addWidget(self.settings_tabs)
        self.cloud_display = CloudDisplayPanel()
        self.settings_tabs.addTab(self.cloud_display, "点云显示")
        self.sync_panel = QWidget()
        settings = QGridLayout(self.sync_panel)
        settings.setContentsMargins(12, 10, 12, 10)
        settings.setHorizontalSpacing(12)
        settings.setVerticalSpacing(8)
        self.basis = QComboBox()
        self.basis.addItem("记录 / 抓包时间", "record")
        self.basis.addItem("设备 / 消息头时间", "device")
        self.tolerance = QDoubleSpinBox()
        self.tolerance.setRange(0, 100_000)
        self.tolerance.setValue(50)
        self.tolerance.setDecimals(3)
        self.tolerance.setKeyboardTracking(False)
        self.tolerance.setSuffix(" ms")
        self.tolerance.setMaximumWidth(155)
        self.offset = QDoubleSpinBox()
        self.offset.setRange(-100_000_000, 100_000_000)
        self.offset.setDecimals(3)
        self.offset.setKeyboardTracking(False)
        self.offset.setSuffix(" ms")
        self.offset.setMaximumWidth(180)
        self.offset.setToolTip("偏移加在对照数据流时间上；正值表示将对照时间向后移")
        self.reset_offset = tool_button("清零", "清除对照时间偏移")
        self.reset_offset.clicked.connect(lambda: self.offset.setValue(0))
        settings.addWidget(QLabel("时间基准"), 0, 0)
        settings.addWidget(self.basis, 0, 1)
        settings.addWidget(QLabel("匹配容差"), 1, 0)
        settings.addWidget(self.tolerance, 1, 1)
        settings.addWidget(QLabel("对照时间偏移"), 2, 0)
        settings.addWidget(self.offset, 2, 1)
        settings.addWidget(self.reset_offset, 2, 2, Qt.AlignLeft)
        self.sync_hint = QLabel("仅匹配容差内最近的帧。缺少所选时间时不会猜测；偏移不会修改原始文件。")
        self.sync_hint.setWordWrap(True)
        self.sync_hint.setObjectName("dim")
        settings.addWidget(self.sync_hint, 3, 0, 1, 3)
        self.sync_diagnostics = tool_button("时间匹配诊断…", "查看区间匹配率、各帧时差和建议偏移")
        self.sync_diagnostics.clicked.connect(self.diagnose_timing)
        settings.addWidget(self.sync_diagnostics, 4, 0, 1, 3, Qt.AlignLeft)
        settings.setRowStretch(5, 1)
        settings.setColumnStretch(1, 1)
        self.calibration_panel = CalibrationPanel()
        for name in ("camera", "calibration_button", "undistort", "overlay", "calibration_label"):
            setattr(self, name, getattr(self.calibration_panel, name))
        self.settings_tabs.addTab(self.calibration_panel, "融合")
        self.settings_tabs.addTab(self.sync_panel, "时间匹配")
        close_settings = QDialogButtonBox(QDialogButtonBox.Close)
        close_settings.button(QDialogButtonBox.Close).setText("关闭")
        close_settings.rejected.connect(self.settings_panel.reject)
        settings_layout.addWidget(close_settings)
        self.settings_panel.hide()
        self.settings_button.toggled.connect(self.settings_panel.setVisible)
        self.settings_panel.finished.connect(lambda: self.settings_button.setChecked(False))

        def open_settings(widget):
            self.settings_tabs.setCurrentWidget(widget)
            self.settings_button.setChecked(True)
            self.settings_panel.raise_()
            self.settings_panel.activateWindow()

        self._open_display_settings = lambda: open_settings(self.cloud_display)
        self._open_fusion_settings = lambda: open_settings(self.calibration_panel)

        self.panes = QSplitter(Qt.Horizontal)
        self.panes.setMinimumHeight(165)
        self.panes.setChildrenCollapsible(False)
        self.panes.setHandleWidth(6)
        self.left = DataView(theme, viewport_factory)
        self.right = DataView(theme, viewport_factory)
        for view in (self.left, self.right):
            view.display_requested.connect(self._open_display_settings)
            view.fusion_requested.connect(self._open_fusion_settings)
        self.panes.addWidget(self.left)
        self.panes.addWidget(self.right)
        self.panes.setStretchFactor(0, 1)
        self.panes.setStretchFactor(1, 1)
        self.right.hide()
        self.box_splitter = QSplitter(Qt.Vertical)
        self.box_splitter.setChildrenCollapsible(False)
        self.box_splitter.addWidget(self.panes)
        layout.addWidget(self.box_splitter, 1)

        self.transport = QFrame()
        self.transport.setObjectName("recordingTransport")
        self.transport.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self._compact_controls = False
        bottom = QVBoxLayout(self.transport)
        bottom.setContentsMargins(10, self._transport_padding, 10, self._transport_padding)
        bottom.setSpacing(5)
        self.slider = FrameRangeSlider(Qt.Horizontal)
        self.slider.setTracking(False)
        self.slider.setToolTip("拖动选择帧，松手后读取；也可输入帧号或按时间定位")
        bottom.addWidget(self.slider)
        self.range_row = QWidget()
        range_layout = QHBoxLayout(self.range_row)
        range_layout.setContentsMargins(0, 0, 0, 0)
        range_layout.addWidget(QLabel("选区"))
        self.range_first, self.range_last = QSpinBox(), QSpinBox()
        for spin, name in ((self.range_first, "起始帧"), (self.range_last, "结束帧")):
            spin.setRange(1, 1)
            spin.setKeyboardTracking(False)
            spin.setAccessibleName(name)
            spin.setMaximumWidth(100)
        self.range_count = QLabel()
        range_layout.addWidget(self.range_first)
        range_layout.addWidget(QLabel("至"))
        range_layout.addWidget(self.range_last)
        range_layout.addWidget(self.range_count)
        range_layout.addStretch(1)
        self.range_hint = ElidedLabel("拖动起止手柄选择区间")
        self.range_hint.setToolTip("拖动时间轴的起止手柄选择导出范围；定位与选区互不影响")
        self.range_hint.setObjectName("dim")
        range_layout.addWidget(self.range_hint, 1)
        self.range_row.hide()
        bottom.addWidget(self.range_row)
        self._navigation = QHBoxLayout()
        self._navigation.setSpacing(4)
        self.first = tool_button("首帧", "首帧（预览中按 Home）")
        self.previous = tool_button("上一帧", "上一帧（←）")
        self.play = tool_button("播放", "播放 / 暂停（预览中按 Space）；读取较慢时按实际速度逐帧播放", True)
        self.next = tool_button("下一帧", "下一帧（→）")
        self.last = tool_button("末帧", "末帧（预览中按 End）")
        self.position = QSpinBox()
        self.position.setRange(1, 1)
        self.position.setMinimumWidth(64)
        self.position.setMaximumWidth(90)
        self.position.setAlignment(Qt.AlignCenter)
        self.position.setAccessibleName("当前帧")
        self.position.setKeyboardTracking(False)
        self.position.setToolTip("当前选中范围内的帧序号，从 1 开始")
        self.total = QLabel("/ 0")
        self.total.setObjectName("dim")
        self.rate = QDoubleSpinBox()
        self.rate.setRange(0.1, 120)
        self.rate.setValue(10)
        self.rate.setDecimals(1)
        self.rate.setSuffix(" 帧/秒")
        self.rate.setAlignment(Qt.AlignCenter)
        self.rate.setAccessibleName("播放速度")
        self.rate.setMaximumWidth(110)
        self.time_label = ElidedLabel()
        self.time_label.setObjectName("dim")
        self.jump_button = tool_button("时间定位", "跳到相对于当前数据流起点的时间")
        self.range_button = tool_button("选择区间", "拖动起止手柄，选择要导出的连续帧", True)
        self.export_button = tool_button("导出", "导出当前帧或选区：动画、投影画面与点云")
        export_menu = QMenu(self.export_button)
        self.export_primary_action = export_menu.addAction("导出主视图当前内容…")
        self.export_secondary_action = export_menu.addAction("导出对照视图当前内容…")
        export_menu.addSeparator()
        self.last_export_action = export_menu.addAction("查看最近导出文件")
        self.last_export_action.setEnabled(False)
        self.export_button.setMenu(export_menu)
        self.export_button.setPopupMode(QToolButton.MenuButtonPopup)
        for widget in (self.first, self.previous, self.play, self.next, self.last,
                       self.position, self.total, self.rate):
            self._navigation.addWidget(widget)
        self._navigation.addStretch(1)
        self._transport_actions = QWidget()
        actions = QHBoxLayout(self._transport_actions)
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(4)
        actions.addWidget(self.jump_button)
        actions.addWidget(self.range_button)
        actions.addWidget(self.export_button)
        self._navigation.addWidget(self._transport_actions)
        bottom.addLayout(self._navigation)
        self.status = ElidedLabel()
        self.status.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.status.setObjectName("dim")
        status_policy = self.status.sizePolicy()
        status_policy.setRetainSizeWhenHidden(True)
        self.status.setSizePolicy(status_policy)
        self.status.hide()
        self._information = QHBoxLayout()
        self._information.setSpacing(8)
        self._information.addWidget(self.time_label, 1)
        self._information.addWidget(self.status, 2)
        bottom.addLayout(self._information)
        layout.addWidget(self.transport)
        self._style_chrome(theme)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_transport()

    def _fit_transport(self):
        actions = self._transport_actions
        navigation, information = self._navigation, self._information
        wrapped = information.indexOf(actions) >= 0
        needed = navigation.minimumSize().width()
        if wrapped:
            needed += actions.minimumSizeHint().width() + navigation.spacing()
        available = self.layout().contentsRect().width()
        for margin in (self.transport.contentsMargins(), self.transport.layout().contentsMargins()):
            available -= margin.left() + margin.right()
        narrow = available < needed
        if narrow != wrapped:
            source, target = (navigation, information) if narrow else (information, navigation)
            source.removeWidget(actions)
            target.addWidget(actions)
            self.transport.layout().activate()
            self.layout().activate()

    def _update_range_row(self):
        active = not self.range_button.isHidden() and self.range_button.isChecked()
        self.range_row.setVisible(active and not self._compact_controls)
        if active:
            first, last = self.slider.selection()
            text = (f"已选第 {first + 1:,} 至 {last + 1:,} 帧，共 {last - first + 1:,} 帧。\n"
                    "拖动时间轴起止手柄调整；导出窗口中也可输入精确帧号。")
        else:
            text = "拖动起止手柄，选择要导出的连续帧"
        self.range_button.setToolTip(text)
        self.range_button.setAccessibleDescription(text)

    def set_compact_controls(self, compact):
        if self._compact_controls == compact:
            return
        self._compact_controls = compact
        toolbar = self.toolbar.layout()
        if compact:
            toolbar.removeWidget(self.comparison_row)
            self._stream_row.insertWidget(2, self.comparison_row, 1)
        else:
            self._stream_row.removeWidget(self.comparison_row)
            toolbar.addWidget(self.comparison_row)
        self._primary_label.setVisible(not compact)
        self._secondary_label.setVisible(not compact)
        toolbar.activate()
        bottom = self.transport.layout()
        padding = 4 if compact else self._transport_padding
        bottom.setContentsMargins(10, padding, 10, padding)
        bottom.setSpacing(3 if compact else 5)
        self._update_range_row()
        bottom.activate()
        self.layout().activate()

    def fit_compact_controls(self, required_preview_height):
        """Use the full chrome's height, so collapsing rows cannot oscillate."""
        bottom = self.transport.layout()
        heights = []
        for index in range(bottom.count()):
            item = bottom.itemAt(index)
            if item.widget() is self.range_row:
                if not self.range_button.isHidden() and self.range_button.isChecked():
                    heights.append(self.range_row.minimumSizeHint().height())
            elif not item.isEmpty():
                heights.append(item.minimumSize().height())
        frame = self.transport.contentsMargins()
        normal_transport = (sum(heights) + 2*self._transport_padding + max(0, len(heights)-1)*5
                            + frame.top() + frame.bottom())
        toolbar = self.toolbar.layout()
        margins = toolbar.contentsMargins()
        frame = self.toolbar.contentsMargins()
        normal_toolbar = (self._stream_row.minimumSize().height() + margins.top() + margins.bottom()
                          + frame.top() + frame.bottom())
        if not self.comparison_row.isHidden():
            normal_toolbar += self.comparison_row.minimumSizeHint().height() + toolbar.spacing()
        layout = self.layout()
        margins = layout.contentsMargins()
        available = (self.height() - normal_toolbar - normal_transport
                     - 2 * layout.spacing() - margins.top() - margins.bottom())
        compact = available < required_preview_height
        self.set_compact_controls(compact)
        return compact

    def _style_chrome(self, theme):
        colors = get_theme(theme)
        for button, icon in ((self.first, "skip-back"), (self.previous, "chevron-left"),
                             (self.next, "chevron-right"), (self.last, "skip-forward")):
            button.setIcon(make_icon(icon, colors["text"]))
        self.setStyleSheet(f"""
            QWidget#recordingBrowser {{ background: {colors['bg']}; }}
            QFrame#recordingToolbar, QFrame#recordingTransport {{
                background: {colors['panel']}; border: 1px solid {colors['border']}; border-radius: 9px;
            }}
            QFrame#recordingTransport QToolButton {{ padding: 5px 6px; }}
            QTabWidget#recordingSettings::pane {{
                background: {colors['panel']}; border: 1px solid {colors['border']}; border-radius: 7px;
            }}
        """)
        self.calibration_panel.set_theme(theme)
        self.slider.set_theme(theme)
