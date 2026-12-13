#!/usr/bin/env python3
"""Sparse image that only writes what changes between two full sparse images.

Usage:  simg_delta.py <base.img> <target.img> <output.img>

<base.img> is the full image that is on the partition NOW (verified by read-back with
verify_dump.py) and <target.img> is the one that should end up there. The output writes only
the blocks that <target> writes and that are not known to be already identical on the tablet:

  target RAW  and base RAW with the same data     -> not written
  target RAW  and base RAW with different data    -> written
  target RAW  and base with no data (DONT_CARE)   -> written (what is there is unknown)
  target DONT_CARE                                -> not written (free block)

The tablet's bootloader skips the DONT_CARE ranges without erasing or writing anything (verified
in its code), so the rest of the partition stays as it was. The first block and the last one
are always written so that the image has the same shape as a full one.
Small gaps between changes are filled in so as not to generate thousands of ranges.
"""
import os
import struct
import sys

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC32 = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
GAP = 16          # gaps of up to 16 identical blocks are written to join ranges
MAX_RAW = 16384   # blocks per RAW range, as in the full images


def load_map(path):
    """Returns (blk, total_blks, map) with map[i] = offset in the file of block i, or -1."""
    f = open(path, "rb")
    magic, _, _, fhsz, chsz, blk, total, chunks, _ = struct.unpack("<IHHHHIIII", f.read(28))
    if magic != MAGIC or blk != 4096:
        sys.exit(f"{path}: not a sparse image with 4096-byte blocks")
    m = [-1] * total
    pos, off = 0, fhsz
    for _ in range(chunks):
        f.seek(off)
        ctype, _, nblk, total_sz = struct.unpack("<HHII", f.read(12))
        if ctype == RAW:
            base = off + chsz
            for i in range(nblk):
                m[pos + i] = base + i * blk
            pos += nblk
        elif ctype == DONT_CARE:
            pos += nblk
        elif ctype == FILL:
            sys.exit(f"{path}: FILL range not supported")
        elif ctype != CRC32:
            sys.exit(f"{path}: unknown chunk type 0x{ctype:04x}")
        off += total_sz
    if pos != total:
        sys.exit(f"{path}: the ranges add up to {pos} blocks and the header says {total}")
    return f, blk, total, m


def main():
    if len(sys.argv) != 4:
        sys.exit(__doc__)
    fa, blk, ta, ma = load_map(sys.argv[1])
    fb, _, tb, mb = load_map(sys.argv[2])
    if ta != tb:
        sys.exit(f"the images describe different partitions ({ta} and {tb} blocks)")

    def rd(f, off):
        f.seek(off)
        return f.read(blk)

    need = bytearray(tb)
    changed = 0
    for i in range(tb):
        if mb[i] < 0:
            continue
        if ma[i] < 0 or rd(fa, ma[i]) != rd(fb, mb[i]):
            need[i] = 1
            changed += 1
    first = next(i for i in range(tb) if mb[i] >= 0)
    last = next(i for i in range(tb - 1, -1, -1) if mb[i] >= 0)
    if first != 0 or last != tb - 1:
        sys.exit("the target image does not write the first or the last block; no delta is generated")
    need[0] = need[tb - 1] = 1
    # fill in short gaps whose blocks the target also writes
    prev = None
    for i in range(tb):
        if not need[i]:
            continue
        if prev is not None and 1 < i - prev <= GAP + 1 and all(mb[j] >= 0 for j in range(prev + 1, i)):
            for j in range(prev + 1, i):
                need[j] = 1
        prev = i

    runs, i = [], 0
    while i < tb:
        j = i
        while j < tb and need[j] == need[i] and (not need[i] or j - i < MAX_RAW):
            j += 1
        runs.append((bool(need[i]), i, j - i))
        i = j
    out = sys.argv[3]
    written = 0
    with open(out, "wb") as fo:
        fo.write(struct.pack("<IHHHHIIII", MAGIC, 1, 0, 28, 12, blk, tb, len(runs), 0))
        for is_raw, start, n in runs:
            if is_raw:
                fo.write(struct.pack("<HHII", RAW, 0, n, 12 + n * blk))
                for k in range(start, start + n):
                    fo.write(rd(fb, mb[k]))
                written += n
            else:
                fo.write(struct.pack("<HHII", DONT_CARE, 0, n, 12))

    # verification: base + delta must give the target in every block that the target writes
    fd, _, td, md = load_map(out)
    bad = 0
    for i in range(tb):
        if mb[i] < 0:
            continue
        got = rd(fd, md[i]) if md[i] >= 0 else (rd(fa, ma[i]) if ma[i] >= 0 else None)
        if got != rd(fb, mb[i]):
            bad += 1
    if td != tb or bad:
        os.unlink(out)
        sys.exit(f"verification failed: {bad} blocks do not match; the delta image is not kept")
    print(f"{os.path.basename(out)}: {changed} blocks differ, {written} blocks written "
          f"({written * blk / 1048576:.1f} MiB) in {sum(1 for r in runs if r[0])} ranges; "
          f"{os.path.getsize(out)} bytes; base + delta = target, verified")


if __name__ == "__main__":
    main()
