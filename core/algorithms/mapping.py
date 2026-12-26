"""Sequential scan registration and weighted voxel fusion in first-frame coordinates."""

from contextlib import nullcontext
from dataclasses import dataclass
from tempfile import SpooledTemporaryFile

import numpy as np

from core.algorithms.registration import _umeyama, apply_transform, icp_point_to_plane
from core.algorithms.neighborhood import query_workers
from core.algorithms.pose_graph import LoopCheck, close_return
from core.algorithms.voxel import VoxelGrid
from core.cancellation import check_cancel
from core.color.colormaps import array_to_rgb
from core.fusion import sample_image_colors


@dataclass
class MapFrame:
    xyz: np.ndarray
    rgb: np.ndarray | None = None
    color_valid: np.ndarray | None = None
    image: np.ndarray | None = None


@dataclass
class MapResult:
    xyz: np.ndarray
    observations: np.ndarray
    poses: np.ndarray
    rmse: np.ndarray
    overlap: np.ndarray
    rgb: np.ndarray | None = None
    color_counts: np.ndarray | None = None
    loop: LoopCheck | None = None
    raw_poses: np.ndarray | None = None


def _reduce(frame, voxel, index, color, calibration):
    xyz = np.asarray(frame.xyz)
    finite = np.isfinite(xyz).all(axis=1)
    valid = slice(None) if finite.all() else finite
    xyz = xyz[valid]
    if len(xyz) < 12:
        raise ValueError(f"第 {index+1} 帧有效点不足。")
    grid = VoxelGrid.from_points(xyz, voxel)
    reduced = grid.mean(xyz)
    if not color:
        return reduced, None, None

    if frame.rgb is not None:
        rgb = array_to_rgb(frame.rgb[valid])
        mask = np.isfinite(rgb).all(axis=1)
        if frame.color_valid is not None:
            mask &= np.asarray(frame.color_valid)[valid].ravel() > 0
        rgb[~mask] = 0
        return reduced, grid.mean(rgb, mask, dtype=np.float32), grid.sum(mask) > 0
    rgb = np.zeros((len(reduced), 3), np.float32)
    mask = np.zeros(len(reduced), bool)
    if frame.image is not None:
        colors, visible = sample_image_colors(reduced, frame.image, calibration)
        rgb[visible], mask[visible] = colors, True
    return reduced, rgb, mask


def _aggregate(xyz, voxel, rgb, valid, weights=None):
    """Each scan contributes at most one position and one color per world voxel."""
    grid = VoxelGrid.from_points(xyz, voxel)
    centers = grid.mean(xyz, weights)
    counts = np.ones(len(centers), np.int64) if weights is None else grid.sum(weights)
    if rgb is None:
        return centers, counts, None, None
    colors = grid.mean(rgb, valid, dtype=np.float32)
    color_counts = grid.sum(valid)
    if weights is None:
        color_counts = color_counts > 0
    return centers, counts, colors, color_counts


def _merge(left, right, voxel):
    xyz, weights, rgb, valid = (np.concatenate((a, b)) if a is not None else None
                                for a, b in zip(left, right))
    return _aggregate(xyz, voxel, rgb, valid, weights)


def _fuse(batches, reduced, pose, voxel, cancel):
    xyz, rgb, valid = reduced
    aligned = xyz @ pose[:3, :3].T + pose[:3, 3]
    batch = _aggregate(aligned, voxel, rgb, valid)
    level = 0
    while level in batches:
        check_cancel(cancel)
        batch = _merge(batches.pop(level), batch, voxel)
        level += 1
    batches[level] = batch


