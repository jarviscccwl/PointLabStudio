"""Random access to Sensing UYVY recordings and Orbbec SDK ROS1 bags."""

import csv
from dataclasses import replace
import json
from pathlib import Path
import struct
from threading import RLock
import zlib

import numpy as np

from core.calibration import CameraCalibration, calibration_to_dict
from core.cancellation import check_cancel
from core.io.recording_messages import _display_depth
from core.io.recording_types import FrameData, FrameRef, RecordingSource, SourceInfo, StreamInfo
from core.model.entities import CloudEntity


def is_orbbec_bag(path):
    # ROS1 writes uncompressed connection records immediately before the chunk index.
    with path.open("rb") as handle:
        header = handle.read(128)
        if not header.startswith(b"#ROSBAG V2.0\n"):
            return False
        pos = header.find(b"index_pos=")
        if pos < 0:
            return False
        handle.seek(struct.unpack_from("<Q", header, pos + 10)[0])
        records = handle.read(65536)
    return b"/cam/sensor_" in records and b"OBStreamProfileInfo" in records


class CameraSource(RecordingSource):
    def __init__(self, path):
        super().__init__(str(path))
        self.file = Path(path)
        self.files = [self.file]
        self._signature = None

    def cache_token(self):
        identity = []
        for file in self.files:
            try:
                stat = file.stat()
                identity.append((str(file), stat.st_size, stat.st_mtime_ns))
            except FileNotFoundError:
                identity.append((str(file), None, None))
        return tuple(identity)

    def _check(self, cancel):
        check_cancel(cancel)
        if self._signature != self.cache_token():
            raise ValueError("相机录包或附属文件已变化，请重新索引数据源。")

    def build_index(self, stream_ids=None, cancel=None, progress=None):
        if self.info is None:
            self.inspect(cancel)
        self._check(cancel)
        for key in stream_ids if stream_ids is not None else self._refs:
            self.index[key] = self._refs[key]
        if progress:
            progress(1.0)
        return self.index

    def _reference(self, stream_id, index, cancel):
        if stream_id not in self.index:
            self.build_index([stream_id], cancel)
        self._check(cancel)
        if not 0 <= index < len(self.index[stream_id]):
            raise IndexError("相机帧号超出范围")
        return self.index[stream_id][index]


