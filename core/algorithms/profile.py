"""Extract an elevation section along an XY polyline in metric scene coordinates."""

from dataclasses import dataclass

import numpy as np

from core.cancellation import check_cancel


@dataclass
class Section:
    indices: np.ndarray
    station: np.ndarray
    offset: np.ndarray
    length: float
    step: float
    center: np.ndarray
    xy: np.ndarray
    count: np.ndarray
    lower: np.ndarray
    median: np.ndarray
    upper: np.ndarray
    grade: np.ndarray

    def csv_rows(self):
        yield "station_m,x_m,y_m,count,p05_m,median_z_m,p95_m,grade_percent\n"
        for i, distance in enumerate(self.center):
            x, y = self.xy[i]
            values = [self.lower[i], self.median[i], self.upper[i], self.grade[i]]
            stats = ",".join(f"{v:.9g}" if np.isfinite(v) else "" for v in values)
            yield f"{distance:.9g},{x:.12g},{y:.12g},{self.count[i]},{stats}\n"


def _closest_segments(points, path, length, direction, starts, half, cancel):
    best = np.full(len(points), np.inf)
    station = np.zeros(len(points))
    signed = np.zeros(len(points))
    for i, (a, b) in enumerate(zip(path, path[1:])):
        check_cancel(cancel)
        x, y = points[:, 0], points[:, 1]
        lo, hi = np.minimum(a, b)-half, np.maximum(a, b)+half
        take = np.flatnonzero((x >= lo[0]) & (x <= hi[0]) & (y >= lo[1]) & (y <= hi[1])
                              & np.isfinite(points[:, 2]))
        if not len(take):
            continue
        dx, dy = x[take]-a[0], y[take]-a[1]
        u, v = direction[i]
        distance = dx*u + dy*v
        along = np.clip(distance, 0, length[i])
        side = dy*u - dx*v
        # Flat caps at the two ends, round joins at internal vertices.
        d2 = (distance-along)**2 + side**2
        use = (d2 <= half**2) & (d2 < best[take])
        if i == 0:
            use &= distance >= -1e-10
        if i == len(length)-1:
            use &= distance <= length[i]+1e-10
        take = take[use]
        best[take] = d2[use]
        station[take] = starts[i] + along[use]
        signed[take] = np.copysign(np.sqrt(d2[use]), side[use])
    keep = np.flatnonzero(np.isfinite(best))
    return keep, station[keep], signed[keep]


def elevation_section(xyz, path, width=1., step=.5, progress=None, cancel=None):
    """Assign each point once to its nearest segment and retain gaps in the profile."""
    check_cancel(cancel)
    path = np.asarray(path, dtype=np.float64)
    if path.ndim != 2 or path.shape[1] != 2 or len(path) < 2 or not np.isfinite(path).all():
        raise ValueError("请提供至少两组有效的 X、Y 坐标。")
    if not 0 < width < np.inf or not 0 < step < np.inf:
        raise ValueError("带宽和采样间距必须为正数。")
    segments = np.diff(path, axis=0)
    length = np.linalg.norm(segments, axis=1)
    if (length < 1e-8).any():
        raise ValueError("相邻测点的平面位置重合，请调整路线。")
    starts = np.r_[0., np.cumsum(length)]
    total = float(starts[-1])
    if total/step > 200_000:
        raise ValueError("分段过多，请增大采样间距或缩短路线。")
    bins = max(1, int(np.ceil(total/step - 1e-10)))
    direction = segments / length[:, None]
    chunks = []
    for start in range(0, len(xyz), 200_000):
        points = np.asarray(xyz[start:start+200_000], np.float64)
        idx, s, t = _closest_segments(points, path, length, direction, starts, width/2, cancel)
        if len(idx):
            chunks.append((idx+start, s, t))
        if progress:
            progress(.7 * (start+len(points)) / len(xyz))
    if not chunks:
        raise ValueError("剖面带内没有点，请检查路线或增大带宽。")
    check_cancel(cancel)
    indices, station, offset = (np.concatenate(values) for values in zip(*chunks))
    keys = np.minimum((station/step).astype(np.int64), bins-1)
    z = xyz[indices, 2]
    sorted_z = z[np.lexsort((z, keys))].astype(np.float64)
    check_cancel(cancel)
    counts = np.bincount(keys, minlength=bins)
    valid = counts > 0
    first = np.cumsum(counts)[valid] - counts[valid]

    def quantile(q):
        positions = (counts[valid]-1)*q
        low, high = np.floor(positions).astype(int), np.ceil(positions).astype(int)
        data = np.full(bins, np.nan)
        data[valid] = sorted_z[first+low] + (positions-low)*(sorted_z[first+high]-sorted_z[first+low])
        return data

    edges = np.minimum(np.arange(bins+1)*step, total)
    edges[-1] = total
    center = (edges[:-1]+edges[1:])*.5
    part = np.minimum(np.searchsorted(starts, center, side="right")-1, len(length)-1)
    xy = path[part] + direction[part] * (center-starts[part])[:, None]
    median = quantile(.5)
    grade = np.r_[np.nan, 100*np.diff(median)/np.diff(center)]
    result = Section(indices, station, offset, total, step, center, xy, counts,
                     quantile(.05), median, quantile(.95), grade)
    if progress:
        progress(1.)
    return result
