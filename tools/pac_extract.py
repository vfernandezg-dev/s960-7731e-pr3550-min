#!/usr/bin/env python3
"""Extractor for Spreadtrum/Unisoc .pac firmware (BP_R1.0.0 / BP_R2.0.1)."""
import os
import struct
import sys

HDR_SIZE = 2124
ENTRY_SIZE = 2580


def wstr(b):
    s = b.decode("utf-16-le", errors="replace")
    return s.split("\x00", 1)[0]


def parse_header(f):
    h = f.read(HDR_SIZE)
    o = 0
    version = wstr(h[o:o + 48]); o += 48
    size_lo, = struct.unpack_from("<I", h, o); o += 4
    prd_name = wstr(h[o:o + 512]); o += 512
    prd_ver = wstr(h[o:o + 512]); o += 512
    count, file_off, mode, flash, nand_strat, nv_backup, nand_page = struct.unpack_from("<iIIIIII", h, o)
    o += 28
    alias = wstr(h[o:o + 200]); o += 200
    oma_flag, is_oma, is_preload = struct.unpack_from("<III", h, o); o += 12
    o += 800
    magic, crc1, crc2 = struct.unpack_from("<IHH", h, o)
    return dict(version=version, size=size_lo, product=prd_name, product_version=prd_ver,
                count=count, file_offset=file_off, mode=mode, flash_type=flash,
                nand_strategy=nand_strat, nv_backup=nv_backup, nand_page_type=nand_page,
                alias=alias, magic=magic, crc1=crc1, crc2=crc2)


def parse_entry(e):
    o = 0
    esize, = struct.unpack_from("<I", e, o); o += 4
    fid = wstr(e[o:o + 512]); o += 512
    fname = wstr(e[o:o + 512]); o += 512
    fver = wstr(e[o:o + 504]); o += 504
    hi_size, hi_off, lo_size, flag, check, lo_off, omit, addr_num = struct.unpack_from("<IIIiiIII", e, o)
    o += 32
    addrs = struct.unpack_from("<5I", e, o)
    return dict(entry_size=esize, id=fid, name=fname, version=fver,
                size=(hi_size << 32) | lo_size, offset=(hi_off << 32) | lo_off,
                flag=flag, check=check, can_omit=omit, addrs=addrs[:addr_num])


def main():
    pac, outdir = sys.argv[1], sys.argv[2]
    list_only = len(sys.argv) > 3 and sys.argv[3] == "--list"
    total = os.path.getsize(pac)
    with open(pac, "rb") as f:
        hdr = parse_header(f)
        for k, v in hdr.items():
            print(f"{k:16}: {v if not isinstance(v, int) else (hex(v) if k in ('magic','crc1','crc2') else v)}")
        print(f"{'real file size':16}: {total}")
        f.seek(hdr["file_offset"])
        entries = [parse_entry(f.read(ENTRY_SIZE)) for _ in range(hdr["count"])]
        print()
        print(f"{'#':>2} {'ID':<18} {'FILE':<44} {'SIZE':>11} {'OFFSET':>11} FLG ADDRS")
        for i, e in enumerate(entries):
            addrs = ",".join(hex(a) for a in e["addrs"])
            print(f"{i:>2} {e['id']:<18} {e['name']:<44} {e['size']:>11} {e['offset']:>11} {e['flag']:>3} {addrs}")
        if list_only:
            return
        os.makedirs(outdir, exist_ok=True)
        print()
        for e in entries:
            if not e["name"] or e["size"] == 0:
                continue
            # only use the basename: names inside the archive are untrusted
            name = os.path.basename(e["name"].replace("\\", "/"))
            if not name or name in (".", ".."):
                continue
            if e["offset"] + e["size"] > total:
                print(f"!! {name}: out of bounds, skipped")
                continue
            dst = os.path.join(outdir, name)
            f.seek(e["offset"])
            left = e["size"]
            with open(dst, "wb") as out:
                while left:
                    chunk = f.read(min(left, 8 << 20))
                    if not chunk:
                        break
                    out.write(chunk)
                    left -= len(chunk)
            print(f"ok {name} ({e['size']} bytes)")


if __name__ == "__main__":
    main()