class SensingSource(CameraSource):
    def __init__(self, path):
        super().__init__(path)
        self.metadata_file = self.file.with_name("metadata.json")
        self.times_file = self.file.with_name("timestamps.csv")
        self.sof_file = self.file.with_name("sof.csv")
        self.files.extend([self.metadata_file, self.times_file, self.sof_file])

    def inspect(self, cancel=None):
        check_cancel(cancel)
        self._signature = self.cache_token()
        self.index.clear()
        meta = json.loads(self.metadata_file.read_text(encoding="utf-8-sig"))
        self.width, self.height = int(meta["width"]), int(meta["height"])
        if (meta["pixel_format"].upper() != "UYVY" or meta["codec"].lower() != "zstd"
                or self.width % 2 or min(self.width, self.height) <= 0
                or self.width * self.height > 64_000_000):
            raise ValueError("需要偶数宽度的 UYVY / Zstd 相机视频。")
        sof = {}
        if self.sof_file.is_file():
            with self.sof_file.open(encoding="utf-8-sig", newline="") as source:
                for row in csv.DictReader(source):
                    check_cancel(cancel)
                    sof[(row["index"], row["sequence"])] = int(row["sof_us"]) * 1000
        size = self.file.stat().st_size
        frames = []
        previous = 0
        with self.times_file.open(encoding="utf-8-sig", newline="") as source:
            for row in csv.DictReader(source):
                check_cancel(cancel)
                offset, length = int(row["offset"]), int(row["length"])
                if offset < previous or length <= 0 or offset + length > size:
                    raise ValueError(f"第 {len(frames)+1} 帧索引越界或视频不完整。")
                previous = offset + length
                device = sof.get((row["index"], row["sequence"]))
                crc = int(row["crc32"], 16) if row.get("crc32") else None
                frames.append(FrameRef(len(frames), device, int(row["rx_unix_ns"]),
                                       (offset, length, crc, int(row["sequence"]))))
        if not frames:
            raise ValueError("timestamps.csv 中没有视频帧。")
        self._check(cancel)
        self._refs = {"video": frames}
        name = self.file.parent.name
        direction = meta.get("direction", "")
        stream = StreamInfo("video", f"森云 · {direction or name}", "image", "UYVY / Zstd",
                            len(frames), frames[0].record_time_ns, frames[-1].record_time_ns,
                            metadata=meta)
        group = self.file.parent.parent
        if group.name.casefold() == "sensing":
            group = group.parent
        self.info = SourceInfo(self.path, "森云 Sensing", [stream], stream.start_ns,
                               stream.end_ns, size, metadata={"capture_directory": str(group)})
        return self.info

    def read_frame(self, stream_id, index, cancel=None):
        import cv2
        import zstandard as zstd

        ref = self._reference(stream_id, index, cancel)
        offset, length, crc, sequence = ref.locator
        expected = self.width * self.height * 2
        if length > 2 * expected + 1024:
            raise ValueError("压缩帧过大，请检查视频尺寸和索引。")
        with self.file.open("rb") as handle:
            handle.seek(offset)
            data = handle.read(length)
        check_cancel(cancel)
        try:
            size = zstd.frame_content_size(data)
            if size not in (-1, expected):
                raise ValueError("解压尺寸与视频分辨率不一致。")
            pixels = zstd.ZstdDecompressor().decompress(
                data, max_output_size=expected, allow_extra_data=False)
        except zstd.ZstdError as exc:
            raise ValueError(f"第 {index+1} 帧 Zstd 解压失败。") from exc
        if len(pixels) != expected or (crc is not None and zlib.crc32(pixels) != crc):
            raise ValueError(f"第 {index+1} 帧尺寸或 CRC32 校验失败。")
        uyvy = np.frombuffer(pixels, np.uint8).reshape(self.height, self.width, 2)
        rgb = cv2.cvtColor(uyvy, cv2.COLOR_YUV2RGB_UYVY)
        return FrameData("image", rgb, ref.timestamp_ns, ref.record_time_ns,
                         self.file.parent.name, {"encoding": "UYVY", "sequence": sequence,
                                                 "shape": list(rgb.shape)})


def _ros_payload(raw):
    # ROS1 Header: sequence, seconds, nanoseconds, frame_id length, frame_id.
    return memoryview(raw)[16 + struct.unpack_from("<I", raw, 12)[0]:]


def _sdk_image(raw):
    # SDK appends device metadata after the standard Image.data array.
    payload = _ros_payload(raw)
    h, w, count = struct.unpack_from("<III", payload)
    encoding = bytes(payload[12:12+count]).decode("ascii").lower()
    big, step, size = struct.unpack_from("<BII", payload, 12+count)
    data = payload[21+count:21+count+size]
    if len(data) != size or not h or not w:
        raise ValueError("奥比图像数据不完整。")
    if encoding in ("mjpg", "mjpeg", "jpeg"):
        import cv2

        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None or image.shape[:2] != (h, w):
            raise ValueError("奥比 MJPEG 图像解码失败。")
        return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
    if encoding not in ("mono16", "16uc1", "y16") or step < w*2 or size < (h-1)*step + w*2:
        raise ValueError(f"无法读取奥比图像编码或步长：{encoding}。")
    return np.ndarray((h, w), dtype=">u2" if big else "<u2", buffer=data, strides=(step, 2))


def _profile(raw):
    data = _ros_payload(raw)
    if len(data) != 105:
        raise ValueError("无法识别奥比流参数版本。")
    stream, fmt, *values = struct.unpack_from("<BB12f3H12fB", data)
    width, height, _fps, fx, fy, cx, cy = values[12:19]
    k1, k2, k3, k4, k5, k6, p1, p2 = values[19:27]
    matrix = [[fx, 0, cx], [0, fy, cy], [0, 0, 1]]
    model = values[27]
    if model == 0:
        cal = CameraCalibration(matrix, [], width, height)
    elif model in (3, 4):
        distortion = [k1, k2, p1, p2, k3, k4, k5, k6]
        cal = (CameraCalibration(matrix, distortion, width, height, "rational_polynomial")
               if model == 4 else CameraCalibration(matrix, distortion[:5], width, height))
    elif model == 5:
        cal = CameraCalibration(matrix, [k1, k2, k3, k4], width, height, "equidistant")
    else:
        raise ValueError(f"暂不支持奥比畸变模型 {model}，忽略该路包内参数。")
    transform = np.eye(4)
    transform[:3, :3] = np.reshape(values[:9], (3, 3))
    transform[:3, 3] = np.array(values[9:12]) / 1000
    return stream, fmt, cal, transform


