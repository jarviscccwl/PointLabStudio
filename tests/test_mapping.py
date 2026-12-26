import numpy as np
import pytest

from core.algorithms.mapping import build_map
from core.algorithms.registration import apply_transform
from core.calibration import extrinsics_from_pose
from core.cancellation import OperationCancelled


@pytest.mark.parametrize("method", ["point", "plane"])
def test_motion_composition_and_weighted_voxels(method):
    rng = np.random.default_rng(100)
    points = rng.uniform(-2, 2, (1400, 3))
    poses = [extrinsics_from_pose([.07*i, -.02*i, .01*i], [0, 0, .4*i]) for i in range(5)]
    frames = (apply_transform(points, np.linalg.inv(t)) for t in poses)
    progress = []
    result = build_map(frames, 5, voxel=.02, max_distance=.25, method=method,
                       progress=progress.append)
    np.testing.assert_allclose(result.poses, poses, atol=.001)
    assert result.overlap.min() > .99 and result.rmse.max() < .01
    assert len(result.xyz) < 1450 and result.observations.sum() > 6950
    assert progress == sorted(progress) and progress[-1] == 1


def test_room_with_occlusions_and_depth_noise():
    rng = np.random.default_rng(5)
    room = np.vstack([
        rng.uniform([-3, 0, 0], [3, 7, 0], (6000, 3)),
        rng.uniform([-3, 7, 0], [3, 7, 3], (4500, 3)),
        rng.uniform([-3, 0, 0], [-3, 7, 3], (3500, 3)),
        rng.uniform([3, 0, 0], [3, 7, 3], (3500, 3)),
    ])
    poses = [extrinsics_from_pose([.02*i, .08*i, 0], [.1*i, 0, .4*i]) for i in range(4)]
    frames = []
    for pose in poses:
        scan = apply_transform(room, np.linalg.inv(pose))
        scan = scan[(scan[:, 1] > 0) & (rng.random(len(scan)) < .85)]
        frames.append(scan + rng.normal(0, .0015, scan.shape))
    result = build_map(frames, len(poses), method="plane", voxel=.04, max_distance=.3)
    np.testing.assert_allclose(result.poses, poses, atol=.01)
    assert result.overlap.min() > .9 and result.rmse.max() < .06


def test_refuse_disjoint_scans_and_cancel():
    xyz = np.random.default_rng(1).normal(size=(200, 3))
    with pytest.raises(ValueError, match="重叠"):
        build_map([xyz, xyz+100], 2)
    with pytest.raises(OperationCancelled):
        build_map([xyz, xyz], 2, cancel=lambda: True)
    with pytest.raises(ValueError, match="几何"):
        build_map([xyz, np.zeros_like(xyz)], 2)
