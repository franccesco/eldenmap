"""Assemble the navigation meshes of one world map into a routing graph.

Usage: build_nav.py <mapId> <overworld bnd dir> <dungeon bnd dir> <frames.json> <out.npz> [player navmesh dir]
  mapId  M00 (Lands Between: overworld tiles plus every dungeon drawn on that map)
         M01 (Underground: the m12 maps)

Without the last argument the graph is the game's own navigation mesh, which is built for
enemies: it is cut at every small ledge and seam, and many of those cuts are only joined
one way. With it (the rc_XX_YY.bin files from recast_tiles.mjs) the player navmesh
generated from collision geometry is added on top: its walking links join the game-mesh
nodes it passes over, and its ground near the game's mesh becomes extra nodes. The game's
mesh is kept whole, because the collision that can be rebuilt has holes (some objects have
no collision file, moving platforms are absent), so the result never connects less than
the game's mesh alone.
"""
import glob, json, os, re, sys
import numpy as np
from multiprocessing import Pool
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
import frames, limits, meshgraph, navmesh

CELL = meshgraph.CELL
W = 10496 // CELL          # grid width/height of the whole map
OFFSET_X, OFFSET_Y = -7168, 16640
SEAM_DH = 1.5              # overworld tile edges: height difference still joined
STITCH_XZ = 0.1            # dungeon borders: horizontal distance that counts as touching
STITCH_Y = 0.5
MASK_CELLS = 2             # player ground must lie within this many cells of the game's mesh
MASK_DH = 6.0              # ... and this many metres of its height
MATCH_DH = 1.0             # a player node this close in height to a game node in its cell is the same place
MIN_FRAGMENT = 150         # nodes; smaller unconnected overworld groups are dropped (rooftops, rocks)
MIN_DUNGEON_FRAGMENT = 8   # dungeon rooms are small and often cut off by a door or lift, so keep them
DIRS = [(1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1)]


def master_of(name):
    area = int(name[1:3])
    return 'M01' if area == 12 else 'M10' if area in (20, 21, 22, 25, 28, 40, 41, 42, 43, 61) else 'M00'


def sea_candidates(path):
    """Heights of flat planes that fill a whole overworld tile (placeholder sea, not ground)."""
    out = []
    for f, e, v in navmesh.load_tile(path, 'n'):
        if not len(f): continue
        flat, h, area = navmesh.flat_faces(f, e, v)
        if not flat.any(): continue
        vals, inv = np.unique(h[flat], return_inverse=True)
        ar = np.bincount(inv, weights=area[flat])
        out += [float(x) for x in vals[ar >= 64000]]
    return out


def merge(parts):
    """Concatenate per-mesh results into one index space."""
    off, out = 0, dict(gx=[], gy=[], h=[], links=[], jumps=[], bpts=[], bnode=[], piece=[])
    for k, r in enumerate(parts):
        n = len(r['h'])
        for key in ('gx', 'gy', 'h'): out[key].append(r[key])
        out['links'].append(r['links'] + off); out['jumps'].append(r['jumps'] + off)
        if 'bpts' in r:
            out['bpts'].append(r['bpts']); out['bnode'].append(r['bnode'] + off); out['piece'].append(np.full(len(r['bnode']), k))
        off += n
    res = {k: (np.concatenate(v) if v else np.zeros((0, 3) if k == 'bpts' else (0, 2) if k in ('links', 'jumps') else 0)) for k, v in out.items()}
    return res


