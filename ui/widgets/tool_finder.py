"""Keyboard access to the same actions as the main menus."""

from dataclasses import dataclass
import re

from PySide6.QtCore import QEvent, QSize, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QHeaderView, QLineEdit, QTreeWidget, QTreeWidgetItem, QVBoxLayout

from ui.theme import get_theme
from ui.theme.icons import make_icon
from ui.widgets.analysis_dialog import active_entry, label
from ui.widgets.fit_dialog import fit_dialog
from ui.widgets.welcome import GUIDES


_ALIASES = {
    "点云显示": "点大小 点云大小 平面网格 地面网格",
    "剖面": "profile 断面 坡度 里程 横断面 地形",
    "高程与土方": "dem dsm dtm earthwork 土方量 地形 填挖方 高差 变化 体积 asc",
    "体素": "voxel 降采样 精简 下采样",
    "双边": "bilateral 平滑 保边 降噪",
    "局部几何": "pca roughness 线性度 平面度 粗糙度 曲率",
    "外参": "pnp extrinsic 相机 雷达 重投影",
    "内参": "intrinsic 畸变 纠正 鱼眼 棋盘 相机",
    "双目": "stereo 双摄 棋盘 基线 相机 校正",
    "图像转点云": "sgbm depth 视差 深度 立体匹配 三维重建",
    "多帧建图": "mapping map 轨迹 彩色 闭环 融合 拼接",
    "时间匹配": "sync 时差 容差 偏移 对时 同步",
    "采集包": "bag mcap ros 相机 奥比 森云 orbbec sensing",
    "渐进形态": "pmf 地面 坡地 提取",
    "坐标系": "transform 平移 旋转 矩阵 坐标变换",
    "精确设置": "数值 相机 camera 角度",
    "标准视图": "正交 六面",
    "全局配准": "对齐 粗配准",
    "专注": "全屏 隐藏侧栏 f11",
    "导出点云视图": "截图 图片 快照 snapshot 截屏",
    "工作区": "项目 pls project",
    "处理链": "批量 pipeline",
}


def _normalize(text):
    return re.sub(r"[\s·、/（）()…→+_-]+", "", text.casefold())


@dataclass
class Tool:
    title: str
    category: str
    icon: str
    run: object
    reason: str = ""

    def score(self, terms):
        name = _normalize(self.title)
        path = _normalize(self.category)
        aliases = "".join(_normalize(v) for k, v in _ALIASES.items() if k in name+path)
        score = 0
        for term in terms:
            if name == term:
                score += 12
            elif name.startswith(term):
                score += 8
            elif term in name:
                score += 6
            elif term in aliases:
                score += 4
            elif term in path:
                score += 2
            else:
                chars = iter(name)
                if not all(c in chars for c in term):
                    return None
                score += 1
        return score


def tools_for(window):
    recording = window.content_stack.currentWidget() is window.recording_browser
    browser = window.recording_browser if recording else None
    viewing = bool(window._active_views())
    cloud = not recording and window.scene_panel.current_entity() is not None
    scan = active_entry(browser, "pointcloud")
    need_cloud = "先选中场景点云"
    skip = {"清空当前工作区", "退出", "清除测量", "脚本控制台…", "操作指南…"}

    def reason(group, title, action):
        if action is window.act_sync and not (recording and browser.sync_diagnostics.isEnabled()):
            return "先启用同步查看"
        if not action.isEnabled():
            return "当前不可用"
        if group == "处理" and not cloud:
            if title.startswith("坐标系") and scan:
                return ""
            return need_cloud
        if title.startswith("多帧建图") and not (scan or len(window.entities) >= 2):
            return "需点云序列"
        if title.startswith("沿线高程") and not cloud:
            return need_cloud
        if title.startswith("高程") and not window.entities:
            return "需场景点云"
        if title.startswith("导出当前点云") and not cloud:
            return need_cloud
        if not viewing and title.startswith(("精确设置", "重置视角", "双窗格", "显示地面", "导出点云视图")):
            return "先打开点云"
        return ""

    def visit(menu, group, path, glyph):
        for action in menu.actions():
            title = action.text().replace("&", "").strip()
            if not title or title in skip or action.isSeparator() or not action.isVisible():
                continue
            sub = window.tool_submenus.get(action)
            if sub is not None:
                if sub not in (window._recent_menu, window._plugin_menu, window.mesh_menu):
                    yield from visit(sub, group, title, glyph)
                continue
            disabled = reason(group, title, action)
            if not viewing and path in ("标准视图", "色彩映射"):
                disabled = "先打开点云"
            yield Tool(title.removesuffix("…"), path, glyph, action.trigger, disabled)

    for btn, icon in ((window.btn_analysis, "layers"), (window.btn_process, "sliders"),
                      (window.btn_view, "eye"), (window.btn_open, "folder-plus"),
                      (window.btn_project, "folder")):
        yield from visit(btn.menu(), btn.text(), btn.text(), icon)
    for i, (title, icon, *_rest) in enumerate(GUIDES):
        yield Tool(title, "功能指南", icon, lambda index=i: window._show_guide(index))


