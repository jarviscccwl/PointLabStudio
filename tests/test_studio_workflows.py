"""Desktop workflows with local, generated recordings and camera images."""

import csv
import json
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import cv2
import numpy as np
import pytest
from PIL import Image
from PySide6.QtCore import QPoint, Qt, QTimer
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QFileDialog, QPushButton

from core.calibration import load_calibration, project_points
from core.io.native_io import read_ply
from core.model.entities import CloudEntity, ScalarField
from test_camera_sources import sdk_bag, sensing
from test_recording_ui import dispose_widget, wait_for
from ui.main_window import MainWindow
from ui.widgets.calibration_solver import CalibrationSolver, CorrespondenceDialog
from ui.widgets.mapping_dialog import MappingDialog
from ui.widgets.recording_export import ExportOptions
from ui.widgets.transform_dialog import TransformDialog
from ui.widgets.welcome import GuideDialog, GUIDES


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


def idle(window):
    wait_for(QApplication.instance(), lambda: not (
        window._recording_threads() or window._recording_importing or window._recording_queue
        or window.recording_browser._pending is not None
    ), timeout=30)


@pytest.fixture
def window(app, tmp_path, monkeypatch):
    monkeypatch.setenv("POINTLAB_HOME", str(tmp_path / "settings"))
    window = MainWindow()
    window.setAttribute(Qt.WA_DontShowOnScreen)
    yield window
    idle(window)
    window._project_baseline = window._project_signature()
    dispose_widget(window)


def solve(dialog, app):
    dialog.run_button.click()
    wait_for(app, lambda: dialog.job is None, timeout=30)
    assert dialog.solution is not None, dialog.status.text()
    assert dialog.save_button.isEnabled()
    return dialog.solution


def test_welcome_guides_and_toolbar(window, app):
    window.show()
    for width in (800, 1440, 940):
        window.resize(width, 680)
        app.processEvents()
        assert window.header.secondary.isHidden()
        assert window.view_tools.isHidden()
    guide = GuideDialog(window, 0)
    for topic in GUIDES:
        assert guide.heading.text() == topic.title
        for step, button in zip(topic.steps, guide.steps, strict=True):
            assert button.isChecked() and step.text in button.text()
            assert guide.picture.step == step
            image = guide.picture.picture
            assert not image.isNull()
            x, y, width, height = step.focus
            assert 0 <= x < x + width <= image.width() / 2
            assert 0 <= y < y + height <= image.height() / 2
            guide.next.click()
    assert guide.heading.text() == "快捷键与鼠标" and not guide.action()
    guide.search.setText("ctrl+o")
    visible = [guide.keys.topLevelItem(i).text(0) for i in range(guide.keys.topLevelItemCount())
               if not guide.keys.topLevelItem(i).isHidden()]
    assert visible == ["打开文件"]
    guide.next.click()
    assert guide.heading.text() == "点云显示"
    dispose_widget(guide)
    window._add_entity(CloudEntity("scene", xyz=np.eye(3, dtype="f4")))
    app.processEvents()
    assert not window.view_tools.isHidden()
    assert not window.header.secondary.isHidden()
    window.resize(1680, 850)
    app.processEvents()
    assert window.header.secondary.isHidden()


def test_guides_find_the_exact_step_and_allow_working_alongside(window, app, monkeypatch):
    window.show()
    monkeypatch.setattr(GuideDialog, "show", lambda self: (
        self.setAttribute(Qt.WA_DontShowOnScreen), self.setVisible(True)))
    window._show_guide()
    guide = window._guide
    assert guide.isVisible() and not guide.isModal()
    guide.topic_filter.setText("网格")
    assert guide.steps[1].isChecked() and guide.picture.step.image == "view"
    guide.steps[2].click()
    assert guide.picture.step.image == "cloud-settings"
    guide.topic_filter.setText("没有这种操作")
    assert guide.empty.isVisible() and not guide.page.isVisible()
    guide.topic_filter.setText("土方")
    assert guide.page.isVisible() and guide.heading.text() == "高程与土方"
    assert guide.action() == "demo"
    for term in ("网格", "平面网格", "点云大小"):
        guide.topic_filter.setText(term)
        assert guide.picture.step.image == ("view" if "网格" in term else "size")
    window._show_shortcuts()
    assert window._guide is guide and guide.keys.isVisible()
    guide.topic_filter.setText("处理链")
    guide.go.click()
    app.processEvents()
    assert window._guide is None and len(window.entities) == 2
    assert all(entity.point_size == .5 for entity in window.entities)


