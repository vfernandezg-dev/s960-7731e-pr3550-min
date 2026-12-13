#!/usr/bin/env python3
"""Compares a partition read back from the tablet with the sparse image that was flashed.

Usage:  verify_dump.py <sparse_image> <partition_dump>

Only the blocks that the sparse image writes (RAW and FILL) are compared. The DONT_CARE ranges
are not written when flashing, so they keep whatever was there before and are not verified.
Exits with 0 if everything written matches.
"""
import struct
import sys

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC32 = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
STEP = 4 << 20


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    bad, checked, skipped, first_bad = 0, 0, 0, None
    with open(sys.argv[1], "rb") as s, open(sys.argv[2], "rb") as d:
        hdr = s.read(28)
        magic, _, _, fhsz, chsz, blk, total_blks, chunks, _ = struct.unpack("<IHHHHIIII", hdr)
        if magic != MAGIC:
            sys.exit("not a sparse image")
        s.seek(fhsz)
        d.seek(0, 2)
        dump_size = d.tell()
        if dump_size < total_blks * blk:
            sys.exit(f"the dump is {dump_size} bytes and the image describes {total_blks * blk}")
        pos = 0
        for _ in range(chunks):
            ch = s.read(chsz)
            ctype, _, nblk, total_sz = struct.unpack("<HHII", ch[:12])
            size = nblk * blk
            if ctype == RAW:
                d.seek(pos)
                left = size
                while left:
                    n = min(left, STEP)
                    a, b = s.read(n), d.read(n)
                    if a != b:
                        for i in range(0, n, blk):
                            if a[i:i + blk] != b[i:i + blk]:
                                bad += 1
                                if first_bad is None:
                                    first_bad = (pos + size - left + i) // blk
                    left -= n
                checked += nblk
            elif ctype == FILL:
                pat = s.read(4) * (blk // 4)
                d.seek(pos)
                for i in range(nblk):
                    if d.read(blk) != pat:
                        bad += 1
                        if first_bad is None:
                            first_bad = pos // blk + i
                checked += nblk
            elif ctype == DONT_CARE:
                skipped += nblk
            elif ctype == CRC32:
                s.read(4)
                continue
            else:
                sys.exit(f"unknown chunk type 0x{ctype:04x}")
            pos += size
    print(f"blocks verified: {checked}, not written (not verified): {skipped}, different: {bad}")
    if bad:
        print(f"first different block: {first_bad}")
        sys.exit(1)
    print("the partition contains exactly what was flashed")


if __name__ == "__main__":
    main()
