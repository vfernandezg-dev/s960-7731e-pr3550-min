#!/usr/bin/env python3
"""Change a string (for example the class name of a tag) in an Android binary XML.

Usage: axml_retag.py <input.xml> <output.xml> <old string> <new string>

Only the string table of the compiled XML is rewritten; the rest (attributes and resource
identifiers) stays byte for byte as it was. Used to reuse, in an overlay (RRO), an already
compiled layout of the original app while changing the class of a view.
"""
import struct
import sys

UTF8 = 1 << 8


def main():
    src, dst, old, new = sys.argv[1:5]
    d = open(src, "rb").read()
    typ, hsize, total = struct.unpack_from("<HHI", d, 0)
    if typ != 0x0003 or total != len(d):
        sys.exit("not an Android binary XML")
    p = hsize
    ptyp, phsize, psize, nstr, nstyle, flags, sstart, ystart = struct.unpack_from("<HHIIIIII", d, p)
    if ptyp != 0x0001 or nstyle != 0:
        sys.exit("unexpected string table (or one with styles)")
    utf8 = bool(flags & UTF8)
    offs = struct.unpack_from(f"<{nstr}I", d, p + phsize)
    strings = []
    for o in offs:
        q = p + sstart + o
        if utf8:
            for _ in range(2):                         # length in characters and length in bytes
                n = d[q]; q += 1
                if n & 0x80:
                    n = (n & 0x7F) << 8 | d[q]; q += 1
            strings.append(d[q:q + n].decode("utf-8"))
        else:
            n = struct.unpack_from("<H", d, q)[0]; q += 2
            if n & 0x8000:
                n = (n & 0x7FFF) << 16 | struct.unpack_from("<H", d, q)[0]; q += 2
            strings.append(d[q:q + 2 * n].decode("utf-16-le"))
    hits = [i for i, s in enumerate(strings) if s == old]
    if len(hits) != 1:
        sys.exit(f"string {old!r} appears {len(hits)} times; expected 1")
    strings[hits[0]] = new

    def enc_len8(n):
        return bytes([n]) if n < 0x80 else bytes([0x80 | n >> 8, n & 0xFF])

    blob, new_offs = b"", []
    for s in strings:
        new_offs.append(len(blob))
        if utf8:
            b = s.encode("utf-8")
            blob += enc_len8(len(s)) + enc_len8(len(b)) + b + b"\x00"
        else:
            n = len(s.encode("utf-16-le")) // 2
            blob += (struct.pack("<H", n) if n < 0x8000 else struct.pack("<HH", 0x8000 | n >> 16, n & 0xFFFF))
            blob += s.encode("utf-16-le") + b"\x00\x00"
    blob += b"\x00" * (-len(blob) % 4)
    nsstart = phsize + 4 * nstr
    pool = struct.pack("<HHIIIIII", ptyp, phsize, nsstart + len(blob), nstr, 0, flags, nsstart, 0)
    pool += d[p + 28:p + phsize] + struct.pack(f"<{nstr}I", *new_offs) + blob
    rest = d[p + psize:]
    out = struct.pack("<HHI", typ, hsize, hsize + len(pool) + len(rest)) + d[8:hsize] + pool + rest
    open(dst, "wb").write(out)
    print(f"{dst}: {old} -> {new} (string {hits[0]} of {nstr}, {'UTF-8' if utf8 else 'UTF-16'}); {len(d)} -> {len(out)} bytes")


if __name__ == "__main__":
    main()
