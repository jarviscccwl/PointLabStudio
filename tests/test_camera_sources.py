import json
import struct
import zlib

import cv2
import numpy as np
import pytest
from rosbags.rosbag1 import Writer
from rosbags.typesys import Stores, get_typestore
import zstandard

from core.cancellation import OperationCancelled
from core.io.recording import discover_sources, open_source


def sensing(folder, count=3, *, images=None):
    w, h = 4, 2
    if images is not None:
        count = len(images)
        h, w = images[0].shape[:2]
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "metadata.json").write_text(json.dumps({
        "width": w, "height": h, "pixel_format": "UYVY", "codec": "zstd", "target_fps": 10,
    }))
    path = folder / "video.uyvy.zst"
    times = ["index,sequence,rx_unix_ns,offset,length,crc32"]
    sof = ["index,sequence,sof_us,flags"]
    with path.open("wb") as out:
        for i in range(count):
            pixels = (bytes([128, 16+(i%3)*80, 128, 235] * 4) if images is None else
                      cv2.cvtColor(images[i], cv2.COLOR_RGB2YUV_UYVY).tobytes())
            data = zstandard.ZstdCompressor().compress(pixels)
            times.append(f"{i},{i+20},{10**18+i*100000000},{out.tell()},{len(data)},{zlib.crc32(pixels):08x}")
            sof.append(f"{i},{i+20},{2000000+i*100000},0")
            out.write(data)
    (folder / "timestamps.csv").write_text("\n".join(times))
    (folder / "sof.csv").write_text("\n".join(sof))
    return path


def sdk_bag(folder, frames=3, precision=0, width=8, height=6, properties=()):
    bag = folder / "orbbec.bag"
    store = get_typestore(Stores.ROS1_NOETIC)
    times = []
    with Writer(bag) as writer:
        def custom(topic, suffix):
            return writer.add_connection("/cam/" + topic, "custom_msg/msg/OB" + suffix,
                                         msgdef="uint8[] data\n", md5sum="0"*32)
        props = custom("property", "Property")
        depth = writer.add_connection("/cam/sensor_3/frameType_3", "sensor_msgs/msg/Image", typestore=store)
        color = writer.add_connection("/cam/sensor_2/frameType_2", "sensor_msgs/msg/Image", typestore=store)
        profiles = [custom(f"streamProfileType_{i}", "StreamProfileInfo") for i in (2, 3)]
        header = bytes(16)
        writer.write(props, 100, header + struct.pack("<4I", 75, 4, precision, 4))
        for prop, data in properties:
            writer.write(props, 100, header + struct.pack("<II", prop, len(data)) + data)
        for i, conn in enumerate(profiles):
            writer.write(conn, 100, header + struct.pack(
                "<BB12f3H12fB", i+2, 8 if i else 5, *np.eye(3).flatten(), -20, 0, 0,
                width, height, 10, width, width, 3, 2, *([0]*8), 4))
        for i in range(frames):
            y, x = np.indices((height, width))
            pixels = np.full((height, width, 3), [25, 50, 200], np.uint8)
            depth_data = (1000 + i + 200*np.sin(x/15) + 100*np.cos(y/7)).astype("<u2")
            depth_data[0, 0] = 0
            depth_data[2, 3] = 1000+i
            record = {}
            for key, conn, encoding, data, step in (
                ("depth", depth, b"mono16", depth_data.tobytes(), width*2),
                ("color", color, b"mjpg", cv2.imencode(".jpg", pixels)[1].tobytes(), width),
            ):
                stamp = 2_000_000_000 + i*100_000_000 + (key == "color")*1000
                payload = struct.pack("<IIIIIII", i, *divmod(stamp, 10**9), 0, height, width, len(encoding))
                payload += encoding + struct.pack("<BII", 0, step, len(data)) + data + b"SDK extra metadata"
                writer.write(conn, stamp, payload)
                record[key] = {"device_timestamp_ns": stamp, "rx_unix_ns": 10**18+i*100000000}
            if i:
                times.append(json.dumps(record))
    bag.with_suffix(".jsonl").write_text("\n".join(times))
    return bag


