"""原生点云格式读写（PLY / PCD / 文本）。

目标：无损保留命名标量场（intensity、labels、自定义字段）与颜色，
避免 "导出时把伪彩色烘进 RGB、丢掉 intensity" 的数据损坏。

- PLY：binary_little_endian，任意 float 标量属性 + uchar RGB
- PCD：binary / ascii，保留 F/U/I 类型、精度与 COUNT 向量字段，rgb 用打包 float
- 文本：首行注释声明列名，后续 x y z + 标量列
"""

from __future__ import annotations

import os
from typing import Optional

import numpy as np

from core.model.entities import CloudEntity, ScalarField
from core.io.output import output_blocks

_PLY_TYPES = {
    "char": "i1", "int8": "i1",
    "uchar": "u1", "uint8": "u1",
    "short": "i2", "int16": "i2",
    "ushort": "u2", "uint16": "u2",
    "int": "i4", "int32": "i4",
    "uint": "u4", "uint32": "u4",
    "float": "f4", "float32": "f4",
    "double": "f8", "float64": "f8",
}
_PCD_TYPES = {"F": "f", "U": "u", "I": "i"}

_XYZ_NAMES = {"x", "y", "z"}


# ---------------- 通用字段提取 ----------------

def _scalar_fields(entity: CloudEntity):
    """返回标量列的视图，分块写出时再转换精度。"""
    out = []
    for name, field in entity.fields.items():
        data = np.asarray(field.data)
        if field.kind == "color" or data.ndim != 1:
            continue
        out.append((name, data))
    return out


def _rgb(entity: CloudEntity) -> Optional[np.ndarray]:
    field = entity.fields.get("rgb")
    if field is None:
        return None
    data = np.asarray(field.data)
    if data.ndim != 2 or data.shape[1] < 3:
        return None
    return data[:, :3]


def _color_scale(rgb):
    # 整数 0/1 是很暗的字节颜色，只有浮点颜色才可能归一化。
    if rgb is not None and rgb.dtype.kind == "f" and rgb.max(initial=0) <= 1.5:
        return 255.
    return 1.


def _normals(entity: CloudEntity) -> Optional[np.ndarray]:
    field = entity.fields.get("normal")
    if field is None:
        return None
    data = np.asarray(field.data)
    return data if data.ndim == 2 and data.shape[1] >= 3 else None


def _make_entity(name: str, path: str, xyz: np.ndarray, fields: dict, info: str) -> CloudEntity:
    return CloudEntity(name=name, path=path, xyz=np.asarray(xyz, dtype=np.float32),
                       fields=fields, dim_hint=3 + len(fields), info=info)