def tile_work(args):
    path, sea, want_border = args
    m = re.search(r'm60_(\d+)_(\d+)_00', path)
    X, Z = int(m.group(1)), int(m.group(2))
    parts = []
    try:
        for f, e, v in navmesh.load_tile(path, 'n'):
            if not len(f): continue
            P = np.stack([X * 256 + 128 + v[:, 0].astype(np.float64) + OFFSET_X, OFFSET_Y - (Z * 256 + 128 + v[:, 2].astype(np.float64)), v[:, 1].astype(np.float64)], 1)
            drop = None
            if len(sea):
                flat, fh, _ = navmesh.flat_faces(f, e, v)
                drop = flat & (np.abs(fh[:, None] - np.asarray(sea)[None, :]).min(1) <= 0.15)
            r = meshgraph.process_mesh(f, e, P, drop, want_border)
            if r: parts.append(r)
    except Exception as ex:
        print('FAIL', path, repr(ex)); return None
    if not parts: return None
    r = merge(parts)
    gx0, gy0 = (X * 256 + OFFSET_X) // CELL, (OFFSET_Y - (Z + 1) * 256) // CELL
    r['border'] = (r['gx'] <= gx0) | (r['gx'] >= gx0 + 63) | (r['gy'] <= gy0) | (r['gy'] >= gy0 + 63)
    r['name'] = f'm60_{X:02d}_{Z:02d}'
    if want_border:   # world frame: x east, height, z north
        r['wpts'] = np.stack([r['bpts'][:, 0] - OFFSET_X, r['bpts'][:, 2], OFFSET_Y - r['bpts'][:, 1]], 1)
    return r


def dungeon_work(args):
    path, anchors = args
    name = os.path.basename(path)[:9]
    parts, lpts, wpts = [], [], []
    try:
        for f, e, v in navmesh.load_tile(path, 'n'):
            if not len(f): continue
            v = v[:, :3].astype(np.float64)
            c = v.mean(0)
            a = min(anchors, key=lambda q: (q['x'] - c[0]) ** 2 + (q['z'] - c[2]) ** 2)
            ax, _, az = a['add']
            ay = anchors[0]['add'][1]        # one height offset for the whole map
            P = np.stack([v[:, 0] + ax + OFFSET_X, OFFSET_Y - (v[:, 2] + az), v[:, 1] + ay], 1)
            r = meshgraph.process_mesh(f, e, P, None, True)
            if not r: continue
            b = r['bpts'].astype(np.float64)
            wx, wz, hy = b[:, 0] - OFFSET_X, OFFSET_Y - b[:, 1], b[:, 2]
            lpts.append(np.stack([wx - ax, hy - ay, wz - az], 1))          # the map's own coordinates
            wpts.append(np.stack([wx, hy - ay + a['add'][1], wz], 1))      # world, with this anchor's height
            parts.append(r)
    except Exception as ex:
        print('FAIL', path, repr(ex)); return None
    if not parts: return None
    r = merge(parts)
    r['lpts'], r['wpts'] = np.concatenate(lpts), np.concatenate(wpts)
    r['name'] = name
    r['border'] = np.zeros(len(r['h']), bool)
    # join the map's own pieces where their open borders coincide
    r['seams'] = touching(r['lpts'], r['bnode'], r['piece'], r['lpts'], r['bnode'], r['piece'])
    return r


def player_tile_work(args):
    """Grid nodes of one tile from the player navmesh (triangles in the tile's coordinates)."""
    path, X, Z = args
    try:
        b = open(path, 'rb').read()
        nv, nt = np.frombuffer(b, '<u4', 2)
        if nt == 0: return None
        V0 = np.frombuffer(b, '<f4', nv * 3, 8).reshape(-1, 3); I = np.frombuffer(b, '<u4', nt * 3, 8 + nv * 12).reshape(-1, 3)
        f, e, V = navmesh.from_triangles(V0, I)
        P = np.stack([X * 256 + 128 + V[:, 0] + OFFSET_X, OFFSET_Y - (Z * 256 + 128 + V[:, 2]), V[:, 1]], 1)
        r = meshgraph.process_mesh(f, e, P)
    except Exception as ex:
        print('FAIL', path, repr(ex)); return None
    if not r: return None
    # the mesh was generated with a margin; keep the tile's own cells
    gx0, gy0 = (X * 256 + OFFSET_X) // CELL, (OFFSET_Y - (Z + 1) * 256) // CELL
    inside = (r['gx'] >= gx0) & (r['gx'] < gx0 + 64) & (r['gy'] >= gy0) & (r['gy'] < gy0 + 64)
    if not inside.any(): return None
    remap = np.cumsum(inside) - 1
    l = r['links']; l = remap[l[inside[l[:, 0]] & inside[l[:, 1]]]]
    gx, gy = r['gx'][inside], r['gy'][inside]
    return dict(gx=gx, gy=gy, h=r['h'][inside], links=l, jumps=np.zeros((0, 2), np.int64), name=f'p60_{X:02d}_{Z:02d}',
                border=(gx <= gx0) | (gx >= gx0 + 63) | (gy <= gy0) | (gy >= gy0 + 63))