class ToolFinder(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("查找工具")
        fit_dialog(self, 610, 480)
        self.setObjectName("toolFinder")
        self.tools = list(tools_for(window))
        self.recent = window.recent_tools
        self.colors = get_theme(window.theme)
        self.choice = None
        self.icons = {key: make_icon(key, self.colors["link"], 19) for key in {t.icon for t in self.tools}}
        root = QVBoxLayout(self)
        root.setContentsMargins(14, 14, 14, 12)
        root.setSpacing(10)
        self.search = QLineEdit()
        self.search.setObjectName("toolSearch")
        self.search.setPlaceholderText("搜索工具或指南，可输入「曲率」、ICP、DEM…")
        self.search.setClearButtonEnabled(True)
        self.search.setMinimumHeight(38)
        self.search.addAction(make_icon("search", self.colors["text3"]), QLineEdit.LeadingPosition)
        self.search.installEventFilter(self)
        root.addWidget(self.search)
        self.items = QTreeWidget()
        self.items.setObjectName("toolItems")
        self.items.setRootIsDecorated(False)
        self.items.setHeaderHidden(True)
        self.items.setColumnCount(2)
        self.items.setUniformRowHeights(True)
        self.items.setIconSize(QSize(19, 19))
        self.items.setFocusPolicy(Qt.NoFocus)
        self.items.header().setStretchLastSection(False)
        self.items.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.items.setColumnWidth(1, 166)
        self.items.itemClicked.connect(self._choose)
        root.addWidget(self.items, 1)
        self.status = label("")
        root.addWidget(self.status)
        self.search.textChanged.connect(self._filter)
        self._filter("")
        self.search.setFocus()

    def _filter(self, text):
        self.items.clear()
        terms = [_normalize(t) for t in text.split() if _normalize(t)]
        candidates = []
        for i, tool in enumerate(self.tools):
            score = tool.score(terms)
            if score is None:
                continue
            recent = self.recent.index(tool.title) if tool.title in self.recent else 10
            candidates.append((bool(tool.reason), -score, tool.category == "功能指南", recent, i))
        for disabled, _, _, recent, i in sorted(candidates):
            tool = self.tools[i]
            category = tool.reason or ("最近使用" if not terms and recent < 10 else tool.category)
            item = QTreeWidgetItem([tool.title, category])
            item.setData(0, Qt.UserRole, i)
            item.setIcon(0, self.icons[tool.icon])
            item.setSizeHint(0, QSize(0, 38))
            item.setTextAlignment(1, Qt.AlignVCenter | Qt.AlignRight)
            item.setForeground(1, QColor(self.colors["text3"]))
            item.setDisabled(disabled)
            self.items.addTopLevelItem(item)
        self.available = sum(not candidate[0] for candidate in candidates)
        if self.available:
            self.items.setCurrentItem(self.items.topLevelItem(0))
            self.status.setText(f"{self.available} 个可用入口     ↑ ↓ 选择    Enter 打开    Esc 关闭")
        else:
            self.status.setText("请先准备对应数据。" if candidates else "未找到匹配项。试试「建图」或「滤波」。")

    def _choose(self, item):
        if item is not None and not item.isDisabled():
            self.choice = self.tools[item.data(0, Qt.UserRole)]
            self.accept()

    def eventFilter(self, watched, event):
        if watched is self.search and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Up, Qt.Key_Down) and self.available:
                current = self.items.indexOfTopLevelItem(self.items.currentItem())
                step = 1 if key == Qt.Key_Down else -1
                self.items.setCurrentItem(self.items.topLevelItem((current+step) % self.available))
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._choose(self.items.currentItem())
                return True
        return super().eventFilter(watched, event)
