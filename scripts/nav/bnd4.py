import struct
def read_bnd4(b):
    assert b[:4] == b'BND4'
    count, = struct.unpack_from('<i', b, 0x0C)
    hsize, = struct.unpack_from('<q', b, 0x20)
    out = []
    for i in range(count):
        o = 0x40 + i * hsize
        csz, usz, off, fid, noff = struct.unpack_from('<qqIiI', b, o + 8)
        e = b.index(b'\0\0\0', noff)
        e += (e - noff) % 2
        name = b[noff:e].decode('utf-16le', 'replace').rstrip('\0')
        out.append((fid, name, b[off:off + csz]))
    return out
