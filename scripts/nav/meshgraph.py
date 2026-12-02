"""Turn one navigation mesh into grid nodes (4 m cells, several height layers per cell) and
links, using the mesh's own face adjacency so walls and cliffs stay closed.

Works on vertices already placed in the map frame: P[:, 0] = map x in metres (east),
P[:, 1] = map y in metres (south), P[:, 2] = height. Cells are aligned to the whole map,
so pieces converted separately share one grid."""
import numpy as np
from scipy.sparse import coo_matrix, identity
from scipy.sparse.csgraph import connected_components
import navmesh

CELL = 4              # metres per grid cell
JUMP_MAX_GAP = 10.0   # horizontal metres a ledge link may span on the mesh
import os
JUMP_MAX_UP = float(os.environ.get('NAV_MAX_UP', 2.0))     # metres (a jump, or Torrent)
JUMP_MAX_DOWN = 15.5  # metres (a fall of 16 m costs no health)
BORDER_STEP = 0.5     # metres between sample points on open mesh borders


def rasterize(tris, face_of_tri, P):
    """Sample every triangle at 1 m spacing. Returns sample x, sample y, face, height."""
    p = P[tris]
    ox, oy = int(np.floor(P[:, 0].min())), int(np.floor(P[:, 1].min()))
    nx, ny = int(np.floor(P[:, 0].max())) - ox + 1, int(np.floor(P[:, 1].max())) - oy + 1
    u = p[:, :, 0] - ox - 0.5
    w = p[:, :, 1] - oy - 0.5
    i0 = np.clip(np.ceil(u.min(1) - 1e-6), 0, nx - 1).astype(int); i1 = np.clip(np.floor(u.max(1) + 1e-6), 0, nx - 1).astype(int)
    j0 = np.clip(np.ceil(w.min(1) - 1e-6), 0, ny - 1).astype(int); j1 = np.clip(np.floor(w.max(1) + 1e-6), 0, ny - 1).astype(int)
    a_, b_ = i1 - i0 + 1, j1 - j0 + 1
    den = (w[:, 1] - w[:, 2]) * (u[:, 0] - u[:, 2]) + (u[:, 2] - u[:, 1]) * (w[:, 0] - w[:, 2])
    ok = (a_ > 0) & (b_ > 0) & (np.abs(den) > 1e-9)
    X, Y, F, H = [], [], [], []
    shape = a_.astype(np.int64) * 100000 + b_
    for sh in np.unique(shape[ok]):
        t = np.where(ok & (shape == sh))[0]
        a, b = int(sh // 100000), int(sh % 100000)
        step = max(1, 4_000_000 // (a * b))          # keep temporary arrays small for big faces
        for q in range(0, len(t), step):
            tt = t[q:q + step]
            gx = i0[tt][:, None, None] + np.arange(a)[None, :, None]
            gz = j0[tt][:, None, None] + np.arange(b)[None, None, :]
            U, W = u[tt][:, :, None, None], w[tt][:, :, None, None]
            d = den[tt][:, None, None]
            l0 = ((W[:, 1] - W[:, 2]) * (gx - U[:, 2]) + (U[:, 2] - U[:, 1]) * (gz - W[:, 2])) / d
            l1 = ((W[:, 2] - W[:, 0]) * (gx - U[:, 2]) + (U[:, 0] - U[:, 2]) * (gz - W[:, 2])) / d
            l2 = 1 - l0 - l1
            inside = (l0 >= -1e-4) & (l1 >= -1e-4) & (l2 >= -1e-4)
            Hh = p[tt][:, :, 2][:, :, None, None]
            h = l0 * Hh[:, 0] + l1 * Hh[:, 1] + l2 * Hh[:, 2]
            ti, xi, zi = np.where(inside)
            X.append(gx[ti, xi, 0] + ox); Y.append(gz[ti, 0, zi] + oy); F.append(face_of_tri[tt][ti]); H.append(h[ti, xi, zi])
    if not X:
        z = np.zeros(0, np.int64)
        return z, z, z, np.zeros(0)
    return np.concatenate(X), np.concatenate(Y), np.concatenate(F), np.concatenate(H)


def lookup(keys, q):
    """Index of each q in sorted unique keys, -1 if absent."""
    i = np.searchsorted(keys, q)
    i[i >= len(keys)] = 0
    return np.where(keys[i] == q, i, -1)


def process_mesh(faces, edges, P, drop_face=None, want_border=False):
    """Returns None, or a dict:
      gx, gy   grid cell of each node          h       node height
      links    (n, 2) walking links, each pair once
      jumps    (n, 2) one-way ledge links
      bpts, bnode   sample points on open borders (map frame) and the node each belongs to
    """
    nf = len(faces)
    if nf == 0:
        return None
    P = np.asarray(P, np.float64)
    own = np.full(len(edges), -1)
    for ne in np.unique(faces['ne']):
        fi = np.where(faces['ne'] == ne)[0]
        own[(faces['se'][fi][:, None] + np.arange(ne)).ravel()] = np.repeat(fi, ne)
    for nu in np.unique(faces['nue']):
        if nu == 0: continue
        fi = np.where(faces['nue'] == nu)[0]
        own[(faces['sue'][fi][:, None] + np.arange(nu)).ravel()] = np.repeat(fi, nu)

    has = (edges['of'] < nf) & (own >= 0)
    user = (edges['fl'] & 16) > 0
    mid = (P[edges['a']] + P[edges['b']]) / 2
    oe = np.where(has, edges['oe'], 0); oe[oe >= len(edges)] = 0
    gap = np.hypot(mid[oe, 0] - mid[:, 0], mid[oe, 1] - mid[:, 1])
    dy = mid[oe, 2] - mid[:, 2]
    # User edges are the mesh's ledge links. Flag 32 on one stops enemies crossing between
    # regions; the ground is still continuous for a player.
    plain = has & (~user | ((gap < 1.0) & (np.abs(dy) < 0.75)))
    jump = has & user & ~plain & (gap <= JUMP_MAX_GAP) & (dy <= JUMP_MAX_UP) & (dy >= -JUMP_MAX_DOWN)

    A = coo_matrix((np.ones(plain.sum(), np.int8), (own[plain], edges['of'][plain])), shape=(nf, nf)).tocsr()
    A = ((A + A.T + identity(nf, dtype=np.int8, format='csr')) > 0).astype(np.int8)
    A2 = ((A @ A) > 0).tocsr()

    tris = navmesh.triangles(faces, edges, P)
    if len(tris) == 0:
        return None
    ftri = []
    for ne in np.unique(faces['ne']):
        fi = np.where(faces['ne'] == ne)[0]
        for k in range(1, ne - 1): ftri.append(fi)
    ftri = np.concatenate(ftri)
    sx, sy, f, h = rasterize(tris, ftri, P)
    # A face smaller than the 1 m sampling grid can fall between samples. Give every such
    # face one sample at its centre, or stairs and narrow passages lose their connections.
    missing = np.ones(nf, bool); missing[f] = False
    if missing.any():
        cs = np.zeros((nf, 3))
        for ne in np.unique(faces['ne']):
            fi = np.where(faces['ne'] == ne)[0]
            cs[fi] = P[edges['a'][faces['se'][fi][:, None] + np.arange(ne)]].mean(1)
        mi = np.where(missing)[0]
        sx = np.concatenate([sx, np.floor(cs[mi, 0]).astype(np.int64)]); sy = np.concatenate([sy, np.floor(cs[mi, 1]).astype(np.int64)])
        f = np.concatenate([f, mi]); h = np.concatenate([h, cs[mi, 2]])
    if drop_face is not None and len(f):
        k = ~drop_face[f]
        sx, sy, f, h = sx[k], sy[k], f[k], h[k]
    if len(f) == 0:
        return None
    cgx, cgy = sx // CELL, sy // CELL
    cx0, cy0 = int(cgx.min()), int(cgy.min())
    ncx, ncy = int(cgx.max()) - cx0 + 1, int(cgy.max()) - cy0 + 1
    cell = (cgy - cy0) * ncx + (cgx - cx0)
    key = cell.astype(np.int64) * nf + f
    keys, inv = np.unique(key, return_inverse=True)
    hh = np.bincount(inv, weights=h) / np.bincount(inv)
    hc, hf = keys // nf, keys % nf
    nh = len(keys)

    # pairs of hits that are joined through the mesh
    indptr, indices = A2.indptr, A2.indices
    deg = indptr[hf + 1] - indptr[hf]
    src = np.repeat(np.arange(nh), deg)
    g = indices[np.repeat(indptr[hf], deg) + (np.arange(len(src)) - np.repeat(np.cumsum(deg) - deg, deg))]
    cx, cz = hc[src] % ncx, hc[src] // ncx
    same_a, same_b, link_a, link_b = [], [], [], []
    for d, (dx, dz) in enumerate([(0, 0), (1, 0), (1, 1), (0, 1), (-1, 1)]):
        x2, z2 = cx + dx, cz + dz
        ok = (x2 >= 0) & (x2 < ncx) & (z2 < ncy)
        t = lookup(keys, (z2[ok] * ncx + x2[ok]).astype(np.int64) * nf + g[ok])
        m = t >= 0
        a, b = src[ok][m], t[m]
        if d == 0: same_a.append(a); same_b.append(b)
        else: link_a.append(a); link_b.append(b)
    sa, sb = np.concatenate(same_a), np.concatenate(same_b)
    nn, lab = connected_components(coo_matrix((np.ones(len(sa), np.int8), (sa, sb)), shape=(nh, nh)), directed=False)
    node_cell = np.zeros(nn, np.int64); node_cell[lab] = hc
    node_h = np.bincount(lab, weights=hh, minlength=nn) / np.bincount(lab, minlength=nn)
    la, lb = lab[np.concatenate(link_a)], lab[np.concatenate(link_b)]
    links = np.unique(np.stack([la, lb], 1), axis=0) if len(la) else np.zeros((0, 2), np.int64)

    def hit_near(pt, face):
        px = np.clip((np.floor(pt[:, 0]) // CELL).astype(np.int64) - cx0, 0, ncx - 1)
        pz = np.clip((np.floor(pt[:, 1]) // CELL).astype(np.int64) - cy0, 0, ncy - 1)
        best = np.full(len(pt), -1)
        for dx, dz in [(0, 0), (1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (-1, -1), (1, -1), (-1, 1)]:
            x2, z2 = px + dx, pz + dz
            ok = (x2 >= 0) & (x2 < ncx) & (z2 >= 0) & (z2 < ncy) & (best < 0)
            t = lookup(keys, (z2 * ncx + x2).astype(np.int64) * nf + face)
            best = np.where(ok & (t >= 0), t, best)
        return best

    jl = np.zeros((0, 2), np.int64)
    je = np.where(jump)[0]
    if len(je):
        a = hit_near(mid[je], own[je]); b = hit_near(mid[edges['oe'][je]], edges['of'][je])
        m = (a >= 0) & (b >= 0)
        a, b = lab[a[m]], lab[b[m]]
        m = a != b
        if m.any(): jl = np.unique(np.stack([a[m], b[m]], 1), axis=0)

    out = dict(gx=(node_cell % ncx + cx0).astype(np.int32), gy=(node_cell // ncx + cy0).astype(np.int32),
               h=node_h.astype(np.float32), links=links.astype(np.int64), jumps=jl.astype(np.int64))
    if want_border:
        be = np.where((edges['of'] == 0xffffffff) & ~user & (own >= 0))[0]
        if drop_face is not None: be = be[~drop_face[own[be]]]
        A_, B_ = P[edges['a'][be]], P[edges['b'][be]]
        n = np.maximum(2, np.ceil(np.linalg.norm(B_ - A_, axis=1) / BORDER_STEP).astype(int) + 1)
        eid = np.repeat(np.arange(len(be)), n)
        t = (np.arange(len(eid)) - np.repeat(np.cumsum(n) - n, n)) / np.repeat(n - 1, n)
        pts = A_[eid] + (B_[eid] - A_[eid]) * t[:, None]
        hit = hit_near(pts, own[be][eid]) if len(pts) else np.zeros(0, int)
        m = hit >= 0
        out['bpts'] = pts[m].astype(np.float32); out['bnode'] = lab[hit[m]].astype(np.int64)
    return out
