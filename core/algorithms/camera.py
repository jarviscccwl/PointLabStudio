"""Chessboard intrinsics and robust 3D-to-pixel pose estimation."""

from dataclasses import dataclass, replace
import re

import numpy as np

from core.calibration import CameraCalibration, project_points
from core.cancellation import check_cancel


@dataclass
class CalibrationResult:
    camera: CameraCalibration
    rms: float
    errors: np.ndarray
    used: np.ndarray
    observed: np.ndarray
    reprojected: np.ndarray


def board_points(columns, rows, square_mm):
    if min(rows, columns) < 3 or square_mm <= 0 or not np.isfinite(square_mm):
        raise ValueError("棋盘每边至少需要 3 个内角点，方格边长应大于 0。")
    points = np.zeros((columns*rows, 3), np.float32)
    points[:, :2] = np.mgrid[:columns, :rows].T.reshape(-1, 2) * (square_mm / 1000)
    return points


def find_board(image, pattern):
    import cv2

    image = np.asarray(image)
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY) if image.ndim == 3 else image
    flags = cv2.CALIB_CB_ADAPTIVE_THRESH | cv2.CALIB_CB_NORMALIZE_IMAGE
    found, corners = cv2.findChessboardCorners(gray, pattern, flags)
    if found:
        criteria = (cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_MAX_ITER, 30, .001)
        return cv2.cornerSubPix(gray, corners, (5, 5), (-1, -1), criteria).reshape(-1, 2)
    found, corners = cv2.findChessboardCornersSB(gray, pattern)
    return corners.reshape(-1, 2) if found else None


def solve_intrinsics(board, observations, size, model="plumb_bob"):
    import cv2

    points = np.asarray(observations, dtype=np.float32)
    if len(points) < 3:
        raise ValueError(f"仅识别到 {len(points)} 张棋盘，请提供至少 3 张不同角度的清晰图像。")
    if points.shape[1:] != (len(board), 2) or not np.isfinite(points).all():
        raise ValueError("棋盘角点坐标或数量有误。")
    # Pure translations of one view do not constrain the focal length.
    spans = points - points.mean(axis=1, keepdims=True)
    if np.max(np.abs(spans - spans[0])) < 1:
        raise ValueError("棋盘姿态过于相似，请改变倾角和距离重新拍摄。")
    objects = [np.asarray(board, np.float32)] * len(points)
    if model == "equidistant":
        constants = cv2 if hasattr(cv2, "CALIB_FIX_SKEW") else cv2.fisheye
        flags = constants.CALIB_RECOMPUTE_EXTRINSIC | constants.CALIB_FIX_SKEW
        rms, K, D, rotations, translations = cv2.fisheye.calibrate(
            [obj[None, :, :].astype(np.float64) for obj in objects],
            [p[None, :, :].astype(np.float64) for p in points], size, None, None, flags=flags)
    else:
        rms, K, D, rotations, translations = cv2.calibrateCamera(
            objects, list(points), size, None, None)
    camera = CameraCalibration(K, D.ravel(), *size, model)
    projected = []
    for rotation, translation in zip(rotations, translations):
        if model == "equidistant":
            pixels = cv2.fisheye.projectPoints(board[:, None, :], rotation, translation, K, D)[0]
        else:
            pixels = cv2.projectPoints(board, rotation, translation, K, D)[0]
        projected.append(pixels.reshape(-1, 2))
    projected = np.asarray(projected)
    errors = np.sqrt(np.mean(np.sum((projected - points)**2, axis=2), axis=1))
    if not np.isfinite(rms) or not np.isfinite(errors).all():
        raise ValueError("标定未收敛，请补充不同角度的棋盘图像。")
    return CalibrationResult(camera, float(rms), errors, np.arange(len(points)), points, projected)


