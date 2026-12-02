"""Read the placed parts of a map (MSB): which collision meshes and objects ("assets")
stand where. Only the fields needed to place collision geometry are decoded."""
import struct
import numpy as np

PART_TYPES = {0: 'MapPiece', 2: 'Enemy', 4: 'Player', 5: 'Collision', 9: 'DummyAsset', 10: 'DummyEnemy', 11: 'ConnectCollision', 13: 'Asset'}


def wstr(b, o):
    e = o
    while b[e:e + 2] != b'\0\0': e += 2
    return b[o:e].decode('utf-16le', 'replace')


def params(b):
    """name -> list of entry offsets"""
    assert b[:4] == b'MSB '
    out, o = {}, 0x10
    while o:
        ver, count = struct.unpack_from('<ii', b, o)
        name_off, = struct.unpack_from('<q', b, o + 8)
        offs = struct.unpack_from('<%dq' % count, b, o + 16)
        out[wstr(b, name_off)] = list(offs[:-1])
        o = offs[-1]
    return out


def read(b):
    """Returns (models [name], parts [dict(name, type, model, pos, rot, scale)])."""
    p = params(b)
    models = [wstr(b, o + struct.unpack_from('<q', b, o)[0]) for o in p['MODEL_PARAM_ST']]
    parts = []
    for o in p['PARTS_PARAM_ST']:
        name_off, inst, ptype, pid, model = struct.unpack_from('<qiIii', b, o)
        pos = struct.unpack_from('<3f', b, o + 0x20); rot = struct.unpack_from('<3f', b, o + 0x2C); scale = struct.unpack_from('<3f', b, o + 0x38)
        parts.append(dict(name=wstr(b, o + name_off), type=PART_TYPES.get(ptype, ptype), model=models[model] if 0 <= model < len(models) else None,
                          pos=pos, rot=rot, scale=scale))
    return models, parts


def objacts(b, parts=None):
    """Interactive-object entries: [(name, part index, action id)]. The names are the
    developers' Japanese labels; DOOR and LIFT_LEVER below pick out the two kinds used here."""
    out = []
    for o in params(b)['EVENT_PARAM_ST']:
        name_off, eid, etype, idx = struct.unpack_from('<qiii', b, o)
        if etype != 7: continue
        type_off, = struct.unpack_from('<q', b, o + 0x20)
        ent, pi, act, st = struct.unpack_from('<iiii', b, o + type_off)
        out.append((wstr(b, o + name_off), pi, act))
    return out


DOOR = '\u6249'                                          # "door"; also part of "one-way door", "double door"
LIFT_LEVER = ('\u30a8\u30ec\u30d9\u30fc\u30bf\u30ec\u30d0\u30fc', '\u30a8\u30ec\u30d9\u30fc\u30bf\u30fc\u30ec\u30d0\u30fc')   # "elevator lever", two spellings
UPPER, LOWER = '\u4e0a', '\u4e0b'                        # "upper", "lower"


def door_parts(b):
    """Indices of parts that are doors. Their collision is the closed door, which would
    shut every doorway in the walking surface; routes ignore locks, so doors count as open."""
    return {pi for name, pi, act in objacts(b) if DOOR in name and pi >= 0}


def matrix(part):
    """3x3 rotation*scale and translation for a part. Angles are degrees; the game applies
    the turn about the vertical axis last."""
    rx, ry, rz = np.radians(part['rot'])
    cx, sx, cy, sy, cz, sz = np.cos(rx), np.sin(rx), np.cos(ry), np.sin(ry), np.cos(rz), np.sin(rz)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    import os
    order = os.environ.get('MSB_ROT', 'YZX')
    M = {'X': Rx, 'Y': Ry, 'Z': Rz}
    R = M[order[0]] @ M[order[1]] @ M[order[2]]
    return R @ np.diag(part['scale']), np.array(part['pos'], np.float64)


def part_entity_ids(b):
    """Entity id of every part, in part order (0 where a part has none)."""
    out = []
    for o in params(b)['PARTS_PARAM_ST']:
        ent_off, = struct.unpack_from('<q', b, o + 0x60)
        out.append(struct.unpack_from('<I', b, o + ent_off)[0] if ent_off else 0)
    return out


def entities(b):
    """Entity id -> (kind, name, position) for every part and region that has one. Event
    scripts refer to objects and spawn points by these ids."""
    p = params(b)
    out = {}
    for o in p['PARTS_PARAM_ST']:
        name_off, inst, ptype = struct.unpack_from('<qiI', b, o)
        ent_off, = struct.unpack_from('<q', b, o + 0x60)
        if not ent_off: continue
        eid, = struct.unpack_from('<I', b, o + ent_off)
        if eid: out[eid] = (PART_TYPES.get(ptype, ptype), wstr(b, o + name_off), struct.unpack_from('<3f', b, o + 0x20))
    for o in p.get('POINT_PARAM_ST', []):
        name_off, = struct.unpack_from('<q', b, o)
        ent_off, = struct.unpack_from('<q', b, o + 0x50)
        if not ent_off: continue
        eid, = struct.unpack_from('<I', b, o + ent_off + 4)
        if eid: out[eid] = ('Region', wstr(b, o + name_off), struct.unpack_from('<3f', b, o + 0x14))
    return out
