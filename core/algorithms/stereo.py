"""Pinhole stereo calibration and left-camera RGB point clouds from rectified pairs."""

from dataclasses import dataclass

import numpy as np

from core.algorithms.camera import CalibrationResult, board_points, find_board, solve_intrinsics
from core.calibration import StereoRig
from core.cancellation import check_cancel


@dataclass
class StereoFit:
    rig: StereoRig
    left: CalibrationResult
    right: CalibrationResult
    rms: float
    errors: np.ndarray
    used: np.ndarray
    vertical_px: np.ndarray


@dataclass
class StereoCloud:
    xyz: np.ndarray
    rgb: np.ndarray
    disparity: np.ndarray
    depth: np.ndarray
    rectified: tuple[np.ndarray, np.ndarray]


def _rectify(rig, size):
    import cv2

    a, b = rig.left, rig.right
    pose = rig.T_right_left
    rect = cv2.stereoRectify(a.K, a.D, b.K, b.D, (a.width, a.height),
                             pose[:3, :3], pose[:3, 3:4], flags=cv2.CALIB_ZERO_DISPARITY,
                             alpha=0, newImageSize=size)
    if (not np.isfinite(rect[2]).all() or rect[2][0, 0] <= 0
            or not np.isfinite(rect[3][0, 3]) or rect[3][0, 3] >= 0):
        raise ValueError("无法校正到同一水平像平面，请检查左右相机顺序、畸变和相对姿态。")
    return rect


def solve_stereo(board, left, right, size, used=None, *, cancel=None):
    import cv2

    if len(left) != len(right) or len(left) < 4:
        raise ValueError(f"有效棋盘只有 {len(left)} 对，请提供至少 4 对同步图像。")
    check_cancel(cancel)
    a = solve_intrinsics(board, left, size)
    check_cancel(cancel)
    b = solve_intrinsics(board, right, size)
    check_cancel(cancel)
    # A half turn of an unmarked board can reverse the corner order in just one camera.
    direction = [p[:, -1] - p[:, 0] for p in (a.observed, b.observed)]
    reverse = (direction[0] * direction[1]).sum(axis=1) < 0
    if reverse.any():
        b.observed = b.observed.copy()
        b.observed[reverse] = b.observed[reverse, ::-1]
    objects = [board] * len(left)
    rms, _, _, _, _, R, t, _, _, rotations, translations, errors = cv2.stereoCalibrateExtended(
        objects, list(a.observed), list(b.observed), a.camera.K, a.camera.D, b.camera.K, b.camera.D,
        size, None, None, flags=cv2.CALIB_FIX_INTRINSIC,
        criteria=(cv2.TERM_CRITERIA_EPS | cv2.TERM_CRITERIA_COUNT, 60, 1e-8))
    if not np.isfinite(rms) or not np.isfinite(errors).all():
        raise ValueError("双目标定未收敛，请核对配对、棋盘尺寸和采集姿态。")
    pose = np.eye(4)
    pose[:3, :3], pose[:3, 3] = R, t.ravel()
    rig = StereoRig(a.camera, b.camera, pose)
    rect = _rectify(rig, size)
    used = np.arange(len(left)) if used is None else np.asarray(used)
    rows = []
    for i, fit in enumerate((a, b)):
        camera = fit.camera
        fit.used = used
        fit.errors = errors[:, i]
        fit.rms = float(np.sqrt(np.mean(fit.errors**2)))
        for j, (rvec, tvec) in enumerate(zip(rotations, translations)):
            check_cancel(cancel)
            if i:
                rvec = R @ cv2.Rodrigues(rvec)[0]
                tvec = R @ tvec.reshape(3, 1) + t.reshape(3, 1)
            pixels, _ = cv2.projectPoints(board, rvec, tvec, camera.K, camera.D)
            fit.reprojected[j] = pixels.reshape(-1, 2)
        corrected = cv2.undistortPoints(fit.observed.reshape(-1, 1, 2), camera.K, camera.D,
                                        R=rect[i], P=rect[i+2])
        rows.append(corrected[:, 0, 1].reshape(len(left), -1))
    vertical = np.sqrt(np.mean((rows[0] - rows[1])**2, axis=1))
    return StereoFit(rig, a, b, float(rms), np.sqrt(np.mean(errors**2, axis=1)), used, vertical)


def calibrate_stereo(pairs, count, columns, rows, square_mm, *, cancel=None, progress=None):
    if rows == columns:
        raise ValueError("请使用行列数不同的矩形棋盘，避免左右图像的角点方向混淆。")
    board = board_points(columns, rows, square_mm)
    observations, used, size = [], [], None
    for i, (a, b) in enumerate(pairs):
        check_cancel(cancel)
        if a.shape[:2] != b.shape[:2] or (size and size != a.shape[1::-1]):
            raise ValueError(f"第 {i+1} 对分辨率不一致，请使用相同尺寸的原图。")
        size = a.shape[1::-1]
        left = find_board(a, (columns, rows))
        if left is not None:
            check_cancel(cancel)
            right = find_board(b, (columns, rows))
            if right is not None:
                observations.append((left, right))
                used.append(i)
        if progress:
            progress(.9 * (i+1) / count)
    left, right = zip(*observations) if observations else ([], [])
    result = solve_stereo(board, left, right, size, used, cancel=cancel)
    if progress:
        progress(1)
    return result


