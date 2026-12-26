import numpy as np
import pytest

from core.algorithms.neighborhood import bilateral_surface, shape_features
from core.algorithms.terrain import progressive_ground
from core.cancellation import OperationCancelled
from core.commands import Command, run_command
from core.model.entities import CloudEntity, ScalarField


def test_progressive_filter_on_slope_with_building_and_tree():
    x, y = np.meshgrid(np.arange(40) + .5, np.arange(40) + .5)
    raised = (x > 17) & (x < 23) & (y > 12) & (y < 20)
    surface = np.stack([x, y, .08*x + .02*y + 3*raised], axis=-1).reshape(-1, 3)
    xyz = np.vstack([surface, [4.5, 4.5, 7], [np.nan, 2, 5]])
    keep = progressive_ground(xyz, step=1., radius=5., slope=.12, height=.15)
    np.testing.assert_array_equal(keep[:-2], ~raised.ravel())
    assert not keep[-2:].any()


def test_bilateral_reduces_plane_noise_without_blurring_a_step():
    x, y = np.meshgrid(np.linspace(-1, 1, 80), np.linspace(-.5, .5, 40))
    truth = (x > 0) * .4
    noisy = truth + np.random.default_rng(1).normal(0, .006, x.shape)
    xyz = np.stack((x, y, noisy), axis=-1).reshape(-1, 3).astype(np.float32)
    original = xyz.copy()
    smooth = bilateral_surface(xyz, k=24, sigma=.025, iterations=2)
    np.testing.assert_array_equal(xyz, original)
    assert np.std(smooth[:, 2] - truth.ravel()) < .003
    assert abs(smooth[:, 2] - truth.ravel()).max() < .02


def test_local_shape_on_line_plane_and_duplicates():
    line = np.zeros((20, 3))
    line[:, 0] = np.arange(20)
    assert np.allclose(shape_features(line, 7)["linearity"], 1)
    result = shape_features(line * 0)
    assert all((data == 0).all() for data in result.values())
    x, y = np.meshgrid(np.arange(3), np.arange(3))
    plane = np.stack((x, y, 0*x), axis=-1).reshape(-1, 3)
    result = shape_features(plane, 9)
    assert np.allclose(result["planarity"], 1)
    assert np.all(result["roughness"] == 0) and np.all(result["curvature"] == 0)


@pytest.mark.parametrize("op", ["features", "pmf", "bilateral"])
def test_new_commands_keep_fields_and_support_cancel(op):
    xyz = np.random.default_rng(8).uniform(-1, 1, (500, 3)).astype(np.float32)
    cloud = CloudEntity("a", xyz=xyz, fields={"ring": ScalarField("ring", np.arange(len(xyz)))})
    progress = []
    result = run_command(cloud, Command(op, {}), progress.append)
    assert progress == sorted(progress) and progress[-1] == 1
    assert len(result.field("ring")) == result.point_count > 0
    assert cloud.field("roughness") is None
    with pytest.raises(OperationCancelled):
        run_command(cloud, Command(op, {}), cancel=lambda: True)
