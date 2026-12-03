"""Refuse a route graph that contains a link a player could not follow.

Usage: check_nav.py <nav.npz> <mapId> [connectors.json] [data.js]
Exits with status 1 and a list of what failed. export_nav.py runs this before it writes.

What is checked:
  1. Every walking link stays under the slope limit (no walking up a wall).
  2. Every ledge link stays inside the rise, fall and gap limits.
  3. Every direction bit points at a cell that holds a node.
  4. Every hand-written connector names a Site of Grace (one that joins two maps is
     only checked for ground at its end on this map), both ends lie within
     CONNECTOR_MAX_OFFSET of that grace on the map, and there is ground at each end near
     the height written for it. (Lifts found from lift events and lever pairs, ladders found from
     their collision boxes and teleporters found in the event scripts come from the
     game's data and are only counted.) An end may never be "the
     nearest ground that happens to be reachable": that is how a route once ended at the
     foot of the cliff under Stormveil's gate.
"""
import json, os, re, sys
import numpy as np
import limits, navgraph, connectors

HERE = os.path.dirname(os.path.abspath(__file__))
FOUND = {'lift event': 'lifts from lift events', 'lever pair': 'lifts from lever pairs', 'ladder model': 'ladders from collision boxes', 'event script': 'teleporters from event scripts', 'jump region': 'spirit springs from jump regions', 'fall region': 'falls without damage from fall regions', 'collision check': 'ways over ground outside the graph'}


def graces(data_js, map_id):
    src = open(data_js).read()
    data = json.loads(src[src.index('{'):src.rindex('}') + 1])
    return {g[2]: (g[0], g[1]) for g in data['poi'][map_id]['graces']}