def _register(source, target, prediction, max_distance, method, cancel):
    from scipy.spatial import cKDTree

    tree = cKDTree(target)
    workers = query_workers(len(source))
    transform = prediction.copy()
    center = target.mean(axis=0) - source.mean(axis=0)
    if np.linalg.norm(center) < max_distance:
        # Prefer a centroid seed only when it improves on the motion prediction.
        sample = source[::max(1, len(source)//2000)]
        predicted = apply_transform(sample, prediction)
        if np.median(tree.query(sample + center)[0]) < np.median(tree.query(predicted)[0]):
            transform = np.eye(4)
            transform[:3, 3] = center
    for _ in range(22):
        check_cancel(cancel)
        moved = source @ transform[:3, :3].T + transform[:3, 3]
        dist, idx = tree.query(moved, distance_upper_bound=max_distance, workers=workers)
        valid = np.isfinite(dist)
        if valid.sum() < max(10, .25 * len(dist)):
            raise ValueError("相邻帧重叠不足，请减小帧间隔或调整匹配距离。")
        keep = dist <= np.quantile(dist[valid], .85)
        if keep.sum() < 6:
            raise ValueError("可用匹配点不足。")
        rotation, translation = _umeyama(moved[keep], target[idx[keep]])
        transform[:3] = rotation @ transform[:3]
        transform[:3, 3] += translation
        if np.linalg.norm(translation) < 1e-5 and np.linalg.norm(rotation - np.eye(3)) < 1e-5:
            break
    if method == "plane":
        transform, _ = icp_point_to_plane(
            source, target, initial_transform=transform, max_iterations=10,
            max_corr_distance=max_distance, cancel=cancel)
    check_cancel(cancel)
    dist = tree.query(apply_transform(source, transform), workers=workers)[0]
    inliers = dist <= max_distance
    overlap = float(inliers.mean())
    if overlap < .25:
        raise ValueError("精配准后重叠不足，已停止融合。")
    rmse = float(np.sqrt(np.mean(dist[inliers]**2)))
    return transform, rmse, overlap


def build_map(frames, count, *, voxel=.05, max_distance=.5, method="point",
              progress=None, cancel=None, color=False, calibration=None,
              loop_closure=False, min_observations=1):
    """Consume the source once. Cache reduced scans only for post-loop fusion."""
    if (count < 2 or not 0 < voxel <= max_distance or not np.isfinite(max_distance)
            or method not in ("point", "plane")):
        raise ValueError("建图至少需要 2 帧，体素尺寸须为正且不超过匹配距离。")
    if not 1 <= min_observations <= count:
        raise ValueError("最少观测帧数不能超过参与建图的帧数。")
    if loop_closure and count < 3:
        raise ValueError("首尾闭环至少需要 3 帧。")
    poses, errors, overlaps = [np.eye(4)], [0.0], [1.0]
    prediction = np.eye(4)
    first = previous = loop = raw_poses = None
    batches = {}
    with SpooledTemporaryFile(max_size=64 << 20) if loop_closure else nullcontext() as cache:
        for i, frame in enumerate(frames):
            check_cancel(cancel)
            if i >= count:
                raise ValueError("点云序列长度与选择的帧范围不一致。")
            if not isinstance(frame, MapFrame):
                frame = MapFrame(frame)
            reduced = _reduce(frame, voxel, i, color, calibration)
            xyz = reduced[0]
            # Bound the registration workload without thinning the fused map.
            scan = xyz[::max(1, (len(xyz)+29999)//30000)].copy()
            if len(scan) < 12 or np.linalg.matrix_rank(scan - scan.mean(axis=0)) < 2:
                raise ValueError(f"第 {i+1} 帧几何信息不足，请减小体素尺寸或选择其他帧。")
            if previous is None:
                first = scan
            else:
                try:
                    prediction, error, overlap = _register(
                        scan, previous, prediction, max_distance, method, cancel)
                except ValueError as exc:
                    raise ValueError(f"第 {i+1} 帧配准失败。{exc}") from exc
                poses.append(poses[-1] @ prediction)
                errors.append(error)
                overlaps.append(overlap)
            previous = scan
            if cache is None:
                _fuse(batches, reduced, poses[-1], voxel, cancel)
            else:
                for values in reduced:
                    if values is not None:
                        np.save(cache, values, allow_pickle=False)
            if progress:
                progress((.60 if loop_closure else .96) * (i+1) / count)
        if len(poses) != count:
            raise ValueError("点云序列长度与选择的帧范围不一致。")
        poses = np.array(poses)
        if loop_closure:
            raw_poses = poses
            poses, loop = close_return(first, previous, poses, errors, overlaps,
                                       max_distance, voxel, _register, cancel)
            cache.seek(0)
            for i, pose in enumerate(poses):
                check_cancel(cancel)
                reduced = (np.load(cache, allow_pickle=False),
                           np.load(cache, allow_pickle=False) if color else None,
                           np.load(cache, allow_pickle=False) if color else None)
                _fuse(batches, reduced, pose, voxel, cancel)
                if progress:
                    progress(.68 + .28 * (i+1) / count)

    remaining = iter(batches.values())
    batch = next(remaining)
    for part in remaining:
        check_cancel(cancel)
        batch = _merge(batch, part, voxel)
    xyz, counts, rgb, color_counts = batch
    keep = counts >= min_observations if min_observations > 1 else slice(None)
    if rgb is not None:
        rgb = rgb[keep]
        color_counts = color_counts[keep].astype(np.uint32)
        rgb[color_counts == 0] = .5
    xyz = xyz[keep].astype(np.float32)
    if not len(xyz):
        raise ValueError("没有满足观测次数的体素。请降低最少观测帧数或增大体素边长。")
    check_cancel(cancel)
    if progress:
        progress(1.0)
    return MapResult(xyz, counts[keep].astype(np.uint32), poses, np.array(errors),
                     np.array(overlaps), rgb, color_counts, loop, raw_poses)
