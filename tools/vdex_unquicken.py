#!/usr/bin/env python3
"""Extract the DEX from an Android 8.1 .vdex (vdex 010) and undo ART's "quickening".

Usage: vdex_unquicken.py <input.vdex> <output.dex>

In the vdex the bytecode carries "-quick" instructions (field access by offset,
calls by vtable index) that decompilers do not understand. The vdex itself stores,
for each method, the original indices of the changed instructions, in order; they are used
to restore them (each method is checked to consume exactly its indices). Only one DEX per vdex is supported (the case for the apps in this firmware).
"""
import struct
import sys

QUICK = {0xE3: 0x52, 0xE4: 0x53, 0xE5: 0x54, 0xE6: 0x59, 0xE7: 0x5A, 0xE8: 0x5B, 0xE9: 0x6E, 0xEA: 0x74,
         0xEB: 0x5C, 0xEC: 0x5D, 0xED: 0x5E, 0xEE: 0x5F, 0xEF: 0x55, 0xF0: 0x56, 0xF1: 0x57, 0xF2: 0x58}


# Length in 16-bit units of each Dalvik instruction (those not listed are 1 unit long).
LEN = {0x02: 2, 0x03: 3, 0x05: 2, 0x06: 3, 0x08: 2, 0x09: 3, 0x13: 2, 0x14: 3, 0x15: 2, 0x16: 2, 0x17: 3, 0x18: 5, 0x19: 2,
       0x1A: 2, 0x1B: 3, 0x1C: 2, 0x1F: 2, 0x20: 2, 0x22: 2, 0x23: 2, 0x24: 3, 0x25: 3, 0x26: 3, 0x29: 2, 0x2A: 3, 0x2B: 3,
       0x2C: 3, 0xE9: 3, 0xEA: 3, 0xFA: 4, 0xFB: 4, 0xFC: 3, 0xFD: 3}
for _op in list(range(0x2D, 0x3E)) + list(range(0x44, 0x6E)) + list(range(0x90, 0xB0)) + list(range(0xD0, 0xE9)) + list(range(0xEB, 0xF3)):
    LEN[_op] = 2
for _op in list(range(0x6E, 0x73)) + list(range(0x74, 0x79)):
    LEN[_op] = 3


def insn_len(u, i):
    """Length of the instruction at u[i], including switch and data tables."""
    op, hi = u[i] & 0xFF, u[i] >> 8
    if op == 0 and hi == 1:
        return u[i + 1] * 2 + 4
    if op == 0 and hi == 2:
        return u[i + 1] * 4 + 2
    if op == 0 and hi == 3:
        return ((u[i + 2] | u[i + 3] << 16) * u[i + 1] + 1) // 2 + 4
    return LEN.get(op, 1)


def main():
    data = open(sys.argv[1], "rb").read()
    if data[:8] != b"vdex010\x00":
        sys.exit(f"unsupported format: {data[:8]!r} (only vdex 010)")
    ndex, dex_size, deps_size, quick_size = struct.unpack_from("<4I", data, 8)
    if ndex != 1:
        sys.exit(f"{ndex} DEX files in the vdex; only one is supported")
    dex_off = 24 + 4 * ndex
    dex = bytearray(data[dex_off:dex_off + dex_size])
    if dex[:4] != b"dex\n" or struct.unpack_from("<I", dex, 32)[0] != dex_size:
        sys.exit("no DEX where one was expected")
    q = data[dex_off + dex_size + deps_size:dex_off + dex_size + deps_size + quick_size]
    if len(q) != quick_size:
        sys.exit("truncated quickening section")
    fixed = methods = 0
    if quick_size:
        table_end = quick_size - 4 * ndex
        table = struct.unpack_from("<I", q, table_end)[0]
        for t in range(table, table_end, 8):
            code_off, info_off = struct.unpack_from("<2I", q, t)
            size = struct.unpack_from("<I", q, info_off)[0]
            idx = list(struct.unpack_from(f"<{size // 2}H", q, info_off + 4))   # one 16-bit index per changed instruction
            n = struct.unpack_from("<I", dex, code_off + 12)[0]
            base = code_off + 16                       # code_item: 16-byte header, then the instructions
            u = list(struct.unpack_from(f"<{n}H", dex, base))
            i = k = 0
            while i < n:
                op = u[i] & 0xFF
                step = insn_len(u, i)
                if op in QUICK:                        # field or method: the original index goes in the second unit
                    u[i] = (u[i] & 0xFF00) | QUICK[op]
                    u[i + 1] = idx[k]
                    k += 1
                    fixed += 1
                elif op == 0x00 and idx:               # ART annotates every NOP: 0xffff if it was a real NOP,
                    ref = idx[k]                       # or (register, type) if it was a removed check-cast
                    k += 1
                    if ref != 0xFFFF:
                        u[i] = 0x1F | (ref << 8)
                        u[i + 1] = idx[k]
                        k += 1
                        step = 2
                        fixed += 1
                elif op == 0x73:                       # return-void-no-barrier
                    u[i] = (u[i] & 0xFF00) | 0x0E
                i += step
            if i != n or k != len(idx):
                sys.exit(f"out of sync at code_item 0x{code_off:x}: {i}/{n} units, {k}/{len(idx)} indices")
            struct.pack_into(f"<{n}H", dex, base, *u)
            methods += 1
    open(sys.argv[2], "wb").write(dex)
    print(f"{sys.argv[2]}: {dex_size} bytes, {fixed} instructions restored in {methods} methods")


if __name__ == "__main__":
    main()