def _consistent_disparities(disp, back, regions, cancel):
    import cv2

    # Both matcher outputs are in sixteenths of a pixel. Check occlusions in
    # strips so 4K inputs do not need two full arrays of coordinate pairs.
    for image, (x, y, w, h) in zip((disp, back), regions):
        image[:y] = image[y+h:] = -16
        image[:, :x] = image[:, x+w:] = -16
    u = np.arange(disp.shape[1], dtype=np.int32)
    for start in range(0, len(disp), 128):
        check_cancel(cancel)
        block = disp[start:start+128]
        right = u - ((np.maximum(block, 0) + 8) // 16)
        other = np.take_along_axis(back[start:start+128], np.maximum(0, right), axis=1)
        block[(right < 0) | (other <= 0) | (np.abs(other - block) > 16)] = -16
    cv2.filterSpeckles(disp, -16, 64, 16)


def reconstruct_stereo(rig, left, right, *, disparities=128, near=.2, far=50.,
                       half=False, progress=None, cancel=None):
    """Drop occlusions using a second, mirrored SGBM pass. Return metres in the left frame."""
    import cv2

    check_cancel(cancel)
    if not 0 < near < far or not np.isfinite(far):
        raise ValueError("近端深度需大于 0 且小于远端深度。")
    w, h = rig.left.width, rig.left.height
    if any(im.shape[:2] != (h, w) for im in (left, right)):
        raise ValueError(f"左右原图必须与标定分辨率 {w} × {h} 一致。")
    if half:
        w, h = w // 2, h // 2
    span = 16 * int(np.ceil(disparities / (32 if half else 16)))
    if span < 16 or span + 8 >= w or h < 8:
        raise ValueError("视差搜索范围与图像宽度不适配，请减小最大视差。")
    rect = _rectify(rig, (w, h))
    images, gray = [], []
    for i, (im, camera) in enumerate(((left, rig.left), (right, rig.right))):
        check_cancel(cancel)
        if im.dtype != np.uint8 or not (im.ndim == 2 or im.ndim == 3 and im.shape[2] == 3):
            raise ValueError("双目重建需要 8 位灰度图或 RGB 原图。")
        maps = cv2.initUndistortRectifyMap(camera.K, camera.D, rect[i], rect[i+2], (w, h), cv2.CV_16SC2)
        warped = cv2.remap(im, *maps, cv2.INTER_LINEAR)
        del maps
        if warped.ndim == 2:
            warped = cv2.cvtColor(warped, cv2.COLOR_GRAY2RGB)
        images.append(warped)
        gray.append(cv2.cvtColor(warped, cv2.COLOR_RGB2GRAY))
    if progress:
        progress(.2)
    check_cancel(cancel)
    matcher = cv2.StereoSGBM_create(
        minDisparity=0, numDisparities=span, blockSize=5, P1=8*25, P2=32*25,
        disp12MaxDiff=1, preFilterCap=31, uniquenessRatio=10, speckleWindowSize=60,
        speckleRange=2, mode=cv2.StereoSGBM_MODE_SGBM_3WAY)
    disp = matcher.compute(*gray)
    if progress:
        progress(.5)
    check_cancel(cancel)
    back = matcher.compute(gray[1][:, ::-1], gray[0][:, ::-1])[:, ::-1]
    if progress:
        progress(.8)
    check_cancel(cancel)
    del gray
    _consistent_disparities(disp, back, rect[5:], cancel)
    del back
    v, u = np.nonzero(disp > 0)
    d = disp[v, u].astype(np.float32) / 16
    z = np.float32(-rect[3][0, 3]) / d
    P = rect[2].astype(np.float32)
    xyz = np.column_stack(((u.astype(np.float32) - P[0, 2]) * z / P[0, 0],
                           (v.astype(np.float32) - P[1, 2]) * z / P[1, 1], z))
    xyz = xyz @ rect[0].astype(np.float32)
    keep = (xyz[:, 2] >= near) & (xyz[:, 2] <= far)
    if not keep.any():
        raise ValueError("深度范围内没有通过左右一致性检查的点。请核对图像顺序、纹理、同步和最大视差。")
    if not keep.all():
        u, v, xyz, d = u[keep], v[keep], xyz[keep], d[keep]
    depth = np.zeros((h, w), np.float32)
    depth[v, u] = xyz[:, 2]
    rgb = images[0][v, u].astype(np.float32) / 255.
    if progress:
        progress(1.)
    return StereoCloud(xyz, rgb, d, depth, tuple(images))