def calibrate_images(images, count, columns, rows, square_mm, model="plumb_bob",
                     *, progress=None, cancel=None):
    board = board_points(columns, rows, square_mm)
    size = None
    observations, used = [], []
    for index, image in enumerate(images):
        check_cancel(cancel)
        current = (image.shape[1], image.shape[0])
        if size is not None and size != current:
            raise ValueError(f"第 {index+1} 张图像的分辨率不一致，请使用同一相机的原始图像。")
        size = current
        corners = find_board(image, (columns, rows))
        if corners is not None:
            observations.append(corners)
            used.append(index)
        if progress:
            progress(.9 * (index+1) / count)
    check_cancel(cancel)
    result = solve_intrinsics(board, observations, size, model)
    if progress:
        progress(1)
    return replace(result, used=np.asarray(used))


def parse_pairs(text):
    rows = []
    for i, line in enumerate(text.strip().splitlines(), 1):
        line = line.split("#")[0].strip()
        if not line:
            continue
        fields = re.split(r"[\s,，;；]+", line)
        if not rows and [name.lower() for name in fields] == ["x", "y", "z", "u", "v"]:
            continue
        try:
            if len(fields) != 5:
                raise ValueError
            rows.append([float(field) for field in fields])
        except ValueError as error:
            raise ValueError(f"第 {i} 行需要 5 个数值（X Y Z u v）。") from error
    return np.array(rows, dtype=np.float64).reshape(-1, 5)


def solve_extrinsics(camera, pairs, threshold=3.0):
    import cv2

    pairs = np.asarray(pairs, np.float64)
    if pairs.ndim != 2 or pairs.shape[1] != 5 or len(pairs) < 6 or not np.isfinite(pairs).all():
        raise ValueError("请至少输入 6 组有效的三维点与像素对应坐标。")
    xyz = np.ascontiguousarray(pairs[:, :3])
    pixels = np.ascontiguousarray(pairs[:, 3:])
    for coords in (xyz, pixels):
        if (len(np.unique(coords, axis=0)) < 6
                or np.linalg.matrix_rank(coords - coords.mean(axis=0)) < 2):
            raise ValueError("点对重复或共线，请选择分散在画面和空间中的特征点。")
    if (pixels < 0).any() or (pixels >= [camera.width, camera.height]).any():
        raise ValueError("像素超出内参对应的原图尺寸，请检查 u、v 和分辨率。")
    K, D = camera.K.copy(), camera.D
    # OpenCV PnP expects zero skew, and accepts Brown distortion only.
    pixels[:, 0] -= K[0, 1] * (pixels[:, 1] - K[1, 2]) / K[1, 1]
    K[0, 1] = 0
    if camera.distortion_model == "equidistant":
        pixels = cv2.fisheye.undistortPoints(pixels[:, None, :], K, D, P=K).reshape(-1, 2)
        D = None
    ok, rvec, tvec, inliers = cv2.solvePnPRansac(
        xyz, pixels, K, D, iterationsCount=500, reprojectionError=threshold,
        confidence=.999, flags=cv2.SOLVEPNP_EPNP)
    if not ok or inliers is None or len(inliers) < 6:
        raise ValueError("有效内点不足 6 组，请检查对应顺序、内参和原图坐标。")
    used = inliers.ravel()
    rvec, tvec = cv2.solvePnPRefineLM(xyz[used], pixels[used], K, D, rvec, tvec)
    T = np.eye(4)
    T[:3, :3] = cv2.Rodrigues(rvec)[0]
    T[:3, 3] = tvec.ravel()
    solved = replace(camera, T_camera_lidar=T)
    projected, idx = project_points(xyz, solved, clip_to_image=False)
    errors = np.full(len(xyz), np.inf)
    errors[idx] = np.linalg.norm(projected - pairs[idx, 3:], axis=1)
    used = np.flatnonzero(errors <= threshold)
    if len(used) < 6:
        raise ValueError("重投影误差过大或点落在相机后方，请核对点对。")
    reprojected = np.full((len(pairs), 2), np.nan)
    reprojected[idx] = projected
    return CalibrationResult(solved, float(np.sqrt(np.mean(errors[used]**2))), errors, used,
                             pairs[:, 3:], reprojected)
