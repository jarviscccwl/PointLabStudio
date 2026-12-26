import numpy as np
import pytest

from core.algorithms.terrain import compare_terrain
from core.cancellation import OperationCancelled


def test_signed_volumes_no_extrapolation_and_north_first_ascii():
    before = np.array([[-.2, .2, 1], [.2, .2, 2], [.4, .4, 4],
                       [-.1, .51, 20], [.1, .51, 2], [.2, .1, np.nan]])
    after = np.array([[-.4, .1, 4], [.1, .1, 2], [-.3, .8, 20.25], [.6, .8, 50]])
    original = before.copy()
    result = compare_terrain(after, before, step=.5, threshold=.25)
    np.testing.assert_equal(result.delta, [[3, -1], [.25, np.nan]])
    assert result.area == .75 and result.changed_area == .5
    assert result.fill == .75 and result.cut == .25
    assert result.grid.ix == -1 and result.grid.iy == 0
    np.testing.assert_array_equal(before, original)
    xyz, pos = result.centers()
    np.testing.assert_equal(xyz, [[-.25, .25, 4], [.25, .25, 2], [-.25, .75, 20.25]])
    np.testing.assert_equal(result.delta[pos], [3, -1, .25])
    rows = "".join(result.ascii_rows()).splitlines()
    assert rows == ["NCOLS 2", "NROWS 2", "XLLCORNER -0.5", "YLLCORNER 0", "CELLSIZE 0.5",
                    "NODATA_VALUE -9999", "0.25 -9999", "3 -1"]


@pytest.mark.parametrize("method, expected", [("min", -1), ("max", 3), ("mean", 1)])
def test_reference_plane_and_minimum_density(method, expected):
    points = np.array([[.1, .1, 3], [.3, .2, 7], [1.2, .1, 40]])
    result = compare_terrain(points, 4, step=1, statistic=method, min_points=2)
    assert result.area == 1 and result.samples[0, 0] == 2
    assert result.fill - result.cut == expected
    assert np.isnan(result.delta[0, 1])


def test_reject_unreasonable_grids_missing_data_and_cancel():
    points = np.array([[.2, .2, 2], [1.2, .2, 2]])
    with pytest.raises(ValueError, match="过大"):
        compare_terrain(points * 1e6, 0., step=.01)
    with pytest.raises(ValueError, match="共同"):
        compare_terrain(points, points + 20)
    with pytest.raises(ValueError, match="点数"):
        compare_terrain(points, 0, min_points=2)
    with pytest.raises(OperationCancelled):
        compare_terrain(points, 0, cancel=lambda: True)


@pytest.mark.parametrize("statistic", ["min", "mean", "max"])
def test_intersecting_extents_can_have_no_samples_in_intersection(statistic):
    outside = np.array([[0., 0., 1.], [12., 12., 3.]])
    middle = np.array([[4., 5., 5.], [7., 6., 6.]])
    with pytest.raises(ValueError, match="共同网格"):
        compare_terrain(outside, middle, statistic=statistic)
