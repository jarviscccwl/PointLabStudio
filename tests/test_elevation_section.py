import numpy as np
import pytest

from core.algorithms.profile import elevation_section
from core.cancellation import OperationCancelled


def test_horizontal_section_excludes_end_caps_and_keeps_empty_bins():
    xyz = np.array([[-.01, 0, 5], [.2, 0, 1], [.4, .5, 3], [1.5, -.5, 4],
                    [1, -.6, 2], [3.2, 0, 9], [4, 0, 11], [4.01, 0, 12]])
    original = xyz.copy()
    result = elevation_section(xyz, [[0, 0], [4, 0]], width=1, step=1)
    np.testing.assert_array_equal(result.indices, [1, 2, 3, 5, 6])
    np.testing.assert_array_equal(result.count, [2, 1, 0, 2])
    np.testing.assert_array_equal(result.median, [2, 4, np.nan, 10])
    np.testing.assert_allclose(result.lower, [1.1, 4, np.nan, 9.1], equal_nan=True)
    np.testing.assert_allclose(result.grade, [np.nan, 200, np.nan, np.nan], equal_nan=True)
    np.testing.assert_array_equal(result.offset, [0, .5, -.5, 0, 0])
    np.testing.assert_array_equal(xyz, original)
    assert list(result.csv_rows())[3] == "2.5,2.5,0,0,,,,\n"


def test_polyline_inside_corner_uses_nearest_segment_only_once():
    xyz = np.array([[.9, .25, 2], [.9, .05, 3], [1.1, -.1, 5], [1.25, 1, 0]])
    result = elevation_section(xyz, [[0, 0], [1, 0], [1, 1]], width=.5, step=.75)
    np.testing.assert_allclose(result.station, [1.25, .9, 1, 2])
    np.testing.assert_allclose(result.offset, [.1, .05, -np.sqrt(.02), -.25])
    np.testing.assert_allclose(result.center, [.375, 1.125, 1.75])
    np.testing.assert_allclose(result.xy, [[.375, 0], [1, .125], [1, .75]])
    assert result.count.sum() == 4


def test_section_rejects_degenerate_missing_and_excessive_input():
    xyz = np.eye(3)
    with pytest.raises(ValueError, match="重合"):
        elevation_section(xyz, [[0, 1], [0, 1]])
    with pytest.raises(ValueError, match="没有点"):
        elevation_section(xyz, [[5, 0], [5, 5]])
    with pytest.raises(ValueError, match="分段"):
        elevation_section(xyz, [[0, 0], [50000, 0]], step=.001)
    with pytest.raises(OperationCancelled):
        elevation_section(xyz, [[0, 0], [1, 0]], cancel=lambda: True)
