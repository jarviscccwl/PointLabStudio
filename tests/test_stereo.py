import json

import cv2
import numpy as np
import pytest

from core.algorithms.camera import board_points
from core.algorithms.stereo import calibrate_stereo, reconstruct_stereo, solve_stereo
from core.calibration import CameraCalibration, StereoRig
from core.cancellation import OperationCancelled


def rig():
    K = np.array([[600., 0, 320.], [0, 600., 240.], [0, 0, 1.]])
    camera = CameraCalibration(K, [], 640, 480)
    pose = np.eye(4)
    pose[0, 3] = -.1
    return StereoRig(camera, camera, pose)


def test_stereo_corner_order_rotated_rig_and_json():
    rng = np.random.default_rng(28)
    board = board_points(9, 6, 25)
    left, right = [], []
    pair = rig()
    R = cv2.Rodrigues(np.array([.015, -.018, .03]))[0]
    t = np.array([-.1, .001, .002])
    for _ in range(14):
        rv = rng.uniform(-.6, .6, 3)
        tv = rng.uniform([-.11, -.1, .65], [-.04, -.05, 1.1])
        for observed, r, v in ((left, rv, tv), (right, R @ cv2.Rodrigues(rv)[0], R @ tv + t)):
            observed.append(cv2.projectPoints(board, r, v, pair.left.K, None)[0].reshape(-1, 2))
    right[3] = right[3][::-1]
    fit = solve_stereo(board, left, right, (640, 480))
    assert fit.rms < .001 and fit.vertical_px.max() < .001
    for item in (fit.left, fit.right):
        np.testing.assert_allclose(item.reprojected, item.observed, atol=.001)
    restored = StereoRig.from_dict(json.loads(json.dumps(fit.rig.to_dict())))
    np.testing.assert_allclose(restored.T_right_left[:3, :3], R, atol=1e-5)
    np.testing.assert_allclose(restored.T_right_left[:3, 3], t, atol=1e-5)
    assert restored.baseline == pytest.approx(np.linalg.norm(t), abs=1e-5)


@pytest.mark.parametrize("half", [True, False])
def test_depth_is_metric_colored_and_consistent(half):
    rng = np.random.default_rng(36)
    left = rng.integers(0, 256, (480, 640, 3), np.uint8)
    right = np.roll(left, -24, axis=1)
    progress = []
    result = reconstruct_stereo(rig(), left, right, disparities=96, half=half,
                                near=2.4, far=2.6, progress=progress.append)
    assert progress == sorted(progress) and progress[-1] == 1.
    assert result.depth.shape == ((240, 320) if half else (480, 640))
    valid = result.depth > 0
    assert valid.mean() > .6 and not valid[:, :40].any()
    assert np.median(result.xyz[:, 2]) == pytest.approx(2.5, abs=.02)
    assert np.median(result.disparity) == pytest.approx(12 if half else 24, abs=.1)
    np.testing.assert_equal(result.depth[valid], result.xyz[:, 2])
    np.testing.assert_allclose(result.rgb * 255, result.rectified[0][valid], atol=.01)
    assert np.all((result.xyz[:, 2] >= 2.4) & (result.xyz[:, 2] <= 2.6))


def test_ambiguous_or_unusable_stereo_inputs():
    pair = rig()
    image = np.zeros((480, 640), np.uint8)
    with pytest.raises(ValueError, match="左"):
        StereoRig(pair.left, pair.right, np.linalg.inv(pair.T_right_left))
    with pytest.raises(ValueError, match="单位"):
        StereoRig.from_dict(dict(pair.to_dict(), translation_units="mm"))
    with pytest.raises(ValueError, match="尺寸|分辨率"):
        calibrate_stereo([(image, image[1:])], 1, 9, 6, 25)
    with pytest.raises(ValueError, match="4 对"):
        calibrate_stereo([], 0, 9, 6, 25)
    with pytest.raises(ValueError, match="矩形"):
        calibrate_stereo([], 0, 6, 6, 25)
    with pytest.raises(ValueError, match="宽度"):
        reconstruct_stereo(pair, image, image, disparities=640)
    with pytest.raises(ValueError, match="一致性"):
        reconstruct_stereo(pair, image, image)
    with pytest.raises(OperationCancelled):
        reconstruct_stereo(pair, image, image, cancel=lambda: True)
    with pytest.raises(OperationCancelled):
        calibrate_stereo([(image, image)], 1, 9, 6, 25, cancel=lambda: True)
