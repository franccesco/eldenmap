"""Links that no mesh contains: hand-written ones (connectors.json) and the lifts found from
lever pairs (lifts.json, written by lifts.py) and the ladders found from their collision
boxes (ladders.json, written by ladders.py) and the teleporters found in the event scripts
(teleports.json, written by teleports.py) and the spirit spring jumps found in the maps'
region lists (springs.json, written by springs.py) and the long falls the game takes no health for
(falls.json, written by falls.py) and the ways over ground that is in no mesh (descents.json,
written by descents.py). A link marked "oneway" runs from a to b only."""
import json, os
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_CELLS, SNAP_DH = 2, 3.0
WIDE_CELLS, WIDE_DH = 8, 1.5
SCRAP, SCRAP_NODES = 1000.0, 30   # a node on a piece of fewer than SCRAP_NODES nodes counts as this much further away
HANG = 30.0      # metres the object of a link marked "hang" may hang above the floor it is used from (a bell on a chain)


def load(map_id):
    """Every link listed for this map. One that leads to another map says so ("am", "bm":
    the map of each end); the per-map tools treat such an end as having no ground."""
    out = []
    for f in ('connectors.json', 'lifts.json', 'ladders.json', 'teleports.json', 'springs.json', 'falls.json', 'descents.json'):
        p = os.path.join(HERE, f)
        if os.path.exists(p): out += json.load(open(p)).get(map_id, [])
    return out


def tenth(v):
    """A node's height as the page has it: the exported graph keeps a tenth of a metre."""
    # (the float32 product, as export_nav.py rounds it: the exact product rounds another way for a few hundred nodes)
    return float(np.round(np.float32(v) * np.float32(10))) / 10


def node_at(key, h, W, CELL, p, wide=False, below=0.0, size=None):
    """Index of the node nearest to p = [x, y, height]: within SNAP_CELLS cells and SNAP_DH
    of the height. -1 when there is none. With wide (lift ends: a lift's platform has no
    ground of its own, and a large one is wider than two cells) the search goes on to the
    nearest ground on the same level, within WIDE_CELLS cells and WIDE_DH of the height.
    With below (the start of a link marked "hang": an object that can hang over the floor
    it is used from) the ground under p comes first: the highest that lies more than
    SNAP_DH and at most that many metres down; what is found at p's own height is likely
    the object's own top.
    With size (the number of nodes in the piece of ground each node belongs to, before
    any link is placed) an end goes to ground of some size when there is any in range: a
    scrap kept for a pin can lie nearer than the floor a lift or ladder serves.
    Same rule as the page (end() in route-core.js)."""
    cx, cy = int(p[0] // CELL), int(p[1] // CELL)
    best, bd = -1, 1e18
    far = (lambda t: SCRAP if size[t] < SCRAP_NODES else 0.0) if size is not None else (lambda t: 0.0)
    if below:
        for dy in range(-SNAP_CELLS, SNAP_CELLS + 1):
            for dx in range(-SNAP_CELLS, SNAP_CELLS + 1):
                k = (cy + dy) * W + cx + dx
                lo, hi = np.searchsorted(key, k, 'left'), np.searchsorted(key, k, 'right')
                for t in range(hi - 1, lo - 1, -1):
                    drop = p[2] - tenth(h[t]); d = np.hypot(dx, dy) * CELL + drop * 3
                    if SNAP_DH < drop <= below and d + far(t) < bd: best, bd = t, d + far(t)
        if best >= 0: return best
        bd = 1e18
    for r, max_dh in ((SNAP_CELLS, SNAP_DH),) + (((WIDE_CELLS, WIDE_DH),) if wide else ()):
        for dy in range(-r, r + 1):
            for dx in range(-r, r + 1):
                k = (cy + dy) * W + cx + dx
                lo, hi = np.searchsorted(key, k, 'left'), np.searchsorted(key, k, 'right')
                for t in range(hi - 1, lo - 1, -1):       # top first, as the page matches a grace or pin
                    dh = abs(tenth(h[t]) - p[2]); d = np.hypot(dx, dy) * CELL + dh * 3 + far(t)
                    if dh <= max_dh and d < bd: best, bd = t, d
        if best >= 0: break
    return best


def piece_sizes(n, a, b):
    """Per node, the number of nodes in its piece of ground: a and b are the two ends of
    every walking and ledge link, taken as undirected."""
    from scipy.sparse import coo_matrix
    from scipy.sparse.csgraph import connected_components
    _, lab = connected_components(coo_matrix((np.ones(len(a), np.int8), (a, b)), shape=(n, n)), directed=False)
    return np.bincount(lab)[lab]


def ends(key, h, W, CELL, c, map_id=None, size=None):
    """The two nodes a link joins (-1 where there is no ground, or the end is on another map).
    size: see node_at; a link marked "exact" names its nodes and is placed without it."""
    if c.get('exact'): size = None
    wide = c.get('name') in ('Lift', 'Grand lift')
    hang = HANG if c.get('hang') else 0.0
    return [-1 if map_id and c.get(e + 'm', map_id) != map_id else node_at(key, h, W, CELL, c[e], wide, hang if e == 'a' else 0.0, size) for e in ('a', 'b')]
