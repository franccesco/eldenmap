"""Decode the triangles of a Havok compressed collision mesh (hknpCompressedMeshShapeData),
the geometry the player physically stands on.

A mesh is split into sections. A vertex is either "packed" (32 bits, relative to its
section) or "shared" between sections (64 bits, relative to the whole mesh). A primitive
is four vertex indices: a triangle when the last two are equal, otherwise a quad.
"""
import struct
import numpy as np
import hktag

SECTION = np.dtype([('nodes', '<u8'), ('npad', '<u8'), ('dmin', '<f4', 4), ('dmax', '<f4', 4), ('codec', '<f4', 6),
                    # first index of this section's packed vertices, shared-vertex indices, primitives, data runs
                    ('firstPacked', '<u4'), ('shared', '<u4'), ('prims', '<u4'), ('runs', '<u4'),
                    ('numPacked', 'u1'), ('numPrims', 'u1'), ('numRuns', 'u1'), ('pad0', 'u1'), ('page', 'u1'), ('flags', 'u1'), ('layer', 'u1'), ('unused', 'u1')])
assert SECTION.itemsize == 96


def meshes(d, compendium=None):
    """Yield (vertices (n, 3) float64 [x, height, z], triangles (m, 3) int) per mesh in the file."""
    _, items = hktag.parse(d, compendium)
    idx = [i for i, it in enumerate(items) if it[0] == 'hknpCompressedMeshShapeData']
    for k, i in enumerate(idx):
        end = idx[k + 1] if k + 1 < len(idx) else len(items)
        own = items[i + 1:end]
        get = lambda nm: [it for it in own if it[0] == nm]
        sec = get('hkcdStaticMeshTree::Section'); prim = get('hkcdStaticMeshTree::Primitive')
        if not sec or not prim: continue
        u16 = get('hkUint16'); u32 = get('unsigned int'); u64 = get('unsigned long long')
        sections = np.frombuffer(d, SECTION, sec[0][3], sec[0][2])
        prims = np.frombuffer(d, 'u1', prim[0][3] * 4, prim[0][2]).reshape(-1, 4).astype(np.int64)
        shared_idx = np.frombuffer(d, '<u2', u16[0][3], u16[0][2]).astype(np.int64) if u16 else np.zeros(0, np.int64)
        packed = np.frombuffer(d, '<u4', u32[-1][3], u32[-1][2]).astype(np.int64) if u32 else np.zeros(0, np.int64)
        shared = np.frombuffer(d, '<u8', u64[0][3], u64[0][2]) if u64 else np.zeros(0, np.uint64)
        # the whole mesh's bounding box is the union of its sections' boxes
        dmin = sections['dmin'][:, :3].min(0).astype(np.float64); dmax = sections['dmax'][:, :3].max(0).astype(np.float64)
        yield decode(sections, prims, shared_idx, packed, shared, dmin, dmax, items[i], d)


def tree_domain(d, item):
    """The mesh tree's own bounding box, stored near the start of the shape data."""
    base = item[2]
    best = None
    for o in range(base, base + 256, 16):
        v = struct.unpack_from('<8f', d, o)
        if v[3] == 0 and v[7] == 0 and all(abs(x) < 1e5 for x in v) and all(v[4 + k] > v[k] for k in range(3)):
            best = (np.array(v[:3], np.float64), np.array(v[4:7], np.float64)); break
    return best


def decode(sections, prims, shared_idx, packed, shared, dmin, dmax, item, d):
    dom = tree_domain(d, item)
    if dom: dmin, dmax = dom
    sx = (shared & np.uint64(0x1FFFFF)).astype(np.float64) / 0x1FFFFF
    sy = ((shared >> np.uint64(21)) & np.uint64(0x1FFFFF)).astype(np.float64) / 0x1FFFFF
    sz = (shared >> np.uint64(42)).astype(np.float64) / 0x3FFFFF
    SV = dmin + np.stack([sx, sy, sz], 1) * (dmax - dmin)
    verts, tris, base = [SV], [], len(SV)
    for s in sections:
        c = s['codec'].astype(np.float64)
        n = int(s['numPacked'])
        pk = packed[int(s['firstPacked']):int(s['firstPacked']) + n]
        pv = c[:3] + np.stack([pk & 0x7FF, (pk >> 11) & 0x7FF, pk >> 22], 1) * c[3:]
        first, count = int(s['prims']), int(s['numPrims'])
        sfirst = int(s['shared'])
        p = prims[first:first + count]
        gi = np.where(p < n, base + p, -1)
        sh = p >= n
        if sh.any():
            si = sfirst + (p[sh] - n)
            gi[sh] = np.where((si >= 0) & (si < len(shared_idx)), shared_idx[np.clip(si, 0, max(0, len(shared_idx) - 1))], -1) if len(shared_idx) else -1
        verts.append(pv); base += n
        t1 = gi[:, :3]
        quad = p[:, 2] != p[:, 3]
        tris.append(t1); tris.append(gi[quad][:, [0, 2, 3]])
    V = np.concatenate(verts); T = np.concatenate(tris) if tris else np.zeros((0, 3), np.int64)
    # drop degenerate triangles and any that point outside the vertex list (a few meshes
    # carry primitives of a kind this decoder does not handle)
    ok = (T[:, 0] != T[:, 1]) & (T[:, 1] != T[:, 2]) & (T[:, 0] != T[:, 2]) & (T.max(1) < len(V)) & (T.min(1) >= 0)
    return V, T[ok]


def convex_meshes(d, compendium=None, unnamed=False):
    """Yield (vertices, triangles) for every convex shape in the file, from its hull. With
    unnamed, also the shapes of files that list a shape's parts without an entry for the
    shape itself. Those are movable objects (crates, chairs, plank ladders), which do not
    belong in the walking surface."""
    from scipy.spatial import ConvexHull
    _, items = hktag.parse(d, compendium)
    named = any(it[0] == 'hknpConvexPolytopeShape' for it in items)
    if not named and not unnamed: return
    for i, it in enumerate(items):
        if named:
            if it[0] != 'hknpConvexPolytopeShape': continue
            vs = next((x for x in items[i + 1:] if x[0] in ('hkVector4f', 'hkVector4')), None)
        else:
            # the shape's corner points are the vector list just before its faces
            if it[0] != 'hknpConvexPolytopeShape::Face': continue
            vs = next((x for x in items[i - 1::-1] if x[0] == 'hkVector4f'), None)
        if not vs or vs[3] < 4: continue
        V = np.frombuffer(d, '<f4', vs[3] * 4, vs[2]).reshape(-1, 4)[:, :3].astype(np.float64)
        try: hull = ConvexHull(V)
        except Exception: continue
        yield V, hull.simplices.astype(np.int64)


def all_meshes(d, compendium=None, unnamed=False):
    yield from meshes(d, compendium)
    yield from convex_meshes(d, compendium, unnamed)
