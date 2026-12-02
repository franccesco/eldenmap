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
import check_nav, connectors as connector_list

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
ew = ew[np.argsort(ew[:, 0], kind='stable')]; j = j[np.argsort(j[:, 0], kind='stable')]
blob = b''.join([cnt.astype(np.uint8).tobytes(), np.round(h * 10).astype('<i2').tobytes(), mask.tobytes(),
                 ew.astype('<u4').tobytes(), j.astype('<u4').tobytes()])
meta = dict(cell=CELL, x0=x0, y0=y0, w=w, h=hgt, n=len(h), nw=len(ew), nj=len(j), connectors=connectors)
gz = gzip.compress(blob, 9)
with open(sys.argv[2], 'w') as f:
    f.write('(window.ER_NAV=window.ER_NAV||{})[%s]={meta:%s,gz:"%s"};\n' % (json.dumps(sys.argv[3]), json.dumps(meta), base64.b64encode(gz).decode()))
print({k: v for k, v in meta.items() if k != 'connectors'}, 'connectors', len(connectors), 'raw', len(blob), 'gz', len(gz))
