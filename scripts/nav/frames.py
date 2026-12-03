"""Where each dungeon map sits in the world.

Reads WorldMapLegacyConvParam from the game's regulation.bin. Every row ties a point in
one map to the same point in another map (usually an overworld tile), heights included.
A map's anchors give the offset to add to its local coordinates:
    world x = x + addX,  world height = y + addY,  world z = z + addZ

Usage: frames.py <Game/regulation.bin> <out.json> [heights.json]   (needs cryptography and zstandard)
heights.json (data/nav-heights.json) gives scripts/build-data.mjs the height offset of each
dungeon map, so pins and graces get the same heights as the route graph.
"""
import json, struct, sys

REGULATION_KEY = bytes.fromhex('99bffc366a6bc8c6f5827d093602d676c42892a01c207fb024d3af4e493fef99')
OVERWORLD = (60, 61)


def read_rows(regulation_path):
    import zstandard
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
    import bnd4
    b = open(regulation_path, 'rb').read()
    d = Cipher(algorithms.AES(REGULATION_KEY), modes.CBC(b[:16])).decryptor()
    p = d.update(b[16:]) + d.finalize()
    assert p[:4] == b'DCX\0' and p[0x28:0x2C] == b'ZSTD', 'unexpected regulation.bin format'
    usz, csz = struct.unpack_from('>II', p, 0x1C)
    files = bnd4.read_bnd4(zstandard.ZstdDecompressor().decompress(p[0x4C:0x4C + csz], max_output_size=usz))
    par = next(f[2] for f in files if f[1].endswith('WorldMapLegacyConvParam.param'))
    n, = struct.unpack_from('<H', par, 0x0A)
    rows = []
    for i in range(n):
        _, off = struct.unpack_from('<ixxxxq', par, 0x40 + i * 24)
        r = par[off:off + 48]
        rows.append(dict(src=list(struct.unpack_from('<BBB', r, 4)), sp=list(struct.unpack_from('<fff', r, 8)),
                         dst=list(struct.unpack_from('<BBB', r, 20)), dp=list(struct.unpack_from('<fff', r, 24))))
    return rows


def name(m):
    return 'm%02d_%02d_%02d' % tuple(m)


def anchors(rows):
    """map name -> list of anchors {x, z, add: [X, Y, Z], area: overworld area}. The first
    anchor is the map's primary one; its Y is used for the whole map."""
    by = {}
    for r in rows:
        by.setdefault(tuple(r['src']), []).append(r)

    def resolve(m, seen):
        out = []
        for r in by.get(m, []):
            d = tuple(r['dst'])
            rel = [a - b for a, b in zip(r['dp'], r['sp'])]
            if d[0] in OVERWORLD:
                add = [d[1] * 256 + 128 + rel[0], rel[1], d[2] * 256 + 128 + rel[2]]
                out.append(dict(x=r['sp'][0], z=r['sp'][2], add=add, area=d[0], direct=True))
            elif d not in seen:
                sub = resolve(d, seen | {m})
                if sub:
                    out.append(dict(x=r['sp'][0], z=r['sp'][2], add=[a + b for a, b in zip(rel, sub[0]['add'])], area=sub[0]['area'], direct=False))
        out.sort(key=lambda a: not a['direct'])
        return out

    res = {}
    for m in by:
        if m[0] in OVERWORLD:
            continue
        a = resolve(m, frozenset())
        if a:
            res[name(m)] = a
    # maps that only appear as the far end of a row: place them from the map that names them
    changed = True
    while changed:
        changed = False
        for a, b, d in relations(rows):
            if a in res and b not in res:
                p = res[a][0]
                res[b] = [dict(x=0.0, z=0.0, add=[u - v for u, v in zip(p['add'], d)], area=p['area'], direct=False)]
                changed = True
    for m, (xz, y) in PLACED.items():
        if m in res and len(res[m]) > max(xz, y):
            a = res[m]
            res[m] = [dict(a[xz], add=[a[xz]['add'][0], a[y]['add'][1], a[xz]['add'][2]])]
    for m, up in RAISED.items():
        if m in res: res[m] = [dict(a, add=[a['add'][0], a['add'][1] + up, a['add'][2]]) for a in res[m]]
    return res


# Maps whose rows do not all describe one placement. Crumbling Farum Azula has two rows that
# tie a point far outside it to the Bestial Sanctum (they carry its height), one that ties
# its origin to an overworld tile (its place on the map, with no height), and one that leads
# through a divine tower to a spot 2 km away. The arena of Metyr has one row that ties it to
# the Cathedral of Manus Metyr, with its height, and rows that tie its origin to distant
# tiles with no height. map -> (row that gives x and z, row that gives the height)
PLACED = {'m13_00_00': (2, 0), 'm25_00_00': (0, 0)}
# Maps the table places inside the ground of the place they are entered from, though the
# player only gets into them by a warp: the arena of Metyr lies at the height of the
# Cathedral of Manus Metyr and 150 m north of it, in the cathedral's own hillside. Left
# there, its floor would be joined to that ground and a pin on it could not be told from
# the hillside. Such a map is raised by this many metres: its place on the map stays, and
# its heights, in the graph and in data/nav-heights.json, are its own.
RAISED = {'m25_00_00': 300.0}


def relations(rows):
    """Pairs of dungeon maps that share geometry: (src name, dst name, [dx, dy, dz]) meaning
    a point p in src is at p + d in dst's local coordinates."""
    out = []
    for r in rows:
        if r['src'][0] not in OVERWORLD and r['dst'][0] not in OVERWORLD:
            out.append((name(r['src']), name(r['dst']), [a - b for a, b in zip(r['dp'], r['sp'])]))
    return out


if __name__ == '__main__':
    rows = read_rows(sys.argv[1])
    json.dump(rows, open(sys.argv[2], 'w'))
    a = anchors(rows)
    print(len(rows), 'rows,', len(a), 'dungeon maps placed')
    if len(sys.argv) > 3:
        json.dump({k: round(v[0]['add'][1], 2) for k, v in sorted(a.items())}, open(sys.argv[3], 'w'), indent=0)