def test_subpixel_point_defaults_and_opt_in_grid(window, app):
    window.show()
    assert window.sld_size.value() == 1 and window.lbl_size.text() == "0.5"
    assert not window.act_grid.isChecked() and not window.viewport._grid_visible
    assert window.viewport._grid_obj is None
    window._show_demo()
    app.processEvents()
    current = window.scene_panel.current_entity()
    assert current.point_size == .5
    material = window.viewport._render_cache[id(current)][1].material
    assert material.size == .5 and window.viewport._grid_obj is None
    window.act_compare.setChecked(True)
    secondary = window.frame_browser.secondary
    assert not secondary._grid_visible
    window.act_grid.setChecked(True)
    for view in (window.viewport, secondary):
        assert view._grid_visible and view._grid_obj.visible
    window.act_grid.setChecked(False)
    assert all(not view._grid_obj.visible for view in (window.viewport, secondary))
    window.sld_size.setValue(3)
    assert current.point_size == material.size == 1.5
    secondary.key_point_size.emit(.5)
    assert current.point_size == material.size == 2
    window._adjust_point_size(-2)
    assert current.point_size == material.size == .5


def test_old_workspaces_keep_custom_sizes_and_default_missing_ones(window, tmp_path):
    entity = CloudEntity("实测", xyz=np.eye(3, dtype="f4"), point_size=3.5)
    window._add_entity(entity)
    path = tmp_path / "显示.pls"
    assert window.save_project(str(path))
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["derived"][0]["point_size"] == 3.5
    data["derived"].append({k: v for k, v in data["derived"][0].items() if k != "point_size"})
    path.write_text(json.dumps(data), encoding="utf-8")
    assert window._clear_project_scene()
    assert window.open_project(str(path))
    assert [e.point_size for e in window.entities] == [3.5, .5]


def test_scene_export_runs_in_background_and_keeps_clipped_fields(window, app, tmp_path, monkeypatch):
    from core.io.native_io import read_pcd

    cloud = CloudEntity("地形", xyz=np.array([[-2., 0., 0.], [0., 1., 0.], [1., 0., 2.]], "f4"),
                        fields={"ring": ScalarField("ring", np.array([8, 9, 10], "u2"))})
    window._add_entity(cloud)
    window.viewport._clip_box = (np.zeros(3), np.array([1., 1., 2.]))
    path = tmp_path / "裁剪"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), "PCD 点云 (*.pcd)"))
    window._export_current_dialog(clipped=True)
    assert window._filter_thread is not None
    assert not window.btn_cancel_task.isHidden()
    wait_for(app, lambda: window._filter_thread is None)
    assert window.btn_cancel_task.isHidden()
    result = read_pcd(path.with_suffix(".pcd"))
    np.testing.assert_array_equal(result.xyz, cloud.xyz[1:])
    np.testing.assert_array_equal(result.field("ring"), [9, 10])
    assert window.entities == [cloud] and cloud.point_count == 3


def test_scene_export_cancel_preserves_file_and_session(window, app, tmp_path, monkeypatch):
    import threading
    from core.io import native_io
    from core.cancellation import check_cancel

    window._add_entity(CloudEntity("cloud", xyz=np.eye(3, dtype="f4")))
    path = tmp_path / "之前.ply"
    path.write_bytes(b"original")
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), "PLY 点云 (*.ply)"))
    started, release = threading.Event(), threading.Event()

    def wait_for_cancel(entity, temporary, *, progress, cancel):
        with open(temporary, "wb") as f:
            f.write(b"partial")
        started.set()
        release.wait(5)
        check_cancel(cancel)

    monkeypatch.setattr(native_io, "write_ply", wait_for_cancel)
    window._export_current_dialog()
    try:
        wait_for(app, started.is_set)
        assert path.read_bytes() == b"original"
        window.btn_cancel_task.click()
    finally:
        release.set()
        wait_for(app, lambda: window._filter_thread is None)
    assert path.read_bytes() == b"original"
    assert not list(tmp_path.glob(".pointlab-*"))
    assert "已取消" in window.status_mode.text()


