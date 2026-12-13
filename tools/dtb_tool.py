#!/usr/bin/env python3
"""Carve flattened device trees out of a blob (dt.img, kernel) and decompile
each one to .dts text (pure Python replacement for `dtc -I dtb -O dts`)."""
import os
import struct
import sys

FDT_MAGIC = b"\xd0\x0d\xfe\xed"
BEGIN_NODE, END_NODE, PROP, NOP, END = 1, 2, 3, 4, 9


def carve(blob):
    pos = 0
    while True:
        pos = blob.find(FDT_MAGIC, pos)
        if pos < 0:
            return
        total, off_struct, off_strings, off_rsv, version = struct.unpack_from(">5I", blob, pos + 4)
        if 0x48 <= total <= len(blob) - pos and version in (16, 17) and off_struct < total and off_strings < total:
            yield pos, blob[pos:pos + total]
            pos += total
        else:
            pos += 4


def is_strings(v):
    if not v or v[-1] != 0:
        return False
    parts = v[:-1].split(b"\0")
    return all(p and all(32 <= c < 127 for c in p) for p in parts)


def fmt_value(v):
    if not v:
        return None
    if is_strings(v):
        return ", ".join('"%s"' % p.decode("ascii").replace("\\", "\\\\").replace('"', '\\"')
                         for p in v[:-1].split(b"\0"))
    if len(v) % 4 == 0:
        return "<" + " ".join("0x%x" % x for x in struct.unpack(">%dI" % (len(v) // 4), v)) + ">"
    return "[" + " ".join("%02x" % b for b in v) + "]"


def decompile(dtb):
    total, off_struct, off_strings, off_rsv, version, last_comp, boot_cpu, size_strings, size_struct = \
        struct.unpack_from(">9I", dtb, 4)
    strings = dtb[off_strings:off_strings + size_strings] if size_strings else dtb[off_strings:]
    out = ["/dts-v1/;", ""]
    o = off_rsv
    while True:
        addr, size = struct.unpack_from(">QQ", dtb, o)
        o += 16
        if addr == 0 and size == 0:
            break
        out.append("/memreserve/ 0x%x 0x%x;" % (addr, size))
    o, depth = off_struct, 0
    while o + 4 <= len(dtb):
        tok, = struct.unpack_from(">I", dtb, o)
        o += 4
        ind = "\t" * depth
        if tok == BEGIN_NODE:
            end = dtb.index(b"\0", o)
            name = dtb[o:end].decode("ascii", "replace") or "/"
            o = (end + 4) & ~3
            out.append("%s%s {" % (ind, name))
            depth += 1
        elif tok == END_NODE:
            depth -= 1
            out.append("%s};" % ("\t" * depth))
        elif tok == PROP:
            ln, nameoff = struct.unpack_from(">II", dtb, o)
            o += 8
            val = dtb[o:o + ln]
            o = (o + ln + 3) & ~3
            pname = strings[nameoff:strings.index(b"\0", nameoff)].decode("ascii", "replace")
            fv = fmt_value(val)
            out.append("%s%s;" % (ind, pname) if fv is None else "%s%s = %s;" % (ind, pname, fv))
        elif tok == NOP:
            continue
        elif tok == END:
            break
        else:
            out.append("/* unknown token 0x%x at 0x%x */" % (tok, o - 4))
            break
    return "\n".join(out) + "\n"


def model_of(dts):
    for line in dts.splitlines():
        s = line.strip()
        if s.startswith("model = "):
            return s[len("model = "):].rstrip(";")
    return "?"


def main():
    src, outdir, prefix = sys.argv[1], sys.argv[2], sys.argv[3]
    blob = open(src, "rb").read()
    os.makedirs(outdir, exist_ok=True)
    n = 0
    for pos, dtb in carve(blob):
        base = os.path.join(outdir, "%s_%d" % (prefix, n))
        with open(base + ".dtb", "wb") as f:
            f.write(dtb)
        dts = decompile(dtb)
        with open(base + ".dts", "w") as f:
            f.write(dts)
        print("%s: offset %#x, %d bytes, %d dts lines, model=%s" %
              (os.path.basename(base), pos, len(dtb), dts.count("\n"), model_of(dts)))
        n += 1
    if not n:
        print("%s: no device tree found" % src)


if __name__ == "__main__":
    main()