def check(npz, map_id, connectors_json=None, data_js=None):
    connectors_json = connectors_json or os.path.join(HERE, 'connectors.json')
    data_js = data_js or os.path.join(HERE, '..', '..', 'data', 'data.js')
    key, h, mask, ew, j, W, CELL = navgraph.load(npz)
    gx, gy = key % W, key // W
    fails = []

    def where(i):
        return f'map ({int(gx[i]) * CELL + CELL // 2}, {int(gy[i]) * CELL + CELL // 2}), height {h[i]:.1f} m'

    def report(title, a, b, bad):
        if bad.any():
            k = np.where(bad)[0]
            worst = k[np.argmax(np.abs(h[b[k]] - h[a[k]]))]
            fails.append(f'{title}: {len(k)} links. Worst: {where(a[worst])} -> {where(b[worst])}')

    A, B, dangling = navgraph.grid_links(key, h, mask, W)
    if dangling:
        fails.append(f'{dangling} direction bits point at a cell with no node')
    for name, a, b in [('grid walking links', A, B), ('extra walking links', ew[:, 0], ew[:, 1])]:
        flat = np.hypot(gx[b] - gx[a], gy[b] - gy[a]) * CELL
        report(f'{name} over the slope limit ({limits.WALK_MAX_SLOPE} m per m)', a, b, np.abs(h[b] - h[a]) > np.maximum(limits.WALK_MAX_SLOPE * flat, limits.SAME_CELL_DH) + 1e-3)
        report(f'{name} spanning too many cells', a, b, flat > CELL * (1.5 if name.startswith('grid') else limits.EXTRA_MAX_CELLS) + 1e-3)
    a, b = j[:, 0], j[:, 1]
    dz = h[b] - h[a]; gap = np.hypot(gx[b] - gx[a], gy[b] - gy[a]) * CELL
    # the limit for open-world ground (ledges.py keeps links between dungeon nodes under LEDGE_MAX_RISE)
    report(f'ledge links rising more than {limits.MOUNTED_MAX_RISE} m', a, b, dz > limits.MOUNTED_MAX_RISE + 1e-3)
    report(f'ledge links falling more than {limits.LEDGE_MAX_FALL} m', a, b, dz < -limits.LEDGE_MAX_FALL - 1e-3)
    report(f'ledge links spanning more than {limits.LEDGE_MAX_GAP} m', a, b, gap > limits.LEDGE_MAX_GAP + 1e-3)

    conns = connectors.load(map_id)
    gr = graces(data_js, map_id) if conns else {}
    found_ok = {}
    size = connectors.piece_sizes(len(key), np.concatenate([A, ew[:, 0], j[:, 0]]), np.concatenate([B, ew[:, 1], j[:, 1]]))
    for c in conns:
        ends = connectors.ends(key, h, W, CELL, c, map_id, size)
        if c.get('source') in FOUND:
            # found from the game's own data; one whose end has no ground in this build is
            # skipped by the page, so it is counted rather than failed
            ok, total = found_ok.get(c['source'], (0, 0))
            found_ok[c['source']] = (ok + (min(ends) >= 0 and ends[0] != ends[1]), total + 1)
            continue
        if c.get('am', map_id) != c.get('bm', map_id):
            # a hand-written link between two maps: its end on this map must have ground
            for end, node in zip(('a', 'b'), ends):
                if c.get(end + 'm') == map_id and node < 0:
                    fails.append(f'connector "{c["name"]}" end {end}: no walkable ground within {connectors.SNAP_CELLS} cells and {connectors.SNAP_DH} m of height {c[end][2]}')
            continue
        if c.get('kind') in ('ride', 'step'):
            # 'ride': something that moves carries the player between two floors (a ceiling
            # that rises and falls, a platform). 'step': a short move the collision check could
            # not confirm. Both need ground at each end and the two ends close together; a step
            # must also stay inside the rise and fall of a ledge link on open-world ground.
            dz = c['b'][2] - c['a'][2]; gap = float(np.hypot(c['b'][0] - c['a'][0], c['b'][1] - c['a'][1]))
            if min(ends) < 0 or ends[0] == ends[1] or gap > limits.LEDGE_MAX_GAP or not c.get('note'):
                fails.append(f'connector "{c["name"]}" ({c.get("note")}): needs a note, ground at both ends and ends at most {limits.LEDGE_MAX_GAP:.0f} m apart (they are {gap:.1f} m apart)')
            elif c['kind'] == 'step' and (dz > limits.MOUNTED_MAX_RISE or dz < -limits.LEDGE_MAX_FALL or (not c.get('oneway') and -dz > limits.MOUNTED_MAX_RISE)):
                fails.append(f'connector "{c["name"]}" ({c.get("note")}): a step of {dz:.1f} m is outside the limits for a ledge link')
            continue
        if c.get('kind') == 'drop':
            # a drop written by hand: one-way, ground at both ends, inside the ledge limits
            dz = c['b'][2] - c['a'][2]; gap = float(np.hypot(c['b'][0] - c['a'][0], c['b'][1] - c['a'][1]))
            if not c.get('oneway') or min(ends) < 0 or dz > 0 or dz < -limits.LEDGE_MAX_FALL or gap > limits.LEDGE_MAX_GAP:
                fails.append(f'connector "{c["name"]}" ({c.get("note")}): not a one-way drop with ground at both ends inside the ledge limits (falls {-dz:.1f} m over {gap:.1f} m)')
            continue
        names = (c.get('grace'), c.get('grace2', c.get('grace')))     # a passage between two graces names one per end
        if not all(nm in gr for nm in names):
            fails.append(f'connector "{c["name"]}": names no Site of Grace that exists on this map ({names!r})')
            continue
        for end, node, nm in zip(('a', 'b'), ends, names):
            g = gr[nm]
            x, y, hz = c[end]
            off = float(np.hypot(x - g[0], y - g[1]))
            if off > limits.CONNECTOR_MAX_OFFSET:
                fails.append(f'connector "{c["name"]}" end {end}: {off:.0f} m from the {nm} grace (limit {limits.CONNECTOR_MAX_OFFSET:.0f} m)')
            if node < 0:
                fails.append(f'connector "{c["name"]}" end {end}: no walkable ground within {connectors.SNAP_CELLS} cells and {connectors.SNAP_DH} m of height {hz}')
    for source, (ok, total) in found_ok.items():
        print(f'{FOUND[source]}: {ok} of {total} have ground at both ends')
    return fails, dict(nodes=len(h), grid=len(A), extra=len(ew), ledge=len(j), connectors=len(conns))


if __name__ == '__main__':
    fails, n = check(*sys.argv[1:5])
    print('checked', n)
    for f in fails:
        print('FAIL', f)
    print('graph check:', 'FAILED' if fails else 'passed')
    sys.exit(1 if fails else 0)
