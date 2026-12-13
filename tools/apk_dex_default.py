#!/usr/bin/env python3
"""Change the default value of a string preference inside the code (classes.dex) of an APK.

Usage: apk_dex_default.py <input apk> <output apk, unsigned> <key> <old value> <new value>

It looks in the dex for the pair of instructions

    const-string vA, "<key>"
    const-string vB, "<old value>"

which is what  StringPref("<key>", "<old value>")  compiles to, and changes the string index of
the second one so that it loads "<new value>". That is 2 bytes; it then recomputes the Adler-32
checksum in the dex header, which is the only thing Android checks in the file.

Conditions (if they are not met, nothing is written):
  - the APK has a single classes.dex;
  - "<new value>" already exists in the dex string table (no strings are added);
  - the pair appears exactly once.

The output APK does not carry the META-INF signature files: it has to be aligned (zipalign) and
signed (apksigner) afterwards; tools/build_lawnchair.sh does that.
"""
import struct
import sys
import zipfile
import zlib

CONST_STRING = 0x1A
SIGNATURE_FILES = (".SF", ".RSA", ".DSA", ".EC")


def strings_of(d):
    n, off = struct.unpack_from("<II", d, 0x38)
    out = {}
    for i in range(n):
        p = struct.unpack_from("<I", d, off + 4 * i)[0]
        while d[p] & 0x80:                      # length in UTF-16 (uleb128): not needed
            p += 1
        p += 1
        out[bytes(d[p:d.index(b"\0", p)])] = i
    return out


def patch_dex(d, key, old, new):
    if d[:4] != b"dex\n" or struct.unpack_from("<I", d, 0x20)[0] != len(d):
        sys.exit("classes.dex: unexpected header")
    if struct.unpack_from("<I", d, 8)[0] != zlib.adler32(bytes(d[12:])) & 0xFFFFFFFF:
        sys.exit("classes.dex: the original Adler-32 checksum does not match")
    idx = strings_of(d)
    for s in (key, old, new):
        if s.encode() not in idx:
            sys.exit(f"classes.dex: string {s!r} does not exist")
    k, o, n = (idx[s.encode()] for s in (key, old, new))
    if max(k, o, n) > 0xFFFF:
        sys.exit("classes.dex: 32-bit string indices (const-string/jumbo); not supported")
    hits = [p for p in range(0, len(d) - 8, 2)
            if d[p] == CONST_STRING and struct.unpack_from("<H", d, p + 2)[0] == k
            and d[p + 4] == CONST_STRING and struct.unpack_from("<H", d, p + 6)[0] == o]
    if len(hits) != 1:
        sys.exit(f"classes.dex: the pair ({key!r}, {old!r}) appears {len(hits)} times; expected 1")
    struct.pack_into("<H", d, hits[0] + 6, n)
    struct.pack_into("<I", d, 8, zlib.adler32(bytes(d[12:])) & 0xFFFFFFFF)
    return hits[0]


def main():
    if len(sys.argv) != 6:
        sys.exit(__doc__)
    src, dst, key, old, new = sys.argv[1:]
    z = zipfile.ZipFile(src)
    infos = z.infolist()
    if [i.filename for i in infos if i.filename.startswith("classes") and i.filename.endswith(".dex")] != ["classes.dex"]:
        sys.exit("expected a single classes.dex")
    where = None
    with zipfile.ZipFile(dst, "w") as out:
        for info in infos:
            name = info.filename
            if name.startswith("META-INF/") and (name.endswith(SIGNATURE_FILES) or name == "META-INF/MANIFEST.MF"):
                continue
            data = z.read(name)
            if name == "classes.dex":
                data = bytearray(data)
                where = patch_dex(data, key, old, new)
                data = bytes(data)
            new_info = zipfile.ZipInfo(name, info.date_time)
            new_info.compress_type = info.compress_type
            new_info.external_attr = info.external_attr
            out.writestr(new_info, data)
    print(f"{dst}: {key} default {old!r} -> {new!r} (instruction at 0x{where:x} in classes.dex)")


if __name__ == "__main__":
    main()
