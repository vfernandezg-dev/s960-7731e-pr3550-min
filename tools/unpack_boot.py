#!/usr/bin/env python3
"""Unpack an Android boot/recovery image (header v0-v2 or legacy dt layout)
and extract its ramdisk (gzip/lz4-legacy/xz/lzma + newc cpio)."""
import gzip
import lzma
import os
import stat
import struct
import sys


def align(n, page):
    return (n + page - 1) // page * page


def decompress(buf):
    if buf[:2] == b"\x1f\x8b":
        return "gzip", gzip.decompress(buf)
    if buf[:6] == b"\xfd7zXZ\x00":
        return "xz", lzma.decompress(buf)
    if buf[:3] == b"\x5d\x00\x00":
        return "lzma", lzma.decompress(buf, format=lzma.FORMAT_ALONE)
    if buf[:6] == b"070701":
        return "none", buf
    return None, buf


def extract_cpio(data, outdir):
    """Minimal newc cpio extractor. Device nodes are recorded, not created."""
    root = os.path.realpath(outdir)
    os.makedirs(root, exist_ok=True)
    o, n, special = 0, 0, []
    while o + 110 <= len(data):
        if data[o:o + 6] not in (b"070701", b"070702"):
            break
        f = [int(data[o + 6 + i * 8:o + 14 + i * 8], 16) for i in range(13)]
        mode, fsize, namesize = f[1], f[6], f[11]
        rmaj, rmin = f[9], f[10]
        name = data[o + 110:o + 110 + namesize - 1].decode("utf-8", "replace")
        o = align(o + 110 + namesize, 4)
        body = data[o:o + fsize]
        o = align(o + fsize, 4)
        if name == "TRAILER!!!":
            break
        parts = [p for p in name.split("/") if p not in ("", ".", "..")]
        if not parts:
            continue
        dst = os.path.join(root, *parts)
        parent = os.path.realpath(os.path.dirname(dst))
        if not (parent == root or parent.startswith(root + os.sep)):
            print(f"!! skipped (escapes root): {name}")
            continue
        os.makedirs(parent, exist_ok=True)
        if stat.S_ISDIR(mode):
            os.makedirs(dst, exist_ok=True)
        elif stat.S_ISLNK(mode):
            if os.path.lexists(dst):
                os.unlink(dst)
            os.symlink(body.decode("utf-8", "replace"), dst)
        elif stat.S_ISREG(mode):
            if os.path.islink(dst):
                os.unlink(dst)
            with open(dst, "wb") as out:
                out.write(body)
            os.chmod(dst, (mode & 0o777) | 0o600)
        else:
            special.append(f"{name} mode={mode:o} dev={rmaj}:{rmin}")
        n += 1
    if special:
        with open(os.path.join(root, "..", "ramdisk_special_files.txt"), "w") as s:
            s.write("\n".join(special) + "\n")
    return n


def main():
    img, outdir = sys.argv[1], sys.argv[2]
    os.makedirs(outdir, exist_ok=True)
    data = open(img, "rb").read()
    if data[:8] != b"ANDROID!":
        sys.exit("not an Android boot image")
    (ksz, kaddr, rsz, raddr, ssz, saddr, tags, page, f9, osver) = struct.unpack_from("<10I", data, 8)
    name = data[48:64].split(b"\0")[0].decode("latin1")
    cmdline = data[64:576].split(b"\0")[0].decode("latin1")
    extra = data[608:1632].split(b"\0")[0].decode("latin1")
    hdr_ver, dt_sz = (f9, 0) if f9 <= 4 else (0, f9)
    dtbo_sz = dtb_sz = 0
    if hdr_ver >= 1:
        dtbo_sz, dtbo_off, hdr_size = struct.unpack_from("<IQI", data, 1632)
    if hdr_ver >= 2:
        dtb_sz, dtb_addr = struct.unpack_from("<IQ", data, 1648)

    info = []
    info.append(f"header_version : {hdr_ver}")
    info.append(f"page_size      : {page}")
    info.append(f"kernel         : size={ksz} addr={kaddr:#x}")
    info.append(f"ramdisk        : size={rsz} addr={raddr:#x}")
    info.append(f"second         : size={ssz} addr={saddr:#x}")
    info.append(f"tags_addr      : {tags:#x}")
    if dt_sz:
        info.append(f"dt (legacy)    : size={dt_sz}")
    if dtbo_sz:
        info.append(f"recovery_dtbo  : size={dtbo_sz}")
    if dtb_sz:
        info.append(f"dtb            : size={dtb_sz}")
    if osver:
        v, p = osver >> 11, osver & 0x7FF
        info.append(f"os_version     : {v >> 14}.{(v >> 7) & 0x7f}.{v & 0x7f}  patch {2000 + (p >> 4)}-{p & 0xf:02d}")
    info.append(f"name           : {name}")
    info.append(f"cmdline        : {cmdline} {extra}".rstrip())

    off = page
    parts = [("kernel", ksz), ("ramdisk.packed", rsz), ("second", ssz)]
    if dt_sz:
        parts.append(("dt.img", dt_sz))
    if dtbo_sz:
        parts.append(("recovery_dtbo", dtbo_sz))
    if dtb_sz:
        parts.append(("dtb", dtb_sz))
    blobs = {}
    for pname, sz in parts:
        if sz:
            blobs[pname] = data[off:off + sz]
            with open(os.path.join(outdir, pname), "wb") as out:
                out.write(blobs[pname])
        off += align(sz, page)

    # trailing data (signature / AVB footer)
    tail = data[off:].rstrip(b"\0")
    if tail:
        info.append(f"trailing data  : {len(tail)} bytes at {off:#x} (starts with {tail[:8]!r})")

    # kernel: look for appended device tree blobs
    k = blobs.get("kernel", b"")
    info.append(f"kernel magic   : {k[:16].hex()}")
    pos, idx = 0, 0
    while True:
        pos = k.find(b"\xd0\x0d\xfe\xed", pos)
        if pos < 0:
            break
        tot, = struct.unpack_from(">I", k, pos + 4)
        ver, = struct.unpack_from(">I", k, pos + 20)
        if 0x100 < tot <= len(k) - pos and ver in (16, 17):
            with open(os.path.join(outdir, f"kernel_dtb_{idx}.dtb"), "wb") as out:
                out.write(k[pos:pos + tot])
            info.append(f"appended dtb   : #{idx} at {pos:#x}, {tot} bytes")
            idx += 1
            pos += tot
        else:
            pos += 4

    if "ramdisk.packed" in blobs:
        kind, raw = decompress(blobs["ramdisk.packed"])
        info.append(f"ramdisk format : {kind}")
        if kind:
            with open(os.path.join(outdir, "ramdisk.cpio"), "wb") as out:
                out.write(raw)
            n = extract_cpio(raw, os.path.join(outdir, "ramdisk"))
            info.append(f"ramdisk entries: {n}")
    text = "\n".join(info) + "\n"
    with open(os.path.join(outdir, "bootimg_info.txt"), "w") as out:
        out.write(text)
    print(text)


if __name__ == "__main__":
    main()
