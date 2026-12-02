"""Add the drops and steps that no mesh contains, each one checked against collision.

Usage: ledges.py <nav.npz> <mapId> <soup dir> <out.npz>

The enemy navmesh has no link where only a player goes: off a ledge into a pit, down
from a balcony, over a kerb, across the seam between two meshes. The graph then falls
into pieces that can be walked within but not between. A piece here is a set of nodes
that can all reach each other. This looks at every place where two pieces lie in the same
or neighbouring grid cells (or two cells apart at nearly the same height, with an empty
cell between) with no link from the first to the second, and adds a one-way
link there only if the collision geometry (the soup_XX_YY.bin files written by
colworld.py) shows that a player can make the move:

  - the floor is sampled every metre; a sample counts as floor when the surface faces
    up, is no steeper than a player can stand on, and has headroom;
  - a move between neighbouring samples is allowed when it rises at most STEP_UP or
    falls at most FALL, nothing is in the way at shin and chest height, and the column
    above the landing is empty down to the floor;
  - the link is added when such moves lead from the floor of the first node to at least
    SHARE (three quarters) of the floor of the second. A wall inside the cell fails this, because the
    floor behind it is not reached.

The rebuilt collision has holes (terrain or objects with no readable collision file).
Where the floor samples of either node are missing, the check above cannot say anything.
For that case only, and only between two nodes of the game's own mesh in neighbouring
cells at nearly the same height (NO_FLOOR_DH), a link is added when three parallel lines
between the two cells, at two heights, cross no collision triangle: the game's mesh says
there is ground on both sides, and nothing known stands between.

It repeats until no more links are found, since joined pieces expose new neighbours.
"""
import json, os, sys
import numpy as np
from multiprocessing import Pool
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
import grace_report, limits

STEP_UP = 1.5        # metres a player gets up without a ladder (a jump)
FALL = 15.5          # metres a player may fall; inside limits.LEDGE_MAX_FALL
HEAD = 1.7           # metres of free space a standing player needs
SKIN = 0.3           # hits this close above a floor sample are the floor itself
NODE_TOL = 1.0       # a floor sample belongs to a node when within this of its height
MIN_NORMAL = 0.64    # cos of the steepest slope that counts as floor (50 degrees)
SHARE = float(os.environ.get('LEDGE_SHARE', 0.5))   # share of a node's floor that must be one piece, and of the landing floor that must be reached
REACH = float(os.environ.get('LEDGE_REACH', 0.25))   # share of the landing node's floor that must be reached (cave floors under low rock break into small pieces)
MIN_SAMPLES = 3      # floor samples a node needs in its cell to be judged at all
TRIES = 12           # candidate places tried per pair of pieces and round
KEEP = 3             # links kept per pair of pieces and round
SPACING = 16.0       # metres between kept links for one pair of pieces
NO_FLOOR_DH = 1.0    # height difference allowed for a link judged without floor samples
MIN_PIECE = int(os.environ.get('LEDGE_MIN_PIECE', 1))   # pieces smaller than this many nodes are not worth a link
ROUNDS = 8
CELL = 4
OFFSET_X, OFFSET_Y = -7168, 16640
SOUP = None
NB = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
NB2 = [(2, 0), (-2, 0), (0, 2), (0, -2), (2, 2), (2, -2), (-2, 2), (-2, -2)]
DROP_MIN = 1.0       # metres a move must fall to count as walking off an edge