def _depth_unit(properties):
    if 85 in properties and not any(properties[85]):
        return None  # Hardware disparity conversion disabled. Y16 may hold disparity.
    levels = (1, .8, .4, .1, .2, .5, .05)
    if 176 in properties:
        unit = struct.unpack_from("<f", properties[176])[0]
        if np.isfinite(unit) and unit > 0:
            return unit / 1000
    if 75 in properties:
        level = struct.unpack_from("<I", properties[75])[0]
        if level < len(levels):
            return levels[level] / 1000
    return None


class OrbbecSource(CameraSource):
    TOPICS = {"/cam/sensor_2/frameType_2": "color", "/cam/sensor_3/frameType_3": "depth"}

    def __init__(self, path):
        super().__init__(path)
        self.sidecar = self.file.with_suffix(".jsonl")
        self.files.append(self.sidecar)
        self._reader = None
        self._cursors = {}
        self._lock = RLock()
        self._rays = None

    def _times(self, cancel):
        times = {"color": {}, "depth": {}}
        if self.sidecar.is_file():
            with self.sidecar.open(encoding="utf-8-sig") as source:
                for line in source:
                    check_cancel(cancel)
                    record = json.loads(line)
                    for key in times:
                        frame = record.get(key)
                        if frame:
                            times[key][int(frame["device_timestamp_ns"])] = int(frame["rx_unix_ns"])
        return times

    def inspect(self, cancel=None):
        from rosbags.rosbag1 import Reader

        self.close()
        self._signature = self.cache_token()
        self.index.clear()
        self._refs = {}
        self._connections = {}
        profiles, props, warnings = {}, {}, []
        times = self._times(cancel)
        use_rx = any(times.values())
        with Reader(self.file) as reader:
            for conn in reader.connections:
                check_cancel(cancel)
                if conn.topic in self.TOPICS:
                    key = self.TOPICS[conn.topic]
                    self._connections[key] = conn.id
                    refs = []
                    ordinal = 0
                    for item in reader.indexes[conn.id]:
                        ordinal = ordinal + 1 if refs and refs[-1].timestamp_ns == item.time else 0
                        record = times[key].get(item.time) if use_rx else item.time
                        refs.append(FrameRef(len(refs), item.time, record, ordinal))
                    if refs:
                        self._refs[key] = refs
                elif conn.msgtype.endswith("/OBStreamProfileInfo"):
                    for _, _, raw in reader.messages(connections=[conn]):
                        try:
                            sensor, fmt, cal, transform = _profile(raw)
                            profiles[sensor] = (fmt, cal, transform)
                        except ValueError as exc:
                            warnings.append(str(exc))
                elif conn.topic == "/cam/property":
                    for _, _, raw in reader.messages(connections=[conn]):
                        data = _ros_payload(raw)
                        if len(data) < 8:
                            continue
                        prop, size = struct.unpack_from("<II", data)
                        sizes = (1, 4) if prop == 85 else (4,)
                        if prop in (75, 85, 176) and size in sizes and len(data) >= 8 + size:
                            props[prop] = data[8:8+size]
        if not self._refs:
            raise ValueError("未发现支持的奥比彩色或深度数据流。")
        self.scale = _depth_unit(props)
        self.depth_calibration = None
        color = profiles[2][1] if 2 in profiles else None
        if "depth" in self._refs:
            if 3 in profiles and self.scale and profiles[3][0] == 8:
                _, self.depth_calibration, transform = profiles[3]
                self._refs["cloud"] = self._refs["depth"]
                if color is not None:
                    try:
                        color = replace(color, T_camera_lidar=transform)
                    except ValueError:
                        warnings.append("深度到彩色外参无效，仅使用内参。")
            else:
                warnings.append("缺少 Y16 深度参数或深度单位，仅显示深度图。")
        streams = []
        for key, label, encoding in (("cloud", "深度点云", "XYZ"), ("color", "彩色", "MJPEG"),
                                     ("depth", "深度图", "Y16")):
            if key not in self._refs:
                continue
            refs = self._refs[key]
            stamps = [ref.record_time_ns for ref in refs if ref.record_time_ns is not None]
            meta = {"role": key}
            if key == "color" and color is not None:
                meta["calibration"] = calibration_to_dict(color)
            streams.append(StreamInfo(key, "奥比 · " + label,
                                      "pointcloud" if key == "cloud" else "image", encoding,
                                      len(refs), min(stamps, default=None), max(stamps, default=None), meta))
        self._check(cancel)
        self.info = SourceInfo(self.path, "奥比 Orbbec SDK", streams,
                               min((s.start_ns for s in streams if s.start_ns is not None), default=None),
                               max((s.end_ns for s in streams if s.end_ns is not None), default=None),
                               self.file.stat().st_size, warnings)
        return self.info

    def _read(self, key, ref):
        from rosbags.rosbag1 import Reader

        with self._lock:
            if self._reader is None:
                reader = Reader(self.file)
                reader.open()
                self._reader = reader
            # Reader.messages scans the connection index from the start on each seek.
            position, cursor = self._cursors.get(key, (-1, None))
            if ref.index != position:
                conn = next(c for c in self._reader.connections if c.id == self._connections[key])
                cursor = self._reader.messages(connections=[conn], start=ref.timestamp_ns)
                for _ in range(ref.locator):
                    next(cursor, None)
            message = next(cursor, None)
            if message is None or message[1] != ref.timestamp_ns:
                raise ValueError("找不到对应的奥比图像帧。")
            self._cursors[key] = (ref.index + 1, cursor)
            return message[2]

    def _cloud(self, depth, index):
        cal = self.depth_calibration
        if depth.shape != (cal.height, cal.width) or depth.dtype.itemsize != 2:
            raise ValueError("深度分辨率或编码与相机参数不符。")
        if self._rays is None:
            v, u = np.indices(depth.shape, dtype=np.float32)
            if np.any(cal.D) or cal.distortion_model == "equidistant":
                import cv2

                pixels = np.stack((u, v), axis=-1).reshape(-1, 1, 2)
                undistort = cv2.fisheye.undistortPoints if cal.distortion_model == "equidistant" else cv2.undistortPoints
                self._rays = undistort(pixels, cal.K, cal.D).reshape(-1, 2)
            else:
                u = (u - float(cal.K[0, 2])) / float(cal.K[0, 0])
                v = (v - float(cal.K[1, 2])) / float(cal.K[1, 1])
                self._rays = np.stack((u, v), axis=-1).reshape(-1, 2)
        values, rays = depth.ravel(), self._rays
        if not values.all():
            valid = np.flatnonzero(values)
            values = values[valid]
            rays = rays.take(valid, axis=0, mode="clip")
        xyz = np.empty((len(values), 3), dtype=np.float32)
        np.multiply(values, np.float32(self.scale), out=xyz[:, 2])
        np.multiply(rays[:, 0], xyz[:, 2], out=xyz[:, 0])
        np.multiply(rays[:, 1], xyz[:, 2], out=xyz[:, 1])
        return CloudEntity(name=f"奥比深度 · {index+1}", xyz=xyz)

    def read_frame(self, stream_id, index, cancel=None):
        ref = self._reference(stream_id, index, cancel)
        key = "depth" if stream_id == "cloud" else stream_id
        value = _sdk_image(self._read(key, ref))
        check_cancel(cancel)
        meta = {"encoding": "MJPEG" if key == "color" else "Y16", "shape": list(value.shape)}
        if key == "depth":
            meta["depth_unit_m"] = self.scale
            if stream_id == "cloud":
                value = self._cloud(value, index)
            else:
                value = _display_depth(value)
                meta["depth_display"] = True
        return FrameData("pointcloud" if stream_id == "cloud" else "image", value,
                         ref.timestamp_ns, ref.record_time_ns, f"camera_{key}_optical_frame", meta)

    def close(self):
        with self._lock:
            self._cursors.clear()
            if self._reader:
                self._reader.close()
                self._reader = None
            self._rays = None
