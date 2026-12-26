import cv2
import numpy as np
import pytest

from core.algorithms.camera import (
    board_points, calibrate_images, find_board, parse_pairs, solve_extrinsics, solve_intrinsics,
)
from core.calibration import CameraCalibration, extrinsics_from_pose, project_points
from core.cancellation import OperationCancelled

K = np.array([[800., 0, 640], [0, 820, 400], [0, 0, 1]])


def test_board_pixels_and_cancel():
    y, x = np.indices((560, 800))
    image = (((x//80+y//80)%2) * 255).astype(np.uint8)
    corners = find_board(image, (9, 6))
    assert corners.shape == (54, 2)
    np.testing.assert_allclose(corners.min(axis=0), [79.5, 79.5], atol=.2)
    with pytest.raises(OperationCancelled):
        calibrate_images([image], 1, 9, 6, 25, cancel=lambda: True)


@pytest.mark.parametrize("model", ["plumb_bob", "equidistant"])
def test_intrinsics_from_varied_board_views(model):
    board = board_points(9, 6, 30)
    rng = np.random.default_rng(12)
    images = []
    for i in range(14):
        rvec = rng.uniform(-.55, .55, 3)
        tvec = rng.uniform([-.23, -.16, .52], [.01, .04, 1.05])
        if model == "equidistant":
            pixels = cv2.fisheye.projectPoints(board[:, None, :], rvec, tvec, K, np.zeros(4))[0]
        else:
            pixels = cv2.projectPoints(board, rvec, tvec, K, np.zeros(5))[0]
        images.append(pixels.reshape(-1, 2))
    result = solve_intrinsics(board, images, (1280, 800), model)
    assert result.rms < .001
    np.testing.assert_allclose(result.camera.K, K, atol=.1)
    with pytest.raises(ValueError, match="姿态"):
        solve_intrinsics(board, [images[0]]*4, (1280, 800))


@pytest.mark.parametrize("model", ["plumb_bob", "equidistant", "rational_polynomial"])
def test_robust_pnp_in_original_pixels(model):
    matrix = K.copy()
    matrix[0, 1] = 7
    pose = extrinsics_from_pose([.2, -.3, .5], [4, 7, -8])
    D = np.zeros(8 if model == "rational_polynomial" else 4)
    D[:2] = [-.05, .03]
    camera = CameraCalibration(matrix, D, 1280, 800, model, pose)
    xyz = np.random.default_rng(22).uniform([-1, -1, 4], [1, 1, 8], (60, 3))
    pixels, _ = project_points(xyz, camera)
    pixels[0] = [30, 60]
    camera.T_camera_lidar = None
    result = solve_extrinsics(camera, np.column_stack((xyz, pixels)))
    assert camera.T_camera_lidar is None
    assert len(result.used) == 59 and result.rms < .001
    np.testing.assert_allclose(result.camera.T_camera_lidar, pose, atol=.0001)
    with pytest.raises(ValueError, match="共线"):
        solve_extrinsics(camera, np.ones((8, 5)))


def test_pairs_input():
    assert parse_pairs("X,Y,Z,u,v\n1,2,3,40,50\n-1 0 2 3 4").shape == (2, 5)
    with pytest.raises(ValueError, match="第 1 行"):
        parse_pairs("1 2 3 4")
