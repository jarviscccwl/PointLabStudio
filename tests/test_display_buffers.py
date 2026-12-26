"""Display budgets and remap caches must preserve full-data color scales."""

import cv2
import numpy as np
import pytest

from core.calibration import CameraCalibration
from core.color.colormaps import compute_colors
from core.fusion import ImageRectifier
from core.geometry.lod import select_lod_indices
from core.io.recording_messages import _display_depth
from core.model.entities import CloudEntity, ScalarField


@pytest.mark.parametrize("mode", ["auto", "height", "rgb", "label", "intensity", "field"])
def test_lod_matches_full_colors_without_modifying_points(mode):
    random = np.random.default_rng(8)
    count = 5000
    sample = select_lod_indices(count, 300)
    xyz = random.normal(size=(count, 3)).astype("f4")
    values = random.normal(size=count).astype("f4")
    values[::7] = np.nan
    rgb = random.integers(255, size=(count, 3), dtype=np.uint8)
    rgb[sample] = 1
    fields = {"rgb": ScalarField("rgb", rgb), "intensity": ScalarField("intensity", values),
              "labels": ScalarField("labels", random.integers(-1, 10, size=count))}
    cloud = CloudEntity("test", xyz=xyz, fields=fields, color_field="intensity")
    original = rgb.copy(), values.copy(), xyz.copy()
    for limits in (None, (-1, 3)):
        cloud.color_range = limits
        np.testing.assert_array_equal(compute_colors(cloud, mode, sample=sample),
                                      compute_colors(cloud, mode)[sample])
    for source, expected in zip((rgb, values, xyz), original):
        np.testing.assert_array_equal(source, expected)


def test_fixed_point_remap_reuses_only_matching_camera_parameters():
    rng = np.random.default_rng(44)
    image = rng.integers(256, size=(240, 320, 3), dtype="u1")
    K = np.array([[215., 0, 158], [0, 215., 121], [0, 0, 1]])
    cache = ImageRectifier()
    for model in ("plumb_bob", "equidistant"):
        D = np.array([-.12, .03, .001, -.001])
        camera = CameraCalibration(K, D, 320, 240, model)
        expected = (cv2.undistort(image, K, D) if model == "plumb_bob" else
                    cv2.fisheye.undistortImage(image, K, D, Knew=K, new_size=(320, 240)))
        np.testing.assert_array_equal(cache.apply(image, camera), expected)
        maps = cache._maps
        np.testing.assert_array_equal(cache.apply(image, camera), expected)
        assert cache._maps is maps
        camera.D[0] += .02
        assert not np.array_equal(cache.apply(image, camera), expected)
        assert cache.apply(image[::2, ::2], camera).shape == (120, 160, 3)


def test_y16_histogram_display_matches_percentiles_and_all_invalid():
    random = np.random.default_rng(142)
    values = random.integers(1, 65536, (480, 640), dtype=np.uint16)
    values[::12] = 0
    low, high = np.percentile(values[values > 0], [1, 99])
    expected = np.clip((values.astype(float) - low) * 255 / (high-low), 0, 255).astype("u1")
    np.testing.assert_array_equal(_display_depth(values), expected)
    values.fill(0)
    assert not _display_depth(values).any()
    values[:10] = 1000
    np.testing.assert_array_equal(_display_depth(values), (values > 0) * 255)
