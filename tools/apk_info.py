#!/usr/bin/env python3
"""Read the binary AndroidManifest.xml of an APK: package, version, sharedUserId,
whether it is persistent, requested permissions and signing certificate (v1 signature).

Usage: apk_info.py [--perms] <apk> [<apk> ...]     (tab-separated output)
"""
import hashlib
import struct
import subprocess
import sys
import zipfile

RES = {0x0101021B: "versionCode", 0x0101021C: "versionName", 0x01010003: "name",
       0x0101000B: "sharedUserId", 0x0101000D: "persistent", 0x0101020C: "minSdkVersion",
       0x01010270: "targetSdkVersion"}


def parse_axml(data):
    """Return a list of (tag, {attribute: value}) in order of appearance."""
    strings, resmap, tags = [], [], []
    pos = 8
    while pos + 8 <= len(data):
        typ, hsz, size = struct.unpack_from("<HHI", data, pos)
        if size < 8:
            break
        if typ == 0x0001:
            count, _, flags, sstart, _ = struct.unpack_from("<IIIII", data, pos + 8)
            utf8 = bool(flags & 0x100)
            for i in range(count):
                o = pos + sstart + struct.unpack_from("<I", data, pos + hsz + 4 * i)[0]
                if utf8:
                    n = data[o]; o += 2 if n & 0x80 else 1
                    n = data[o]
                    if n & 0x80:
                        n = ((n & 0x7F) << 8) | data[o + 1]; o += 2
                    else:
                        o += 1
                    strings.append(data[o:o + n].decode("utf-8", "replace"))
                else:
                    n, = struct.unpack_from("<H", data, o); o += 2
                    if n & 0x8000:
                        n = ((n & 0x7FFF) << 16) | struct.unpack_from("<H", data, o)[0]; o += 2
                    strings.append(data[o:o + 2 * n].decode("utf-16-le", "replace"))
        elif typ == 0x0180:
            resmap = list(struct.unpack_from(f"<{(size - 8) // 4}I", data, pos + 8))
        elif typ == 0x0102:
            _, name, astart, asize, acount = struct.unpack_from("<IIHHH", data, pos + 16)
            attrs = {}
            for i in range(acount):
                a = pos + 16 + astart + i * asize
                _, aname, raw, _, _, dtype, val = struct.unpack_from("<IIIHBBI", data, a)
                key = strings[aname] if aname < len(strings) else ""
                if aname < len(resmap) and resmap[aname] in RES:
                    key = RES[resmap[aname]]
                if dtype == 0x03 and val < len(strings):
                    v = strings[val]
                elif dtype == 0x12:
                    v = bool(val)
                elif raw != 0xFFFFFFFF and raw < len(strings):
                    v = strings[raw]
                else:
                    v = val
                attrs[key] = v
            tags.append((strings[name] if name < len(strings) else "?", attrs))
        pos += size
    return tags


def cert_sha256(z):
    for n in z.namelist():
        if n.startswith("META-INF/") and n.rsplit(".", 1)[-1] in ("RSA", "DSA", "EC"):
            p = subprocess.run(["openssl", "pkcs7", "-inform", "DER", "-print_certs", "-outform", "PEM"],
                               input=z.read(n), capture_output=True)
            d = subprocess.run(["openssl", "x509", "-outform", "DER"], input=p.stdout, capture_output=True).stdout
            return hashlib.sha256(d).hexdigest().upper() if d else "?"
    return "(not v1-signed)"


def info(path):
    with zipfile.ZipFile(path) as z:
        tags = parse_axml(z.read("AndroidManifest.xml"))
        cert = cert_sha256(z)
        has_dex = any(n.endswith(".dex") for n in z.namelist())
    man = next((a for t, a in tags if t == "manifest"), {})
    app = next((a for t, a in tags if t == "application"), {})
    perms = [a.get("name") for t, a in tags if t == "uses-permission" and a.get("name")]
    return dict(package=man.get("package", "?"), versionName=str(man.get("versionName", "")),
                versionCode=man.get("versionCode", ""), sharedUserId=man.get("sharedUserId", ""),
                persistent=bool(app.get("persistent", False)), perms=perms, cert=cert, has_dex=has_dex)


def main():
    args = sys.argv[1:]
    show_perms = "--perms" in args
    for path in (a for a in args if a != "--perms"):
        try:
            i = info(path)
        except Exception as e:
            print(f"{path}\tERROR {e}")
            continue
        print("\t".join([path.rsplit("/", 1)[-1], i["package"], i["versionName"][:28], str(i["versionCode"]),
                         "persistent" if i["persistent"] else "-", i["sharedUserId"] or "-", i["cert"][:16]]))
        if show_perms:
            for p in i["perms"]:
                print("\t" + p)


if __name__ == "__main__":
    main()
