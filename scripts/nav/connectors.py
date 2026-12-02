"""Links that no mesh contains: hand-written ones (connectors.json) and the lifts found from
lever pairs (lifts.json, written by lifts.py) and the ladders found from their collision
boxes (ladders.json, written by ladders.py) and the teleporters found in the event scripts
(teleports.json, written by teleports.py). A link marked "oneway" runs from a to b only."""
import json, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_CELLS, SNAP_DH = 2, 3.0
WIDE_CELLS, WIDE_DH = 8, 1.5


def load(map_id):
    """Every link listed for this map. One that leads to another map says so ("am", "bm":
    the map of each end); the per-map tools treat such an end as having no ground."""
    out = []
    for f in ('connectors.json', 'lifts.json', 'ladders.json', 'teleports.json'):
        p = os.path.join(HERE, f)
        if os.path.exists(p): out += json.load(open(p)).get(map_id, [])
    return out


def node_at(key, h, W, CELL, p, wide=False):
    """Index of the node nearest to p = [x, y, height]: within SNAP_CELLS cells and SNAP_DH
    of the height. -1 when there is none. With wide (lift ends: a lift's platform has no
    ground of its own, and a large one is wider than two cells) the search goes on to the
    nearest ground on the same level, within WIDE_CELLS cells and WIDE_DH of the height.
    Same rule as the page (route-core.js)."""
    cx, cy = int(p[0] // CELL), int(p[1] // CELL)
    best, bd = -1, 1e18
    for r, max_dh in ((SNAP_CELLS, SNAP_DH),) + (((WIDE_CELLS, WIDE_DH),) if wide else ()):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                k = (cy + dy) * W + cx + dx
                lo, hi = np.searchsorted(key, k, 'left'), np.searchsorted(key, k, 'right')
                for t in range(hi - 1, lo - 1, -1):       # top first, as the page matches a grace or pin
                    dh = abs(float(h[t]) - p[2]); d = np.hypot(dx, dy) * CELL + dh * 3
                    if dh <= max_dh and d < bd: best, bd = t, d
        if best >= 0: break
    return best


def ends(key, h, W, CELL, c, map_id=None):
    """The two nodes a link joins (-1 where there is no ground, or the end is on another map)."""
    wide = c.get('name') in ('Lift', 'Grand lift')
    return [-1 if map_id and c.get(e + 'm', map_id) != map_id else node_at(key, h, W, CELL, c[e], wide) for e in ('a', 'b')]
