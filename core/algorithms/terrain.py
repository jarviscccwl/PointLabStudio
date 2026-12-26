"""Metric XY rasters and signed changes. Rows are stored from low to high Y."""

from dataclasses import dataclass

import numpy as np

from core.cancellation import check_cancel


def _points(xyz):
    xyz = np.asarray(xyz)
    if xyz.ndim != 2 or xyz.shape[1] != 3:
        raise ValueError("需要 XYZ 三维点云。")
    valid = np.isfinite(xyz).all(axis=1)
    if not valid.any():
        raise ValueError("没有有效的 XYZ 坐标。")
    return (xyz, slice(None)) if valid.all() else (xyz[valid], valid)


@dataclass(frozen=True)
class Grid:
    ix: int
    iy: int
    width: int
    height: int
    step: float

    @classmethod
    def covering(cls, arrays, step):
        if not np.isfinite(step) or step <= 0:
            raise ValueError("网格边长必须为正数。")
        lower, upper = [], []
        for axis in (0, 1):
            low = max(float(a[:, axis].min()) for a in arrays)
            high = min(float(a[:, axis].max()) for a in arrays)
            if max(abs(low), abs(high)) / step >= 2**52:
                raise ValueError("网格过细，请检查坐标量级或增大边长。")
            lower.append(int(np.floor(low / step)))
            upper.append(int(np.floor(high / step)))
        width, height = (high-low+1 for low, high in zip(lower, upper))
        if width <= 0 or height <= 0:
            raise ValueError("两期点云在 XY 平面没有共同网格，请检查坐标系。")
        if width * height > 4_194_304 or max(width, height) > 32768:
            raise ValueError(f"网格过大（{width:,} × {height:,}），请增大边长或先裁切感兴趣区域。")
        return cls(*lower, width, height, step)

    def indices(self, points):
        x = np.floor(points[:, 0].astype(np.float64) / self.step) - self.ix
        y = np.floor(points[:, 1].astype(np.float64) / self.step) - self.iy
        inside = (x >= 0) & (x < self.width) & (y >= 0) & (y < self.height)
        if inside.all():
            inside = slice(None)
        return (y[inside].astype(np.intp) * self.width + x[inside].astype(np.intp)), inside

    def raster(self, xyz, statistic, indices=None):
        keys, inside = self.indices(xyz) if indices is None else indices
        if not len(keys):
            raise ValueError("两期点云的共同网格内没有采样点，请检查数据覆盖范围。")
        values = xyz[inside, 2]
        size = self.width * self.height
        count = np.bincount(keys, minlength=size)
        if statistic == "mean":
            z = np.bincount(keys, weights=values, minlength=size)
            np.divide(z, count, out=z, where=count > 0)
        elif statistic in ("min", "max"):
            z = np.full(size, np.inf if statistic == "min" else -np.inf)
            op = np.minimum if statistic == "min" else np.maximum
            op.at(z, keys, values)
        else:
            raise ValueError("格内统计须为平均值、最低点或最高点。")
        z[count == 0] = np.nan
        return z.reshape(self.height, self.width), count.astype(np.uint32).reshape(self.height, self.width)


@dataclass
class TerrainResult:
    grid: Grid
    elevation: np.ndarray
    reference: np.ndarray
    delta: np.ndarray
    samples: np.ndarray
    threshold: float
    area: float
    fill: float
    cut: float
    changed_area: float

    def centers(self):
        y, x = np.nonzero(np.isfinite(self.delta))
        xyz = np.empty((len(x), 3), np.float32)
        xyz[:, 0] = (self.grid.ix + x + .5) * self.grid.step
        xyz[:, 1] = (self.grid.iy + y + .5) * self.grid.step
        xyz[:, 2] = self.elevation[y, x]
        return xyz, (y, x)

    def ascii_rows(self, layer="delta"):
        data = {"delta": self.delta, "elevation": self.elevation, "reference": self.reference}[layer]
        g = self.grid
        nodata = -9999
        if np.any(data == nodata):
            nodata = min(nodata, int(np.nanmin(data))) - 1
        yield (f"NCOLS {g.width}\nNROWS {g.height}\nXLLCORNER {g.ix*g.step:.15g}\n"
               f"YLLCORNER {g.iy*g.step:.15g}\nCELLSIZE {g.step:.15g}\nNODATA_VALUE {nodata}\n")
        for row in data[::-1]:
            yield " ".join(np.char.mod("%.12g", np.where(np.isfinite(row), row, nodata))) + "\n"


