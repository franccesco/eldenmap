"""Find every ladder in the game and write them as two-way links.

Usage: ladders.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out ladders.json>

The navigation meshes stop at the foot and the head of a ladder. A ladder is a placed
object like any other, with no flag that says what it is, but its collision is always
the same box: the space the climber occupies. It is 0.8 to 1.1 m wide, centred on the
object, reaches from the ladder's face 0.5 to 1.1 m out to the climber's side (+z), starts
at the object's origin and is as tall as the climb. Every object model with that box is
taken as a ladder (the models found are printed), and each placement gives a link from
the ground in front of its foot to the ground behind its head.

A second kind of ladder object has the ladder itself as its collision: an upright plank
0.7 to 1.1 m wide and a few centimetres thick. A third has the climber's box but away
from the object's origin: a ladder inside a tower, stored with the tower's origin. Nothing
in these two says which side is climbed, so each placement gives two links, one per side
(foot on that side, head on the other); the side with no ground at an end is dropped when
the links are placed on the graph. A box need not start at the object's origin in height
either: some ladders hang down from it.
"""
import glob, json, os, sys
import numpy as np
import colworld, frames, msb
from lifts import master_of, OFFSET_X, OFFSET_Y

HALF_WIDTH = (0.38, 0.55)   # metres either side of the centre line
FACE = (-0.2, 0.0)          # where the box starts, measured from the ladder's face
REACH = (0.5, 1.15)          # where it ends on the climber's side (some models have a shallower box)
PLAIN = (0.78, 0.83, 1.14, 1.2)   # the one model whose box is centred instead: width and depth ranges
MIN_CLIMB = 2.0             # metres
FOOT = 0.3                  # the box starts within this of the object's origin
STAND = 0.6                 # metres in front of the face where the climber stands at the foot
STEP_OFF = 0.8              # metres behind the face where the climber steps off at the head
PLANK_THICK = 0.15          # a plank ladder's box is at most this thick
PLANK_TILT = 5.0            # degrees a plank ladder may lean (fallen ladders are scenery)
FAR_DEPTH = (0.75, 1.25)    # depth of a climber's box that lies away from the object's origin
GET_ON = 3.0                # a hanging ladder's box reaches at most this far above the floor it hangs from
DEEP_FACE = (-0.55, -0.2)   # where a box that includes the rails starts
DEEP_OFF, DEEP_MIN = 0.15, 1.2   # ... how far its centre lies in front of the origin, and its least depth (a square pillar has neither)
FAR_FROM = 0.6              # ... and how far its centre must lie from the origin to count as that


def is_ladder(meshes):
    """The climbs a model's collision box gives, as a list of (foot, head) points in the
    object's own coordinates; empty if the model is not a ladder. A box in front of the
    ladder's face gives one climb. A plank, or a box that lies away from the object's origin
    (a ladder inside a tower, stored with the tower's origin), does not say which side is
    climbed and gives one per side."""
    if not meshes: return []
    V = np.concatenate([v for v, t in meshes])
    if not len(V): return []
    lo, hi = V.min(0), V.max(0)
    if hi[1] - lo[1] < MIN_CLIMB: return []
    wide = HALF_WIDTH[0] - 0.03 <= hi[0] <= HALF_WIDTH[1] + 0.02
    depth, mid = hi[2] - lo[2], (lo[2] + hi[2]) / 2
    if abs(lo[0] + hi[0]) > 0.1 or not wide: return []
    sym = abs(lo[0] + hi[0]) <= 0.05 and HALF_WIDTH[0] <= hi[0] <= HALF_WIDTH[1]
    offset = FACE[0] <= lo[2] <= FACE[1] and REACH[0] <= hi[2] <= REACH[1]
    plain = PLAIN[0] <= hi[0] - lo[0] <= PLAIN[1] and PLAIN[2] <= depth <= PLAIN[3] and abs(mid) <= 0.1
    if sym and (offset or plain):
        # The climber's box, in front of the face. It need not start at the object's origin:
        # a ladder that hangs down from a floor has its origin on that floor, and its box
        # goes on above it for the height of a climber getting on.
        top = 0.0 if lo[1] < -1.0 and 0 < hi[1] <= GET_ON else hi[1]
        # a box centred on the ladder does not say which side is climbed
        return [((0.0, lo[1], STAND * s), (0.0, top, -STEP_OFF * s)) for s in ((1, -1) if plain and not offset else (1,))]
    if depth <= PLANK_THICK and abs(mid) <= 0.1 and abs(lo[1]) <= FOOT:
        return [((0.0, lo[1], STAND * s), (0.0, hi[1], -STEP_OFF * s)) for s in (1, -1)]
    if sym and abs(lo[1]) <= FOOT and DEEP_FACE[0] <= lo[2] < FACE[0] and REACH[0] <= hi[2] <= REACH[1] and mid >= DEEP_OFF and depth >= DEEP_MIN:
        # the same box starting behind the face (the model includes the ladder's rails)
        return [((0.0, lo[1], mid + 0.3 * s), (0.0, hi[1], mid - (depth / 2 + STEP_OFF - 0.3) * s)) for s in (1, -1)]
    if sym and FAR_DEPTH[0] <= depth <= FAR_DEPTH[1] and abs(mid) > FAR_FROM:
        return [((0.0, lo[1], mid + 0.15 * s), (0.0, hi[1], mid - (depth / 2 + STEP_OFF - 0.1) * s)) for s in (1, -1)]
    return []


def main(game, keys, cache, undcx, frames_json, bnd_dir, out):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    tiers = set()
    for n in names:
        if n.startswith(('m60', 'm61')):
            X, Z = int(n[4:6]), int(n[7:9]); tiers.add(f'{n[:3]}_{X >> 1:02d}_{Z >> 1:02d}_01'); tiers.add(f'{n[:3]}_{X >> 2:02d}_{Z >> 2:02d}_02')
    todo = [(n, W.read(f'/map/mapstudio/{n}.msb.dcx')) for n in names + sorted(tiers)]
    todo = [(n, b) for n, b in todo if b is not None]
    maps = [(n, msb.read(raw)[1]) for (n, _), raw in zip(todo, W.un([b for _, b in todo]))]
    models = sorted({p['model'] for _, parts in maps for p in parts if p['type'] == 'Asset' and p['model']})
    climb, plank = {}, set()
    for m in models:
        t = is_ladder(W.asset(m))
        if not t:
            t = is_ladder(W.asset(m, True))      # planks are movable objects
            if t: plank.add(m)
        if t: climb[m] = t
    print('object models:', len(models), '| ladder models:', len(climb), '| of them planks:', len(plank), '| with a climb on either side:', sum(len(t) > 1 for t in climb.values()))
    print('  ' + ', '.join(f'{m} {t[0][1][1] - t[0][0][1]:.1f} m' for m, t in sorted(climb.items())))
    result, unplaced = {}, 0
    for n, parts in maps:
        for p in parts:
            if p['type'] != 'Asset' or p['model'] not in climb: continue
            if max(abs(p['rot'][0]), abs(p['rot'][2])) > PLANK_TILT: continue
            R, t = msb.matrix(p)
            for foot, head in climb[p['model']]:
              ends = []
              for x, y, z in (t + R @ np.array(foot), t + R @ np.array(head)):
                  if n.startswith(('m60', 'm61')):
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
