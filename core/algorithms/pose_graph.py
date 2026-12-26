"""Anchored pose graph for an explicitly requested return to the starting scene."""

from dataclasses import dataclass

import numpy as np

from core.algorithms.neighborhood import query_workers
from core.cancellation import check_cancel


@dataclass(frozen=True)
class LoopCheck:
    accepted: bool
    detail: str
    overlap: float = 0
    before_m: float = 0
    after_m: float = 0
    before_deg: float = 0
    after_deg: float = 0


def pose_error(pose, measured):
    from scipy.spatial.transform import Rotation

    translation = np.linalg.norm(pose[:3, 3] - measured[:3, 3])
    angle = Rotation.from_matrix(measured[:3, :3].T @ pose[:3, :3]).magnitude()
    return float(translation), float(np.degrees(angle))


def optimize_return(poses, closure, rmse, overlap, scale, cancel=None):
    """Fit inter-frame transforms and a first-to-last observation, fixing frame 0."""
    from scipy.optimize import least_squares
    from scipy.sparse import csr_matrix, kron
    from scipy.spatial.transform import Rotation

    poses = np.asarray(poses, dtype=np.float64)
    count = len(poses)
    if count < 3:
        raise ValueError("首尾闭环至少需要 3 帧。")
    relative = np.linalg.inv(poses[:-1]) @ poses[1:]
    edges = np.concatenate((relative, closure[None]))
    starts = np.r_[np.arange(count-1), 0]
    ends = np.r_[np.arange(1, count), count-1]
    weights = np.sqrt(np.asarray(overlap)[1:]) / np.maximum(np.asarray(rmse)[1:], scale * .002)
    weights = np.r_[np.clip(weights / np.median(weights), .35, 2.5), 2.0]
    base_rotation = poses[:, :3, :3]
    base_position = poses[:, :3, 3]

    def world(x):
        increments = np.vstack((np.zeros(6), x.reshape(-1, 6)))
        rotation = Rotation.from_rotvec(increments[:, :3]).as_matrix() @ base_rotation
        return rotation, base_position + increments[:, 3:]

    def residual(x):
        check_cancel(cancel)
        rotation, position = world(x)
        inv = rotation[starts].transpose(0, 2, 1)
        error_r = edges[:, :3, :3].transpose(0, 2, 1) @ inv @ rotation[ends]
        error_t = (inv @ (position[ends] - position[starts])[:, :, None])[:, :, 0] - edges[:, :3, 3]
        rotation_error = Rotation.from_matrix(error_r).as_rotvec() * scale
        return (np.column_stack((rotation_error, error_t)) * weights[:, None]).ravel()

    # Each residual depends only on its two endpoint poses.
    row = np.repeat(np.arange(count), 2)
    col = np.column_stack((starts, ends)).ravel()
    pattern = csr_matrix((np.ones(len(row)), (row, col)), shape=(count, count))[:, 1:]
    delta = Rotation.from_matrix(closure[:3, :3] @ base_rotation[-1].T).as_rotvec()
    correction = np.r_[delta, closure[:3, 3] - base_position[-1]]
    initial = (np.arange(1, count)[:, None] / (count - 1)) * correction
    solved = least_squares(residual, initial.ravel(), jac_sparsity=kron(pattern, np.ones((6, 6))),
                           loss="soft_l1", f_scale=max(.001, scale * .025), max_nfev=30)
    result = poses.copy()
    result[:, :3, :3], result[:, :3, 3] = world(solved.x)
    result[0] = poses[0]
    return result


def close_return(first, last, poses, rmse, overlap, distance, voxel, register, cancel):
    """Validate an independent scan match in both directions before optimizing."""
    from scipy.spatial import cKDTree

    radius = max(voxel, float(np.median(np.linalg.norm(first - first.mean(axis=0), axis=1))))
    gate = min(distance, max(voxel * 2.5, distance * .5))
    tree = cKDTree(first)
    candidates = []
    for seed in (poses[-1], np.eye(4)):
        check_cancel(cancel)
        try:
            transform, _, _ = register(last, first, seed, distance, "point", cancel)
        except ValueError:
            continue
        moved = last @ transform[:3, :3].T + transform[:3, 3]
        forward = tree.query(moved, workers=query_workers(len(moved)))[0]
        backward = cKDTree(moved).query(first, workers=query_workers(len(first)))[0]
        coverage = min(float(np.mean(dist <= gate)) for dist in (forward, backward))
        score = max(float(np.median(dist)) for dist in (forward, backward))
        candidates.append((coverage, score, transform))
    if not candidates:
        return poses, LoopCheck(False, "首尾帧无法配准，保留原轨迹")
    coverage, score, transform = min(candidates, key=lambda c: c[1] + gate * (1-c[0]))
    dt, dr = pose_error(poses[-1], transform)
    if coverage < .60 or score > .7 * gate:
        return poses, LoopCheck(False, "首尾双向重叠不足，保留原轨迹", coverage)
    if dt > max(3 * distance, .65 * radius) or dr > 25:
        return poses, LoopCheck(False, "闭环修正幅度过大，保留原轨迹", coverage)
    corrected = optimize_return(poses, transform, rmse, overlap, radius, cancel)
    after_t, after_r = pose_error(corrected[-1], transform)
    if after_t + radius * np.deg2rad(after_r) > dt + radius * np.deg2rad(dr) + 1e-7:
        return poses, LoopCheck(False, "优化未改善首尾误差，保留原轨迹", coverage)
    return corrected, LoopCheck(True, "已优化首尾闭环", coverage, dt, after_t, dr, after_r)
