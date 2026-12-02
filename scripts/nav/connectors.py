"""Links that no mesh contains: hand-written ones (connectors.json) and the lifts found from
lever pairs (lifts.json, written by lifts.py) and the ladders found from their collision
boxes (ladders.json, written by ladders.py) and the teleporters found in the event scripts
(teleports.json, written by teleports.py). A link marked "oneway" runs from a to b only."""
import json, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_CELLS, SNAP_DH = 2, 3.0


def load(map_id):
    out = []
    for f in ('connectors.json', 'lifts.json', 'ladders.json', 'teleports.json'):
        p = os.path.join(HERE, f)
        if os.path.exists(p): out += json.load(open(p)).get(map_id, [])
    return out


def node_at(key, h, W, CELL, p):
    """Index of the node nearest to p = [x, y, height]: within SNAP_CELLS cells and SNAP_DH
    of the height. -1 when there is none. Same rule as the page (route-core.js)."""
    cx, cy = int(p[0] // CELL), int(p[1] // CELL)
    best, bd = -1, 1e18
    for dy in range(-SNAP_CELLS, SNAP_CELLS + 1):
        for dx in range(-SNAP_CELLS, SNAP_CELLS + 1):
            k = (cy + dy) * W + cx + dx
            lo, hi = np.searchsorted(key, k, 'left'), np.searchsorted(key, k, 'right')
            for t in range(lo, hi):
                dh = abs(float(h[t]) - p[2]); d = np.hypot(dx, dy) * CELL + dh * 3
                if dh <= SNAP_DH and d < bd: best, bd = t, d
    return best
