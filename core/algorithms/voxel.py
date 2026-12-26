"""Compact point-to-cell indices shared by sampling and map fusion."""

from dataclasses import dataclass
import math

import numpy as np


def group_keys(keys, span):
    """Use direct addresses for compact grids and sort only sparse keys."""
    if span <= min(4_000_000, max(4096, 5 * len(keys))):
        counts = np.bincount(keys)
        occupied = np.flatnonzero(counts)
        lookup = np.empty(len(counts), np.int32)
        lookup[occupied] = np.arange(len(occupied), dtype=np.int32)
        return lookup[keys], counts[occupied]
    _, inverse, counts = np.unique(keys, return_inverse=True, return_counts=True)
    return inverse.ravel(), counts


@dataclass
class VoxelGrid:
    index: np.ndarray
    counts: np.ndarray

    @classmethod
    def from_points(cls, xyz, step, *, relative=False):
        if not np.isfinite(step) or step <= 0:
            raise ValueError("体素边长须为正数。")
        if not len(xyz):
            return cls(np.empty(0, np.intp), np.empty(0, np.intp))
        sizes = []
        keys = np.zeros(len(xyz), np.int64)
        # Build one axis at a time to avoid multiple full N × 3 buffers.
        for axis in range(3):
            values = xyz[:, axis].astype(np.float64)
            if relative:
                values -= values.min()
            values /= step
            np.floor(values, out=values)
            values -= values.min()
            maximum = values.max()
            if not np.isfinite(maximum) or maximum >= 2**63:
                raise ValueError("无法划分体素，请检查点坐标和体素边长。")
            size = int(maximum) + 1
            sizes.append(size)
            if math.prod(sizes) >= 2**63:
                # Very large coordinates relative to the voxel size cannot be packed into int64.
                cells = xyz.astype(np.float64)
                if relative:
                    cells -= cells.min(axis=0)
                np.floor(cells / step, out=cells)
                _, index, counts = np.unique(cells, axis=0, return_inverse=True, return_counts=True)
                return cls(index.ravel(), counts)
            keys *= size
            keys += values.astype(np.int64)
        return cls(*group_keys(keys, math.prod(sizes)))

    def sum(self, values):
        return np.bincount(self.index, weights=values, minlength=len(self.counts))

    def mean(self, values, weights=None, *, dtype=np.float64):
        values = np.asarray(values)
        total = self.counts if weights is None else self.sum(weights)
        scalar = values.ndim == 1
        if scalar:
            values = values[:, None]
        result = np.zeros((len(total), values.shape[1]), dtype=dtype)
        valid = total > 0
        for column in range(values.shape[1]):
            data = values[:, column]
            if weights is not None:
                data = data * weights
            np.divide(self.sum(data), total, out=result[:, column], where=valid)
        return result[:, 0] if scalar else result

    def representatives(self, xyz, centers):
        """Pick the closest measured point to each centroid, breaking ties by input order."""
        sq = np.zeros(len(xyz), np.float64)
        for axis in range(3):
            sq += (xyz[:, axis] - centers[self.index, axis]) ** 2
        best = np.full(len(centers), np.inf)
        np.minimum.at(best, self.index, sq)
        tied = np.flatnonzero(sq == best[self.index])
        chosen = np.full(len(centers), len(xyz), np.intp)
        np.minimum.at(chosen, self.index[tied], tied)
        return chosen
