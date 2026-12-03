"""Rebuild the collision geometry of the world, tile by tile, as input for the player
navmesh (recast_tiles.mjs).

Usage: colworld.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out dir> [M01|M10]

With M01 as the last argument it writes the Underground instead: only the m12 maps, cut
into the same 256 m tiles in the frame that map is drawn in. With M10 it writes the Land
of Shadow: the m61 overworld tiles and the dungeon maps drawn on them.

The ground a player stands on is spread over several places in the game files:
  - each 256 m overworld tile (m60_XX_YY_00) has terrain collision and small objects;
  - the 512 m and 1024 m tiles above it (..._01, ..._02) hold the large objects: cliffs,
    big rocks, bridges;
  - objects ("assets") are stored once per model and placed by the map's part list (MSB);
  - dungeon maps have their own collision and objects, in their own coordinates.
For every 256 m tile that has a navigation mesh, and every tile a dungeon map reaches into
(the Stone Coffin Fissure lies under the sea, where the overworld has no tile), this writes
soup_XX_YY.bin: all triangles that touch the tile (plus a margin), in the tile's own
coordinates [x, height, z].
"""
import glob, json, os, re, struct, subprocess, sys, tempfile
import numpy as np
from multiprocessing import Pool
import bhd, bnd4, collision, emevd, frames, msb

# Fog walls: thin planes that close a boss room or a sealed doorway until an event removes
# them. Routes assume bosses are beaten and seals are broken, so they are left out.
# (AEG092_607: the plane across the doorway of the Fog Rift Catacombs)
FOG_MODELS = ('AEG099_001', 'AEG099_230', 'AEG099_264', 'AEG099_270', 'AEG099_271', 'AEG099_272', 'AEG092_607')
# Shared events that open a gate: by a lever, by a Stonesword Key at an imp statue, or when
# something is done elsewhere. The objects a map's script hands to them are left out too.
GATE_EVENTS = (90005525, 90005650, 90005651)
OPEN_PARTS = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'open_parts.json')))
NEIGHBOUR_MAX_TRIANGLE = 64.0   # metres; wider triangles of a neighbouring tile are left out
MARGIN = 8.0     # metres of geometry kept around a tile so its navmesh meets the neighbours'
W = None         # per-process state
OVER = 'm60'     # overworld tiles of the map being written (m61 for the Land of Shadow)


