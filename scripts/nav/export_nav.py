"""Write the routing graph as a gzip+base64 JS file the page can load from file:// or http.

Usage: export_nav.py <nav.npz> <out.js> <mapId>
Runs check_nav.py first and writes nothing if the graph fails it. The hand-written links
in connectors.json are copied into the file so the page and the checks share one source.
Layout of the binary blob (little endian):
  cnt   u8  [w*h]      layers per grid cell, row-major inside the bounding box
  h     i16 [n]        node height in 0.1 m, nodes ordered by cell then height
  mask  u8  [n]        bit d set = walk link to the nearest-height node of the neighbour cell in direction d
  walk  u32 [nw*2]     extra walk links (from, to) that the mask cannot express, sorted by from
  jump  u32 [nj*2]     one-way drop/jump links (from, to), sorted by from
"""
import os, sys, json, gzip, base64
import numpy as np
import check_nav, navgraph, connectors as connector_list

fails, _ = check_nav.check(sys.argv[1], sys.argv[3])
if fails:
    for f in fails:
        print('FAIL', f)
    sys.exit('graph check failed; nothing written')
connectors = connector_list.load(sys.argv[3])
z = np.load(sys.argv[1]); key, h, mask, ew, j, W = z['key'], z['h'], z['mask'], z['extra_walk'], z['jumps'], int(z['W'])
CELL = int(z['CELL'])
gx, gy = key % W, key // W
x0, y0, x1, y1 = int(gx.min()), int(gy.min()), int(gx.max()) + 1, int(gy.max()) + 1
w, hgt = x1 - x0, y1 - y0
cnt = np.bincount((gy - y0) * w + (gx - x0), minlength=w * hgt)
assert cnt.max() < 256
# A direction bit means "the nearest-height node of the neighbour cell". The page sees heights
# rounded to 0.1 m, so where two nodes of that cell round alike it would pick the other one.
# Those links are taken out of the mask and stored as explicit pairs.
hq = np.round(h * 10).astype(np.int64)
mask = mask.copy(); moved = []
for d, (dx, dy) in enumerate(navgraph.DIRS):
    a = np.where(mask & (1 << d))[0]
    q = (gy[a] + dy) * W + gx[a] + dx
    lo = np.searchsorted(key, q, 'left'); hi = np.searchsorted(key, q, 'right')
    best = lo.copy(); bd = np.abs(h[lo] - h[a]); bq = lo.copy(); bdq = np.abs(hq[lo] - hq[a])
    for k in range(1, int((hi - lo).max()) if len(lo) else 0):
        t = lo + k; ok = t < hi; t = np.where(ok, t, lo)
        dd = np.abs(h[t] - h[a]); m = ok & (dd < bd); best[m] = t[m]; bd[m] = dd[m]
        dq = np.abs(hq[t] - hq[a]); m = ok & (dq < bdq); bq[m] = t[m]; bdq[m] = dq[m]
    diff = best != bq
    mask[a[diff]] &= ~np.uint8(1 << d)
    moved.append(np.stack([a[diff], best[diff]], 1))
moved = np.concatenate(moved)
print('walking links stored as pairs because two nodes round to one height:', len(moved))
ew = np.concatenate([ew, moved]) if len(moved) else ew
ew = ew[np.argsort(ew[:, 0], kind='stable')]; j = j[np.argsort(j[:, 0], kind='stable')]
blob = b''.join([cnt.astype(np.uint8).tobytes(), np.round(h * 10).astype('<i2').tobytes(), mask.tobytes(),
                 ew.astype('<u4').tobytes(), j.astype('<u4').tobytes()])
# frame: maps drawn to one set of coordinates share one (the Lands Between and the
# Underground); the Land of Shadow is a world of its own
meta = dict(cell=CELL, x0=x0, y0=y0, w=w, h=hgt, n=len(h), nw=len(ew), nj=len(j), frame=1 if sys.argv[3] == 'M10' else 0, connectors=connectors)
gz = gzip.compress(blob, 9)
with open(sys.argv[2], 'w') as f:
    f.write('(window.ER_NAV=window.ER_NAV||{})[%s]={meta:%s,gz:"%s"};\n' % (json.dumps(sys.argv[3]), json.dumps(meta), base64.b64encode(gz).decode()))
print({k: v for k, v in meta.items() if k != 'connectors'}, 'connectors', len(connectors), 'raw', len(blob), 'gz', len(gz))