def test_decline_sample_and_appended_suffix_overwrite(window, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    cloud = CloudEntity("样本", xyz=np.eye(3, dtype="f4"), loaded=.25)
    window._add_entity(cloud)
    path = tmp_path / "原件.ply"
    path.write_bytes(b"original")
    prompts = []

    def decline(parent, title, *args):
        prompts.append(title)
        return QMessageBox.Cancel

    monkeypatch.setattr(QMessageBox, "question", decline)
    monkeypatch.setattr(QFileDialog, "getSaveFileName",
                        lambda *a: (str(path.with_suffix("")), "PLY 点云 (*.ply)"))
    window._export_current_dialog()
    cloud.loaded = 1.
    window._export_current_dialog()
    assert prompts == ["仅导出已加载的点", "确认覆盖"]
    assert path.read_bytes() == b"original" and window._filter_thread is None


def test_transform_new_axes_and_matrix_round_trip(app):
    dialog = TransformDialog()
    dialog.pose[0].setValue(2)
    dialog.pose[-1].setValue(90)
    point = np.array([1., 0, 0, 1])
    moved = dialog.matrix() @ point
    np.testing.assert_allclose(moved, [2, 1, 0, 1])
    dialog.direction.setCurrentIndex(1)
    dialog.mode.setCurrentIndex(1)
    np.testing.assert_allclose(dialog.matrix() @ moved, point, atol=1e-6)
    dialog.set_matrix(np.diag([1., 2., 3., 1.]))
    dialog.mode.setCurrentIndex(0)
    assert dialog.mode.currentIndex() == 1 and dialog.error.text()
    dialog.set_matrix(np.diag([1., 2., 0., 1.]))
    dialog.accept()
    assert not dialog.result() and dialog.error.text()
    dispose_widget(dialog)


def test_orthographic_faces_and_restore(window, app, tmp_path, monkeypatch):
    window.show()
    points = np.array([[x, y, z] for x in (-2, 9) for y in (-1, 1) for z in (0, 3)], dtype="f4")
    window._add_entity(CloudEntity("box", xyz=points))
    app.processEvents()
    view = window.viewport
    for key, axis in (("front", [0,-1,0]), ("back", [0,1,0]), ("left", [-1,0,0]),
                      ("right", [1,0,0]), ("top", [0,0,1]), ("bottom", [0,0,-1])):
        view.view_strip.buttons[key].click()
        view._step_view(view._view_motion[0]+.3)
        assert view._view_motion is None and view.camera.fov == 0
        assert view.view_strip.buttons[key].isChecked()
        pos = (np.array(view.camera.local.position)-view._pivot) / view._distance
        np.testing.assert_allclose(pos, axis, atol=1e-7)
        np.testing.assert_allclose(view.camera.world.matrix[:3, 2], axis, atol=1e-7)
        x, y, _, valid = view._project_points(points)
        assert valid.all()
        assert np.all((x > 0) & (x < view.width()) & (y > 0) & (y < view.height()))
    view.set_orbit_pose([5, 6, 7], 45, 30, 17, True)
    state = view.camera_state()
    assert not view.metric_scale.isHidden()
    path = tmp_path / "正交视图.png"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    window._export_view()
    with Image.open(path) as png:
        assert png.size == tuple(view.get_physical_size())
    assert view.camera_state() == state
    view.reset_view()
    assert view.camera.fov == 50 and view.metric_scale.isHidden()
    assert view.set_camera_state(state)
    np.testing.assert_allclose(view._pivot, [5, 6, 7])
    assert np.isclose(view.camera.height, 17)
    np.testing.assert_allclose(np.rad2deg([view._yaw, view._pitch]), [45, 30])


def test_freehand_selection_keeps_fields_and_source(window, app):
    window.show()
    points = np.array([[x, y, 0] for y in (-1, 0, 1) for x in (-1, 0, 1)], dtype="f4")
    field = ScalarField("intensity", np.arange(9))
    cloud = CloudEntity("grid", xyz=points.copy(), fields={field.name: field})
    window._add_entity(cloud)
    app.processEvents()
    view = window.viewport
    view.view_strip.buttons["top"].click()
    view._step_view(view._view_motion[0]+.3)

    def draw():
        window.act_lasso.trigger()
        assert view._mode == "lasso" and window.act_lasso.isChecked()
        sx, sy, _, _ = view._project_points(cloud.xyz)
        x, y = round(float(sx[4])), round(float(sy[4]))
        radius = round(float(sx[5] - sx[4]) * .55)
        start = QPoint(x - radius, y)
        QTest.mousePress(view, Qt.LeftButton, pos=start)
        for dx, dy in [(0, -radius), (radius, 0), (0, radius)]:
            QTest.mouseMove(view, QPoint(x + dx, y + dy))
        QTest.mouseRelease(view, Qt.LeftButton, pos=start)
        assert window.act_extract_selection.isEnabled()
        assert window.act_delete_selection.isEnabled()
        np.testing.assert_array_equal(window._selection[0][1], [4])

    draw()
    window.act_extract_selection.trigger()
    assert view._mode is None and not window.act_lasso.isChecked()
    assert not window.act_extract_selection.isEnabled()
    np.testing.assert_array_equal(window.entities[-1].field("intensity"), [4])
    window._undo()
    assert window.entities == [cloud] and cloud.visible and view.entities == [cloud]
    draw()
    window.act_delete_selection.trigger()
    np.testing.assert_array_equal(window.entities[-1].field("intensity"), [0, 1, 2, 3, 5, 6, 7, 8])
    window._undo()
    np.testing.assert_array_equal(cloud.xyz, points)
    np.testing.assert_array_equal(field.data, np.arange(9))
    draw()
    window._escape_tools()
    assert not window._selection and view._sel_highlight is None
    draw()
    window._add_entity(CloudEntity("other", xyz=points.copy()))
    assert not window._selection and not window.act_delete_selection.isEnabled()


def test_camera_recordings_to_fusion_and_map(window, app, tmp_path, monkeypatch):
    bag = sdk_bag(tmp_path, frames=4, width=128, height=90)
    video = sensing(tmp_path / "sensing" / "camera_0", count=4)
    window._open_recording_sources([str(video), str(bag)], prompt=False)
    idle(window)
    browser = window.recording_browser
    assert browser.primary.currentData() == (str(bag), "cloud")
    assert browser.secondary.currentData() == (str(bag), "color")
    assert browser.position.value() == 2
    assert browser.calibration.T_camera_lidar[0, 3] == -.02
    assert browser.left.cloud is not None
    assert browser.point_size == browser.cloud_display.size.value() == browser.left.cloud.point_size == .5
    assert not browser.left.cloud_view._grid_visible
    assert window.sld_size.minimum() == window.sld_size.value() == 1
    browser._change_point_size(-.5)
    assert browser.point_size == .5
    window.sld_size.setValue(4)
    assert browser.point_size == browser.cloud_display.size.value() == 2
    browser.cloud_display.size.setValue(.5)
    assert window.sld_size.value() == 1 and browser.left.cloud.point_size == .5
    from ui.widgets.sync_dialog import SyncDialog

    browser.offset.setValue(3.5)
    timing = SyncDialog(browser)
    report, proposal = solve(timing, app)
    assert report.missing == 1 and proposal.offset_ns == 0
    timing.use_proposal.setChecked(True)
    assert timing.plot.report.median_ms == 0
    timing.setAttribute(Qt.WA_DontShowOnScreen)
    timing.show()
    app.processEvents()
    assert not timing.plot.grab().isNull()
    report_file = tmp_path / "匹配明细.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(report_file), ""))
    timing.save_button.click()
    wait_for(app, lambda: timing.job is None, timeout=10)
    assert len(report_file.read_text().splitlines()) == 5
    dispose_widget(timing)
    browser.offset.setValue(0)
    idle(window)
    camera = browser.calibration
    frames = {f.kind: f.value for f in browser._source_frames}
    cloud, image = frames["pointcloud"], frames["image"]
    solver = CalibrationSolver(window, browser, extrinsic=True)
    assert solver.pick.isEnabled()
    picker = CorrespondenceDialog(solver, cloud, image, window.theme)
    picker.setAttribute(Qt.WA_DontShowOnScreen)
    picker.show()
    app.processEvents()
    picker.cloud.set_standard_view("top")
    x, y, _, valid = picker.cloud._project_points(cloud.xyz)
    n = np.flatnonzero(valid)[len(x)//2]
    QTest.mouseClick(picker.cloud._subwidget, Qt.LeftButton, Qt.ControlModifier,
                     QPoint(round(x[n]), round(y[n])))
    assert picker.point is not None
    QTest.mouseClick(picker.image.viewport(), Qt.LeftButton, Qt.ControlModifier,
                     picker.image.mapFromScene(40.5, 20.5))
    assert len(picker.pairs) == 1
    np.testing.assert_allclose(picker.pairs[0][3:], [40, 20], atol=.6)
    picker._undo()
    assert not picker.pairs
    picker.cloud.stop()
    dispose_widget(picker)
    pixels, indices = project_points(cloud.xyz, camera)
    pairs = np.column_stack([cloud.xyz[indices], pixels])[::177]
    solver.pairs.setPlainText("\n".join(",".join(map(str, line)) for line in pairs))
    solution = solve(solver, app)
    review = solver._review()
    review.setAttribute(Qt.WA_DontShowOnScreen)
    review.show()
    app.processEvents()
    assert review.table.topLevelItemCount() == len(pairs)
    assert review.plot.index == np.argmax(solution.errors)
    assert not review.plot.grab().isNull()
    dispose_widget(review)
    assert solution.rms < .01
    np.testing.assert_allclose(solution.camera.T_camera_lidar, camera.T_camera_lidar, atol=.0001)
    output = tmp_path / "外参.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    solver.save_button.click()
    saved = load_calibration(output)
    browser._apply_calibration(saved, "test")
    browser.overlay.setChecked(True)
    browser.undistort.setChecked(True)
    idle(window)
    assert "投影预览" in browser.status.text()
    browser.calibration_panel.colorize.setChecked(True)
    idle(window)
    browser.exporter.start(tmp_path / "组合.png", ExportOptions(1, 2, format="png_ply", layout="image"),
                           show_progress=False)
    wait_for(app, lambda: not browser.exporter.busy, timeout=30)
    idle(window)
    assert browser.exporter.last_error == ""
    assert browser.position.value() == 2
    for index in (2, 3):
        name = f"组合_{index:06d}"
        with Image.open(tmp_path / f"{name}.png") as frame:
            assert frame.size == (128, 90)
        exported = read_ply(str(tmp_path / f"{name}.ply"))
        assert len(exported.xyz) == len(cloud.xyz)
        assert exported.field("rgb").shape == exported.xyz.shape
        assert exported.field("image_color_valid").sum() > len(exported.xyz) * .5
    browser.calibration_panel.colorize.setChecked(False)
    idle(window)
    solver.threshold.setValue(1)
    assert solver.solution is None and not solver.apply_button.isEnabled()
    dispose_widget(solver)
    browser.position.setValue(1)
    idle(window)
    assert "无所选时间" in browser.time_label.text()
    browser.slider.setSelectionEnabled(True)
    browser.slider.setSelection(0, 3)
    intrinsic = CalibrationSolver(window, browser)
    assert [ref.index for ref in intrinsic.refs] == [1, 2, 3]
    assert intrinsic.keep_pose.isChecked()
    intrinsic.mode.setCurrentIndex(0)
    assert not intrinsic.keep_pose.isChecked()
    dispose_widget(intrinsic)
    browser.offset.setValue(2000)
    intrinsic = CalibrationSolver(window, browser)
    assert intrinsic.refs == [] and intrinsic.mode.currentData() == "files"
    dispose_widget(intrinsic)
    browser.offset.setValue(0)
    browser.slider.setSelection(0, 2)
    idle(window)
    mapping = MappingDialog(window, browser)
    mapping.voxel.setValue(.025)
    mapping.distance.setValue(.1)
    assert mapping.color.model().item(2).isEnabled()
    mapping.color.setCurrentIndex(2)
    mapping.loop.setChecked(True)
    mapping.run_button.click()
    mapping.dismiss.click()
    wait_for(app, lambda: mapping.job is None, timeout=30)
    assert mapping.solution is None and not mapping.save_button.isEnabled()
    assert mapping.status.text() == "已取消计算"
    result = solve(mapping, app)
    assert len(result.poses) == 3 and np.max(result.rmse) < .02
    assert result.loop and result.color_counts.max() <= 2
    assert (result.color_counts > 0).mean() > .5
    preview = mapping._review()
    preview.setAttribute(Qt.WA_DontShowOnScreen)
    preview.show()
    preview.position.setValue(2)
    preview.colors.setCurrentIndex(2)
    assert preview.view.entities[0].color_mode == "field"
    app.processEvents()
    assert "第 3 帧" in preview.info.text()
    assert not preview.view._render_failures
    np.testing.assert_array_equal(preview.view.entities[-1].xyz[0], [0, 0, 0])
    dispose_widget(preview)
    output = tmp_path / "轨迹.csv"
    mapping.save_button.click()
    with output.open(encoding="utf-8", newline="") as stream:
        rows = list(csv.DictReader(stream))
    assert rows[0]["record_time_ns"] == ""
    assert rows[-1]["frame"] == "3" and rows[-1]["T_map_frame_33"] == "1.0"
    cloud = mapping.cloud()
    window._add_recording_cloud(cloud)
    assert cloud in window.entities and cloud.field("observations").max() > 1
    assert cloud.color_mode == "rgb" and cloud.field("color_observations").max() > 0
    dispose_widget(mapping)
    browser.position.setValue(2)
    browser.secondary.setCurrentIndex(next(i for i in range(browser.secondary.count())
                                           if browser.secondary.itemData(i) == (str(video), "video")))
    idle(window)
    assert browser.calibration is None
    assert browser._source_frames[1].value.shape[:2] == (2, 4)

    original = browser.current_frames[0].value.xyz.copy()
    def accept_transform():
        dialog = window.findChild(TransformDialog)
        dialog.pose[0].setValue(50.)
        dialog.accept()

    window._show_recording_browser()
    QTimer.singleShot(0, accept_transform)
    window._open_transform_dialog()
    wait_for(app, lambda: window._filter_thread is None)
    moved = window.entities[-1]
    np.testing.assert_allclose(moved.xyz[:, 0], original[:, 0] + 50.)
    np.testing.assert_array_equal(browser.current_frames[0].value.xyz, original)
    assert window.viewport._pivot[0] > 49.
    window._undo()
    assert moved not in window.entities


def test_terrain_from_clouds_to_ascii_and_scene(window, app, tmp_path, monkeypatch):
    from ui.widgets.terrain_dialog import TerrainDialog

    old = np.array([[.25, .25, 0], [-.25, .25, 0], [-.25, -.25, 0], [.25, -.25, 0]], np.float32)
    new = old.copy()
    new[:, 2] = [2, -1, 1, 0]
    for name, xyz in (("上期", old), ("本期", new)):
        window._add_entity(CloudEntity(name, xyz=xyz))
    dialog = TerrainDialog(window)
    dialog.current.setCurrentIndex(1)
    dialog.baseline.setCurrentIndex(1)
    result = solve(dialog, app)
    assert result.fill == .75 and result.cut == .25
    preview = dialog._review()
    preview.setAttribute(Qt.WA_DontShowOnScreen)
    preview.show()
    app.processEvents()
    preview.layer.setCurrentIndex(1)
    assert not preview.plot.image.isNull()
    assert preview.plot.image.pixelColor(1, 0) != preview.plot.image.pixelColor(1, 1)
    dispose_widget(preview)
    output = tmp_path / "高差.asc"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(output), ""))
    dialog.save_button.click()
    wait_for(app, lambda: dialog.job is None, timeout=10)
    assert output.read_text().endswith("-1 2\n1 0\n")
    assert dialog.apply_button.isEnabled() and dialog.solution is result
    entity = dialog.cloud()
    np.testing.assert_array_equal(entity.field("delta_z"), [1, 0, -1, 2])
    window._add_recording_cloud(entity)
    assert entity in window.entities and entity.field("rgb").shape == (4, 3)
    dialog.threshold.setValue(.5)
    assert dialog.solution is None
    dispose_widget(dialog)


