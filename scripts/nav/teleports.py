"""Find the teleporters in the event scripts and write them as one-way links.

Usage: teleports.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out teleports.json>

A teleporter is an event that warps the player to a spawn point when they use an object.
Four kinds are read:
  - Shared events (common_func) that each map's script starts with its own arguments:
    sending gates, and the statues that return the player from a dungeon's boss room to
    its entrance. The destination map and spawn point are among the arguments; the origin
    is the first argument that is the id of an object placed in that map.
  - Events of one map's own script that work the same way (the seals at the gates of Raya
    Lucaria, a few lone sending gates).
  - Coffins: an event that plays a cutscene and then puts the player somewhere else, and
    that refers to a coffin object. The coffin is the origin. The same for an event that
    refers to a prompt object and moves the player at least MIN_WARP away (the ledge in
    Crumbling Farum Azula where lying down leads to Dragonlord Placidusax).
  - Two warps of the main story, run by the common script (STORY): from the Forge of the
    Giants to Crumbling Farum Azula, and from Maliketh's arena to the capital.
Evergaol entries are left out (the gaol lies at the same spot on the map). A link whose
ends are drawn on different maps names the map of each end ("am", "bm").
"""
import glob, json, os, struct, sys
import colworld, emevd, frames, msb
from lifts import master_of, OFFSET_X, OFFSET_Y

NAMES = {90005605: 'Sending gate', 90005645: 'Return statue', 90005646: 'Return statue'}
EVERGAOL = (90005880, 90005881)
CUTSCENE_WARP = ((2002, 11), (2002, 12), (2002, 13))   # (cutscene, playback, spawn region, map as aabbccdd, ...)
COFFIN = 'AEG237_018'
PROMPT = 'AEG099_090'     # the invisible object a "lie down" or "touch" prompt hangs on
MIN_WARP = 50.0           # metres such a prompt must move the player to count as a teleporter
# common-script event -> (name, origin). The origin is a Site of Grace on the Lands
# Between ("grace:<name>"): the place the player is when the story moves them.
STORY = {901: ('Farum Azula (after the Forge of the Giants)', 'grace:Forge of the Giants'), 900: ('Return to the capital', 'grace:Maliketh, the Black Blade')}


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
    scripts = {n: emevd.parse(raw) for n, raw in load('/event/%s.emevd.dcx', names + ['common_func', 'common']).items()}
    ents = {n: msb.entities(raw) for n, raw in load('/map/mapstudio/%s.msb.dcx', names).items()}
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'data.js')).read()
    graces = {g[2]: [g[0], g[1], g[-1]] for g in json.loads(src[src.index('{'):src.rindex('}') + 1])['poi']['M00']['graces']}
    result, seen = {}, set()
    skipped = {'no origin object': 0, 'destination not found': 0, 'map not placed': 0}

    def add(name, n, a_pos, dest, b_pos):
        if not a_pos or not b_pos: skipped['map not placed'] += 1; return
        k = (tuple(a_pos), tuple(b_pos))
        if k in seen: return
        seen.add(k)
        c = dict(name=name, note=f'{n[:9]} to {dest[:9]}', source='event script', oneway=True, a=a_pos, b=b_pos, cost=20)
        if master_of(n) != master_of(dest): c.update(am=master_of(n), bm=master_of(dest))
        result.setdefault(master_of(n), []).append(c)

    def warp_params(events):
        """Events whose warp takes its destination from the start arguments: id -> {target byte: argument byte}"""
        out = {}
        for eid, ins, pars in events:
            for k, (bank, iid, _) in enumerate(ins):
                m = {t: s for i, t, s, _ in pars if i == k}
                if (bank, iid) == emevd.WARP and all(t in m for t in range(5)): out[eid] = m
        return out
    shared = {e: m for e, m in warp_params(scripts.pop('common_func')).items() if e not in EVERGAOL}
    common = scripts.pop('common')
    for n, events in sorted(scripts.items()):
        here, local = ents.get(n, {}), warp_params(events)
        for eid, ins, pars in events:
            # 1 and 2: events started with the destination in their arguments
            for bank, iid, a in ins:
                if (bank, iid) not in emevd.START or len(a) < 8: continue
                ev, = struct.unpack_from('<I', a, 4)
                m = shared.get(ev) or local.get(ev)
                if not m: continue
                args = a[8:]
                if max(m[t] for t in range(4)) >= len(args) or m[4] + 4 > len(args): continue
                dest = 'm%02d_%02d_%02d_%02d' % tuple(args[m[t]] for t in range(4))
                spawn, = struct.unpack_from('<I', args, m[4])
                origin = next((here[v] for v in struct.unpack_from('<%dI' % (len(args) // 4), args) if v in here and here[v][0] == 'Asset'), None)
                target = ents.get(dest, {}).get(spawn)
                if not origin: skipped['no origin object'] += 1; continue
                if not target: skipped['destination not found'] += 1; continue
                add(NAMES.get(ev, 'Sending gate'), n, place(n, origin[2], anchors), dest, place(dest, target[2], anchors))
            # 3: coffins
            refs = [here[v] for bank, iid, a in ins for v in struct.unpack_from('<%dI' % (len(a) // 4), a) if v in here]
            coffin = next((r for r in refs if r[0] == 'Asset' and r[1].startswith(COFFIN)), None)
            prompt = None if coffin else next((r for r in refs if r[0] == 'Asset' and r[1].startswith(PROMPT)), None)
            for k, (bank, iid, a) in enumerate(ins):
                if not (coffin or prompt) or (bank, iid) not in CUTSCENE_WARP or any(i == k for i, *_ in pars): continue
                region, mp = struct.unpack_from('<II', a, 8)
                dest = 'm%02d_%02d_%02d_%02d' % (mp // 1000000, mp // 10000 % 100, mp // 100 % 100, mp % 100)
                target = ents.get(dest, {}).get(region)
                if not target: skipped['destination not found'] += 1; continue
                a_pos, b_pos = place(n, (coffin or prompt)[2], anchors), place(dest, target[2], anchors)
                if prompt and (not a_pos or not b_pos or ((a_pos[0] - b_pos[0]) ** 2 + (a_pos[1] - b_pos[1]) ** 2 + (a_pos[2] - b_pos[2]) ** 2) ** .5 < MIN_WARP): continue
                add('Coffin' if coffin else 'Warp', n, a_pos, dest, b_pos)
                break
    # 4: the story warps
    where = {}
    for n, e in ents.items():
        for eid, v in e.items(): where.setdefault(eid, (n,) + v)
    for eid, ins, pars in common:
        if eid not in STORY: continue
        name, origin = STORY[eid]
        for bank, iid, a in ins:
            if (bank, iid) not in CUTSCENE_WARP: continue
            target = where.get(struct.unpack_from('<I', a, 8)[0])
            if not target: skipped['destination not found'] += 1; break
            add(name, 'm60_00_00_00', graces[origin[6:]], target[0], place(target[0], target[3], anchors))
            break
    json.dump(result, open(out, 'w'), indent=1)
    print('teleporters found:', {k: len(v) for k, v in result.items()}, '| between maps:', sum(1 for v in result.values() for c in v if 'am' in c), '| left out:', skipped)


if __name__ == '__main__':
    main(*sys.argv[1:8])
