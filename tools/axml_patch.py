#!/usr/bin/env python3
"""Change attribute values in an Android binary XML (an already compiled layout).

Usage: axml_patch.py <input.xml> <output.xml> <rule> [<rule> ...]

  rule  = <attribute>[@<key>]:<type>:<data>=<type>:<data>:<times>
  type  = ref    resource reference        (@...)   data = id in hexadecimal
          attr   theme attribute           (?...)   data = id in hexadecimal
          color  literal color             (#...)   data = aarrggbb
          int    integer                            data = value in hexadecimal

  With @<key> the rule only applies inside the element whose android:key is <key> (preference
  screens):  defaultValue@pref_theme:int:0=int:1:1

Example: background:ref:0106000b=attr:01010031:1
  the single android:background="@android:color/white" becomes "?android:attr/colorBackground".

Only the 5 bytes (type and data) of each matching attribute are touched; the rest of the file, with
its resource identifiers from the original app, stays byte for byte the same. This lets an overlay
(RRO) carry a layout of the app with a fixed color corrected without having to recompile it.
It fails if a rule does not match exactly the stated number of times.
"""
import struct
import sys

TYPES = {"ref": (0x01,), "attr": (0x02,), "color": (0x1C, 0x1D, 0x1E, 0x1F), "int": (0x10,)}
TYPE_STRING = 0x03
START_ELEMENT = 0x0102


def read_strings(d, p):
    ptyp, phsize, psize, nstr, nstyle, flags, sstart, ystart = struct.unpack_from("<HHIIIIII", d, p)
    if ptyp != 0x0001:
        sys.exit("the string table is missing")
    utf8 = bool(flags & 0x100)
    out = []
    for o in struct.unpack_from(f"<{nstr}I", d, p + phsize):
        q = p + sstart + o
        if utf8:
            for _ in range(2):
                n = d[q]; q += 1
                if n & 0x80:
                    n = (n & 0x7F) << 8 | d[q]; q += 1
            out.append(d[q:q + n].decode("utf-8", "replace"))
        else:
            n = struct.unpack_from("<H", d, q)[0]; q += 2
            if n & 0x8000:
                n = (n & 0x7FFF) << 16 | struct.unpack_from("<H", d, q)[0]; q += 2
            out.append(d[q:q + 2 * n].decode("utf-16-le", "replace"))
    return out, p + psize


def parse_rule(text):
    left, right = text.split("=")
    name, ot, od = left.split(":")
    name, _, key = name.partition("@")
    nt, nd, times = right.split(":")
    return {"name": name, "key": key or None, "old": (TYPES[ot], int(od, 16)), "new": (TYPES[nt][0], int(nd, 16)),
            "times": int(times), "hits": 0, "text": text}


def main():
    if len(sys.argv) < 4:
        sys.exit(__doc__)
    src, dst = sys.argv[1:3]
    rules = [parse_rule(r) for r in sys.argv[3:]]
    d = bytearray(open(src, "rb").read())
    typ, hsize, total = struct.unpack_from("<HHI", d, 0)
    if typ != 0x0003 or total != len(d):
        sys.exit(f"{src}: not an Android binary XML")
    strings, p = read_strings(d, hsize)
    while p < len(d):
        ctyp, chsize, csize = struct.unpack_from("<HHI", d, p)
        if csize < 8 or p + csize > len(d):
            sys.exit(f"{src}: corrupt chunk at {p}")
        if ctyp == START_ELEMENT:
            ext = p + chsize
            astart, asize, acount = struct.unpack_from("<HHH", d, ext + 8)
            attrs = [ext + astart + i * asize for i in range(acount)]
            key = None                                  # value of this element's android:key, if it has one
            for a in attrs:
                name_idx, raw, vsize, _res0, vtype, vdata = struct.unpack_from("<IIHBBI", d, a + 4)
                if strings[name_idx] == "key" and vtype == TYPE_STRING:
                    key = strings[vdata]
            for a in attrs:
                name_idx, raw, vsize, _res0, vtype, vdata = struct.unpack_from("<IIHBBI", d, a + 4)
                for r in rules:
                    if r["key"] is not None and r["key"] != key:
                        continue
                    if strings[name_idx] == r["name"] and vtype in r["old"][0] and vdata == r["old"][1]:
                        if raw != 0xFFFFFFFF or vsize != 8:
                            sys.exit(f"{src}: attribute {r['name']} has a text value; left untouched")
                        struct.pack_into("<BI", d, a + 15, r["new"][0], r["new"][1])
                        r["hits"] += 1
                        break
        p += csize
    bad = [r for r in rules if r["hits"] != r["times"]]
    if bad:
        sys.exit(f"{src}: " + "; ".join(f"rule {r['text']} matches {r['hits']} times" for r in bad))
    open(dst, "wb").write(d)
    print(f"{dst}: " + ", ".join(f"{r['name']} x{r['hits']}" for r in rules))


if __name__ == "__main__":
    main()