class Tile:
    """Collision triangles of one 256 m tile, with lookups by 4 m cell."""

    def __init__(self, path, cells):
        with open(path, 'rb') as f:
            nv, nt = np.frombuffer(f.read(8), '<u4')
            V = np.frombuffer(f.read(int(nv) * 12), '<f4').reshape(-1, 3).astype(np.float64)
            T = np.frombuffer(f.read(int(nt) * 12), '<u4').reshape(-1, 3)
        P = V[T]
        lo, hi = P.min(1), P.max(1)
        cs = np.array(sorted(cells))
        x0, x1 = (cs[:, 0].min() - 1) * CELL - 128, (cs[:, 0].max() + 2) * CELL - 128
        z0, z1 = (cs[:, 1].min() - 1) * CELL - 128, (cs[:, 1].max() + 2) * CELL - 128
        k = (hi[:, 0] >= x0) & (lo[:, 0] <= x1) & (hi[:, 2] >= z0) & (lo[:, 2] <= z1)
        self.P, self.lo, self.hi = P[k], lo[k], hi[k]
        n = np.cross(self.P[:, 1] - self.P[:, 0], self.P[:, 2] - self.P[:, 0])
        ln = np.linalg.norm(n, axis=1)
        self.ny = np.where(ln > 1e-12, n[:, 1] / np.maximum(ln, 1e-12), 0.0)
        self.tris, self.cols, self.done = {}, {}, set()

    def cell(self, cx, cz):
        c = (cx, cz)
        if c not in self.tris:
            x0, z0 = cx * CELL - 128, cz * CELL - 128
            self.tris[c] = np.where((self.hi[:, 0] >= x0) & (self.lo[:, 0] <= x0 + CELL) & (self.hi[:, 2] >= z0) & (self.lo[:, 2] <= z0 + CELL))[0]
        return self.tris[c]

    def column(self, px, pz):
        """All hits of the vertical line through sample (px, pz): heights (ascending) and
        whether each is a walkable-facing surface."""
        c = (px // CELL, pz // CELL)
        if c not in self.done:
            idx = self.cell(*c)
            out = {}
            p = self.P[idx]
            xs = c[0] * CELL - 128 + 0.5 + np.arange(CELL); zs = c[1] * CELL - 128 + 0.5 + np.arange(CELL)
            gx, gz = np.meshgrid(xs, zs, indexing='ij')
            gx, gz = gx.ravel()[:, None], gz.ravel()[:, None]
            if len(idx):
                u, w, y = p[:, :, 0], p[:, :, 2], p[:, :, 1]
                den = (w[:, 1] - w[:, 2]) * (u[:, 0] - u[:, 2]) + (u[:, 2] - u[:, 1]) * (w[:, 0] - w[:, 2])
                ok = np.abs(den) > 1e-9
                d = np.where(ok, den, 1.0)
                l0 = ((w[:, 1] - w[:, 2]) * (gx - u[:, 2]) + (u[:, 2] - u[:, 1]) * (gz - w[:, 2])) / d
                l1 = ((w[:, 2] - w[:, 0]) * (gx - u[:, 2]) + (u[:, 0] - u[:, 2]) * (gz - w[:, 2])) / d
                l2 = 1 - l0 - l1
                inside = ok & (l0 >= -1e-6) & (l1 >= -1e-6) & (l2 >= -1e-6)
                yy = l0 * y[:, 0] + l1 * y[:, 1] + l2 * y[:, 2]
                walk = self.ny[idx] >= MIN_NORMAL
            for k in range(CELL * CELL):
                key = (c[0] * CELL + k // CELL, c[1] * CELL + k % CELL)
                if len(idx) and inside[k].any():
                    m = inside[k]; o = np.argsort(yy[k][m])
                    out[key] = (yy[k][m][o], walk[m][o])
                else:
                    out[key] = (np.zeros(0), np.zeros(0, bool))
            self.cols.update(out); self.done.add(c)
        return self.cols[(px, pz)]

    def floors(self, px, pz):
        """Heights at this sample where a player can stand."""
        ys, walk = self.column(px, pz)
        out = []
        for i in np.where(walk)[0]:
            y = ys[i]
            # overlapping triangles give the same floor twice; keep one
            if not ((ys > y + SKIN) & (ys < y + HEAD)).any() and not (out and y - out[-1] <= SKIN): out.append(float(y))
        return out

    def empty(self, px, pz, a, b):
        ys, _ = self.column(px, pz)
        return not ((ys > a) & (ys < b)).any()

    def clear(self, p, q, y):
        """No triangle crosses the straight line from sample p to sample q at height y."""
        return self.clear_line(p[0] + 0.5, p[1] + 0.5, q[0] + 0.5, q[1] + 0.5, y)

    def clear_line(self, x1, z1, x2, z2, y):
        """The same for any two points, in metres from the tile's corner."""
        cells = {(int(x1 // CELL), int(z1 // CELL)), (int(x2 // CELL), int(z2 // CELL))}
        idx = np.unique(np.concatenate([self.cell(*c) for c in cells]))
        if not len(idx): return True
        o = np.array([x1 - 128, y, z1 - 128]); d = np.array([x2 - x1, 0.0, z2 - z1], np.float64)
        T = self.P[idx]
        e1, e2 = T[:, 1] - T[:, 0], T[:, 2] - T[:, 0]
        pv = np.cross(d, e2); det = (e1 * pv).sum(1)
        ok = np.abs(det) > 1e-12
        inv = 1.0 / np.where(ok, det, 1.0)
        tv = o - T[:, 0]
        u = (tv * pv).sum(1) * inv
        qv = np.cross(tv, e1)
        v = (qv @ d) * inv
        t = (e2 * qv).sum(1) * inv
        return not (ok & (u >= -1e-6) & (v >= -1e-6) & (u + v <= 1 + 1e-6) & (t >= -1e-6) & (t <= 1 + 1e-6)).any()


def can_step(t, p, y1, q, y2):
    dy = y2 - y1
    if dy > STEP_UP or dy < -FALL: return False
    top = max(y1, y2)
    if not t.empty(q[0], q[1], y2 + SKIN, top + HEAD) or not t.empty(p[0], p[1], y1 + SKIN, top + HEAD): return False
    return t.clear(p, q, top + 0.5) and t.clear(p, q, top + 1.3)


def unseen(t, ca, ha, cb, hb):
    """No collision between two neighbouring cells: three parallel lines, two heights."""
    x1, z1, x2, z2 = ca[0] * CELL + 2.0, ca[1] * CELL + 2.0, cb[0] * CELL + 2.0, cb[1] * CELL + 2.0
    ln = np.hypot(x2 - x1, z2 - z1); nx, nz = -(z2 - z1) / ln, (x2 - x1) / ln
    top = max(ha, hb)
    return all(t.clear_line(x1 + nx * o, z1 + nz * o, x2 + nx * o, z2 + nz * o, top + y) for o in (-1.0, 0.0, 1.0) for y in (0.6, 1.3))


def judge(t, ca, ha, cb, hb, game=False):
    """True when collision shows a player can get from node a's floor to node b's."""
    x0, x1 = min(ca[0], cb[0]) * CELL, (max(ca[0], cb[0]) + 1) * CELL
    z0, z1 = min(ca[1], cb[1]) * CELL, (max(ca[1], cb[1]) + 1) * CELL
    lo, hi = min(ha, hb) - NODE_TOL - 0.5, max(ha, hb) + NODE_TOL + 0.5
    surf = {}
    for px in range(x0, x1):
        for pz in range(z0, z1):
            fl = [y for y in t.floors(px, pz) if lo <= y <= hi]
            if fl: surf[(px, pz)] = fl
    def of(c, h):
        return {(p, y) for p, fl in surf.items() if (p[0] // CELL, p[1] // CELL) == c for y in fl if abs(y - h) <= NODE_TOL}
    FA, FB = of(ca, ha), of(cb, hb)
    if len(FA) < MIN_SAMPLES or len(FB) < MIN_SAMPLES:
        return unseen(t, ca, ha, cb, hb) if game and ca != cb and abs(hb - ha) <= NO_FLOOR_DH else False
    def flood(seeds, both_ways=False):
        seen, todo = set(seeds), list(seeds)
        while todo:
            p, y = todo.pop()
            for dx, dz in NB:
                q = (p[0] + dx, p[1] + dz)
                for y2 in surf.get(q, ()):
                    if (q, y2) in seen: continue
                    if can_step(t, p, y, q, y2) and (not both_ways or can_step(t, q, y2, p, y)):
                        seen.add((q, y2)); todo.append((q, y2))
            if both_ways: continue
            # walking off an edge carries a body a metre or two: a drop may land two samples
            # away when the sample between holds no floor to land on first
            for dx, dz in NB2:
                q = (p[0] + dx, p[1] + dz); mid = (p[0] + dx // 2, p[1] + dz // 2)
                for y2 in surf.get(q, ()):
                    if (q, y2) in seen or y2 > y - DROP_MIN: continue
                    if any(y2 - 0.5 <= v <= y + STEP_UP for v in t.floors(*mid)): continue
                    if can_step(t, p, y, q, y2):
                        seen.add((q, y2)); todo.append((q, y2))
        return seen
    # the first node's own floor must be mostly one piece, or its samples include another
    # room; the largest piece is taken as the node
    own, left = set(), set(FA)
    while left and len(left) > len(own & FA):
        part = flood([next(iter(left))], both_ways=True)
        left -= part
        if len(part & FA) > len(own & FA): own = part
    if len(FA & own) < SHARE * len(FA): return False
    start = FA & own
    if FA & FB:
        # same floor height in the same place: both must be one walkable piece
        allf = FA | FB
        return len(allf & own) >= SHARE * len(allf)
    seen = flood(start)
    return len(FB & seen) >= REACH * len(FB)


def tile_job(args):
    X, Z, tasks = args
    path = os.path.join(SOUP, f'soup_{X:02d}_{Z:02d}.bin')
    if not os.path.exists(path): return [(k, False) for k, *_ in tasks]
    cells = {c for _, ca, _, cb, _, _ in tasks for c in (ca, cb)}
    t = Tile(path, cells)
    return [(k, judge(t, ca, ha, cb, hb, game)) for k, ca, ha, cb, hb, game in tasks]


def init(soup):
    global SOUP
    SOUP = soup


def main(npz, map_id, soup, out):
    z = dict(np.load(npz, allow_pickle=True))
    g = grace_report.load_graph(npz, map_id)
    key, h, gx, gy, W, n = g['key'], g['h'].astype(np.float64), g['gx'], g['gy'], g['W'], g['n']
    game = np.array([str(nm) != 'player' for nm in z['unit_names']])[z['unit']]      # nodes of the game's own mesh
    G = g['G'].tocoo()
    src, dst = [G.row], [G.col]
    added, judged = [], {}
    pool = Pool(8, init, (soup,))
    for rnd in range(1, ROUNDS + 1):
        s_all, d_all = np.concatenate(src), np.concatenate(dst)
        A = coo_matrix((np.ones(len(s_all), np.int8), (s_all, d_all)), shape=(n, n)).tocsr()
        npiece, piece = connected_components(A, directed=True, connection='strong')
        size = np.bincount(piece, minlength=npiece)
        # pairs of pieces that already have a link from the first to the second
        linked = set(np.unique(piece[s_all].astype(np.int64) * npiece + piece[d_all]).tolist())
        # Candidate pairs: node a (of any piece: the ledge a player drops from is often a
        # single node), node b of another piece of at least MIN_PIECE nodes, in the same or
        # a neighbouring cell. Two cells apart counts too when the nodes are nearly level:
        # a cell in between that holds no node at all.
        big = np.arange(n)
        ca, cb = [], []
        for dx in (-2, -1, 0, 1, 2):
            for dy in (-2, -1, 0, 1, 2):
                far = max(abs(dx), abs(dy)) == 2
                q = (gy[big] + dy) * W + gx[big] + dx
                lo, hi = np.searchsorted(key, q, 'left'), np.searchsorted(key, q, 'right')
                for k in range(int((hi - lo).max()) if len(lo) else 0):
                    b = lo + k; ok = b < hi; b = np.where(ok, b, 0)
                    dh = h[b] - h[big]
                    ok &= (piece[b] != piece[big]) & (size[piece[b]] >= MIN_PIECE) & (dh <= STEP_UP + NODE_TOL) & (dh >= (-(STEP_UP + NODE_TOL) if far else -FALL))
                    ca.append(big[ok]); cb.append(b[ok])
        ca, cb = np.concatenate(ca), np.concatenate(cb)
        pair = piece[ca].astype(np.int64) * npiece + piece[cb]
        fresh = ~np.isin(pair, np.fromiter(linked, np.int64, len(linked)))
        ca, cb, pair = ca[fresh], cb[fresh], pair[fresh]
        # per pair of pieces: the least demanding candidates first, a limited number per round
        cost = np.abs(h[cb] - h[ca]) + np.hypot(gx[cb] - gx[ca], gy[cb] - gy[ca]) * CELL
        order = np.lexsort((cost, pair))
        ca, cb, pair = ca[order], cb[order], pair[order]
        todo, count = [], {}
        for a, b, k in zip(ca.tolist(), cb.tolist(), pair.tolist()):
            if (a, b) in judged or count.get(k, 0) >= TRIES: continue
            count[k] = count.get(k, 0) + 1; todo.append((a, b))
        jobs = {}
        for a, b in todo:
            wx, wz = gx[a] * CELL + 2 - OFFSET_X, OFFSET_Y - (gy[a] * CELL + 2)
            X, Z = int(wx // 256), int(wz // 256)
            def local(i):
                lx = gx[i] * CELL - OFFSET_X - X * 256
                lz = OFFSET_Y - (gy[i] + 1) * CELL - Z * 256
                return (int(lx // CELL), int(lz // CELL))
            adjacent = max(abs(int(gx[a] - gx[b])), abs(int(gy[a] - gy[b]))) <= 1
            # the no-floor rule is for neighbouring cells only: two cells apart with nothing between is a gap
            jobs.setdefault((X, Z), []).append(((a, b), local(a), float(h[a]), local(b), float(h[b]), bool(adjacent and game[a] and game[b])))
        for res in pool.imap_unordered(tile_job, [(X, Z, t) for (X, Z), t in jobs.items()]):
            for k, ok in res: judged[k] = ok
        # keep a few well separated links per pair of pieces
        new, kept = [], {}
        for a, b, k in zip(ca.tolist(), cb.tolist(), pair.tolist()):
            if not judged.get((a, b)): continue
            lst = kept.setdefault(k, [])
            if len(lst) >= KEEP or any(np.hypot(gx[b] - gx[o], gy[b] - gy[o]) * CELL < SPACING for o in lst): continue
            lst.append(b); new.append((a, b))
        print(f'round {rnd}: pieces of at least {MIN_PIECE} nodes {int((size >= MIN_PIECE).sum())}, largest {int(size.max())} of {n} | neighbouring pairs without a link {len(count)} | places tried {len(todo)} | links added {len(new)}', flush=True)
        if not new: break
        new = np.array(new)
        added.append(new); src.append(new[:, 0]); dst.append(new[:, 1])
    pool.close()
    added = np.concatenate(added) if added else np.zeros((0, 2), np.int64)
    dz = h[added[:, 1]] - h[added[:, 0]]
    ok = (dz <= limits.LEDGE_MAX_RISE) & (dz >= -limits.LEDGE_MAX_FALL)
    added = added[ok]
    have = set(map(tuple, z['jumps'].tolist()))
    extra = np.array([p for p in map(tuple, added.tolist()) if p not in have], np.int64).reshape(-1, 2)
    z['jumps'] = np.concatenate([z['jumps'], extra])
    z['ledge_checked'] = extra
    np.savez_compressed(out, **z)
    print(f'collision-checked links added: {len(extra)} (falls up to {-dz.min() if len(dz) else 0:.1f} m, rises up to {dz.max() if len(dz) else 0:.1f} m)')


if __name__ == '__main__':
    main(*sys.argv[1:5])
