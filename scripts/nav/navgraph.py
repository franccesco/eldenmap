"""Read a built graph (.npz) back into explicit link lists."""
import numpy as np
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def load(path):
    z = np.load(path)
    return z['key'], z['h'], z['mask'], z['extra_walk'], z['jumps'], int(z['W']), int(z['CELL'])


def grid_links(key, h, mask, W):
    """Expand the direction masks into (from, to) node pairs. Also returns how many mask
    bits point at a cell that holds no node at all."""
    gx, gy = key % W, key // W
    A, B, dangling = [], [], 0
    for d, (dx, dy) in enumerate(DIRS):
        a = np.where(mask & (1 << d))[0]
        q = (gy[a] + dy) * W + gx[a] + dx
        lo = np.searchsorted(key, q, 'left'); hi = np.searchsorted(key, q, 'right')
        ok = hi > lo
        dangling += int((~ok).sum())
        a, lo, hi = a[ok], lo[ok], hi[ok]
        best = lo.copy(); bd = np.abs(h[lo] - h[a])
        for k in range(1, int((hi - lo).max()) if len(lo) else 0):
            t = lo + k; m = t < hi; t = np.where(m, t, lo)
            dd = np.abs(h[t] - h[a]); m &= dd < bd
            best[m] = t[m]; bd[m] = dd[m]
        A.append(a); B.append(best)
    return np.concatenate(A), np.concatenate(B), dangling
