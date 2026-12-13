#!/usr/bin/env python3
"""Raw partition image -> Android sparse image, with the same conventions as the
manufacturer's original (only RAW and DONT_CARE chunks).

Inside the ext4 file system:
    block free according to the block bitmap -> DONT_CARE (its contents are irrelevant)
    block in use                             -> RAW
Outside the file system (hashtree, FEC, vbmeta and AVB footer):
    must be byte-for-byte identical to the original image; its chunking is kept.

Usage: img2simg.py <raw> <original_sparse> <original_raw> <output>
"""
import re
import struct
import subprocess
import sys

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
BLK = 4096
MAX_RAW = 16384            # blocks per RAW chunk (64 MiB), the maximum seen in the original


def fs_geometry(raw):
    out = subprocess.run(["dumpe2fs", raw], capture_output=True, text=True, env={"LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"}).stdout
    head, _, groups = out.partition("\nGroup 0:")
    bs = int(re.search(r"^Block size:\s+(\d+)", head, re.M).group(1))
    count = int(re.search(r"^Block count:\s+(\d+)", head, re.M).group(1))
    if bs != BLK:
        sys.exit(f"block size {bs} not supported")
    free = bytearray(count)
    for m in re.finditer(r"^\s+Free blocks:[ \t]*(.*)$", groups, re.M):
        for part in m.group(1).split(","):
            part = part.strip()
            if not part:
                continue
            a, _, b = part.partition("-")
            a, b = int(a), int(b or a)
            for i in range(a, b + 1):
                free[i] = 1
    return count, free


def original_dontcare(sparse, total_blocks):
    dc = bytearray(total_blocks)
    with open(sparse, "rb") as f:
        magic, _, _, fhsz, chsz, blk, total, chunks, _ = struct.unpack("<IHHHHIIII", f.read(28))
        if magic != MAGIC or blk != BLK or total != total_blocks:
            sys.exit("the original sparse image does not correspond to this partition")
        f.seek(fhsz)
        pos = 0
        for _ in range(chunks):
            t, _, n, tot = struct.unpack("<HHII", f.read(12))
            if t == DONT_CARE:
                for i in range(pos, pos + n):
                    dc[i] = 1
            elif t == FILL:
                sys.exit("the original uses FILL; this convention is not handled")
            f.seek(tot - chsz, 1)
            if t != CRC:
                pos += n
    return dc


def main():
    raw, orig_sparse, orig_raw, dst = sys.argv[1:5]
    with open(raw, "rb") as f:
        f.seek(0, 2)
        size = f.tell()
    if size % BLK:
        sys.exit("the image size is not a multiple of 4096")
    total = size // BLK
    fs_blocks, free = fs_geometry(raw)
    dc_orig = original_dontcare(orig_sparse, total)

    # 1) the final range (outside the file system) must be identical to the original
    with open(raw, "rb") as a, open(orig_raw, "rb") as b:
        a.seek(fs_blocks * BLK)
        b.seek(fs_blocks * BLK)
        while True:
            x, y = a.read(1 << 22), b.read(1 << 22)
            if x != y:
                sys.exit("ERROR: the final range (hashtree/AVB footer) differs from the original")
            if not x:
                break
    tail = (total - fs_blocks) * BLK

    # 2) decide the type of each block
    kind = bytearray(total)       # 1 = RAW, 0 = DONT_CARE
    zero = bytes(BLK)
    with open(raw, "rb") as f:
        for i in range(total):
            if i < fs_blocks:
                kind[i] = 0 if free[i] else 1
            else:
                f.seek(i * BLK)
                kind[i] = 0 if (dc_orig[i] and f.read(BLK) == zero) else 1

    # 3) group into chunks
    chunks, i = [], 0
    while i < total:
        j = i
        lim = total if kind[i] == 0 else min(total, i + MAX_RAW)
        while j < lim and kind[j] == kind[i]:
            j += 1
        chunks.append((RAW if kind[i] else DONT_CARE, i, j - i))
        i = j

    # 4) write
    with open(raw, "rb") as f, open(dst, "wb") as out:
        out.write(struct.pack("<IHHHHIIII", MAGIC, 1, 0, 28, 12, BLK, total, len(chunks), 0))
        for t, start, n in chunks:
            if t == RAW:
                out.write(struct.pack("<HHII", RAW, 0, n, 12 + n * BLK))
                f.seek(start * BLK)
                left = n * BLK
                while left:
                    buf = f.read(min(left, 1 << 23))
                    out.write(buf)
                    left -= len(buf)
            else:
                out.write(struct.pack("<HHII", DONT_CARE, 0, n, 12))

    # 5) verify by reading back the output
    raw_blocks = dc_blocks = 0
    with open(raw, "rb") as f, open(dst, "rb") as s:
        hdr = struct.unpack("<IHHHHIIII", s.read(28))
        pos = 0
        for _ in range(hdr[7]):
            t, _, n, tot = struct.unpack("<HHII", s.read(12))
            if t == RAW:
                f.seek(pos * BLK)
                left = n * BLK
                while left:
                    k = min(left, 1 << 23)
                    if s.read(k) != f.read(k):
                        sys.exit("ERROR: the sparse image does not match the raw image")
                    left -= k
                raw_blocks += n
            else:
                dc_blocks += n
            pos += n
        if pos != total or s.read(1):
            sys.exit("ERROR: wrong block count in the sparse image")
    in_use = sum(1 for i in range(fs_blocks) if not free[i])
    print(f"{dst}: {len(chunks)} chunks, RAW {raw_blocks} blocks ({raw_blocks * BLK >> 20} MiB), "
          f"DONT_CARE {dc_blocks} blocks; fs {fs_blocks} blocks, {in_use} in use; "
          f"final range {tail} bytes identical to the original; verified")


if __name__ == "__main__":
    main()