def board_photos(tmp_path, offset=0.):
    rng = np.random.default_rng(762)
    matrix = np.array([[595., 0, 320], [0, 600., 240], [0, 0, 1]])
    board = np.repeat(np.repeat(np.indices((7, 10)).sum(0) % 2, 60, axis=0), 60, axis=1).astype("u1") * 255
    plane = np.array([[-5., -3.5, 0], [5., -3.5, 0], [5., 3.5, 0], [-5., 3.5, 0]])*.025
    corners = np.array([[0,0], [599,0], [599,419], [0,419]], "f4")
    paths = []
    for i in range(9):
        rotation = rng.uniform(-.45, .45, 3)
        translation = rng.uniform([-.035, -.03, .49], [.035, .03, .65])
        translation[0] += offset
        pixels = cv2.projectPoints(plane, rotation, translation, matrix, None)[0]
        h = cv2.getPerspectiveTransform(corners, pixels.astype("f4").reshape(-1, 2))
        image = cv2.warpPerspective(board, h, (640, 480), borderValue=210)
        path = tmp_path / f"棋盘-{i}.png"
        Image.fromarray(image).save(path)
        paths.append(str(path))
    return paths, matrix


def test_intrinsic_board_photos_to_file(window, app, tmp_path, monkeypatch):
    paths, matrix = board_photos(tmp_path)
    solver = CalibrationSolver(window)
    solver.run_button.click()
    assert "至少" in solver.status.text()
    monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: (paths, ""))
    solver._choose()
    solution = solve(solver, app)
    assert solution.rms < .5 and len(solution.used) >= 7
    np.testing.assert_allclose(solution.camera.K, matrix, atol=16)
    review = solver._review()
    review.setAttribute(Qt.WA_DontShowOnScreen)
    review.show()
    app.processEvents()
    assert review.plot.boards and not review.plot.grab().isNull()
    first = review.table.topLevelItem(0)
    excluded = solution.used[first.data(0, Qt.UserRole)]
    first.setCheckState(0, Qt.Unchecked)
    assert review.refit.isEnabled()
    review.refit.click()
    solver._refit(review.keep)
    wait_for(app, lambda: solver.job is None, timeout=10)
    assert excluded not in solver.solution.used
    assert len(solver.solution.used) == len(solution.used)-1
    assert solver.detected is solution
    dispose_widget(review)
    adjusted = solver._review()
    assert not adjusted.restore.isHidden()
    adjusted.restore.click()
    assert adjusted.keep == "all"
    solver._done(solver.detected)
    dispose_widget(adjusted)
    output = tmp_path / "内参.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    solver.save_button.click()
    np.testing.assert_allclose(load_calibration(output).K, solution.camera.K)
    dispose_widget(solver)


