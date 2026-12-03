"""Find the ways that lead over ground the graph does not hold, and write them as links.

Usage: descents.py <nav.npz> <mapId> <soup dir> <out descents.json> [entry grace]

ledges.py joins two nodes that lie next to each other. Some ways lead over ground that is
in no mesh at all: down a shaft from one hanging jar to the next, down a cliff over
gravestones that stick out of it, across the lids of stone coffins. The graph then has
a floor at the top and a floor at the bottom and nothing between, and the two can be
60 m apart in height.

This looks at the places where ground a route already reaches (from the entry grace when
one is named, else from any Site of Grace) lies near ground that leads to a grace, item
pin, boss or NPC no route reaches yet. The map is cut into windows of WIN cells; for each
window that holds both kinds of ground, the collision geometry (the soup_XX_YY.bin files
written by colworld.py) of the window and PAD cells around it is searched with the moves
ledges.py allows (a step up of STEP_UP, a fall of FALL, a running jump, nothing in the
way, headroom at the landing), starting from the reached ground and passing over any
floor the collision shows, in the graph or not. When the search arrives on the floor of
a node of the other kind, a one-way link is written from the last reached node it left to
that node. Every move of such a way is one a player can make, so its length is not held
to the limit for a single fall.

It repeats while it finds links, since ground reached this way exposes new places.
Maps not named keep the links they have in the output file.
"""
import json, os, sys
import numpy as np
from multiprocessing import Pool
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import breadth_first_order
import grace_report, ledges

WIN = 8              # cells per window (32 m)
PAD = 4              # cells searched around a window
ROUNDS = 10
CELL = ledges.CELL
OFFSET_X, OFFSET_Y = ledges.OFFSET_X, ledges.OFFSET_Y
SOUP = None


