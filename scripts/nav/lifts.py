"""Find every lift in the game and write them as links.

Usage: lifts.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out lifts.json>

The navigation meshes do not contain lifts at all, which is what cuts most large dungeons
into separate parts. Two sources in the game's files say where they are:

  - Event scripts. Each map's script starts the shared lift events (LIFT_EVENTS) once per
    lift, and the arguments name two trigger regions, one on the platform at each end.
    Their positions are the two floors the lift joins.
  - Lever pairs. A lift called by levers has one at each end; the maps list both as
    interactive objects whose names differ only in the word for "upper" or "lower".
    These are added where the scripts gave no lift at that spot.
"""
import glob, json, os, re, sys
import numpy as np
import struct
import colworld, emevd, frames, msb

OFFSET_X, OFFSET_Y = -7168, 16640
MIN_RISE = 3.0     # metres between the two ends for the pair to count as a lift
LIFT_EVENTS = (90005500, 90005507)   # shared events that run a lift; two of their arguments are its end regions
MAX_SHIFT = 40.0   # metres the two end regions may lie apart on the map
SAME = 10.0        # a lever pair this close to a scripted lift is the same lift


def master_of(name):
    area = int(name[1:3])
    return 'M01' if area == 12 else 'M10' if area in (20, 21, 22, 25, 28, 40, 41, 42, 43, 61) else 'M00'


def main(game, keys, cache, undcx, frames_json, bnd_dir, out):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    tiers = set()
    for n in names:
        if n.startswith('m60'):
            X, Z = int(n[4:6]), int(n[7:9]); tiers.add(f'm60_{X >> 1:02d}_{Z >> 1:02d}_01'); tiers.add(f'm60_{X >> 2:02d}_{Z >> 2:02d}_02')
    names += sorted(tiers)

    def load(kind):
        got = [(n, W.read(kind % n)) for n in names]
        got = [(n, b) for n, b in got if b is not None]
        return dict(zip([n for n, _ in got], W.un([b for _, b in got])))

    def to_map(n, pos):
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

    def add(n, lo, hi, source):
        ends = [to_map(n, lo), to_map(n, hi)]
        if None in ends: return False
        rise = ends[1][2] - ends[0][2]
        result.setdefault(master_of(n), []).append(dict(name='Lift', note=f'{n[:9]}, rises {rise:.0f} m', source=source, a=ends[0], b=ends[1], cost=round(20 + rise * 1.5)))
        return True

    maps, scripts = load('/map/mapstudio/%s.msb.dcx'), load('/event/%s.emevd.dcx')
    result, odd, scripted, paired = {}, [], 0, 0
    for n, raw in sorted(maps.items()):
        # lifts started by this map's script
        found = []
        if n in scripts:
            ents = msb.entities(raw)
            for eid, ins, pars in emevd.parse(scripts[n]):
                for bank, iid, a in ins:
                    if (bank, iid) not in emevd.START or len(a) < 8 or struct.unpack_from('<I', a, 4)[0] not in LIFT_EVENTS: continue
                    args = struct.unpack_from('<%dI' % ((len(a) - 8) // 4), a, 8)
                    regs = sorted({ents[v][2] for v in args if v >= 10000 and v in ents and ents[v][0] == 'Region'}, key=lambda p: p[1])
                    if len(regs) < 2: odd.append((n, 'script', len(regs))); continue
                    lo, hi = regs[0], regs[-1]
                    if hi[1] - lo[1] < MIN_RISE or ((hi[0] - lo[0]) ** 2 + (hi[2] - lo[2]) ** 2) ** .5 > MAX_SHIFT: odd.append((n, 'script', 'ends')); continue
                    if add(n, lo, hi, 'lift event'): found.append((lo, hi)); scripted += 1
        # lever pairs that are not one of those
        parts = msb.read(raw)[1]
        groups = {}
        for name, pi, act in msb.objacts(raw):
            if not any(w in name for w in msb.LIFT_LEVER) or not (0 <= pi < len(parts)): continue
            base = re.sub('[' + msb.UPPER + msb.LOWER + ']側?', '', name)      # drop "upper (side)" / "lower (side)"
            groups.setdefault(base, []).append(parts[pi]['pos'])
        for base, ps in groups.items():
            if len(ps) != 2 or abs(ps[0][1] - ps[1][1]) < MIN_RISE:
                odd.append((n, 'levers', len(ps))); continue
            lo, hi = sorted(ps, key=lambda p: p[1])
            def near(p, q): return ((p[0] - q[0]) ** 2 + (p[2] - q[2]) ** 2) ** .5 <= SAME and abs(p[1] - q[1]) <= SAME
            if any(near(lo, a) or near(hi, b) for a, b in found): continue
            if add(n, lo, hi, 'lever pair'): paired += 1
    json.dump(result, open(out, 'w'), indent=1)
    print('lifts found:', {k: len(v) for k, v in result.items()}, f'| from scripts {scripted}, from lever pairs alone {paired} | entries skipped (not a clean pair of ends): {len(odd)}')


if __name__ == '__main__':
    main(*sys.argv[1:8])