class World:
    def __init__(self, game, keys, cache, undcx):
        self.arcs = bhd.open_archives(game, keys, cache)
        self.known = set()
        for _, e, _ in self.arcs: self.known |= set(e)
        self.undcx = undcx
        self.assets = {}

    def read(self, path):
        return bhd.read_file(self.arcs, path) if bhd.path_hash(path) in self.known else None

    def un(self, blobs):
        """Decompress a list of DCX blobs in one call."""
        if not blobs: return []
        with tempfile.TemporaryDirectory() as t:
            paths = []
            for i, b in enumerate(blobs):
                p = os.path.join(t, f'{i}.dcx'); open(p, 'wb').write(b); paths.append(p)
            for k in range(0, len(paths), 400):
                subprocess.run([self.undcx, t] + paths[k:k + 400], check=True)
            return [open(os.path.join(t, str(i)), 'rb').read() for i in range(len(blobs))]

    def asset(self, model, movable=False):
        """Collision meshes of an object model. With movable, also those of movable objects
        (see collision.convex_meshes); the walking surface leaves them out."""
        a = model.lower()
        if movable:
            if ('movable', a) not in self.assets:
                suffix = next((x for x in ('l', 'h') if bhd.path_hash(f'/asset/aeg/{a[:6]}/{a}_{x}.geomhkxbnd.dcx') in self.known), None)
                d = self.read(f'/asset/aeg/{a[:6]}/{a}_{suffix}.geomhkxbnd.dcx') if suffix else None
                out = []
                if d is not None:
                    try:
                        fs = bnd4.read_bnd4(self.un([d])[0])
                        main = next((f for f in fs if f[1].lower().endswith(f'{a}_{suffix}.hkx')), fs[0])
                        out = list(collision.all_meshes(main[2], None, True))
                    except Exception: pass
                self.assets[('movable', a)] = out
            return self.assets[('movable', a)]
        if a not in self.assets:
            self.assets[a] = []
            # most models keep their collision in a "_l" file, some only in a "_h" one
            suffix = next((x for x in ('l', 'h') if bhd.path_hash(f'/asset/aeg/{a[:6]}/{a}_{x}.geomhkxbnd.dcx') in self.known), None)
            d = self.read(f'/asset/aeg/{a[:6]}/{a}_{suffix}.geomhkxbnd.dcx') if suffix else None
            if d is not None:
                try:
                    fs = bnd4.read_bnd4(self.un([d])[0])
                    main = next((f for f in fs if f[1].lower().endswith(f'{a}_{suffix}.hkx')), fs[0])
                    self.assets[a] = list(collision.all_meshes(main[2], None))
                except Exception as ex:
                    print('asset failed', a, repr(ex)[:80])
        return self.assets[a]

    def map_meshes(self, name):
        """Yield (vertices, triangles) for every collision mesh and placed object of a map,
        in the map's own coordinates."""
        mb = self.read(f'/map/mapstudio/{name}.msb.dcx')
        if mb is None: return
        raw = self.un([mb])[0]
        parts = msb.read(raw)[1]
        doors = msb.door_parts(raw)
        opened = set(OPEN_PARTS.get(name, []))
        script = self.read(f'/event/{name}.emevd.dcx')
        if script is not None:
            gates = set()
            for eid, ins, pars in emevd.parse(self.un([script])[0]):
                for bank, iid, a in ins:
                    if (bank, iid) in emevd.START and len(a) >= 8 and struct.unpack_from('<I', a, 4)[0] in GATE_EVENTS:
                        gates |= set(struct.unpack_from('<%dI' % ((len(a) - 8) // 4), a, 8))
            gates.discard(0)
            if gates:
                ids = msb.part_entity_ids(raw)
                doors = doors | {i for i, e in enumerate(ids) if e in gates and parts[i]['type'] == 'Asset'}
        area = name[:3]
        bh = self.read(f'/map/{area}/{name}/h{name[1:]}.hkxbhd')
        files, comp = {}, None
        if bh is not None:
            bd = self.read(f'/map/{area}/{name}/h{name[1:]}.hkxbdt')
            count, = struct.unpack_from('<i', bh, 0x0C); hs, = struct.unpack_from('<q', bh, 0x20)
            names, blobs = [], []
            for i in range(count):
                o = 0x40 + i * hs
                csz, usz, off, fid, noff = struct.unpack_from('<qqIiI', bh, o + 8)
                e = bh.index(b'\0\0\0', noff); e += (e - noff) % 2
                names.append(bh[noff:e].decode('utf-16le').rstrip('\0').split('\\')[-1].lower()); blobs.append(bd[off:off + csz])
            files = dict(zip(names, self.un(blobs)))
            comp = next((v for k, v in files.items() if 'compendium' in k), None)
        for index, p in enumerate(parts):
            if index in doors or p['name'] in opened:
                continue
            if p['type'] == 'Collision':
                key = next((k for k in files if p['model'][1:] in k and k.endswith('.hkx.dcx')), None)
                try: ms = list(collision.all_meshes(files[key], comp)) if key else []
                except Exception as ex: print('collision failed', name, key, repr(ex)[:80]); ms = []
            elif p['type'] == 'Asset' and p['model']:
                if p['model'].upper().startswith(FOG_MODELS): continue
                ms = self.asset(p['model'])
            else:
                continue
            if not ms: continue
            R, t = msb.matrix(p)
            mirrored = np.linalg.det(R) < 0
            for v, tr in ms:
                yield v @ R.T + t, (tr[:, ::-1] if mirrored else tr)


def merge(meshes):
    V, T, off = [], [], 0
    for v, t in meshes:
        V.append(v); T.append(t + off); off += len(v)
    if not V: return np.zeros((0, 3)), np.zeros((0, 3), np.int64)
    return np.concatenate(V), np.concatenate(T)


def init(game, keys, cache, undcx, over='m60'):
    global W, OVER
    W = World(game, keys, cache, undcx)
    OVER = over


def dungeon_job(args):
    """World-frame geometry of one dungeon map, saved for the tile jobs."""
    name, anchors, out = args
    path = os.path.join(out, f'dungeon_{name}.npz')
    if os.path.exists(path): return name
    V, T, off = [], [], 0
    for v, t in W.map_meshes(name + '_00'):
        c = v.mean(0)
        a = min(anchors, key=lambda q: (q['x'] - c[0]) ** 2 + (q['z'] - c[2]) ** 2)
        add = np.array([a['add'][0], anchors[0]['add'][1], a['add'][2]])     # one height offset per map
        V.append(v + add); T.append(t + off); off += len(v)
    if V:
        V, T = np.concatenate(V).astype(np.float32), np.concatenate(T).astype(np.int64)
    else:
        V, T = np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int64)
    np.savez(path, V=V, T=T)
    return name


def clip(V, T, lo, hi, max_size=None):
    """Triangles whose bounding box touches the box lo..hi in x and z, re-indexed. With
    max_size, only triangles no wider than that many metres."""
    if not len(T): return np.zeros((0, 3), np.float32), np.zeros((0, 3), np.int64)
    p = V[T]
    k = (p[:, :, 0].max(1) > lo[0]) & (p[:, :, 0].min(1) < hi[0]) & (p[:, :, 2].max(1) > lo[1]) & (p[:, :, 2].min(1) < hi[1])
    if max_size is not None:
        k &= (p[:, :, 0].max(1) - p[:, :, 0].min(1) <= max_size) & (p[:, :, 2].max(1) - p[:, :, 2].min(1) <= max_size)
    T = T[k]
    used = np.unique(T)
    remap = np.zeros(len(V), np.int64); remap[used] = np.arange(len(used))
    return V[used], remap[T]


def group_job(args):
    """All 256 m tiles under one 1024 m tile."""
    tx2, tz2, tiles, dungeons, out = args
    todo = [(X, Z) for X, Z in tiles if not os.path.exists(os.path.join(out, f'soup_{X:02d}_{Z:02d}.bin'))]
    if not todo: return 0
    cache = {}
    def world(tx, tz, tier):
        """Geometry of one map tile in world coordinates (empty when the tile does not exist)."""
        name = f'{OVER}_{tx:02d}_{tz:02d}_{tier:02d}'
        if name not in cache:
            size = 256 << tier
            V, T = merge(W.map_meshes(name))
            cache[name] = (V + np.array([tx * size + size / 2, 0, tz * size + size / 2]), T) if len(V) else (V, T)
        return cache[name]
    dcache = {}
    for X, Z in todo:
        lo = np.array([X * 256 - MARGIN, Z * 256 - MARGIN]); hi = np.array([(X + 1) * 256 + MARGIN, (Z + 1) * 256 + MARGIN])
        # The tile's own objects, and those of the eight tiles around it: an object placed in
        # one tile often reaches into the next (a bridge, a castle's entrance). The same for
        # the 512 m and 1,024 m tiles above each of them.
        tiles = set()
        for dx in (-1, 0, 1):
            for dz in (-1, 0, 1):
                x, z = X + dx, Z + dz
                if x < 0 or z < 0: continue
                tiles |= {(x, z, 0), (x >> 1, z >> 1, 1), (x >> 2, z >> 2, 2)}
        # From the tiles around, only ordinary triangles: the water and placeholder planes
        # of a sea tile are single triangles hundreds of metres wide, and taking them whole
        # would stretch this tile's bounds over its neighbours.
        own = {(X, Z, 0), (X >> 1, Z >> 1, 1), (X >> 2, Z >> 2, 2)}
        parts = [clip(*world(*t), lo, hi, None if t in own else NEIGHBOUR_MAX_TRIANGLE) for t in sorted(tiles)]
        for name, (x0, z0, x1, z1) in dungeons.items():
            if x1 < lo[0] or x0 > hi[0] or z1 < lo[1] or z0 > hi[1]: continue
            if name not in dcache:
                z = np.load(os.path.join(out, f'dungeon_{name}.npz')); dcache[name] = (z['V'].astype(np.float64), z['T'])
            parts.append(clip(*dcache[name], lo, hi))
        V, T = merge(parts)
        V = (V - np.array([X * 256 + 128, 0, Z * 256 + 128])).astype('<f4')
        with open(os.path.join(out, f'soup_{X:02d}_{Z:02d}.bin'), 'wb') as f:
            f.write(np.array([len(V), len(T)], '<u4').tobytes()); f.write(V.tobytes()); f.write(T.astype('<u4').tobytes())
    return len(todo)


def plain_tile_job(args):
    """One tile of a map that has no overworld under it: just the dungeon maps that touch it."""
    X, Z, names, out = args
    path = os.path.join(out, f'soup_{X:02d}_{Z:02d}.bin')
    if os.path.exists(path): return 0
    lo = np.array([X * 256 - MARGIN, Z * 256 - MARGIN]); hi = np.array([(X + 1) * 256 + MARGIN, (Z + 1) * 256 + MARGIN])
    parts = []
    for n in names:
        z = np.load(os.path.join(out, f'dungeon_{n}.npz'))
        parts.append(clip(z['V'].astype(np.float64), z['T'], lo, hi))
    V, T = merge(parts)
    if not len(T): return 0
    V = (V - np.array([X * 256 + 128, 0, Z * 256 + 128])).astype('<f4')
    with open(path, 'wb') as f:
        f.write(np.array([len(V), len(T)], '<u4').tobytes()); f.write(V.tobytes()); f.write(T.astype('<u4').tobytes())
    return 1


def main(game, keys, cache, undcx, frames_json, bnd_dir, out, master='M00'):
    os.makedirs(out, exist_ok=True)
    names = [os.path.basename(p)[:9] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))]
    over = 'm61' if master == 'M10' else 'm60'
    tiles = sorted((int(n[4:6]), int(n[7:9])) for n in names if n.startswith(over))
    anchors = frames.anchors(json.load(open(frames_json)))
    # dungeon maps drawn on the Lands Between (the underground maps keep the enemy navmesh)
    dnames = sorted(n for n in names if not n.startswith(('m60', 'm61', 'm12')) and n in anchors and anchors[n][0]['area'] == int(over[1:]))
    if master == 'M01':
        dnames = sorted(n for n in names if n.startswith('m12') and n in anchors)
        with Pool(8, init, (game, keys, cache, undcx)) as p:
            for n in p.imap_unordered(dungeon_job, [(n, anchors[n], out) for n in dnames]): pass
            jobs = {}
            for n in dnames:
                V = np.load(os.path.join(out, f'dungeon_{n}.npz'))['V']
                if not len(V): continue
                for X in range(int((V[:, 0].min() - MARGIN) // 256), int((V[:, 0].max() + MARGIN) // 256) + 1):
                    for Z in range(int((V[:, 2].min() - MARGIN) // 256), int((V[:, 2].max() + MARGIN) // 256) + 1):
                        jobs.setdefault((X, Z), []).append(n)
            done = sum(p.imap_unordered(plain_tile_job, [(X, Z, ns, out) for (X, Z), ns in jobs.items()]))
        print('underground maps', len(dnames), '| tiles written', done, 'of', len(jobs))
        return
    with Pool(8, init, (game, keys, cache, undcx, over)) as p:
        for n in p.imap_unordered(dungeon_job, [(n, anchors[n], out) for n in dnames]): pass
        dungeons, under = {}, set()
        for n in dnames:
            V = np.load(os.path.join(out, f'dungeon_{n}.npz'))['V']
            if not len(V): continue
            dungeons[n] = (float(V[:, 0].min()), float(V[:, 2].min()), float(V[:, 0].max()), float(V[:, 2].max()))
            under |= set(map(tuple, np.unique(np.floor(V[:, [0, 2]] / 256).astype(int), axis=0).tolist()))
        print('dungeon maps with geometry', len(dungeons), 'of', len(dnames))
        extra = sorted(under - set(tiles))
        if extra: print('tiles with no overworld mesh that a dungeon map reaches into:', len(extra))
        tiles = sorted(set(tiles) | under)
        groups = {}
        for X, Z in tiles: groups.setdefault((X >> 2, Z >> 2), []).append((X, Z))
        done = 0
        for k in p.imap_unordered(group_job, [(tx, tz, ts, dungeons, out) for (tx, tz), ts in groups.items()]):
            done += k
        print('tiles written', done, 'of', len(tiles))


if __name__ == '__main__':
    main(*sys.argv[1:9])