def test_tool_search_demo_and_focus_roundtrip(window, app):
    from ui.widgets.tool_finder import ToolFinder

    window.resize(1290, 750)
    window.show()
    app.processEvents()
    for width in (1290, 820):
        window.resize(width, 615)
        app.processEvents()
        home = window.welcome
        assert set(home.findChildren(QPushButton)) == {home.open_file, home.open_folder}
        for button in (home.open_file, home.open_folder):
            assert button.isVisible() and home.rect().contains(button.geometry())
        assert not home.open_file.geometry().intersects(home.open_folder.geometry())
    dialog = ToolFinder(window)
    dialog.search.setText("DEM")
    assert not dialog.items.topLevelItem(0).isDisabled()
    assert any(dialog.items.topLevelItem(i).isDisabled() for i in range(dialog.items.topLevelItemCount()))
    dialog.search.setText("体验")
    QTest.keyClick(dialog.search, Qt.Key_Return)
    assert dialog.choice.title == "体验两期地形"
    dialog.choice.run()
    dispose_widget(dialog)
    app.processEvents()
    assert [e.visible for e in window.entities] == [False, True]
    assert not window._has_unsaved_project()
    assert window.demo_analysis.isVisible()
    dialog = ToolFinder(window)
    for text, title in (("dem", "高程与土方分析"), ("曲率", "局部几何特征"), ("pnp", "外参标定"),
                        ("pmf", "渐进形态滤波"), ("ICP", "ICP")):
        dialog.search.setText(text)
        assert title in dialog.items.currentItem().text(0)
    original = dialog.items.currentItem()
    QTest.keyClick(dialog.search, Qt.Key_Down)
    assert original != dialog.items.currentItem()
    dialog.search.setText("这个功能不存在")
    assert dialog.available == 0
    dispose_widget(dialog)
    window.resize(1350, 740)
    app.processEvents()
    overview = window.overview_scroll.isVisible()
    window.act_focus.trigger()
    app.processEvents()
    assert not window.scene_panel.isVisible() and not window.overview_scroll.isVisible()
    window._escape_tools()
    app.processEvents()
    assert window.scene_panel.isVisible() and window.overview_scroll.isVisible() == overview
    window._undo()
    assert not window.entities
    window._redo()
    assert len(window.entities) == 2 and not window._has_unsaved_project()