def compare_terrain(current, reference, *, step=.5, statistic="mean", threshold=0.,
                    min_points=1, progress=None, cancel=None):
    """Positive change means material added since the reference epoch."""
    check_cancel(cancel)
    if not np.isfinite(threshold) or threshold < 0 or min_points < 1:
        raise ValueError("忽略高差须为非负数，每格最少点数须为正数。")
    current, _ = _points(current)
    constant = np.isscalar(reference)
    if constant:
        if not np.isfinite(reference):
            raise ValueError("参考平面高程无效。")
    else:
        reference, _ = _points(reference)
    grid = Grid.covering([current] if constant else [current, reference], step)
    if progress:
        progress(.12)
    check_cancel(cancel)
    measured, samples = grid.raster(current, statistic)
    if progress:
        progress(.46)
    check_cancel(cancel)
    valid = samples >= min_points
    if constant:
        baseline = np.full(measured.shape, reference, np.float64)
    else:
        baseline, counts = grid.raster(reference, statistic)
        valid &= counts >= min_points
    if not valid.any():
        raise ValueError("没有同时满足点数要求的网格。请调大网格或检查两期点云是否对齐。")
    if progress:
        progress(.82)
    check_cancel(cancel)
    measured[~valid] = np.nan
    baseline[~valid] = np.nan
    delta = measured - baseline
    cell_area = step**2
    positive = delta > threshold
    negative = delta < -threshold
    fill = float(delta[positive].sum() * cell_area)
    cut = float(-delta[negative].sum() * cell_area)
    area = float(np.count_nonzero(valid) * cell_area)
    changed = float((np.count_nonzero(positive) + np.count_nonzero(negative)) * cell_area)
    if progress:
        progress(1.)
    return TerrainResult(grid, measured, baseline, delta, samples, threshold, area, fill, cut, changed)


def progressive_ground(xyz, step=.5, radius=5., slope=.15, height=.15, progress=None, cancel=None):
    """Classify ground with progressive openings of the minimum-elevation surface."""
    from scipy.ndimage import maximum_filter, minimum_filter

    check_cancel(cancel)
    xyz = np.asarray(xyz)
    points, valid = _points(xyz)
    grid = Grid.covering([points], step)
    indices = grid.indices(points)
    keys = indices[0]
    base, _ = grid.raster(points, "min", indices)
    measured = np.isfinite(base)
    surface = base.copy()
    ground = measured.copy()
    limit = max(1, min(max(grid.width, grid.height), int(np.ceil(radius / step))))
    windows = [1]
    while windows[-1] < limit:
        windows.append(min(limit, 2 * windows[-1]))
    previous = 0
    for index, r in enumerate(windows):
        check_cancel(cancel)
        size = 2*r + 1
        lowest = minimum_filter(np.where(measured, surface, np.inf), size=size, mode="nearest")
        opened = maximum_filter(np.where(measured, lowest, -np.inf), size=size, mode="nearest")
        tolerance = height + slope * step * (r-previous)
        ground &= (surface-opened) <= tolerance
        surface[measured] = opened[measured]
        previous = r
        if progress:
            progress((index+1)/(len(windows)+1))
    check_cancel(cancel)
    keep = np.zeros(len(xyz), bool)
    keep[valid] = ground.ravel()[keys] & (points[:, 2] <= base.ravel()[keys] + height)
    if progress:
        progress(1.)
    return keep
