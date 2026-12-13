#!/usr/bin/env bash
# Unpack the original firmware into extracted/, which is what build.py and tools/flash.sh read.
#
#   tools/prepare.sh [path/to/S960-7731e-V2.0.pac]
#
# The firmware is not part of this repository. Put your own copy in the repository root (or pass
# its path: it is linked there). Only the exact file this project was developed against is
# accepted, because every stage edits its images in place and keeps their signed tail untouched.
set -euo pipefail
cd "$(dirname "$0")/.."

PAC=S960-7731e-V2.0.pac
PAC_SIZE=1660130384
PAC_SHA256=f72e4cd367444e5fba6e4723e1912c85415868b3a10660038c0c9796545227f4

for t in python3 debugfs e2fsck dumpe2fs sha256sum; do
	command -v "$t" >/dev/null || { echo "Missing tool: $t (debugfs, e2fsck and dumpe2fs come with e2fsprogs)"; exit 1; }
done

if [ $# -ge 1 ] && [ ! -e "$PAC" ]; then
	[ -f "$1" ] || { echo "No such file: $1"; exit 1; }
	ln -s "$(realpath "$1")" "$PAC"
fi
[ -f "$PAC" ] || { echo "Put $PAC in $(pwd) or pass its path as the first argument."; exit 1; }

echo "== Checking $PAC"
size=$(stat -L -c %s "$PAC")
[ "$size" = "$PAC_SIZE" ] || { echo "Wrong size: $size bytes, expected $PAC_SIZE. This is not the supported firmware."; exit 1; }
sha=$(sha256sum "$PAC" | cut -d' ' -f1)
[ "$sha" = "$PAC_SHA256" ] || { echo "Wrong SHA-256: $sha"; echo "Expected:      $PAC_SHA256"; exit 1; }

echo "== Extracting the images to extracted/pac"
mkdir -p extracted/pac extracted/raw
python3 -I tools/pac_extract.py "$PAC" extracted/pac

echo "== Expanding system and vendor to extracted/raw (about 1.5 GB)"
for p in system vendor; do
	python3 -I tools/simg2img.py "extracted/pac/$p.img" "extracted/raw/$p.ext4.img"
done

# Only tools/build_overlays.sh needs these two: aapt compiles the overlays against them.
echo "== Copying framework-res.apk and Settings.apk out of the system image"
mkdir -p extracted/system/framework extracted/system/priv-app/Settings
debugfs -R "dump /framework/framework-res.apk extracted/system/framework/framework-res.apk" extracted/raw/system.ext4.img 2>/dev/null
debugfs -R "dump /priv-app/Settings/Settings.apk extracted/system/priv-app/Settings/Settings.apk" extracted/raw/system.ext4.img 2>/dev/null
for f in extracted/system/framework/framework-res.apk extracted/system/priv-app/Settings/Settings.apk; do
	[ -s "$f" ] || { echo "Could not read $f from the system image"; exit 1; }
done

echo "Done. Next: tools/fetch_third_party.sh, then python3 -I build.py 10 --pac"
