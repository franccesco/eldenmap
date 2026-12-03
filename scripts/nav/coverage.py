"""Report how well each dungeon map is connected in a built graph.

Usage: coverage.py <nav.npz>
For every dungeon map: its node count, the share of it in its largest connected group,
and the share joined (in any direction) to the overworld. A low figure means the mesh is
cut there by something it does not contain: a door, a lift, a ladder or a teleporter.
"""
import sys
import numpy as np
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components
import navgraph

z = np.load(sys.argv[1])
key, h, mask, ew, j, W = z['key'], z['h'], z['mask'], z['extra_walk'], z['jumps'], int(z['W'])
unit, names = z['unit'], z['unit_names']
n = len(key)
A, B, _ = navgraph.grid_links(key, h, mask, W)
src = np.concatenate([A, ew[:, 0], j[:, 0]]); dst = np.concatenate([B, ew[:, 1], j[:, 1]])
_, lab = connected_components(coo_matrix((np.ones(len(src), np.int8), (src, dst)), shape=(n, n)), directed=False)
over = np.array([nm.startswith(('m60', 'm61')) for nm in names])[unit]
with_over = np.zeros(lab.max() + 1, bool); with_over[np.unique(lab[over])] = True
rows = []
for k, nm in enumerate(names):
    if nm.startswith(('m60', 'm61')): continue
    m = unit == k
    if not m.any(): rows.append((nm, 0, 0.0, 0.0)); continue
    rows.append((nm, int(m.sum()), np.bincount(lab[m]).max() / m.sum(), float(with_over[lab[m]].mean())))
print(f'{"map":10} {"nodes":>6} {"largest group":>14} {"joined to overworld":>20}')
for nm, c, big, ov in rows: print(f'{nm:10} {c:6d} {big:14.0%} {ov:20.0%}')
has_over = over.any()
kept = [r for r in rows if r[1]]
print(f'{len(rows)} dungeon maps, {len(rows) - len(kept)} with nothing kept;', (f'{sum(r[3] >= 0.5 for r in kept)} mostly joined to the overworld, {sum(0 < r[3] < 0.5 for r in kept)} partly, {sum(r[3] == 0 for r in kept)} not at all' if has_over else f'{sum(r[2] >= 0.8 for r in kept)} are at least 80% one group'))
