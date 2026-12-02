"""Find every ladder in the game and write them as two-way links.

Usage: ladders.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out ladders.json>

The navigation meshes stop at the foot and the head of a ladder. A ladder is a placed
object like any other, with no flag that says what it is, but its collision is always
the same box: the space the climber occupies. It is 0.8 to 1.1 m wide, centred on the
object, reaches from the ladder's face about 1.1 m out to the climber's side (+z), starts
at the object's origin and is as tall as the climb. Every object model with that box is
taken as a ladder (the models found are printed), and each placement gives a link from
the ground in front of its foot to the ground behind its head.
"""
import glob, json, os, sys
import numpy as np
import colworld, frames, msb
from lifts import master_of, OFFSET_X, OFFSET_Y

HALF_WIDTH = (0.38, 0.55)   # metres either side of the centre line
FACE = (-0.2, 0.0)          # where the box starts, measured from the ladder's face
REACH = (1.0, 1.15)         # where it ends on the climber's side
PLAIN = (0.78, 0.83, 1.14, 1.2)   # the one model whose box is centred instead: width and depth ranges
MIN_CLIMB = 2.0             # metres
FOOT = 0.3                  # the box starts within this of the object's origin
STAND = 0.6                 # metres in front of the face where the climber stands at the foot
STEP_OFF = 0.8              # metres behind the face where the climber steps off at the head


def is_ladder(meshes):
    """Height of the climb if these collision meshes are a ladder's box, else 0."""
    if not meshes: return 0
    V = np.concatenate([v for v, t in meshes])
    if not len(V): return 0
    lo, hi = V.min(0), V.max(0)
    tall = hi[1] - lo[1]
    if tall < MIN_CLIMB or abs(lo[1]) > FOOT: return 0
    sym = abs(lo[0] + hi[0]) <= 0.05 and HALF_WIDTH[0] <= hi[0] <= HALF_WIDTH[1]
    offset = FACE[0] <= lo[2] <= FACE[1] and REACH[0] <= hi[2] <= REACH[1]
    plain = PLAIN[0] <= hi[0] - lo[0] <= PLAIN[1] and PLAIN[2] <= hi[2] - lo[2] <= PLAIN[3]
    return float(hi[1]) if sym and (offset or plain) else 0


def main(game, keys, cache, undcx, frames_json, bnd_dir, out):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    tiers = set()
    for n in names:
        if n.startswith('m60'):
            X, Z = int(n[4:6]), int(n[7:9]); tiers.add(f'm60_{X >> 1:02d}_{Z >> 1:02d}_01'); tiers.add(f'm60_{X >> 2:02d}_{Z >> 2:02d}_02')
    todo = [(n, W.read(f'/map/mapstudio/{n}.msb.dcx')) for n in names + sorted(tiers)]
    todo = [(n, b) for n, b in todo if b is not None]
    maps = [(n, msb.read(raw)[1]) for (n, _), raw in zip(todo, W.un([b for _, b in todo]))]
    models = sorted({p['model'] for _, parts in maps for p in parts if p['type'] == 'Asset' and p['model']})
    climb = {}
    for m in models:
        t = is_ladder(W.asset(m))
        if t: climb[m] = t
    print('object models:', len(models), '| ladder models:', len(climb))
    print('  ' + ', '.join(f'{m} {t:.1f} m' for m, t in sorted(climb.items())))
    result, unplaced = {}, 0
    for n, parts in maps:
        for p in parts:
            if p['type'] != 'Asset' or p['model'] not in climb: continue
            R, t = msb.matrix(p)
            ends = []
            for x, y, z in (t + R @ np.array([0, 0, STAND]), t + R @ np.array([0, climb[p['model']], -STEP_OFF])):
                if n.startswith('m60'):
                    tier = int(n[-2:]); size = 256 << tier
                    wx, wy, wz = int(n[4:6]) * size + size / 2 + x, y, int(n[7:9]) * size + size / 2 + z
                else:
                    a = anchors.get(n[:9])
                    if not a: ends = None; break
                    q = min(a, key=lambda q: (q['x'] - x) ** 2 + (q['z'] - z) ** 2)
                    wx, wy, wz = x + q['add'][0], y + a[0]['add'][1], z + q['add'][2]
                ends.append([round(wx + OFFSET_X, 1), round(OFFSET_Y - wz, 1), round(wy, 1)])
            if not ends: unplaced += 1; continue
            rise = ends[1][2] - ends[0][2]
            result.setdefault(master_of(n), []).append(dict(name='Ladder', note=f'{n[:9]}, climbs {rise:.0f} m', source='ladder model', a=ends[0], b=ends[1], cost=round(4 + rise * 3)))
    json.dump(result, open(out, 'w'), indent=1)
    print('ladders found:', {k: len(v) for k, v in result.items()}, '| on maps that are not placed:', unplaced)


if __name__ == '__main__':
    main(*sys.argv[1:8])
