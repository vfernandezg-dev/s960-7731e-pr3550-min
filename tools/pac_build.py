#!/usr/bin/env python3
"""Rebuilds a Spreadtrum/Unisoc .pac (BP_R1.0.0), replacing some of its images.

Usage: pac_build.py <original_pac> <dir_with_extracted_images> <output.pac> [NAME=path ...]
       NAME is the file name inside the pac (e.g. system.img=out/02/system.img).

Copies the header and the entries of the original and only changes sizes, offsets and the two
CRC16s. With no replacements it produces a file that is byte-for-byte identical to the original.
"""
import os
import struct
import subprocess
import sys

HDR, ENTRY = 2124, 2580
OFF_SIZE_HI, OFF_OFFS_HI, OFF_SIZE_LO, OFF_OFFS_LO = 1532, 1536, 1540, 1552
HERE = os.path.dirname(os.path.abspath(__file__))


def wstr(b):
    return b.decode("utf-16-le", "replace").split("\x00", 1)[0]


def crc16_file(path, offset=0, length=-1):
    exe = os.path.join(HERE, "bin", "crc16")
    if not os.path.exists(exe):
        os.makedirs(os.path.dirname(exe), exist_ok=True)
        subprocess.run(["gcc", "-O2", "-D_FILE_OFFSET_BITS=64", "-o", exe, os.path.join(HERE, "crc16.c")], check=True)
    out = subprocess.run([exe, path, str(offset), str(length)], check=True, capture_output=True, text=True).stdout
    return int(out.strip(), 16)


def crc16_bytes(data):
    crc = 0
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def main():
    src, imgdir, dst = sys.argv[1:4]
    over = dict(a.split("=", 1) for a in sys.argv[4:])
    with open(src, "rb") as f:
        hdr = bytearray(f.read(HDR))
        count, table_off = struct.unpack_from("<iI", hdr, 48 + 4 + 512 + 512)
        f.seek(table_off)
        entries = [bytearray(f.read(ENTRY)) for _ in range(count)]
    used = set()
    with open(dst, "wb") as out:
        out.write(hdr)
        out.write(b"".join(entries))
        pos = table_off + count * ENTRY
        for e in entries:
            name = wstr(e[516:1028])
            hi, _, lo = struct.unpack_from("<III", e, OFF_SIZE_HI)
            if not name or (hi == 0 and lo == 0):
                continue
            base = os.path.basename(name.replace("\\", "/"))
            path = over.get(base, os.path.join(imgdir, base))
            if base in over:
                used.add(base)
            size = os.path.getsize(path)
            struct.pack_into("<I", e, OFF_SIZE_HI, size >> 32)
            struct.pack_into("<I", e, OFF_OFFS_HI, pos >> 32)
            struct.pack_into("<I", e, OFF_SIZE_LO, size & 0xFFFFFFFF)
            struct.pack_into("<I", e, OFF_OFFS_LO, pos & 0xFFFFFFFF)
            with open(path, "rb") as f:
                while True:
                    buf = f.read(1 << 23)
                    if not buf:
                        break
                    out.write(buf)
            pos += size
            print(f"  {base:<44} {size:>11} bytes{'   <- replaced' if base in over else ''}")
        if pos > 0xFFFFFFFF:
            sys.exit("the pac exceeds 4 GiB: not supported")
        out.seek(table_off)
        out.write(b"".join(entries))
        struct.pack_into("<I", hdr, 48, pos)
        out.seek(0)
        out.write(hdr)
    if set(over) - used:
        sys.exit(f"replacements with no entry in the pac: {sorted(set(over) - used)}")
    crc2 = crc16_file(dst, HDR)
    struct.pack_into("<H", hdr, HDR - 2, crc2)
    crc1 = crc16_bytes(bytes(hdr[:HDR - 4]))
    struct.pack_into("<H", hdr, HDR - 4, crc1)
    with open(dst, "r+b") as out:
        out.write(hdr)
    print(f"{dst}: {pos} bytes, crc1={crc1:#06x} crc2={crc2:#06x}")


if __name__ == "__main__":
    main()
