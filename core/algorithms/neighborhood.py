"""Bounded k-neighborhood PCA for normals, local shape and surface denoising."""

import os

import numpy as np

from core.cancellation import check_cancel


_MAX_WORKERS = min(8, os.cpu_count() or 1)


def query_workers(count, k=1):
    # cKDTree creates a new worker group for each call, including small ICP iterations.
    if count * min(k, 8) < 12_000:
        return 1
    return min(_MAX_WORKERS, max(2, count * min(k, 8) // 6000))


def pca_blocks(xyz, k, *, vectors=True, progress=None, cancel=None):
    from scipy.spatial import cKDTree

    check_cancel(cancel)
    if len(xyz) < 3:
        raise ValueError("至少需要 3 个点才能估计局部表面。")
    k = int(min(max(3, k), len(xyz)))
    tree = cKDTree(xyz)
    batch_size = min(20000, max(1, 400000 // k))
    for start in range(0, len(xyz), batch_size):
        check_cancel(cancel)
        stop = min(start+batch_size, len(xyz))
        points = xyz[start:stop]
        distances, idx = tree.query(points, k=k, workers=query_workers(len(points), k))
        neighbors = xyz[idx]
        neighbors -= neighbors.mean(axis=1, keepdims=True)
        cov = neighbors.transpose(0, 2, 1) @ neighbors
        cov /= k
        if vectors:
            values, axes = np.linalg.eigh(cov)
            normal = axes[:, :, 0]
        else:
            values, normal = np.linalg.eigvalsh(cov), None
        yield slice(start, stop), np.maximum(0, values), normal, distances, idx
        if progress:
            progress(stop / len(xyz))


def shape_features(xyz, k=24, progress=None, cancel=None):
    xyz = np.asarray(xyz, dtype=np.float64)
    result = np.zeros((4, len(xyz)), np.float32)
    for region, values, *_ in pca_blocks(xyz, k, vectors=False, progress=progress, cancel=cancel):
        a, b, c = values.T
        result[0, region] = np.sqrt(a)
        np.divide(a, a+b+c, out=result[1, region], where=c > 0)
        np.divide(b-a, c, out=result[2, region], where=c > 0)
        np.divide(c-b, c, out=result[3, region], where=c > 0)
    return dict(zip(("roughness", "curvature", "planarity", "linearity"), result))


def bilateral_surface(xyz, k=24, sigma=.05, iterations=1, progress=None, cancel=None):
    """Average normal displacements using spatial and point-to-plane Gaussian kernels."""
    points = np.asarray(xyz, dtype=np.float64)
    if sigma <= 0 or iterations < 1:
        raise ValueError("平滑尺度和迭代次数必须为正。")
    for i in range(iterations):
        output = points.copy()

        def report(t):
            if progress:
                progress((i+t)/iterations)

        for region, values, normal, dist, idx in pca_blocks(points, k, progress=report, cancel=cancel):
            offsets = points[idx] - points[region, None, :]
            height = np.einsum("nki,ni->nk", offsets, normal)
            support = np.maximum(dist[:, -1:] * .5, 1e-12)
            weights = np.exp(-.5 * ((dist/support)**2 + (height/sigma)**2))
            shift = np.einsum("nk,nk->n", height, weights) / weights.sum(axis=1)
            # Lines and isotropic neighborhoods have no stable normal.
            shift[values[:, 1] <= np.maximum(values[:, 0] * 1.2, values[:, 2] * 1e-6)] = 0
            output[region] += normal * shift[:, None]
        points = output
    return points.astype(np.float32)