def _write_binary(stream, columns, dtype, rgb, progress, cancel, *, packed=False):
    """按记录宽度限制暂存区；整片点云共用一个颜色比例。"""
    count = len(columns[0][1])
    scale = _color_scale(rgb)
    size = min(131072, max(1, (4 * 1024**2) // dtype.itemsize))
    buffer = np.empty(min(size, count), dtype=dtype)
    for part in output_blocks(count, size, progress, cancel):
        rows = buffer[:part.stop - part.start]
        for name, data in columns:
            rows[name] = data[part].reshape(rows[name].shape)
        if rgb is not None:
            colors = np.asarray(rgb[part], dtype=np.float32) * scale
            np.clip(colors, 0, 255, out=colors)
            if packed:
                # PCD 的 float32 rgb 实际保存 0x00RRGGBB 的位模式。
                r, g, b = colors.astype(np.uint32).T
                rows["rgb"].view("<u4")[:] = (r << 16) | (g << 8) | b
            else:
                rows["red"], rows["green"], rows["blue"] = colors.T
        stream.write(rows.view(np.uint8))


def _binary_table(stream, dtype, count, kind):
    """只映射顶点记录，各列转换到独立数组后即可释放文件。"""
    offset = stream.tell()
    remaining = os.fstat(stream.fileno()).st_size - offset
    if not dtype.itemsize or count < 0 or count * dtype.itemsize > remaining:
        raise ValueError(f"{kind} 点数与实际数据长度不符")
    if not count:
        return np.empty(0, dtype=dtype)
    return np.memmap(stream, mode="r", dtype=dtype, offset=offset, shape=(count,))


# ---------------- PLY ----------------

def write_ply(entity: CloudEntity, path: str, *, progress=None, cancel=None) -> None:
    xyz = np.asarray(entity.xyz)
    n = xyz.shape[0]
    scalars = _scalar_fields(entity)
    rgb = _rgb(entity)
    normals = _normals(entity)

    columns = [(axis, xyz[:, i]) for i, axis in enumerate("xyz")] + scalars
    if normals is not None:
        columns.extend(("n" + axis, normals[:, i]) for i, axis in enumerate("xyz"))
    props = [(name, "f4") for name, _ in columns]
    if rgb is not None:
        props += [("red", "u1"), ("green", "u1"), ("blue", "u1")]
    for name, _ in props:
        if not name or any(c.isspace() for c in name) or "\x00" in name:
            raise ValueError(f"PLY 字段名称无效：{name!r}")
    if any(len(data) != n for _, data in columns) or (rgb is not None and len(rgb) != n):
        raise ValueError("PLY 字段长度与点数不一致")
    dtype = np.dtype([(name, "<" + dt) for name, dt in props])

    with open(path, "wb") as f:
        f.write(b"ply\nformat binary_little_endian 1.0\n")
        f.write(f"element vertex {n}\n".encode())
        for name, code in props:
            kind = "uchar" if code == "u1" else "float"
            f.write(f"property {kind} {name}\n".encode())
        f.write(b"end_header\n")

        _write_binary(f, columns, dtype, rgb, progress, cancel)


def read_ply(path: str) -> CloudEntity:
    with open(path, "rb") as f:
        if f.readline().strip() != b"ply":
            raise ValueError("不是 PLY 文件")
        fmt = "ascii"
        elements = []          # [name, count, [(prop, dtype)]]
        while True:
            line = f.readline()
            if not line:
                raise ValueError("PLY 头不完整")
            parts = line.decode("utf-8", "replace").split()
            if not parts:
                continue
            key = parts[0]
            if key == "format":
                fmt = parts[1]
            elif key == "element":
                elements.append([parts[1], int(parts[2]), []])
            elif key == "property" and elements:
                elements[-1][2].append((parts[-1], parts[1]))
            elif key == "end_header":
                break

        if not elements or elements[0][0] != "vertex":
            raise ValueError("PLY 缺少 vertex 元素")
        vname, count, props = elements[0]
        props = [(n, _PLY_TYPES.get(t, "f4")) for n, t in props]

        if fmt.startswith("binary"):
            endian = "<" if "little" in fmt else ">"
            dtype = np.dtype([(n, endian + t) for n, t in props])
            table = _binary_table(f, dtype, count, "PLY")
        else:
            if count <= 0:
                raise ValueError("PLY 顶点为空")
            table = np.loadtxt(f, dtype=np.float64, ndmin=2, max_rows=count)
            if table.shape != (count, len(props)):
                raise ValueError("PLY 顶点数量或字段数与实际数据不符")

    if table.dtype.names:
        names = list(table.dtype.names)
        index = {name: i for i, name in enumerate(names)}

        def get(name: str):
            return np.asarray(table[name]) if name in index else None
    else:
        names = [p[0] for p in props]
        index = {name: i for i, name in enumerate(names)}

        def get(name: str):
            return table[:, index[name]] if name in index else None

    xyz = np.stack([get("x"), get("y"), get("z")], axis=1, dtype=np.float32)
    fields = {}

    channels = next((keys for keys in (("red", "green", "blue"), ("r", "g", "b"))
                     if all(k in index for k in keys)), ())
    if channels:
        rgb = np.stack([get(k) for k in channels], axis=1, dtype=np.float32)
        types = dict(props)
        if all(types[k] == "u1" for k in channels) or rgb.max(initial=0.0) > 1.5:
            rgb /= 255.0
        fields["rgb"] = ScalarField("rgb", rgb, kind="color")

    for name in names:
        key = name.lower()
        if key in _XYZ_NAMES or name in channels or key.startswith("normal_") or key in {"nx", "ny", "nz"}:
            continue
        # 不让单个字段的视图长期持有整个二进制文件。
        data = np.array(get(name), dtype=np.float32, copy=True)
        fields[name] = ScalarField(name, data)

    normals = None
    if all(get(k) is not None for k in ("nx", "ny", "nz")):
        normals = np.stack([get("nx"), get("ny"), get("nz")], axis=1, dtype=np.float32)
    elif all(get("normal_" + k) is not None for k in "xyz"):
        normals = np.stack([get("normal_" + k) for k in "xyz"], axis=1, dtype=np.float32)
    if normals is not None:
        fields["normal"] = ScalarField("normal", normals, kind="normal")

    return _make_entity(os.path.basename(path), path, xyz, fields, f"ply {fmt}")


# ---------------- PCD ----------------

def write_pcd(entity: CloudEntity, path: str, *, progress=None, cancel=None) -> None:
    xyz = np.asarray(entity.xyz)
    n = xyz.shape[0]
    rgb_data, normal_data = entity.field("rgb"), entity.field("normal")
    rgb = np.asarray(rgb_data) if np.shape(rgb_data) == (n, 3) else None
    normals = (np.asarray(normal_data) if normal_data is not None and np.shape(normal_data) == (n, 3) else None)
    properties = [(axis, xyz[:, index]) for index, axis in enumerate("xyz")]
    for name, field in entity.fields.items():
        if name == "rgb" and rgb is not None or name == "normal" and normals is not None:
            continue
        properties.append((name, np.asarray(field.data)))
    if normals is not None:
        properties.extend((name, normals[:, index]) for index, name in enumerate(("normal_x", "normal_y", "normal_z")))
    names, sizes, types, counts, descriptors = [], [], [], [], []
    for name, data in properties:
        if (not name or not name.isascii() or any(char.isspace() for char in name)
                or "\x00" in name or name in names):
            raise ValueError(f"PCD 字段名称无效或重复：{name!r}")
        if data.ndim not in (1, 2) or len(data) != n or data.dtype.kind not in "biuf":
            raise ValueError(f"PCD 字段必须是每点的数值或数值向量：{name}")
        count = 1 if data.ndim == 1 else data.shape[1]
        if count < 1:
            raise ValueError(f"PCD 字段向量不能为空：{name}")
        dtype = np.dtype("<f4") if name in _XYZ_NAMES else data.dtype.newbyteorder("<")
        if dtype.kind == "b":
            dtype = np.dtype("u1")
        if dtype.kind == "f" and dtype.itemsize < 4:
            dtype = np.dtype("<f4")
        if dtype.itemsize not in (1, 2, 4, 8):
            raise ValueError(f"PCD 不支持此字段精度：{name}")
        names.append(name)
        sizes.append(str(dtype.itemsize))
        types.append({"f": "F", "u": "U", "i": "I"}[dtype.kind])
        counts.append(str(count))
        descriptors.append((name, dtype) if count == 1 else (name, dtype, (count,)))
    if rgb is not None:
        names.append("rgb")
        sizes.append("4")
        types.append("F")
        counts.append("1")
        descriptors.append(("rgb", "<f4"))
    dtype = np.dtype(descriptors)
    with open(path, "wb") as f:
        header = [
            "# .PCD v0.7 - Point Cloud Data file format",
            "VERSION 0.7",
            "FIELDS " + " ".join(names),
            "SIZE " + " ".join(sizes),
            "TYPE " + " ".join(types),
            "COUNT " + " ".join(counts),
            f"WIDTH {n}", "HEIGHT 1", "VIEWPOINT 0 0 0 1 0 0 0",
            f"POINTS {n}", "DATA binary",
        ]
        f.write(("\n".join(header) + "\n").encode())

        _write_binary(f, properties, dtype, rgb, progress, cancel, packed=True)


def read_pcd(path: str) -> CloudEntity:
    header = {}
    with open(path, "rb") as f:
        while True:
            line = f.readline()
            if not line:
                raise ValueError("PCD 头不完整")
            text = line.decode("ascii", "ignore").strip()
            if not text or text.startswith("#"):
                continue
            key, value = text.split(maxsplit=1)
            header[key.upper()] = value
            if key.upper() == "DATA":
                fmt = value.lower()
                break
        names = header["FIELDS"].split()
        sizes = [int(v) for v in header.get("SIZE", "4 " * len(names)).split()]
        types = header.get("TYPE", "F " * len(names)).split()
        counts = [int(v) for v in header.get("COUNT", "1 " * len(names)).split()]
        n = (int(header["POINTS"]) if "POINTS" in header else
             int(header.get("WIDTH", 0)) * int(header.get("HEIGHT", 1)))
        if (not names or len(set(names)) != len(names) or n < 0
                or not len(names) == len(sizes) == len(types) == len(counts)):
            raise ValueError("PCD 字段定义不完整或重复")

        rows = []
        for name, size, kind, count in zip(names, sizes, types, counts):
            code = _PCD_TYPES.get(kind.upper())
            if code is None or count < 1 or size not in (1, 2, 4, 8) or code == "f" and size not in (4, 8):
                raise ValueError("PCD 字段类型、长度或 COUNT 无效")
            dtype = np.dtype(f"<{code}{size}")
            rows.append((name, dtype) if count == 1 else (name, dtype, (count,)))
        dtype = np.dtype(rows)

        if fmt == "ascii":
            table = np.loadtxt(f, dtype=dtype, ndmin=1, max_rows=n or None)
        elif fmt == "binary":
            if not n:
                n, remainder = divmod(os.fstat(f.fileno()).st_size - f.tell(), dtype.itemsize)
                if remainder:
                    raise ValueError("PCD 二进制记录不完整")
            table = _binary_table(f, dtype, n, "PCD")
        else:
            raise ValueError(f"PCD 原生读取暂不支持 DATA {fmt}")
        if n and len(table) != n:
            raise ValueError("PCD 点数与实际数据长度不符")

    index = {name: i for i, name in enumerate(names)}

    def get(name: str):
        if name not in index:
            return None
        return np.asarray(table[name])

    xyz = np.stack([get("x"), get("y"), get("z")], axis=1, dtype=np.float32)
    fields = {}
    packed_rgb = ("rgb" in index and counts[index["rgb"]] == 1 and sizes[index["rgb"]] == 4)
    if packed_rgb:
        packed = get("rgb").view("<u4")
        rgb = np.empty((len(packed), 3), dtype=np.float32)
        for channel, shift in enumerate((16, 8, 0)):
            rgb[:, channel] = (packed >> shift) & 0xFF
        rgb /= 255.
        fields["rgb"] = ScalarField("rgb", rgb, kind="color")

    skip = {"x", "y", "z", "normal_x", "normal_y", "normal_z"}
    if packed_rgb:
        skip.add("rgb")
    for name in names:
        if name.lower() in skip:
            continue
        fields[name] = ScalarField(name, np.array(get(name), copy=True))

    if get("normal_x") is not None:
        normals = np.stack([get("normal_x"), get("normal_y"), get("normal_z")], axis=1)
        fields["normal"] = ScalarField("normal", normals, kind="normal")

    return _make_entity(os.path.basename(path), path, xyz, fields, f"pcd {fmt}")


# ---------------- 文本 ----------------

def write_text(entity: CloudEntity, path: str, *, progress=None, cancel=None) -> None:
    _write_text_rows(entity, path, _scalar_fields(entity), progress, cancel, pts=False)


def write_pts(entity: CloudEntity, path: str, *, progress=None, cancel=None) -> None:
    """标准 PTS：首行点数，随后 x y z [intensity] r g b。"""
    intensity = entity.field("intensity")
    columns = [] if intensity is None else [("intensity", np.asarray(intensity).reshape(-1))]
    _write_text_rows(entity, path, columns, progress, cancel, pts=True)


def _write_text_rows(entity, path, scalars, progress, cancel, *, pts):
    xyz = np.asarray(entity.xyz)
    rgb = _rgb(entity)
    scale = _color_scale(rgb)
    sep = "," if os.path.splitext(path)[1].lower() == ".csv" else " "
    names = ["x", "y", "z"] + [name for name, _ in scalars]
    formats = ["%.6f"] * len(names)
    if rgb is not None:
        names.extend(("r", "g", "b"))
        formats.extend(["%d"] * 3)
    if any(len(data) != len(xyz) for _, data in scalars) or (rgb is not None and len(rgb) != len(xyz)):
        raise ValueError("文本字段长度与点数不一致")
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        if pts:
            f.write(f"{len(xyz)}\n")
        elif sep != ",":
            f.write("# columns: " + " ".join(names) + "\n")
        for part in output_blocks(len(xyz), 8192, progress, cancel):
            columns = [xyz[part]] + [data[part] for _, data in scalars]
            if rgb is not None:
                colors = np.asarray(rgb[part], dtype=np.float32) * scale
                np.clip(colors, 0, 255, out=colors)
                columns.append(np.rint(colors))
            np.savetxt(f, np.column_stack(columns), fmt=formats, delimiter=sep)


def read_text(path: str, ext: str) -> CloudEntity:
    ext = ext.lower()
    delimiter = "," if ext == ".csv" else None
    columns = None
    with open(path, "r", encoding="utf-8", errors="ignore") as f:
        first = f.readline()
    skip_rows = 0
    if ext == ".pts":
        head = first.strip().split()
        if len(head) == 1 and head[0].isdigit():
            skip_rows = 1
    if first.startswith("#"):
        if "columns:" in first:
            columns = first.split("columns:", 1)[1].split()

    array = np.loadtxt(path, dtype=np.float32, delimiter=delimiter,
                       comments="#", ndmin=2, skiprows=skip_rows)
    if array.shape[1] < 3:
        raise ValueError(f"文本点云不是 Nx3+: shape={array.shape}")

    ncols = array.shape[1]
    if columns and len(columns) == ncols:
        index = {name.lower(): i for i, name in enumerate(columns)}
        xyz = np.stack([array[:, index["x"]], array[:, index["y"]], array[:, index["z"]]], axis=1)
        fields = {}
        for name in columns:
            key = name.lower()
            if key in _XYZ_NAMES:
                continue
            data = array[:, index[key]]
            if key in {"r", "g", "b"}:
                continue
            fields[name] = ScalarField(name, data)
        if all(k in index for k in ("r", "g", "b")):
            rgb = np.stack([array[:, index[k]] for k in ("r", "g", "b")], axis=1)
            fields["rgb"] = ScalarField("rgb", rgb / 255.0 if rgb.max() > 1.5 else rgb, kind="color")
        return _make_entity(os.path.basename(path), path, xyz, fields, f"text {ncols} cols")

    xyz = array[:, :3]
    fields = {}
    if ext == ".pts" and ncols >= 7:
        fields["intensity"] = ScalarField("intensity", array[:, 3])
        color = array[:, 4:7]
    else:
        if ncols >= 4:
            fields["intensity"] = ScalarField("intensity", array[:, 3])
        color = array[:, 3:6] if ncols >= 6 else None
    if color is not None:
        fields["rgb"] = ScalarField("rgb", color / 255.0 if color.max() > 1.5 else color, kind="color")
    return _make_entity(os.path.basename(path), path, xyz, fields, f"text {ncols} cols")