def test_profile_follows_measurements_and_exports_stations(window, app, tmp_path, monkeypatch):
    from ui.widgets.profile_dialog import ProfileDialog

    window._show_demo()
    window.viewport._measure_pts = [np.array(p) for p in [(-30, 4, 1), (0, 0, 1), (13, -11, 2)]]
    section = ProfileDialog(window)
    assert section.presets.currentText() == "当前测量折线"
    result = solve(section, app)
    assert len(result.indices) > 1200
    assert result.length > 45 and result.count.min() > 0
    preview = section._review()
    preview.setAttribute(Qt.WA_DontShowOnScreen)
    preview.show()
    app.processEvents()
    assert not preview.plot.grab().isNull()
    dispose_widget(preview)
    path = tmp_path / "剖面.csv"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *a: (str(path), ""))
    section.save_button.click()
    wait_for(app, lambda: section.job is None, timeout=10)
    assert len(path.read_text().splitlines()) == len(result.count)+1
    cloud = section.cloud()
    assert cloud.field("rgb").shape == cloud.xyz.shape
    np.testing.assert_equal(cloud.field("station_m"), result.station)
    assert np.abs(cloud.field("offset_m")).max() <= .5
    assert window.entities[-1].field("station_m") is None
    window._add_recording_cloud(cloud)
    assert window._has_unsaved_project()
    dispose_widget(section)