def seam_links(key, hh, unit, border, gx, gy):
    """Links between tiles: cells on a tile edge join the neighbouring tile's edge cells at
    the same height. Arrays must be sorted by key."""
    b = np.where(border)[0]
    seam = [np.zeros((0, 2), np.int64)]
    for dx, dy in DIRS:
        lo, hi = ranges(key, (gy[b] + dy) * W + gx[b] + dx)
        for k in range(int((hi - lo).max()) if len(lo) else 0):
            t = lo + k
            ok = t < hi
            t = np.where(ok, t, 0)
            ok &= border[t] & (unit[t] != unit[b]) & (np.abs(hh[t] - hh[b]) <= SEAM_DH)
            seam.append(np.stack([b[ok], t[ok]], 1))
    return np.concatenate(seam)


def player_layer(player_dir, egx, egy, eh):
    """What the player navmesh adds to the game-mesh nodes (egx, egy, eh, in their current
    order): extra nodes and walking links. Link ends are indices into the game nodes, or
    len(game nodes) + index for an extra node."""
    jobs = []
    for q in sorted(glob.glob(os.path.join(player_dir, 'rc_*.bin'))):
        m = re.search(r'rc_(\d+)_(\d+)\.bin', q); jobs.append((q, int(m.group(1)), int(m.group(2))))
    with Pool(8) as p:
        pres = [r for r in p.map(player_tile_work, jobs, chunksize=4) if r]
    if not pres: return None
    off = np.cumsum([0] + [len(r['h']) for r in pres])
    pgx = np.concatenate([r['gx'] for r in pres]).astype(np.int64); pgy = np.concatenate([r['gy'] for r in pres]).astype(np.int64)
    ph = np.concatenate([r['h'] for r in pres]); punit = np.concatenate([np.full(len(r['h']), k) for k, r in enumerate(pres)])
    pborder = np.concatenate([r['border'] for r in pres])
    plinks = np.concatenate([r['links'] + off[k] for k, r in enumerate(pres)])
    # joins between player tiles
    pkey = pgy * W + pgx
    o = np.lexsort((ph, pkey)); inv = np.empty(len(o), np.int64); inv[o] = np.arange(len(o))
    seam = o[seam_links(pkey[o], ph[o], punit[o], pborder[o], pgx[o], pgy[o])]
    plinks = np.concatenate([plinks, seam])
    # where does each player node sit relative to the game's mesh?
    ekey = egy.astype(np.int64) * W + egx
    eo = np.lexsort((eh, ekey)); ekey_s, eh_s = ekey[eo], eh[eo]
    near = near_layers(ekey_s, eh_s, pgx, pgy, ph, MASK_CELLS, MASK_DH) >= 0          # inside the mask
    same = near_layers(ekey_s, eh_s, pgx, pgy, ph, 0, MATCH_DH)                        # the game node it coincides with
    matched = same >= 0
    new = near & ~matched
    target = np.full(len(ph), -1, np.int64)
    target[matched] = eo[same[matched]]
    target[new] = len(eh) + np.arange(int(new.sum()))
    a, b = target[plinks[:, 0]], target[plinks[:, 1]]
    ok = (a >= 0) & (b >= 0) & (a != b)
    links = np.unique(np.stack([np.minimum(a[ok], b[ok]), np.maximum(a[ok], b[ok])], 1), axis=0)
    print('player tiles', len(pres), 'nodes', len(ph), '| coincide with a game node', int(matched.sum()), '| extra ground kept', int(new.sum()), '| outside the mask', int((~near).sum()), '| links added', len(links))
    return dict(gx=pgx[new], gy=pgy[new], h=ph[new], links=links)


