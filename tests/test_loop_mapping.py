import numpy as np
import pytest

from core.algorithms.mapping import MapFrame, build_map
from core.algorithms.pose_graph import close_return, optimize_return, pose_error
from core.calibration import CameraCalibration, extrinsics_from_pose
from core.cancellation import OperationCancelled


def test_sparse_pose_graph_reduces_rotational_and_linear_drift():
    poses = np.array([extrinsics_from_pose([.01*i, np.sin(i/4), 0], [0, .2*i, 0])
                      for i in range(13)])
    original = poses.copy()
    closure = extrinsics_from_pose([.02, 0, .01], [0, 0, .25])
    optimized = optimize_return(poses, closure, np.full(13, .01), np.ones(13), 2.5)
    np.testing.assert_array_equal(original, poses)
    np.testing.assert_array_equal(optimized[0], poses[0])
    before = np.array(pose_error(poses[-1], closure))
    after = np.array(pose_error(optimized[-1], closure))
    assert np.all(after < before / 5)
    shift = np.linalg.norm(optimized[:, :3, 3] - poses[:, :3, 3], axis=1)
    assert shift[6] > .01 and np.max(np.diff(shift)) < .05
    with pytest.raises(OperationCancelled):
        optimize_return(poses, closure, np.ones(13), np.ones(13), 2.5, cancel=lambda: True)


def test_one_way_overlap_rejects_false_return():
    first = np.random.default_rng(8).normal(size=(3000, 3))
    poses = np.tile(np.eye(4), (3, 1, 1))
    unchanged, loop = close_return(first, first[:100], poses, [0]*3, [1]*3, .1, .02,
                                   lambda *_: (np.eye(4), 0, 1), None)
    assert not loop.accepted and loop.overlap < .6
    assert unchanged is poses


def test_color_averaged_only_over_visible_observations_and_loop_replay():
    points = np.random.default_rng(4).uniform(-2, 2, (550, 3))
    red, blue = np.tile([255, 0, 0], (550, 1)), np.tile([0, 0, 255], (550, 1))
    visible = points[:, 0] > 0
    frames = [MapFrame(points, red), MapFrame(points, blue, visible), MapFrame(points)]
    progress = []
    result = build_map(iter(frames), 3, color=True, voxel=.01, progress=progress.append,
                       loop_closure=True, min_observations=3)
    assert result.loop.accepted and result.loop.overlap == 1
    assert np.all(result.observations == 3)
    assert len(result.xyz) == 550
    mask = result.xyz[:, 0] > 0
    assert (result.rgb[mask] == [.5, 0, .5]).all() and (result.color_counts[mask] == 2).all()
    assert (result.rgb[~mask] == [1, 0, 0]).all() and (result.color_counts[~mask] == 1).all()
    assert progress == sorted(progress) and progress[-1] == 1
    assert np.all(red == [255, 0, 0])


def test_image_color_coverage_and_missing_image():
    xyz = np.random.default_rng(97).uniform([-2, -2, 1], [2, 2, 2], (900, 3))
    image = np.full((80, 100, 3), [204, 102, 255], np.uint8)
    camera = CameraCalibration(K=np.array([[60., 0, 50], [0, 60, 40], [0, 0, 1]]),
                               D=np.zeros(0), width=100, height=80, T_camera_lidar=np.eye(4))
    result = build_map([MapFrame(xyz, image=image), MapFrame(xyz)], 2,
                       color=True, calibration=camera, voxel=.01)
    mask = result.color_counts > 0
    assert mask.any() and not mask.all()
    assert np.allclose(result.rgb[mask], [.8, .4, 1])
    assert np.all(result.rgb[~mask] == .5)
    assert result.color_counts.max() == 1


def test_invalid_loop_range_observation_cutoff_and_sequence_length():
    xyz = np.random.default_rng(42).normal(size=(300, 3))
    with pytest.raises(ValueError, match="闭环"):
        build_map([xyz] * 2, 2, loop_closure=True)
    with pytest.raises(ValueError, match="观测"):
        build_map([xyz] * 2, 2, min_observations=3)
    with pytest.raises(ValueError, match="长度"):
        build_map([xyz] * 3, 2)
    result = build_map([xyz, xyz + .01, xyz], 3, min_observations=2)
    assert result.observations.min() >= 2 and result.observations.max() == 3