def test_stereo_board_pairs_to_review_depth_and_cloud(window, app, tmp_path, monkeypatch):
    from ui.widgets.stereo_dialog import StereoCalibration, StereoReconstruction
    from ui.widgets.tool_finder import ToolFinder

    finder = ToolFinder(window)
    finder.search.setText("sgbm")
    assert "双目图像转点云" in finder.items.currentItem().text(0)
    dispose_widget(finder)
    solver = StereoCalibration(window)
    folders = [tmp_path / "左", tmp_path / "右"]
    for i, folder in enumerate(folders):
        folder.mkdir()
        paths, _ = board_photos(folder, -.065*i)
        if i:
            paths.reverse()
        monkeypatch.setattr(QFileDialog, "getOpenFileNames", lambda *args: (paths, ""))
        solver.input.buttons[i].click()
    assert len(solver.input.pairs) == 9
    fitted = solve(solver, app)
    assert fitted.rms < .65 and len(fitted.used) >= 7
    assert fitted.rig.baseline == pytest.approx(.065, abs=.003)
    review = solver._review()
    review.setAttribute(Qt.WA_DontShowOnScreen)
    review.show()
    app.processEvents()
    assert review.plot.index == review.right.index and not review.right.grab().isNull()
    review.table.topLevelItem(0).setCheckState(0, Qt.Unchecked)
    review.refit.click()
    solver._refit(review.keep)
    wait_for(app, lambda: solver.job is None, timeout=10)
    assert len(solver.solution.used) == len(fitted.used)-1
    dispose_widget(review)
    solver._done(fitted)
    output = tmp_path / "双目.json"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(output), ""))
    solver.save_button.click()
    dispose_widget(solver)

    depth = StereoReconstruction(window)
    monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(output), ""))
    depth._load()
    assert depth.rig.baseline == fitted.rig.baseline
    texture = np.random.default_rng(82).integers(0, 256, (480, 640, 3), np.uint8)
    for i, folder in enumerate(folders):
        path = folder / "纹理.png"
        Image.fromarray(np.roll(texture, -20*i, axis=1)).save(path)
        monkeypatch.setattr(QFileDialog, "getOpenFileName", lambda *args: (str(path), ""))
        depth.input.buttons[i].click()
    depth.disparities.setValue(64)
    result = solve(depth, app)
    assert np.median(result.xyz[:, 2]) == pytest.approx(.065*595/20, rel=.05)
    assert len(result.xyz) > 120000
    preview = depth._review()
    preview.setAttribute(Qt.WA_DontShowOnScreen)
    preview.show()
    for mode in (1, 2, 0):
        preview.mode.setCurrentIndex(mode)
        app.processEvents()
        assert preview.view.snapshot_rgb().shape == (480, 1280 if mode == 1 else 640, 3)
    dispose_widget(preview)
    out = tmp_path / "米制深度.tiff"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *args: (str(out), ""))
    depth.save_button.click()
    wait_for(app, lambda: depth.job is None, timeout=10)
    with Image.open(out) as im:
        np.testing.assert_equal(np.asarray(im), result.depth)
    cloud = depth.cloud()
    window._add_recording_cloud(cloud)
    assert cloud in window.entities and cloud.field("disparity_px") is not None
    np.testing.assert_array_equal(cloud.field("depth_m"), cloud.xyz[:, 2])
    depth.near.setValue(1.)
    assert depth.solution is None and not depth.apply_button.isEnabled()
    dispose_widget(depth)


