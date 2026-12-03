"""How many Sites of Grace can route to each other on a built graph.

Usage: grace_report.py <nav.npz> <mapId> [--list]
A grace is "on the graph" when a node lies within 12 m of it on the map and 4 m of its
height. Graces are then grouped by two-way reachability (hand-written connectors
included): two graces in one group can route to each other in both directions. The size
of the largest group over the number of graces is the map's reliability figure.
"""
import json, os, sys
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
import navgraph, connectors

HERE = os.path.dirname(os.path.abspath(__file__))
SNAP_M, SNAP_DH = 12.0, 4.0


def load_graph(npz, map_id):
    key, h, mask, ew, j, W, CELL = navgraph.load(npz)
    gx, gy = key % W, key // W
    A, B, _ = navgraph.grid_links(key, h, mask, W)
    src = [A, ew[:, 0], j[:, 0]]; dst = [B, ew[:, 1], j[:, 1]]
    size = connectors.piece_sizes(len(key), np.concatenate(src), np.concatenate(dst))
    for c in connectors.load(map_id):
        ends = connectors.ends(key, h, W, CELL, c, map_id, size)
        if min(ends) >= 0 and ends[0] != ends[1]:
            src.append(np.array(ends[:1])); dst.append(np.array(ends[1:]))
            if not c.get('oneway'): src.append(np.array(ends[1:])); dst.append(np.array(ends[:1]))
    src, dst = np.concatenate(src), np.concatenate(dst)
    n = len(key)
    G = coo_matrix((np.ones(len(src), np.int8), (src, dst)), shape=(n, n)).tocsr()
    return dict(key=key, h=h, gx=gx, gy=gy, W=W, CELL=CELL, G=G, n=n)


def snap(g, x, y, hz):
    CELL, W = g['CELL'], g['W']
    r = int(SNAP_M // CELL) + 1
    cx, cy = int(x // CELL), int(y // CELL)
    best, bd = -1, 1e9
    for dy in range(-r, r + 1):
        k0 = (cy + dy) * W + cx - r
        lo, hi = np.searchsorted(g['key'], k0, 'left'), np.searchsorted(g['key'], k0 + 2 * r, 'right')
        for t in range(lo, hi):
            d = np.hypot(g['gx'][t] * CELL + CELL / 2 - x, g['gy'][t] * CELL + CELL / 2 - y)
            dh = abs(g['h'][t] - hz)
            if d <= SNAP_M and dh <= SNAP_DH and d + dh * 3 < bd: best, bd = t, d + dh * 3
    return best


def report(npz, map_id, data_js=None):
    data_js = data_js or os.path.join(HERE, '..', '..', 'data', 'data.js')
    src = open(data_js).read()
    graces = json.loads(src[src.index('{'):src.rindex('}') + 1])['poi'][map_id]['graces']
    g = load_graph(npz, map_id)
    _, scc = connected_components(g['G'], directed=True, connection='strong')
    _, wcc = connected_components(g['G'], directed=False)
    rows = []
    for gr in graces:
        hz = gr[-1]
        node = snap(g, gr[0], gr[1], hz) if isinstance(hz, (int, float)) else -1
        rows.append(dict(name=gr[2], region=gr[3], x=gr[0], y=gr[1], h=hz, node=node, group=int(scc[node]) if node >= 0 else -1, island=int(wcc[node]) if node >= 0 else -1))
    on = [r for r in rows if r['node'] >= 0]
    groups = {}
    for r in on: groups.setdefault(r['group'], []).append(r)
    main = max(groups.values(), key=len) if groups else []
    return rows, on, main, groups


if __name__ == '__main__':
    rows, on, main, groups = report(sys.argv[1], sys.argv[2])
    print(f'{sys.argv[2]}: {len(rows)} graces, {len(on)} on the graph, {len(main)} in the largest two-way group ({len(main) / len(rows):.0%}), {len(groups)} groups')
    if '--list' in sys.argv:
        for grp in sorted(groups.values(), key=len, reverse=True):
            regions = {}
            for r in grp: regions.setdefault(r['region'] or '?', []).append(r['name'])
            if len(grp) >= 4: print(f'  group of {len(grp)}: ' + '; '.join(f'{k} ({len(v)})' for k, v in sorted(regions.items(), key=lambda kv: -len(kv[1]))))
            else: print(f'  group of {len(grp)}: ' + ', '.join(f'{r["name"]} [{r["region"]}]' for r in grp))
        off = [r for r in rows if r['node'] < 0]
        if off: print('  no ground at its position: ' + ', '.join(f'{r["name"]} [{r["region"]}]' for r in off))