def test_sensing_seek_group_and_validate(tmp_path):
    video = sensing(tmp_path / "sensing" / "camera_0")
    assert discover_sources([str(tmp_path)]) == [str(video)]
    source = open_source(str(video))
    assert source.inspect().streams[0].count == 3
    assert source.build_index()["video"][2].timestamp_ns == 2200000000
    assert source.read_frame("video", 2).value[0, 0, 0] > 175
    assert source.read_frame("video", 0).value[0, 0].tolist() == [0, 0, 0]
    with pytest.raises(OperationCancelled):
        source.read_frame("video", 1, cancel=lambda: True)
    csv = video.with_name("timestamps.csv")
    csv.write_text(csv.read_text()[:-8] + "00000000")
    with pytest.raises(ValueError, match="重新索引"):
        source.read_frame("video", 2)
    source.inspect()
    with pytest.raises(ValueError, match="CRC32"):
        source.read_frame("video", 2)


def test_orbbec_sdk_uses_device_index_and_optical_projection(tmp_path):
    source = open_source(str(sdk_bag(tmp_path)))
    try:
        info = source.inspect()
        assert [s.id for s in info.streams] == ["cloud", "color", "depth"]
        assert info.streams[1].metadata["calibration"]["T_camera_lidar"][0][3] == -.02
        assert source.build_index()["cloud"][0].record_time_ns is None
        color = source.read_frame("color", 2)
        assert color.record_time_ns == 10**18 + 200000000
        assert color.value[2, 3, 0] > 180
        cloud = source.read_frame("cloud", 0)
        assert cloud.value.xyz.shape == (47, 3)
        np.testing.assert_allclose(cloud.value.xyz[18], [0, 0, 1])
        assert source.read_frame("depth", 1).value[0, 0] == 0
    finally:
        source.close()


def test_unknown_precision_does_not_invent_metric_cloud(tmp_path):
    source = open_source(str(sdk_bag(tmp_path, precision=99)))
    info = source.inspect()
    assert info.warnings and all(s.kind == "image" for s in info.streams)
    source.close()


@pytest.mark.parametrize("properties, scale", [
    ((), .0001), (((85, b"\x00"),), None), (((85, b"\x01"), (176, struct.pack("<f", .5))), .0005),
])
def test_depth_precision_and_disparity(tmp_path, properties, scale):
    bag = sdk_bag(tmp_path, precision=3, properties=properties)
    source = open_source(str(bag))
    try:
        info = source.inspect()
        assert source.scale == scale
        if scale is None:
            assert info.warnings and all(s.kind == "image" for s in info.streams)
        else:
            for index in (1, 2, 0, 1):
                frame = source.read_frame("cloud", index)
                assert frame.value.xyz[18, 2] == pytest.approx((1000+index)*scale)
    finally:
        source.close()


def test_dense_and_empty_depth_keep_pixel_order(tmp_path):
    source = open_source(str(sdk_bag(tmp_path)))
    try:
        source.inspect()
        depth = np.arange(1, 49, dtype=">u2").reshape(6, 8)
        points = source._cloud(depth, 0).xyz
        z = np.arange(1, 49) * .001
        y, x = np.indices(depth.shape)
        expected = np.column_stack(((x.ravel()-3)*z/8, (y.ravel()-2)*z/8, z))
        np.testing.assert_allclose(points, expected, atol=1e-8)
        assert source._cloud(np.zeros_like(depth), 1).xyz.shape == (0, 3)
    finally:
        source.close()


def test_sensing_optional_clock_and_truncated_index(tmp_path):
    path = sensing(tmp_path)
    path.with_name("sof.csv").rename(path.with_name("saved_clock.csv"))
    source = open_source(str(path))
    source.inspect()
    ref = source.build_index()["video"][1]
    assert ref.timestamp_ns is None
    assert ref.record_time_ns == 10**18 + 100_000_000
    times = tmp_path / "timestamps.csv"
    times.write_text(times.read_text() + "\n3,23,1000000,1000000,100,")
    with pytest.raises(ValueError, match="第 4 帧索引越界"):
        source.inspect()
