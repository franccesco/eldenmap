"""Extract every navigation mesh file from Elden Ring's Data*.bhd/bdt archives, and from
DLC.bhd/bdt (Shadow of the Erdtree) when that archive is in the same folder.

Usage: bhd.py <GameDir> <ArchiveKeys.cs> <outdir>
ArchiveKeys.cs is the key file from the UXM Selective Unpack source (UXM/ArchiveKeys.cs).
Writes <map>.nvmhktbnd.dcx for every overworld tile (m60) and dungeon map that exists.
"""
import os, re, struct, sys
from cryptography.hazmat.primitives.serialization import load_pem_public_key
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

ARCHIVES = ['Data0', 'Data1', 'Data2', 'Data3']
OPTIONAL = ['DLC']       # read after the others, and only if present


def load_keys(cs_path):
    src = open(cs_path).read()
    block = src[src.index('EldenRingKeys'):]
    block = block[:block.index('};')]
    keys = {}
    for m in re.finditer(r'\["([^"]+)"\]\s*=\s*@"(-----BEGIN RSA PUBLIC KEY-----.*?-----END RSA PUBLIC KEY-----)"', block, re.S):
        keys[m.group(1)] = load_pem_public_key(m.group(2).encode()).public_numbers()
    return keys


def rsa_decrypt(data, nums):
    out = bytearray()
    for i in range(0, len(data), 256):
        c = int.from_bytes(data[i:i + 256], 'big')
        out += pow(c, nums.e, nums.n).to_bytes(256, 'big')[1:]
    return bytes(out)


def path_hash(p):
    h = 0
    for ch in p.lower().replace('\\', '/'):
        h = (h * 0x85 + ord(ch)) & 0xFFFFFFFFFFFFFFFF
    return h


def parse_bhd(b):
    assert b[:4] == b'BHD5', b[:16]
    # header: magic, i8 endian + 3 pad, i32 1, i32 fileSize, i32 bucketCount, i32 bucketsOffset, i32 saltLen, salt
    file_size, bucket_count, buckets_off, salt_len = struct.unpack_from('<iiii', b, 12)
    entries = {}
    for i in range(bucket_count):
        cnt, off = struct.unpack_from('<ii', b, buckets_off + i * 8)
        for j in range(cnt):
            h, padded, unpadded, foff, sha_off, aes_off = struct.unpack_from('<QiiqqQ', b, off + j * 40)
            aes = None
            if aes_off:
                key = b[aes_off:aes_off + 16]
                n, = struct.unpack_from('<i', b, aes_off + 16)
                ranges = [struct.unpack_from('<qq', b, aes_off + 20 + k * 16) for k in range(n)]
                aes = (key, ranges)
            entries[h] = (padded, unpadded, foff, aes)
    return entries


def open_archives(game_dir, keys_cs, cache_dir):
    keys = load_keys(keys_cs)
    arcs = []
    for name in ARCHIVES + [n for n in OPTIONAL if os.path.exists(os.path.join(game_dir, n + '.bhd'))]:
        cache = os.path.join(cache_dir, name + '.bhd.dec')
        if os.path.exists(cache):
            dec = open(cache, 'rb').read()
        else:
            dec = rsa_decrypt(open(os.path.join(game_dir, name + '.bhd'), 'rb').read(), keys[name])
            open(cache, 'wb').write(dec)
        arcs.append((name, parse_bhd(dec), open(os.path.join(game_dir, name + '.bdt'), 'rb')))
    return arcs


def read_file(arcs, vpath):
    h = path_hash(vpath)
    for name, entries, f in arcs:
        e = entries.get(h)
        if not e:
            continue
        padded, unpadded, foff, aes = e
        f.seek(foff)
        data = bytearray(f.read(padded))
        if aes:
            key, ranges = aes
            for s, t in ranges:
                if s < 0 or t <= s:
                    continue
                d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
                data[s:t] = d.update(bytes(data[s:t])) + d.finalize()
        return bytes(data[:unpadded] if unpadded > 0 else data)
    return None


def map_names():
    """Every map id that could have a navigation mesh: overworld tiles and dungeon maps."""
    for aa in range(10, 62):
        over = aa in (60, 61)
        for b in range(80 if over else 100):
            for c in range(80 if over else 30):
                for d in range(3 if over else 20):
                    yield f'm{aa:02d}_{b:02d}_{c:02d}_{d:02d}'


if __name__ == '__main__':
    game, keys_cs, out = sys.argv[1:4]
    os.makedirs(out, exist_ok=True)
    arcs = open_archives(game, keys_cs, out)
    known = set()
    for _, entries, _ in arcs: known |= set(entries)
    found = {}
    for n in map_names():
        p = f'/map/{n[:3]}/{n}/{n}.nvmhktbnd.dcx'
        if path_hash(p) not in known or not n.endswith('_00'):
            continue
        open(os.path.join(out, n + '.nvmhktbnd.dcx'), 'wb').write(read_file(arcs, p))
        found[n[:3]] = found.get(n[:3], 0) + 1
    print('navigation meshes extracted', sum(found.values()), found)
