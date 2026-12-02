import struct
def sections(d, o, end, out, prefix=''):
    while o < end:
        w, = struct.unpack_from('>I', d, o); size = w & 0x3fffffff
        tag = d[o+4:o+8].decode()
        if w & 0x40000000: out[tag] = (o + 8, o + size)
        else: sections(d, o + 8, o + size, out)
        o += size
    return out
def packed(d, o):
    b = d[o]
    if b < 0x80: return b, o + 1
    k = b >> 3
    if k < 0x18: return ((b << 8) | d[o+1]) & 0x3fff, o + 2
    if k < 0x1C: return ((b << 16) | (d[o+1] << 8) | d[o+2]) & 0x1fffff, o + 3
    if k == 0x1C: return int.from_bytes(d[o:o+4], 'big') & 0x7ffffff, o + 4
    if k == 0x1D: return int.from_bytes(d[o:o+5], 'big') & 0x7ffffffff, o + 5
    raise ValueError(hex(b))
def parse(d, compendium=None):
    """compendium: bytes of the .compendium file that holds the type names, for files
    (collision) that only carry a reference to it."""
    s = sections(d, 0, len(d), {})
    t, ts = (d, s) if 'TSTR' in s else (compendium, sections(compendium, 0, len(compendium), {}))
    a, b = ts['TSTR']; tstr = t[a:b].split(b'\0')
    a, b = ts['TNA1'] if 'TNA1' in ts else ts['TNAM']
    n, o = packed(t, a)
    types = [None]
    for i in range(1, n):
        ni, o = packed(t, o); nt, o = packed(t, o); tp = []
        for _ in range(nt):
            ti, o = packed(t, o); tv, o = packed(t, o); tp.append((tstr[ti].decode(), tv))
        types.append((tstr[ni].decode(), tp))
    def tname(i):
        nm, tp = types[i]
        if tp: nm += '<' + ','.join(tname(v) if k.startswith('t') else str(v) for k, v in tp) + '>'
        return nm
    a, b = s['ITEM']; items = []
    da = s['DATA'][0]
    for o in range(a, b, 12):
        f, off, cnt = struct.unpack_from('<III', d, o)
        t = f & 0xffffff
        items.append((tname(t) if t else None, f >> 24, da + off, cnt))
    return s, items
if __name__ == '__main__':
    import sys
    d = open(sys.argv[1], 'rb').read()
    s, items = parse(d, open(sys.argv[2], 'rb').read() if len(sys.argv) > 2 else None)
    for i, it in enumerate(items): print(i, it)
