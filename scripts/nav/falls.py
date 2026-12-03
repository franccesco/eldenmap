"""Find the places where the game takes no health for a long fall and write them as links.

Usage: falls.py <GameDir> <ArchiveKeys.cs> <cache dir> <undcx binary> <frames.json> <bnd dir> <out falls.json> <mapId>=<graph.npz> ...

A fall of more than 16 m costs health and one of 20 m kills, so the drops the meshes and
ledges.py give stop at 15.5 m. Where a level is meant to be entered by a longer fall (the
pit of Dragon's Pit, the floor that gives way in the Stone Coffin Fissure), the map's
script starts a shared event (SAFE_FALL) with a region, and while the player is inside
that region a fall costs nothing.

The region is a box or cylinder standing on the floor the fall ends on; it need not reach
up to where the fall starts (the player only has to be inside it when they land). The
links are taken from the graph built so far (mesh_<map>.npz from build_nav.py): the
ground over the region's footprint, up to ABOVE over its top, is sorted into levels; the
lowest is the landing, and every level above it gets a one-way link down from its node
nearest to the landing. A falling body drifts, so the footprint is widened by EDGE plus
SPREAD times the height of the fall (MAX_SPREAD at most) when ground is looked for.

Maps given no graph keep the links they have in the output file.
"""
import glob, json, os, struct, sys
import numpy as np
import colworld, emevd, frames, msb, navgraph
from lifts import master_of
from teleports import place

SAFE_FALL = 90005690   # shared event: no fall damage while the player is inside the region it is started with
EDGE = 6.0             # metres outside the region a ledge may lie (the player walks off it into the region)
SPREAD, MAX_SPREAD = 0.1, 30.0   # ... plus this share of the fall's height, up to this many metres
ABOVE = 60.0           # metres over the region's top that a fall may start
LEVEL_GAP = 4.0        # ground more than this above the level below it is another level
MIN_FALL = 6.0         # a level this little above the landing needs no link
CELL = 4


def region_shapes(raw):
    """entity id -> (position, shape type, shape numbers, turn about the vertical axis in degrees)"""
    out = {}
    for o in msb.params(raw).get('POINT_PARAM_ST', []):
        shape, = struct.unpack_from('<I', raw, o + 0x10)
        shape_off, ent_off = struct.unpack_from('<qq', raw, o + 0x48)
        if not ent_off or not shape_off: continue
        eid, = struct.unpack_from('<I', raw, o + ent_off + 4)
        if eid: out[eid] = (struct.unpack_from('<3f', raw, o + 0x14), shape, struct.unpack_from('<3f', raw, o + shape_off), struct.unpack_from('<3f', raw, o + 0x20)[1])
    return out


def inside(shape, nums, turn, dx, dz, margin):
    """Which points (offsets from the region's position, map-file axes) lie in its footprint."""
    if shape == 3:      # cylinder: radius, height
        return np.hypot(dx, dz) <= nums[0] + margin
    if shape == 5:      # box: width, depth, height, turned about the vertical axis
        a = np.radians(turn); c, s = np.cos(a), np.sin(a)
        lx, lz = c * dx - s * dz, s * dx + c * dz
        return (np.abs(lx) <= nums[0] / 2 + margin) & (np.abs(lz) <= nums[1] / 2 + margin)
    return np.zeros(len(dx), bool)


def main(game, keys, cache, undcx, frames_json, bnd_dir, out, *graphs):
    W = colworld.World(game, keys, cache, undcx)
    anchors = frames.anchors(json.load(open(frames_json)))
    names = sorted({os.path.basename(p)[:12] for p in glob.glob(os.path.join(bnd_dir, 'm*_00.nvmhktbnd'))})
    regions = {}
    for n in names:
        script = W.read(f'/event/{n}.emevd.dcx')
        if script is None: continue
        ids = set()
        for eid, ins, pars in emevd.parse(W.un([script])[0]):
            for bank, iid, a in ins:
                if (bank, iid) in emevd.START and len(a) >= 12 and struct.unpack_from('<I', a, 4)[0] == SAFE_FALL: ids.add(struct.unpack_from('<I', a, 8)[0])
        if not ids: continue
        shapes = region_shapes(W.un([W.read(f'/map/mapstudio/{n}.msb.dcx')])[0])
        for i in sorted(ids):
            if i in shapes and shapes[i][1] in (3, 5): regions.setdefault(master_of(n), []).append((n,) + shapes[i])
    result = json.load(open(out)) if os.path.exists(out) else {}
    for spec in graphs:
        master, path = spec.split('=')
        key, h, _, _, _, Wd, cell = navgraph.load(path)
        gx, gy = key % Wd, key // Wd
        links = []
        for n, pos, shape, nums, turn in regions.get(master, []):
            base = place(n, pos, anchors)
            if not base: continue
            height = nums[1] if shape == 3 else nums[2]
            r = (nums[0] if shape == 3 else float(np.hypot(nums[0], nums[1])) / 2) + EDGE + MAX_SPREAD + CELL
            cx, cy = int(base[0] // CELL), int(base[1] // CELL); k = int(r // CELL) + 1
            idx = []
            for y in range(cy - k, cy + k + 1):
                lo, hi = np.searchsorted(key, y * Wd + cx - k, 'left'), np.searchsorted(key, y * Wd + cx + k, 'right')
                idx.append(np.arange(lo, hi))
            i = np.concatenate(idx)
            # offsets in the map file's axes: x east, z north (the map is drawn with north up)
            dx, dz = gx[i] * CELL + CELL / 2 - base[0], -(gy[i] * CELL + CELL / 2 - base[1])
            i = i[inside(shape, nums, turn, dx, dz, EDGE + np.clip(SPREAD * (h[i] - base[2]), 0, MAX_SPREAD)) & (h[i] >= base[2] - 3) & (h[i] <= base[2] + height + ABOVE)]
            if not len(i): print(f'  no ground in the region at {base} ({n[:9]})'); continue
            i = i[np.argsort(h[i])]
            level = np.concatenate([[0], np.cumsum(np.diff(h[i]) > LEVEL_GAP)])
            land = i[level == 0]
            # the landing is the floor the region stands on: the part of the lowest level inside it proper
            px, py = gx * CELL + CELL / 2, gy * CELL + CELL / 2
            made = 0
            for lv in range(1, level.max() + 1):
                src = i[level == lv]
                if h[src].min() - h[land].max() < MIN_FALL: continue
                d = np.hypot(px[src][:, None] - px[land][None, :], py[src][:, None] - py[land][None, :])
                a, b = np.unravel_index(np.argmin(d), d.shape)
                a, b = int(src[a]), int(land[b])
                fall = float(h[a] - h[b])
                links.append(dict(name='Safe fall', note=f'{n[:9]}, falls {fall:.0f} m with no damage', source='fall region', oneway=True,
                                  a=[float(px[a]), float(py[a]), round(float(h[a]), 1)], b=[float(px[b]), float(py[b]), round(float(h[b]), 1)], cost=round(10 + fall * 0.3)))
                made += 1
            print(f'  {n[:9]} region at {base}, {height:.0f} m high: ground on {level.max() + 1} levels, links {made}')
        result[master] = links
        print(f'{master}: regions without fall damage {len(regions.get(master, []))} | links written {len(links)}')
    json.dump(result, open(out, 'w'), indent=1)


if __name__ == '__main__':
    main(*sys.argv[1:])
