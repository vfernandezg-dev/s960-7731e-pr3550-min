#!/usr/bin/env python3
"""Convert an Android sparse image to a raw image (pure Python simg2img)."""
import struct
import sys

MAGIC = 0xED26FF3A
RAW, FILL, DONT_CARE, CRC32 = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4


def main():
    src, dst = sys.argv[1], sys.argv[2]
    with open(src, "rb") as f, open(dst, "wb") as out:
        hdr = f.read(28)
        magic, major, minor, fhsz, chsz, blk, total_blks, total_chunks, _ = struct.unpack("<IHHHHIIII", hdr)
        if magic != MAGIC:
            sys.exit(f"{src}: not a sparse image")
        f.seek(fhsz)
        written = 0
        for _ in range(total_chunks):
            ch = f.read(chsz)
            ctype, _, nblk, total_sz = struct.unpack("<HHII", ch[:12])
            data_sz = total_sz - chsz
            if ctype == RAW:
                left = data_sz
                while left:
                    buf = f.read(min(left, 8 << 20))
                    if not buf:
                        sys.exit("unexpected EOF")
                    out.write(buf)
                    left -= len(buf)
            elif ctype == FILL:
                fill = f.read(4)
                if fill == b"\x00\x00\x00\x00":
                    out.seek(nblk * blk, 1)
                else:
                    block = fill * (blk // 4)
                    for _ in range(nblk):
                        out.write(block)
            elif ctype == DONT_CARE:
                f.seek(data_sz, 1)
                out.seek(nblk * blk, 1)
            elif ctype == CRC32:
                f.seek(data_sz, 1)
                continue
            else:
                sys.exit(f"unknown chunk type {ctype:#x}")
            written += nblk
        out.truncate(total_blks * blk)
        print(f"{dst}: {total_blks * blk} bytes ({written}/{total_blks} blocks, {total_chunks} chunks)")


if __name__ == "__main__":
    main()