def stereo_recordings(root):
    videos = []
    rng = np.random.default_rng(310)
    texture = rng.integers(0, 256, (480, 640, 3), np.uint8)
    for i in range(2):
        folder = root / f"camera_{i}"
        folder.mkdir(parents=True)
        paths, _ = board_photos(folder, -.065*i)
        images = []
        for path in paths:
            with Image.open(path) as photo:
                images.append(np.asarray(photo.convert("RGB")))
        scene = np.roll(texture, -20*i, axis=1)
        scene[125:355, 220-40*i:455-40*i] = texture[125:355, 220:455]
        images.append(scene)
        videos.append(str(sensing(folder, images=images)))
    return videos


def test_matched_stereo_recordings_selected_range_and_current_pair(window, app, tmp_path):
    from ui.widgets.stereo_dialog import StereoCalibration, StereoReconstruction

    videos = stereo_recordings(tmp_path / "双目采集")
    window._open_recording_sources(videos, prompt=False)
    idle(window)
    browser = window.recording_browser
    browser.select_stream((videos[0], "video"))
    browser.compare.setChecked(True)
    browser.range_button.setChecked(True)
    browser.slider.setSelection(0, 8)
    browser.position.setValue(10)
    browser.offset.setValue(.5)
    idle(window)
    solver = StereoCalibration(window, browser)
    assert solver.input.mode.currentData() == 0
    assert solver.input.pairs == [(i, i) for i in range(9)]
    assert "0.50 ms" in solver.input.hint.text()
    fit = solve(solver, app)
    assert fit.rig.baseline == pytest.approx(.065, abs=.003)
    depth = StereoReconstruction(window, browser, fit.rig, order=0)
    assert depth.input.pairs == [(9, 9)]
    depth.disparities.setValue(64)
    result = solve(depth, app)
    assert np.median(result.xyz[:, 2]) == pytest.approx(.065*595/20, rel=.05)
    assert np.median(result.depth[180:280, 260:400]) == pytest.approx(.065*595/40, rel=.05)
    assert browser.position.value() == 10 and browser.slider.selection() == (0, 8)
    dispose_widget(solver)
    dispose_widget(depth)
