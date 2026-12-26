"""点云坐标系与矩阵编辑。"""

from __future__ import annotations

import numpy as np
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QDoubleSpinBox, QGridLayout, QLabel, QPushButton,
    QComboBox, QSizePolicy, QStackedWidget, QVBoxLayout, QWidget,
)


from core.calibration import extrinsics_from_pose, pose_from_extrinsics


class TransformDialog(QDialog):
    """编辑 4×4 刚体变换：3×3 旋转 + 平移，实时显示组合结果。"""

    def __init__(self, parent=None, matrix=None, title="变换矩阵"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(530)
        self._active = 0
        self._original = np.eye(4)
        self._angles = [0., 0., 0.]

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 18, 20, 16)
        root.setSpacing(12)
        self.direction = QComboBox()
        self.direction.addItem("移动点云   ·   p′ = R p + t")
        self.direction.addItem("重设坐标系   ·   p′ = R⁻¹ (p − t)")
        root.addWidget(self.direction)
        hint = QLabel("移动点云时输入位移。重设坐标系时输入新原点在原坐标系中的位置和朝向。结果将加入场景。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self.mode = QComboBox()
        self.mode.addItems(["位置与旋转角", "变换矩阵"])
        self.mode.setAccessibleName("坐标编辑方式")
        root.addWidget(self.mode)
        self.pages = QStackedWidget()
        root.addWidget(self.pages)
        pose_page = QWidget()
        pose_layout = QGridLayout(pose_page)
        pose_layout.setContentsMargins(0, 0, 0, 0)
        self.pose = []
        for i, name in enumerate(("X", "Y", "Z", "绕 X 轴", "绕 Y 轴", "绕 Z 轴")):
            r, c = divmod(i, 3)
            spin = QDoubleSpinBox()
            spin.setRange(-1e9, 1e9)
            spin.setDecimals(6)
            spin.setSingleStep(.01 if i < 3 else 1)
            spin.setSuffix(" m" if i < 3 else " °")
            spin.setAccessibleName(name)
            pose_layout.addWidget(QLabel(name), r*2, c)
            pose_layout.addWidget(spin, r*2+1, c)
            self.pose.append(spin)
        pose_layout.addWidget(QLabel("按右手系依次绕固定 X、Y、Z 轴旋转。"), 4, 0, 1, 3)
        self.pages.addWidget(pose_page)
        grid = QWidget()
        lay = QGridLayout(grid)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setHorizontalSpacing(6)
        lay.setVerticalSpacing(6)
        self._spins = [[None] * 4 for _ in range(3)]
        for row in range(3):
            for col in range(4):
                spin = QDoubleSpinBox()
                spin.setDecimals(9)
                spin.setRange(-1e9, 1e9)
                spin.setAccessibleName(f"矩阵第 {row+1} 行第 {col+1} 列")
                spin.setSingleStep(0.01)
                spin.setMinimumWidth(92)
                spin.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
                lay.addWidget(spin, row, col)
                self._spins[row][col] = spin
        lay.addWidget(QLabel("最后一行固定为  0   0   0   1"), 3, 0, 1, 4)
        self.pages.addWidget(grid)
        self.error = QLabel()
        self.error.setObjectName("warning")
        root.addWidget(self.error)

        buttons = QWidget()
        row = QGridLayout(buttons)
        row.setContentsMargins(0, 0, 0, 0)
        self.btn_identity = QPushButton("单位矩阵")
        self.btn_identity.setAutoDefault(False)
        self.btn_identity.clicked.connect(self.reset_identity)
        self.btn_swap = QPushButton("反转旋转方向")
        self.btn_swap.setAutoDefault(False)
        self.btn_swap.clicked.connect(self.invert_rotation)
        row.addWidget(self.btn_identity, 0, 0)
        row.addWidget(self.btn_swap, 0, 1)
        root.addWidget(buttons)

        box = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        box.button(QDialogButtonBox.Ok).setText("应用")
        box.button(QDialogButtonBox.Ok).setObjectName("primary")
        box.button(QDialogButtonBox.Cancel).setText("取消")
        box.accepted.connect(self.accept)
        box.rejected.connect(self.reject)
        root.addWidget(box)

        self.mode.currentIndexChanged.connect(self._switch)
        self.set_matrix(np.eye(4) if matrix is None else matrix)

    def _switch(self, target):
        m = self._draft()
        if target == 0:
            try:
                pose_from_extrinsics(m)
            except ValueError:
                self.mode.blockSignals(True)
                self.mode.setCurrentIndex(1)
                self.mode.blockSignals(False)
                self.error.setText("当前矩阵含缩放或剪切，请继续使用矩阵编辑。")
                return
        self._active = target
        self.pages.setCurrentIndex(target)
        self.set_matrix(m)

    def set_matrix(self, matrix):
        m = np.asarray(matrix, dtype=np.float64)
        if m.shape != (4, 4):
            raise ValueError("需要 4×4 矩阵")
        self.error.clear()
        if self._active == 0:
            try:
                translation, angles = pose_from_extrinsics(m)
            except ValueError:
                self.mode.setCurrentIndex(1)
            else:
                for spin, value in zip(self.pose, (*translation, *angles)):
                    spin.setValue(float(value))
                self._original = m.copy()
                self._angles = [s.value() for s in self.pose[3:]]
        for row in range(3):
            for col in range(4):
                self._spins[row][col].setValue(float(m[row, col]))

    def matrix(self) -> np.ndarray:
        m = self._draft()
        return np.linalg.inv(m) if self.direction.currentIndex() else m

    def _draft(self):
        if self._active == 0:
            values = [spin.value() for spin in self.pose]
            if values[3:] != self._angles:
                return extrinsics_from_pose(values[:3], values[3:])
            m = self._original.copy()
            m[:3, 3] = values[:3]
            return m
        m = np.eye(4, dtype=np.float64)
        for row in range(3):
            for col in range(4):
                m[row, col] = self._spins[row][col].value()
        return m

    def accept(self):
        if np.linalg.matrix_rank(self._draft()[:3, :3]) != 3:
            self.error.setText("矩阵不可逆，请检查前三列。")
            return
        super().accept()

    def reset_identity(self):
        self.set_matrix(np.eye(4))

    def invert_rotation(self):
        """把旋转部分转置（正交矩阵的逆），平移保持不变。"""
        m = self._draft()
        m[:3, :3] = m[:3, :3].T
        self.set_matrix(m)