def near_layers(key, hh, qx, qy, qh, radius, max_dh):
    """For each query (cell x, cell y, height): the node within `radius` cells whose height is
    closest (and within max_dh), preferring the same cell. -1 when there is none."""
    best = np.full(len(qx), -1, np.int64); bd = np.full(len(qx), np.inf)
    for dy in range(-radius, radius + 1):
        for dx in range(-radius, radius + 1):
            lo, hi = ranges(key, (qy + dy) * W + qx + dx)
            pen = np.hypot(dx, dy) * 0.01
            for k in range(int((hi - lo).max()) if len(lo) else 0):
                t = lo + k; ok = t < hi; t = np.where(ok, t, 0)
                d = np.abs(hh[t] - qh)
                ok &= (d <= max_dh) & (d + pen < bd)
                best[ok] = t[ok]; bd[ok] = (d + pen)[ok]
    return best


def touching(pa, na, ga, pb, nb, gb):
    """Node pairs (a, b) whose border points coincide. Points are [x, height, z]; g* is a
    group id per point, and points of the same group are never matched."""
    if not len(pa) or not len(pb): return np.zeros((0, 2), np.int64)
    tree = cKDTree(pb[:, [0, 2]])
    out = []
    for i, js in enumerate(tree.query_ball_point(pa[:, [0, 2]], STITCH_XZ)):
        for j in js:
            if ga[i] != gb[j] and abs(pa[i, 1] - pb[j, 1]) <= STITCH_Y: out.append((na[i], nb[j]))
    return np.unique(np.array(out, np.int64).reshape(-1, 2), axis=0)


def ranges(keys, q):
    return np.searchsorted(keys, q, 'left'), np.searchsorted(keys, q, 'right')


