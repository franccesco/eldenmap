"""Two facts about pins that the datamined source of scripts/build-data.mjs does not carry.

Usage: pin_facts.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <bnd dir> <out data/pin-facts.json>

  placeholder  Enemies a map lists as "dummy enemy" parts. The game does not load these:
               they are placements kept in the file but switched off (eight of Taylew's
               Ruined Forge stand 300 m outside the forge, in empty space). The source
               lists their drops like any other enemy's. Per map file, their entity ids.
  y            The height of the enemy, object or region an event reward belongs to. The
               source gives event rewards a position on the map but no height (it is 0
               for all 590 of them), so a pin in a dungeon would sit at the height of the
               map's origin. Per map file, entity id -> height in the map file's own
               coordinates, for the entity each event reward's pin in data/data.js is
               named after.

build-data.mjs reads the file if it is there.
"""
import glob, json, os, sys
import colworld, msb


def main(game, keys, cache, undcx, bnd_dir, out):
    W = colworld.World(game, keys, cache, undcx)
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    tiers = set()
    for n in names:
        if n.startswith(('m60', 'm61')):
            X, Z = int(n[4:6]), int(n[7:9]); tiers.add(f'{n[:3]}_{X >> 1:02d}_{Z >> 1:02d}_01'); tiers.add(f'{n[:3]}_{X >> 2:02d}_{Z >> 2:02d}_02')
    # an overworld tile can have a second file for a later state of the world (..._10, with
    # ..._11 and ..._12 above it); the source names placements in those as well
    names = sorted(set(names) | tiers)
    names += [n[:-2] + '1' + n[-1] for n in names if n.startswith(('m60', 'm61'))]
    todo = [(n, W.read(f'/map/mapstudio/{n}.msb.dcx')) for n in names]
    todo = [(n, b) for n, b in todo if b is not None]
    # the event rewards' pins: "<map without its m>.<entity id>.1"
    src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'data', 'data.js')).read()
    data = json.loads(src[src.index('{'):src.rindex('}') + 1])
    wanted = {}
    for rows in data['markers'].values():
        for m in rows:
            k = m[3].split('.')
            if m[2] == 1 and len(k) >= 3 and k[1].isdigit(): wanted.setdefault('m' + k[0], set()).add(int(k[1]))
    placeholder, y = {}, {}
    for (n, _), raw in zip(todo, W.un([b for _, b in todo])):
        parts, ids = msb.read(raw)[1], msb.part_entity_ids(raw)
        dummy = sorted({e for e, p in zip(ids, parts) if e and p['type'] == 'DummyEnemy'})
        if dummy: placeholder[n] = dummy
        ys = {str(e): round(pos[1], 2) for e, (kind, _, pos) in msb.entities(raw).items() if e in wanted.get(n, ())}
        if ys: y[n] = ys
    json.dump(dict(about='Written by scripts/nav/pin_facts.py from the maps\' part lists. placeholder: entity ids of enemies the game does not load. y: height of an entity in its map file\'s coordinates, for the event rewards the source gives no height.',
                   placeholder=placeholder, y=y), open(out, 'w'), separators=(',', ':'))
    print('maps', len(todo), '| placeholder enemies', sum(len(v) for v in placeholder.values()), '| entities with a height', sum(len(v) for v in y.values()))


if __name__ == '__main__':
    main(*sys.argv[1:7])
