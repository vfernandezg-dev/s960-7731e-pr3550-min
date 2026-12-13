#!/usr/bin/env python3
"""Replace files inside an unsigned APK.  Usage: apk_replace.py <apk> <entry>=<file> ...

The order, compression and dates of the other entries are kept. Used to put already compiled
layouts, which aapt does not accept as input, into an overlay (RRO).
"""
import sys
import zipfile


def main():
    apk, repl = sys.argv[1], dict(a.split("=", 1) for a in sys.argv[2:])
    src = zipfile.ZipFile(apk)
    items = [(i, src.read(i.filename)) for i in src.infolist()]
    src.close()
    missing = set(repl) - {i.filename for i, _ in items}
    if missing:
        sys.exit(f"not in the APK: {sorted(missing)}")
    with zipfile.ZipFile(apk, "w") as out:
        for info, data in items:
            if info.filename in repl:
                with open(repl[info.filename], "rb") as f:
                    data = f.read()
            new = zipfile.ZipInfo(info.filename, info.date_time)
            new.compress_type = info.compress_type
            new.external_attr = info.external_attr
            out.writestr(new, data)


if __name__ == "__main__":
    main()
