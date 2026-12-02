"""Find the teleporters in the event scripts and write them as one-way links.

Usage: teleports.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out teleports.json>

A teleporter is an event that warps the player to a spawn point when they use an object.
The shared script file (common_func) holds the event bodies; each map's script starts
them with its own arguments. For every such start this reads the destination map and
spawn point from the arguments the warp instruction takes, and takes as the origin the
first argument that is the id of an object placed in that map. Both ends are then looked
up in the map files. Kept: sending gates and the statues that return the player from a
dungeon's boss room to its entrance. Evergaol entries are left out (the gaol lies at the
same spot on the map), and so is any warp whose two ends are drawn on different maps.
"""
import glob, json, os, struct, sys
import colworld, emevd, frames, msb
from lifts import master_of, OFFSET_X, OFFSET_Y

NAMES = {90005605: 'Sending gate', 90005645: 'Return statue', 90005646: 'Return statue'}


def place(n, pos, anchors):
    """Map-file position -> [map x, map y, height], or None when the map is not placed."""
    x, y, z = pos
    if n.startswith('m60'):
        tier = int(n[-2:]); size = 256 << tier
        wx, wy, wz = int(n[4:6]) * size + size / 2 + x, y, int(n[7:9]) * size + size / 2 + z
    else:
        a = anchors.get(n[:9])
        if not a: return None
        q = min(a, key=lambda q: (q['x'] - x) ** 2 + (q['z'] - z) ** 2)
        wx, wy, wz = x + q['add'][0], y + a[0]['add'][1], z + q['add'][2]
    return [round(wx + OFFSET_X, 1), round(OFFSET_Y - wz, 1), round(wy, 1)]


def main(game, keys, cache, undcx, frames_json, bnd_dir, out):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    tiers = set()
    for n in names:
        if n.startswith('m60'):
            X, Z = int(n[4:6]), int(n[7:9]); tiers.add(f'm60_{X >> 1:02d}_{Z >> 1:02d}_01'); tiers.add(f'm60_{X >> 2:02d}_{Z >> 2:02d}_02')
    names += sorted(tiers)

    def load(kind, ns):
        got = [(n, W.read(kind % n)) for n in ns]
        got = [(n, b) for n, b in got if b is not None]
        return dict(zip([n for n, _ in got], W.un([b for _, b in got])))
    scripts = load('/event/%s.emevd.dcx', names + ['common_func'])
    ents = {n: msb.entities(raw) for n, raw in load('/map/mapstudio/%s.msb.dcx', names).items()}
    # events whose warp takes its destination from the start arguments: target byte -> argument byte
    warps = {}
    for eid, ins, pars in emevd.parse(scripts.pop('common_func')):
        for k, (bank, iid, _) in enumerate(ins):
            if (bank, iid) == emevd.WARP and eid in NAMES:
                warps[eid] = {t: s for i, t, s, _ in pars if i == k}
    result, skipped = {}, {'no origin object': 0, 'destination not found': 0, 'other map': 0, 'map not placed': 0}
    for n, raw in sorted(scripts.items()):
        for eid, ins, pars in emevd.parse(raw):
            for bank, iid, a in ins:
                if (bank, iid) not in emevd.START or len(a) < 8: continue
                ev, = struct.unpack_from('<I', a, 4)
                if ev not in warps: continue
                args, m = a[8:], warps[ev]
                dest = 'm%02d_%02d_%02d_%02d' % tuple(args[m[t]] for t in range(4))
                spawn, = struct.unpack_from('<I', args, m[4])
                here = ents.get(n, {})
                origin = next((here[v] for v in struct.unpack_from('<%dI' % (len(args) // 4), args) if v in here and here[v][0] == 'Asset'), None)
                target = ents.get(dest, {}).get(spawn)
                if not origin: skipped['no origin object'] += 1; continue
                if not target: skipped['destination not found'] += 1; continue
                a_pos, b_pos = place(n, origin[2], anchors), place(dest, target[2], anchors)
                if not a_pos or not b_pos: skipped['map not placed'] += 1; continue
                if master_of(n) != master_of(dest): skipped['other map'] += 1; continue
                result.setdefault(master_of(n), []).append(dict(name=NAMES[ev], note=f'{n[:9]} to {dest[:9]}', source='event script', oneway=True, a=a_pos, b=b_pos, cost=20))
    json.dump(result, open(out, 'w'), indent=1)
    print('teleporters found:', {k: len(v) for k, v in result.items()}, '| left out:', skipped)


if __name__ == '__main__':
    main(*sys.argv[1:8])
