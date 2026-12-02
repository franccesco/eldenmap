import numpy as np, bnd4, hktag
FACE = np.dtype([('se','<i4'),('sue','<i4'),('ne','<i2'),('nue','<i2'),('cl','<i2'),('pad','<i2')])
EDGE = np.dtype([('a','<u4'),('b','<u4'),('oe','<u4'),('of','<u4'),('fl','u1'),('p','u1'),('uc','<i2')])
def load_hkx(d):
    _, items = hktag.parse(d)
    get = lambda nm: next((it for it in items if it[0] == nm), None)
    f, e, v = get('hkaiNavMesh::Face'), get('hkaiNavMesh::Edge'), get('hkVector4')
    if not f: return None
    faces = np.frombuffer(d, FACE, f[3], f[2]); edges = np.frombuffer(d, EDGE, e[3], e[2])
    verts = np.frombuffer(d, '<f4', v[3] * 4, v[2]).reshape(-1, 4)
    return faces, edges, verts
def load_tile(path, prefix='n'):
    out = []
    for fid, name, d in bnd4.read_bnd4(open(path, 'rb').read()):
        if name.split('\\')[-1].startswith(prefix):
            m = load_hkx(d)
            if m: out.append(m)
    return out
def triangles(faces, edges, verts):
    """Fan-triangulate faces -> (n,3) vertex index array."""
    tris = []
    for ne in np.unique(faces['ne']):
        fs = faces[faces['ne'] == ne]
        idx = fs['se'][:, None] + np.arange(ne)[None, :]
        a = edges['a'][idx]
        for k in range(1, ne - 1):
            tris.append(np.stack([a[:, 0], a[:, k], a[:, k + 1]], 1))
    return np.concatenate(tris) if tris else np.zeros((0, 3), int)

def flat_faces(faces, edges, verts):
    """Per face: is it exactly flat, its height (rounded to 0.1 m) and its area."""
    nf = len(faces); y = verts[:, 1]
    ymin = np.zeros(nf); ymax = np.ones(nf); area = np.zeros(nf)
    for ne in np.unique(faces['ne']):
        fi = np.where(faces['ne'] == ne)[0]
        a = edges['a'][faces['se'][fi][:, None] + np.arange(ne)]
        ymin[fi] = y[a].min(1); ymax[fi] = y[a].max(1)
        px, pz = verts[a, 0].astype(np.float64), verts[a, 2].astype(np.float64)
        area[fi] = np.abs((px * np.roll(pz, -1, 1) - np.roll(px, -1, 1) * pz).sum(1)) / 2
    return (ymax - ymin) < 0.02, np.round(ymin, 1), area


def from_triangles(P, I, weld_xz=0.02, weld_y=0.8):
    """Faces and edges (same layout as the game's navmesh) from a plain triangle list, with
    neighbours found through shared edges. P: (n, 3) vertices [x, height, z], I: (m, 3).

    Vertices are merged when they share a horizontal position and lie within weld_y of each
    other in height. A generator that works in sub-tiles repeats the vertices on sub-tile
    borders with slightly different heights; without this the borders would stay open."""
    P = np.asarray(P, np.float64)
    qx = np.round(P[:, 0] / weld_xz).astype(np.int64); qz = np.round(P[:, 2] / weld_xz).astype(np.int64)
    order = np.lexsort((P[:, 1], qz, qx))
    sx, sz, sy = qx[order], qz[order], P[order, 1]
    new = np.ones(len(P), bool)
    new[1:] = (sx[1:] != sx[:-1]) | (sz[1:] != sz[:-1]) | (sy[1:] - sy[:-1] > weld_y)
    gid = np.cumsum(new) - 1
    inv = np.empty(len(P), np.int64); inv[order] = gid
    V = np.zeros((gid[-1] + 1, 3)); cnt = np.bincount(gid)
    for k in range(3): V[:, k] = np.bincount(gid, weights=P[order, k]) / cnt
    T = inv[np.asarray(I, np.int64)]
    T = T[(T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2])]
    m = len(T)
    a = T.reshape(-1); b = np.roll(T, -1, axis=1).reshape(-1)
    n = len(V) + 1
    key = a * n + b; rkey = b * n + a
    order = np.argsort(key); pos = np.searchsorted(key[order], rkey)
    pos[pos >= len(key)] = 0
    hit = key[order][pos] == rkey
    opp = np.where(hit, order[pos], -1)
    faces = np.zeros(m, FACE); faces['se'] = np.arange(m) * 3; faces['sue'] = -1; faces['ne'] = 3
    edges = np.zeros(m * 3, EDGE); edges['a'] = a; edges['b'] = b; edges['fl'] = 4
    edges['oe'] = np.where(opp >= 0, opp, 0xffffffff); edges['of'] = np.where(opp >= 0, opp // 3, 0xffffffff)
    return faces, edges, V
