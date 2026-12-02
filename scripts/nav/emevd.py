"""Read an event script file (EMEVD): events, their instructions, and which instruction
arguments are filled in from the arguments the event is started with."""
import struct


def parse(b):
    """[(event id, [(bank, id, argument bytes)], [(instruction index, target byte, source byte, length)])]"""
    assert b[:4] == b'EVD\0'
    ec, eo, ic, io, uc, uo, lc, lo, pc, po, fc, fo, al, ao, sl, so = struct.unpack_from('<16q', b, 0x10)
    events = []
    for k in range(ec):
        eid, n, off, pn, poff = struct.unpack_from('<qqqqq', b, eo + k * 0x30)
        ins = []
        for i in range(n):
            bank, iid, alen, aoff = struct.unpack_from('<iiqi', b, io + off + i * 0x20)
            ins.append((bank, iid, b[ao + aoff: ao + aoff + alen] if aoff >= 0 else b''))
        pars = [struct.unpack_from('<qqqi', b, po + poff + i * 0x20) for i in range(pn)]
        events.append((eid, ins, pars))
    return events


WARP = (2003, 14)       # WarpPlayer(area, block, region, index: 4 bytes; spawn point entity: int)
START = ((2000, 0), (2000, 6))   # start an event with arguments: (slot, event id, arguments...)