class Soup:
    """The collision of all tiles, addressed by whole metres of the world frame (x east, z
    north). Has the interface of ledges.Tile, so the same moves work on it."""

    def __init__(self, soup_dir, box):
        self.dir, self.box, self.tiles = soup_dir, box, {}

    def tile(self, X, Z):
        if (X, Z) not in self.tiles:
            path = os.path.join(self.dir, f'soup_{X:02d}_{Z:02d}.bin')
            x0, x1, z0, z1 = self.box
            cells = {(max(-2, (x0 - X * 256) // CELL), max(-2, (z0 - Z * 256) // CELL)), (min(65, (x1 - X * 256) // CELL), min(65, (z1 - Z * 256) // CELL))}
            self.tiles[(X, Z)] = ledges.Tile(path, cells) if os.path.exists(path) else None
        return self.tiles[(X, Z)]

    def floors(self, ix, iz):
        t = self.tile(ix // 256, iz // 256)
        return t.floors(ix % 256, iz % 256) if t else []

    def empty(self, ix, iz, a, b):
        t = self.tile(ix // 256, iz // 256)
        return t.empty(ix % 256, iz % 256, a, b) if t else True

    def landing(self, ix, iz, y, top):
        t = self.tile(ix // 256, iz // 256)
        return t.landing(ix % 256, iz % 256, y, top) if t else True

    def clear(self, p, q, y):
        # in the frame of p's tile; a tile's file holds 8 m of its neighbours, more than a move spans
        X, Z = p[0] // 256, p[1] // 256
        t = self.tile(X, Z)
        return t.clear((p[0] - X * 256, p[1] - Z * 256), (q[0] - X * 256, q[1] - Z * 256), y) if t else True


class Floors:
    """Floor heights per sample inside a box and a height band, worked out when asked for."""

    def __init__(self, soup, box, lo, hi):
        self.soup, self.box, self.lo, self.hi, self.known = soup, box, lo, hi, {}

    def get(self, q, default=()):
        if q not in self.known:
            x0, x1, z0, z1 = self.box
            self.known[q] = [y for y in self.soup.floors(*q) if self.lo <= y <= self.hi] if x0 <= q[0] < x1 and z0 <= q[1] < z1 else []
        return self.known[q]


def samples(gx, gy):
    """World samples (whole metres) of a grid cell."""
    x0, z0 = gx * CELL - OFFSET_X, OFFSET_Y - (gy + 1) * CELL
    return [(x, z) for x in range(x0, x0 + CELL) for z in range(z0, z0 + CELL)]


class Near:
    """The floors of a Floors object inside a smaller box only."""

    def __init__(self, surf, box):
        self.surf, self.box = surf, box

    def get(self, q, default=()):
        x0, x1, z0, z1 = self.box
        return self.surf.get(q) if x0 <= q[0] < x1 and z0 <= q[1] < z1 else ()


def own_floor(soup, surf, states, up):
    """Of the floor samples taken for one node, the largest part that can be walked both ways,
    as a set; empty when that part is less than ledges.SHARE of them. A wall through the
    node's cell leaves samples on both sides of it, and only one side is the node (the
    same test as `own` in ledges.judge)."""
    xs, zs = [s[0][0] for s in states], [s[0][1] for s in states]
    box = (min(xs) - CELL, max(xs) + 1 + CELL, min(zs) - CELL, max(zs) + 1 + CELL)
    if len(states) < ledges.MIN_SAMPLES: return set()          # too little floor to tell, as in ledges.judge
    near, left, best = Near(surf, box), set(states), set()
    while left and len(left) > len(best):
        part = ledges.flood(soup, near, [next(iter(left))], up, box, both_ways=True) & set(states)
        left -= part
        if len(part) > len(best): best = part
    return best if len(best) >= ledges.SHARE * len(states) else set()


def window_job(args):
    """Search one window. nodes: (index, cell x, cell y, height, is it reached ground).
    Returns (reached node left last, node arrived at, moves, greatest single fall) or None."""
    box, nodes, up = args
    soup = Soup(SOUP, box)
    surf = Floors(soup, box, min(n[3] for n in nodes) - 2.0, max(n[3] for n in nodes) + 2.0)
    seeds, goals, of = {}, {}, {}
    for i, gx, gy, h, reached in nodes:
        for q in samples(gx, gy):
            for y in surf.get(q):
                if abs(y - h) <= ledges.NODE_TOL:
                    (seeds if reached else goals)[(q, y)] = i
                    of.setdefault(i, []).append((q, y))
    own = {}
    def sound(state):
        """Is this reached sample on its node's own floor? If not, the node's samples outside it are taken out."""
        i = seeds[state]
        if i not in own: own[i] = own_floor(soup, surf, [s for s in of[i] if seeds.get(s) == i], up)
        if state in own[i]: return True
        for s in of[i]:
            if seeds.get(s) == i and s not in own[i]: del seeds[s]
        return False
    mine = {i: {s for s in ss if goals.get(s) == i} for i, ss in of.items()}
    def lands(state):
        """Does arriving on this sample arrive on its node? As for the landing of a drop in
        ledges.judge: the moves lead on from it over ledges.REACH of the node's floor (a
        floor of rubble or jars is not one piece that can be walked both ways, so the test
        for a node left does not fit). If not, the samples reached from it are taken out."""
        i = goals[state]
        xs, zs = [s[0][0] for s in mine[i]], [s[0][1] for s in mine[i]]
        near = (min(xs) - CELL, max(xs) + 1 + CELL, min(zs) - CELL, max(zs) + 1 + CELL)
        seen = ledges.flood(soup, Near(surf, near), [state], up, near) & mine[i]
        if len(seen) >= max(ledges.MIN_SAMPLES, ledges.REACH * len(mine[i])): return True
        for s in seen: goals.pop(s, None)
        return False
    # every attempt that fails takes at least one sample out, so this ends
    while seeds and goals:
        both = next((s for s in seeds if s in goals), None)       # one floor that two nodes share
        if both:
            if sound(both) and lands(both): return seeds[both], goals[both], 0, 0.0
            continue
        came = {}
        ledges.flood(soup, surf, list(seeds), up, box, goal=goals.__contains__, came=came)
        end = came.get('goal')
        if end is None: return None
        path = [end]
        while path[-1] in came: path.append(came[path[-1]])
        path.reverse()
        k = max(j for j, s in enumerate(path) if s in seeds)       # leave from the last reached floor on the way
        # the way must leave from its node's own floor and arrive on the other's; if not, search again without the samples that failed
        if not sound(path[k]) or not lands(end): continue
        falls = [a[1] - b[1] for a, b in zip(path[k:], path[k + 1:])]
        return seeds[path[k]], goals[end], len(path) - 1 - k, max(falls + [0.0])
    return None


def init(soup):
    global SOUP
    SOUP = soup


def main(npz, map_id, soup, out, entry=None):
    result = json.load(open(out)) if os.path.exists(out) else {}
    result[map_id] = []
    json.dump(result, open(out, 'w'), indent=1)          # the graph below is read without this map's old links
    z = np.load(npz, allow_pickle=True)
    g = grace_report.load_graph(npz, map_id)
    key, h, gx, gy, n = g['key'], g['h'].astype(np.float64), g['gx'], g['gy'], g['n']
    mounted = ledges.open_world(z, key, h, gx, gy)
    src = open(os.path.join(grace_report.HERE, '..', '..', 'data', 'data.js')).read()
    data = json.loads(src[src.index('{'):src.rindex('}') + 1])
    graces = data['poi'][map_id]['graces']
    wanted = [[r[0], r[1], r[-1]] for kind in ('graces', 'bosses', 'npcs') for r in data['poi'][map_id].get(kind, []) if isinstance(r[-1], (int, float))]
    wanted += [[m[0], m[1], m[8]] for m in data['markers'][map_id] if isinstance(m[8], (int, float)) and m[5] != 3]
    at = [grace_report.snap(g, *p) for p in wanted]
    # an enemy's pin with no ground at its height: the ground under it (build_nav.py gives it a node)
    for m in data['markers'][map_id]:
        if m[2] == 2 and m[5] != 3 and isinstance(m[8], (int, float)):
            lo, hi = np.searchsorted(key, int(m[1] // CELL) * g['W'] + int(m[0] // CELL), 'left'), np.searchsorted(key, int(m[1] // CELL) * g['W'] + int(m[0] // CELL), 'right')
            below = [t for t in range(lo, hi) if 0 < m[8] - h[t] <= 40]
            if below and not any(abs(h[t] - m[8]) <= 3 for t in range(lo, hi)): at.append(below[-1])
    # a pin with no height in the source: the top level at its spot, as the page takes it
    for m in data['markers'][map_id]:
        if m[8] is None and m[5] == 0:
            lo, hi = np.searchsorted(key, int(m[1] // CELL) * g['W'] + int(m[0] // CELL), 'left'), np.searchsorted(key, int(m[1] // CELL) * g['W'] + int(m[0] // CELL), 'right')
            if hi > lo: at.append(hi - 1)
    at = np.array(at); at = np.unique(at[at >= 0])
    starts = [grace_report.snap(g, gr[0], gr[1], gr[-1]) for gr in graces if entry is None or gr[2] == entry]
    starts = [s for s in starts if s >= 0]
    if not starts: sys.exit(f'no grace named {entry!r} on the graph')
    A = g['G'].tocoo(); rows, cols = [A.row], [A.col]
    hq = np.round(g['h'] * 10)
    def named(t):
        """The node a link's end written for node t is placed on: a link names a cell and a
        height to a tenth of a metre, and of two nodes of one cell with that height the
        upper one is taken (connectors.node_at, and end() on the page)."""
        hi = np.searchsorted(key, key[t], 'right')
        return int(max(u for u in range(t, hi) if hq[u] == hq[t]))
    links, failed = [], {}
    pool = Pool(8, init, (soup,))
    for rnd in range(1, ROUNDS + 1):
        r, c = np.concatenate(rows), np.concatenate(cols)
        def closure(a, b, seeds):
            M = csr_matrix((np.ones(len(a) + len(seeds), np.int8), (np.concatenate([a, np.full(len(seeds), n)]), np.concatenate([b, seeds]))), shape=(n + 1, n + 1))
            m = np.zeros(n + 1, bool); m[breadth_first_order(M, n, directed=True, return_predecessors=False)] = True
            return m[:n]
        reached = closure(r, c, np.array(starts))
        lost = at[~reached[at]]
        leads = closure(c, r, lost) & ~reached                     # ground from which a place still wanted can be walked to
        if not len(lost): print(f'round {rnd}: every grace, pin, boss and NPC with ground under it is reached'); break
        wx, wy = gx // WIN, gy // WIN
        jobs = []
        for kx, ky in set(zip(wx[leads].tolist(), wy[leads].tolist())):
            cx0, cx1, cy0, cy1 = kx * WIN - PAD, (kx + 1) * WIN + PAD, ky * WIN - PAD, (ky + 1) * WIN + PAD
            i = np.concatenate([np.arange(np.searchsorted(key, y * g['W'] + cx0, 'left'), np.searchsorted(key, y * g['W'] + cx1 - 1, 'right')) for y in range(cy0, cy1)])
            s, d = i[reached[i]], i[leads[i]]
            if not len(s) or not len(d): continue
            # reached ground far below everything wanted cannot be the start of a way to it
            s = s[h[s] >= h[d].min() - ledges.MOUNT_UP - 1]
            if not len(s) or failed.get((kx, ky)) == (len(s), len(d)): continue
            failed[(kx, ky)] = (len(s), len(d))
            box = (cx0 * CELL - OFFSET_X, cx1 * CELL - OFFSET_X, OFFSET_Y - cy1 * CELL, OFFSET_Y - cy0 * CELL)
            up = ledges.MOUNT_UP if mounted[s].all() and mounted[d].all() else ledges.STEP_UP
            nodes = [(int(t), int(gx[t]), int(gy[t]), float(h[t]), True) for t in s] + [(int(t), int(gx[t]), int(gy[t]), float(h[t]), False) for t in d]
            jobs.append((box, nodes, up))
        new = [res for res in pool.imap_unordered(window_job, jobs) if res]
        print(f'round {rnd}: places still wanted {len(lost)} | ground that leads to one {int(leads.sum())} nodes | windows searched {len(jobs)} | ways found {len(new)}', flush=True)
        if not new: break
        seen = set()
        for a, b, moves, drop in new:
            a, b = named(a), named(b)
            if (a, b) in seen or a == b: continue
            seen.add((a, b))
            dz = float(h[b] - h[a])
            name = 'Climb down' if dz < -2.5 else 'Climb up' if dz > 2.5 else 'Passage'
            # said to the player in the route box; the ground it leads over is in no mesh
            what = ('one floor' if moves == 0 else f'{abs(dz):.0f} m down over ledges, no drop longer than {max(drop, 1):.0f} m' if dz < -2.5
                    else f'{dz:.0f} m up over steps' if dz > 2.5 else f'{moves} m over ground between two floors')
            # exact: both ends are the positions of nodes, so they are not moved to larger ground when placed
            links.append(dict(name=name, note=what, source='collision check', oneway=True, exact=True,
                              a=[float(gx[a] * CELL + CELL / 2), float(gy[a] * CELL + CELL / 2), round(float(h[a]), 1)],
                              b=[float(gx[b] * CELL + CELL / 2), float(gy[b] * CELL + CELL / 2), round(float(h[b]), 1)], cost=round(6 + moves * 1.2 + abs(dz) * 0.5)))
            rows.append(np.array([a])); cols.append(np.array([b]))
    pool.close()
    result[map_id] = links
    json.dump(result, open(out, 'w'), indent=1)
    print(f'{map_id}: ways over ground outside the graph written: {len(links)}')


if __name__ == '__main__':
    main(*sys.argv[1:6])