def main(master, tile_dir, dungeon_dir, frames_json, out, player_dir=None):
    rows = json.load(open(frames_json))
    anchors, relations = frames.anchors(rows), frames.relations(rows)
    dpaths = [p for p in sorted(glob.glob(os.path.join(dungeon_dir, 'm*_00.nvmhktbnd')))
              if not os.path.basename(p).startswith(('m60', 'm61')) and master_of(os.path.basename(p)) == master]
    unplaced = [os.path.basename(p)[:9] for p in dpaths if os.path.basename(p)[:9] not in anchors]
    if unplaced: print('dungeon maps with no position in the game table, left out:', unplaced)
    dpaths = [p for p in dpaths if os.path.basename(p)[:9] in anchors]
    tpaths = sorted(glob.glob(os.path.join(tile_dir, 'm60_*_00.nvmhktbnd'))) if master == 'M00' else []

    with Pool(8) as p:
        dres = [r for r in p.map(dungeon_work, [(q, anchors[os.path.basename(q)[:9]]) for q in dpaths]) if r]
        # overworld tiles that a dungeon reaches need their open borders for joining
        need = set()
        for r in dres:
            x0, z0, x1, z1 = r['wpts'][:, 0].min() - 8, r['wpts'][:, 2].min() - 8, r['wpts'][:, 0].max() + 8, r['wpts'][:, 2].max() + 8
            for X in range(int(x0 // 256), int(x1 // 256) + 1):
                for Z in range(int(z0 // 256), int(z1 // 256) + 1): need.add(f'm60_{X:02d}_{Z:02d}')
        sea = sorted({h for hs in p.map(sea_candidates, tpaths, chunksize=4) for h in hs})
        if tpaths: print('sea plane heights', sea)
        tres = [r for r in p.map(tile_work, [(q, sea, os.path.basename(q)[:9] in need) for q in tpaths], chunksize=4) if r]
    units = tres + dres
    print('overworld tiles', len(tres), 'dungeon maps', len(dres))

    off, base = 0, {}
    for r in units:
        base[r['name']] = off; off += len(r['h'])
    gx = np.concatenate([r['gx'] for r in units]).astype(np.int64); gy = np.concatenate([r['gy'] for r in units]).astype(np.int64)
    hh = np.concatenate([r['h'] for r in units])
    unit = np.concatenate([np.full(len(r['h']), k) for k, r in enumerate(units)])
    border = np.concatenate([r['border'] for r in units])
    links = np.concatenate([r['links'] + base[r['name']] for r in units])
    jumps = np.concatenate([r['jumps'] + base[r['name']] for r in units])
    stitch = [r['seams'] + base[r['name']] for r in dres]
    print('nodes', len(hh), 'links', len(links), 'ledge links', len(jumps), 'joins inside dungeon maps', sum(len(s) for s in stitch))

    names = [r['name'] for r in units]
    if player_dir:
        add = player_layer(player_dir, gx, gy, hh)
        if add:
            links = np.concatenate([links, add['links']])
            gx, gy, hh = np.concatenate([gx, add['gx']]), np.concatenate([gy, add['gy']]), np.concatenate([hh, add['h']])
            unit = np.concatenate([unit, np.full(len(add['h']), len(units))]); border = np.concatenate([border, np.zeros(len(add['h']), bool)])
            names.append('player')

    byname = {r['name']: r for r in units}
    # dungeon map to dungeon map, where the game table says they share geometry
    for a, b, d in relations:
        if a in byname and b in byname and a != b:
            ra, rb = byname[a], byname[b]
            s = touching(ra['lpts'] + np.asarray(d), ra['bnode'], np.zeros(len(ra['bnode'])), rb['lpts'], rb['bnode'], np.ones(len(rb['bnode'])))
            if len(s): stitch.append(s + [base[a], base[b]]); print(f'  joined {a} to {b}: {len(s)} links')
    # dungeon map to the overworld
    tb = [r for r in tres if 'wpts' in r and len(r['wpts'])]
    if tb and dres:
        tp = np.concatenate([r['wpts'] for r in tb]); tn = np.concatenate([r['bnode'] + base[r['name']] for r in tb])
        for r in dres:
            s = touching(r['wpts'], r['bnode'] + base[r['name']], np.zeros(len(r['bnode'])), tp, tn, np.ones(len(tn)))
            if len(s): stitch.append(s); print(f'  joined {r["name"]} to the overworld: {len(s)} links')
    stitch = np.concatenate(stitch) if stitch else np.zeros((0, 2), np.int64)

    # sort nodes by cell then height
    key = gy * W + gx
    order = np.lexsort((hh, key))
    rank = np.empty(len(order), np.int64); rank[order] = np.arange(len(order))
    key, hh, unit, border, gx, gy = key[order], hh[order], unit[order], border[order], gx[order], gy[order]
    links, jumps, stitch = rank[links], rank[jumps], rank[stitch]

    # overworld tile edges, by height
    seam = seam_links(key, hh, unit, border, gx, gy)
    print('tile edge links', len(seam), 'dungeon joins', len(stitch))
    und = np.concatenate([links, links[:, ::-1], seam, seam[:, ::-1], stitch, stitch[:, ::-1]])
    und = np.unique(und[und[:, 0] != und[:, 1]], axis=0)
    is_dungeon = (unit >= len(tres)) & (unit < len(units))

    # Enforce the physical limits on the grid nodes each link joins. A link can be fine on the
    # mesh and still wrong here, because a node's height is the average over its 4 m cell.
    flat = np.hypot(gx[und[:, 1]] - gx[und[:, 0]], gy[und[:, 1]] - gy[und[:, 0]]) * CELL
    ok = (np.abs(hh[und[:, 1]] - hh[und[:, 0]]) <= np.maximum(limits.WALK_MAX_SLOPE * flat, limits.SAME_CELL_DH)) & (flat <= CELL * limits.EXTRA_MAX_CELLS)
    print('walk links over the slope limit removed', int((~ok).sum()))
    und = und[ok]
    dzj = hh[jumps[:, 1]] - hh[jumps[:, 0]]
    gapj = np.hypot(gx[jumps[:, 1]] - gx[jumps[:, 0]], gy[jumps[:, 1]] - gy[jumps[:, 0]]) * CELL
    ok = (dzj <= limits.LEDGE_MAX_RISE) & (dzj >= -limits.LEDGE_MAX_FALL) & (gapj <= limits.LEDGE_MAX_GAP)
    print('ledge links outside the rise/fall/gap limits removed', int((~ok).sum()))
    jumps = jumps[ok]

    # drop fragments too small to matter
    n = len(hh)
    allp = np.concatenate([und, jumps])
    _, lab = connected_components(coo_matrix((np.ones(len(allp), np.int8), (allp[:, 0], allp[:, 1])), shape=(n, n)), directed=False)
    size = np.bincount(lab)
    dungeon = np.zeros(len(size), bool); dungeon[np.unique(lab[is_dungeon])] = True
    keep = (size >= MIN_FRAGMENT)[lab] | (dungeon & (size >= MIN_DUNGEON_FRAGMENT))[lab]
    print('dropped fragment nodes', int((~keep).sum()), 'kept', int(keep.sum()))
    remap = np.cumsum(keep) - 1
    und = remap[und[keep[und[:, 0]] & keep[und[:, 1]]]]
    jumps = remap[jumps[keep[jumps[:, 0]] & keep[jumps[:, 1]]]]
    key, hh, gx, gy, unit = key[keep], hh[keep], gx[keep], gy[keep], unit[keep]

    # direction masks: bit d means "linked to the nearest-height node in the cell at DIRS[d]";
    # every other walking link is stored as an explicit pair
    a, c = und[:, 0], und[:, 1]
    ddx, ddy = gx[c] - gx[a], gy[c] - gy[a]
    adj = (np.maximum(np.abs(ddx), np.abs(ddy)) == 1)
    dcode = np.full((3, 3), -1)
    for d, (dx, dy) in enumerate(DIRS): dcode[dy + 1, dx + 1] = d
    d = np.where(adj, dcode[np.clip(ddy, -1, 1) + 1, np.clip(ddx, -1, 1) + 1], 0)
    lo, hi = ranges(key, key[c])
    best = lo.copy(); bd = np.abs(hh[lo] - hh[a])
    for k in range(1, int((hi - lo).max())):
        t = lo + k; ok = t < hi; t = np.where(ok, t, lo)
        dd = np.abs(hh[t] - hh[a])
        m = ok & (dd < bd)
        best[m] = t[m]; bd[m] = dd[m]
    nearest = adj & (best == c)
    mask = np.zeros(len(hh), np.uint8)
    np.bitwise_or.at(mask, a[nearest], (1 << d[nearest]).astype(np.uint8))
    extra_walk = und[~nearest]
    print('grid links', int(nearest.sum()), 'explicit walk links', len(extra_walk))

    jk = set(map(tuple, und.tolist()))
    jumps = np.array([p for p in map(tuple, np.unique(jumps, axis=0).tolist()) if p not in jk], np.int64).reshape(-1, 2)
    print('ledge links kept', len(jumps))
    names = np.array(names)
    np.savez_compressed(out, key=key, h=hh, mask=mask, extra_walk=extra_walk, jumps=jumps, W=W, CELL=CELL, unit=unit.astype(np.int32), unit_names=names)


if __name__ == '__main__':
    main(*sys.argv[1:7])
