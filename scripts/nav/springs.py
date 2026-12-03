"""Find every spirit spring in the game and write the jumps as links.

Usage: springs.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out springs.json> <mapId>=<graph.npz> ...

A spirit spring is a region in a map's region list: a sphere of 5 m on the ground, with
the height the jump reaches (types 46 and 54; 54 is a spring sealed by a pile of stones,
which routes take as broken, as they take doors as open). Most have a second region on
the same spot (types 52 and 55), a cylinder in which a fall on Torrent costs no health:
the way back down.

The region says where the jump starts and how high it goes, not where it lands. The
landing is taken from the graph built so far (mesh_<map>.npz from build_nav.py): of the
ground within REACH of the spring and between a third of the jump's height and its top,
the highest level, and on it the node nearest to the spring; and, when they are other
levels, the ones nearest to the stored height and to the top of the fall region (the
ledges the spring was placed for). The height stored with a region is not the top of the
jump: where a spring serves one ledge only, that ledge lies higher (40 m stored, ledge at
50 m; 72 m, 87 m; 60 m, 67 m; and 25 m stored under a ledge at 40 m, the height of that
spring's fall region). The top is taken as APEX times the stored height plus OVER, or
the top of the fall region plus FALL_OVER if that is higher. The link runs both ways when
that node lies within the fall cylinder's radius plus EDGE (the rider walks off the edge
into it), otherwise up only.

Maps given no graph keep the links they have in the output file.
"""
import glob, json, os, struct, sys
import numpy as np
import colworld, frames, msb, navgraph
from lifts import master_of
from teleports import place

JUMP, SEALED_JUMP, FALL, SEALED_FALL = 46, 54, 52, 55
REACH = 28.0        # metres from the spring a landing may lie (a rider steers a little in the air)
LOW = 1 / 3         # a landing lies at least this share of the jump's height above the spring
APEX = 1.2          # the rider gets this many times the stored height (see above)
OVER = 5.0          # ... plus this many metres
FALL_OVER = 6.0     # a landing may lie this far above the top of the spring's fall region (the ledge of the spring under Scaduview Cross lies 5.1 m above it)
LEVEL_GAP = 3.0     # ground more than this below the highest candidate is another level
EDGE = 8.0          # metres outside the fall cylinder a landing may lie and still lead back down
SAME = 8.0          # a fall region this close to a jump region belongs to it
CELL = 4


def regions(raw):
    """[(type, name, position, shape numbers, type numbers)] for the jump and fall regions of a map."""
    out = []
    for o in msb.params(raw).get('POINT_PARAM_ST', []):
        name_off, typ = struct.unpack_from('<qI', raw, o)
        if typ not in (JUMP, SEALED_JUMP, FALL, SEALED_FALL): continue
        shape_off, _, type_off = struct.unpack_from('<qqq', raw, o + 0x48)
        out.append((typ, msb.wstr(raw, o + name_off), struct.unpack_from('<3f', raw, o + 0x14),
                    struct.unpack_from('<2f', raw, o + shape_off) if shape_off else (0.0, 0.0),
                    struct.unpack_from('<f', raw, o + type_off)[0] if type_off else 0.0))
    return out


def landings(key, h, W, p, jump, fall):
    """Indices of the nodes a jump from p = [x, y, height] lands on: the highest level in
    reach, and the levels nearest the stored jump height and nearest the top of the fall
    region where those are others."""
    gx, gy = key % W, key // W
    r = int(REACH // CELL) + 1
    cx, cy = int(p[0] // CELL), int(p[1] // CELL)
    lo = np.searchsorted(key, (cy - r) * W + cx - r, 'left'); hi = np.searchsorted(key, (cy + r) * W + cx + r, 'right')
    i = np.arange(lo, hi)
    d = np.hypot(gx[i] * CELL + CELL / 2 - p[0], gy[i] * CELL + CELL / 2 - p[1])
    ok = (d <= REACH) & (h[i] >= p[2] + max(jump * LOW, 4.0)) & (h[i] <= p[2] + max(jump * APEX + OVER, fall + FALL_OVER))
    i, d = i[ok], d[ok]
    if not len(i): return []
    out = []
    for want in [h[i].max()] + [h[i][np.argmin(np.abs(h[i] - p[2] - t))] for t in (jump, fall) if t]:
        lvl = np.abs(h[i] - want) <= LEVEL_GAP
        b = int(i[lvl][np.argmin(d[lvl])])
        if all(abs(h[b] - h[o]) > 2 * LEVEL_GAP for o in out): out.append(b)
    return out


def main(game, keys, cache, undcx, frames_json, bnd_dir, out, *graphs):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    todo = [(n, W.read(f'/map/mapstudio/{n}.msb.dcx')) for n in names]
    todo = [(n, b) for n, b in todo if b is not None]
    springs = {}
    for (n, _), raw in zip(todo, W.un([b for _, b in todo])):
        rs = regions(raw)
        falls = [r for r in rs if r[0] in (FALL, SEALED_FALL)]
        for typ, name, pos, shape, height in rs:
            if typ not in (JUMP, SEALED_JUMP): continue
            p = place(n, pos, anchors)
            if not p: continue
            f = next((f for f in falls if np.hypot(f[2][0] - pos[0], f[2][2] - pos[2]) <= SAME), None)
            springs.setdefault(master_of(n), []).append(dict(map=n[:9], p=p, jump=float(height), sealed=typ == SEALED_JUMP, fall=float(f[3][0]) if f else 0.0, fall_height=float(f[2][1] - pos[1] + f[3][1]) if f else 0.0))   # the cylinder stands on its own base, which can lie under the spring
    result = json.load(open(out)) if os.path.exists(out) else {}
    for spec in graphs:
        master, path = spec.split('=')
        key, h, _, _, _, Wd, cell = navgraph.load(path)
        assert cell == CELL
        import connectors
        links, missed = [], 0
        for s in springs.get(master, []):
            a = connectors.node_at(key, h, Wd, CELL, s['p'])
            bs = landings(key, h, Wd, s['p'], s['jump'], s['fall_height']) if a >= 0 else []
            if not bs: missed += 1; print(f'  no {"ground at" if a < 0 else "landing for"} the spring at {s["p"]} ({s["map"]}, jumps {s["jump"]:.0f} m)'); continue
            for b in bs:
                top = [float(key[b] % Wd * CELL + CELL / 2), float(key[b] // Wd * CELL + CELL / 2), round(float(h[b]), 1)]
                rise = top[2] - s['p'][2]
                c = dict(name='Spirit spring', note=f'{s["map"]}, jumps {rise:.0f} m' + (', sealed by a pile of stones until it is broken' if s['sealed'] else ''), source='jump region',
                         a=s['p'], b=top, cost=round(10 + rise * 0.5))
                if not s['fall'] or np.hypot(top[0] - s['p'][0], top[1] - s['p'][1]) > s['fall'] + EDGE: c['oneway'] = True
                links.append(c)
        result[master] = links
        print(f'{master}: spirit springs {len(springs.get(master, []))} | links written {len(links)} ({sum(1 for c in links if "oneway" not in c)} both ways) | without ground or a landing {missed}')
    json.dump(result, open(out, 'w'), indent=1)


if __name__ == '__main__':
    main(*sys.argv[1:])
