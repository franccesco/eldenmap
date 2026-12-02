"""Find the shift that makes a dungeon's open borders meet the overworld's.

The game's position table is exact for some dungeon maps and several metres off (mostly in
height) for others, because it only has to place the player's marker on the world map.
Where a dungeon entrance meets the overworld the two meshes share a seam, so the right
shift makes many border points coincide at once. Every nearby pair of border points votes
for the shift that would join it; a real seam shows up as one shift with many votes.
"""
import numpy as np
from scipy.spatial import cKDTree

SEARCH_XZ = 4.0     # metres searched horizontally
BIN = 0.1           # metres; votes are counted per cube of this size
MIN_VOTES = 12
MIN_RATIO = 2.5     # the winner must beat any unrelated shift by this factor


def best_shift(dpts, opts):
    """dpts, opts: (n, 3) [x, height, z] border points of the dungeon and of the overworld.
    Returns (shift [dx, dy, dz], votes, runner-up votes) or None when no shift stands out."""
    if not len(dpts) or not len(opts): return None
    tree = cKDTree(opts[:, [0, 2]])
    pairs = tree.query_ball_point(dpts[:, [0, 2]], SEARCH_XZ)
    a = np.repeat(np.arange(len(dpts)), [len(p) for p in pairs])
    if not len(a): return None
    b = np.concatenate([np.asarray(p, np.int64) for p in pairs if len(p)])
    off = opts[b] - dpts[a]
    q = np.round(off / BIN).astype(np.int64)
    keys, inv, cnt = np.unique(q, axis=0, return_inverse=True, return_counts=True)
    # count each dungeon point once per shift, and add the votes of the neighbouring cubes
    order = np.argsort(cnt)[::-1]
    top = keys[order[0]]
    near = (np.abs(keys - top).max(1) <= 1)
    votes = len(np.unique(a[near[inv]]))
    far = ~(np.abs(keys - top).max(1) <= 3)
    runner = int(cnt[far].max()) if far.any() else 0
    if votes < MIN_VOTES or votes < MIN_RATIO * runner: return None
    shift = off[near[inv]].mean(0)
    return shift, votes, runner
