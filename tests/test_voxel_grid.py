import numpy as np
import pytest

from core.algorithms.filters import voxel_downsample
from core.algorithms.voxel import VoxelGrid
from core.cancellation import OperationCancelled
from core.commands.builtin import run_command
from core.commands.command import Command
from core.model.entities import CloudEntity, ScalarField


@pytest.mark.parametrize("scale", [2, 500, 1e9])
def test_index_dense_sparse_and_wide_cells(scale):
    rng = np.random.default_rng(308)
    xyz = np.vstack([rng.uniform(-scale, scale, (1000, 3)), np.zeros((9, 3))])
    grid = VoxelGrid.from_points(xyz, .5)
    groups, index, count = np.unique(np.floor(xyz / .5), axis=0, return_inverse=True, return_counts=True)
    np.testing.assert_array_equal(grid.index, index.ravel())
    np.testing.assert_array_equal(grid.counts, count)
    avg = grid.mean(xyz)
    np.testing.assert_array_equal(np.floor(avg / .5), groups)
    selected = grid.representatives(xyz, avg)
    np.testing.assert_array_equal(grid.index[selected], np.arange(len(count)))


def test_voxel_preserves_measured_attributes_and_averages_rgb():
    xyz = np.array([[0, 0, 1], [.3, 0, 1], [.5, 0, 1], [1.1, 0, 1]], np.float32)
    rgb = np.array([[1, 0, 0], [0, 1, 0], [0, 0, 1], [0, 0, 0]], np.float32)
    ring = np.arange(4, dtype="u2")
    fields = {"ring": ScalarField("ring", ring), "rgb": ScalarField("rgb", rgb, "color"),
              "intensity": ScalarField("intensity", np.array([10., 20, 30, 40]))}
    entity = CloudEntity("扫描", xyz=xyz, fields=fields)
    result = run_command(entity, Command("voxel", {"voxel": 1}))
    np.testing.assert_allclose(result.field("rgb")[0], [1/3, 1/3, 1/3])
    np.testing.assert_array_equal(result.field("ring"), [1, 3])
    assert result.field("ring").dtype == ring.dtype
    np.testing.assert_array_equal(result.field("intensity"), [20, 40])
    assert len(entity.xyz) == 4
    with pytest.raises(OperationCancelled):
        voxel_downsample(xyz, cancel=lambda: True)


def test_empty_input_and_zero_weight():
    xyz = np.empty((0, 3), dtype=np.float32)
    assert voxel_downsample(xyz)[0].shape == (0, 3)
    g = VoxelGrid.from_points(np.zeros((4, 3)), .1)
    np.testing.assert_array_equal(g.mean(np.ones((4, 3)), weights=np.zeros(4)), np.zeros((1, 3)))
