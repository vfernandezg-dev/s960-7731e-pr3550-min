#!/usr/bin/env python3
"""Ranges that a sparse image writes, to read them back from the tablet and compare them.

Usage:  simg_ranges.py list  <image>           prints "<n> <offset> <length>" per range
        simg_ranges.py check <image> <prefix>  compares <prefix>.<n> with the data of range n

Exits with 0 only if all the ranges read back match the image.
"""
import os
import struct
import sys

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC32 = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4


def runs(path):
    """Yields (n, offset_in_partition, length, offset_in_file)."""
    with open(path, "rb") as f:
        magic, _, _, fhsz, chsz, blk, total, chunks, _ = struct.unpack("<IHHHHIIII", f.read(28))
        if magic != MAGIC:
            sys.exit(f"{path}: not a sparse image")
        pos, off, n = 0, fhsz, 0
        for _ in range(chunks):
            f.seek(off)
            ctype, _, nblk, total_sz = struct.unpack("<HHII", f.read(12))
            if ctype == RAW:
                yield n, pos * blk, nblk * blk, off + chsz
                n += 1
                pos += nblk
            elif ctype == DONT_CARE:
                pos += nblk
            elif ctype != CRC32:
                sys.exit(f"{path}: unsupported chunk type 0x{ctype:04x}")
            off += total_sz


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "list":
        for n, pos, size, _ in runs(sys.argv[2]):
            print(n, pos, size)
        return
    if len(sys.argv) != 4 or sys.argv[1] != "check":
        sys.exit(__doc__)
    img, prefix = sys.argv[2], sys.argv[3]
    bad = total = count = 0
    with open(img, "rb") as f:
        for n, pos, size, foff in runs(img):
            part = f"{prefix}.{n}"
            count += 1
            total += size
            if not os.path.exists(part) or os.path.getsize(part) != size:
                print(f"range {n} (offset {pos}): not read back completely")
                bad += 1
                continue
            f.seek(foff)
            with open(part, "rb") as g:
                left, same = size, True
                while left:
                    k = min(left, 4 << 20)
                    if f.read(k) != g.read(k):
                        same = False
                        break
                    left -= k
            if not same:
                print(f"range {n} (offset {pos}, {size} bytes): DIFFERENT")
                bad += 1
    print(f"{os.path.basename(img)}: {count} ranges, {total / 1048576:.1f} MiB read back, {bad} with differences")
    sys.exit(1 if bad else 0)


if __name__ == "__main__":
    main()
