"""大点云分块读写、颜色精度和取消后的文件完整性。"""
import numpy as np
import pytest

from core.cancellation import OperationCancelled
from core.io.exporters import export_entity
from core.io.native_io import read_pcd, read_ply
from core.model.entities import CloudEntity, ScalarField


def sample(count):
    values = np.arange(count, dtype=np.float32)
    xyz = np.column_stack((values, -values, values * .5))
    colors = np.zeros((count, 3), dtype=np.uint8)
    colors[:, 1] = 1
    return CloudEntity("样本", xyz=xyz, fields={
        "rgb": ScalarField("rgb", colors, "color"),
        "intensity": ScalarField("intensity", values[::-1]),
    })


@pytest.mark.parametrize("extension", ["ply", "pcd", "las", "xyz", "pts", "csv"])
def test_cancel_keeps_existing_file_and_cleans_own_temp(tmp_path, extension):
    path = tmp_path / f"保留原件.{extension}"
    path.write_bytes(b"existing data")
    updates = []
    with pytest.raises(OperationCancelled):
        export_entity(sample(140_001), path, progress=updates.append, cancel=lambda: bool(updates))
    assert 0 < updates[0] < 1
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"existing data"


@pytest.mark.parametrize("extension,read", [("ply", read_ply), ("pcd", read_pcd)])
def test_chunk_boundary_and_dark_colors_survive_reopen(tmp_path, extension, read):
    cloud = sample(131_083)
    cloud.fields["normal"] = ScalarField("normal", cloud.xyz[::-1], "normal")
    path = tmp_path / f"中文 点云.{extension}"
    progress = []
    export_entity(cloud, path, progress=progress.append)
    assert len(progress) > 1 and progress == sorted(progress) and progress[-1] == 1.
    restored = read(path)
    path.rename(path.with_suffix(".saved"))  # Windows 上不能遗留文件映射。
    np.testing.assert_array_equal(restored.xyz, cloud.xyz)
    np.testing.assert_allclose(restored.field("rgb"), cloud.field("rgb") / 255.)
    for key in ("normal", "intensity"):
        np.testing.assert_array_equal(restored.field(key), cloud.field(key))
    assert restored.field("intensity").flags.owndata


def test_pcd_uses_organized_dimensions_when_point_count_is_omitted(tmp_path):
    path = tmp_path / "organized.pcd"
    data = np.arange(12, dtype="<f4").reshape(4, 3)
    header = b"FIELDS x y z\nWIDTH\t2\nHEIGHT 2\nDATA binary\n"
    path.write_bytes(header + data.tobytes())
    np.testing.assert_array_equal(read_pcd(path).xyz, data)
    path.write_bytes(header + data[:-1].tobytes())
    with pytest.raises(ValueError, match="点数"):
        read_pcd(path)


def test_ply_keeps_short_color_names_and_unicode_measurements(tmp_path):
    path = tmp_path / "字段.ply"
    path.write_text("ply\nformat ascii 1.0\nelement vertex 1\n"
                    "property float x\nproperty float y\nproperty float z\n"
                    "property uchar r\nproperty uchar g\nproperty uchar b\n"
                    "property float 高差\nend_header\n10 20 30 0 1 0 1.25\n", encoding="utf8")
    cloud = read_ply(path)
    export_entity(cloud, path)
    reopened = read_ply(path)
    np.testing.assert_allclose(reopened.field("rgb"), [[0, 1/255, 0]])
    np.testing.assert_allclose(reopened.field("高差"), [1.25])


def test_pcd_preserves_format_when_user_only_needs_xyz(tmp_path):
    path = tmp_path / "坐标.pcd"
    cloud = sample(5)
    export_entity(cloud, path, include_fields=False)
    restored = read_pcd(path)
    assert not restored.fields and cloud.fields
    np.testing.assert_array_equal(restored.xyz, cloud.xyz)


def test_las_roundtrip_matches_independent_reader(tmp_path):
    laspy = pytest.importorskip("laspy")
    path = tmp_path / "有颜色.las"
    cloud = sample(131_083)
    cloud.fields["intensity"].data = np.arange(cloud.point_count, dtype=np.uint16)
    cloud.fields["classification"] = ScalarField("classification", np.full(cloud.point_count, 2))
    cloud.xyz[:, 2] += .0006
    export_entity(cloud, path)
    result = laspy.read(path)
    np.testing.assert_allclose(result.xyz, cloud.xyz, atol=.00051, rtol=0)
    np.testing.assert_array_equal(result.green, 257)
    np.testing.assert_array_equal(result.intensity, cloud.field("intensity"))
    np.testing.assert_array_equal(result.classification, 2)
    np.testing.assert_array_equal(result.header.mins, result.xyz.min(axis=0))
    assert result.header.number_of_points_by_return[0] == cloud.point_count


def test_invalid_last_block_does_not_replace_destination(tmp_path):
    cloud = sample(131_073)
    labels = np.zeros(cloud.point_count, dtype=np.uint8)
    labels[-1] = 32
    cloud.fields["classification"] = ScalarField("classification", labels)
    path = tmp_path / "上次结果.las"
    path.write_bytes(b"unchanged")
    with pytest.raises(ValueError, match="分类"):
        export_entity(cloud, path)
    assert list(tmp_path.iterdir()) == [path]
    assert path.read_bytes() == b"unchanged"
