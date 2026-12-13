#!/usr/bin/env bash
# Download the two third-party pieces this project uses but does not ship, into third_party/:
#
#   - spd_dump (github.com/ilyakurdyukov/spreadtrum_flash, public domain), the open-source tool that
#     talks to the tablet in download mode. Pinned to one commit, patched with
#     tools/patches/spd_dump-local.patch and built here. Only tools/flash.sh needs it.
#   - The official Lawnchair 1.2.0.1884 APK (GPL-3.0), which build.py installs at stage 6 and
#     tools/build_lawnchair.sh uses as the base of the modified launcher.
#
#   tools/fetch_third_party.sh            both
#   tools/fetch_third_party.sh lawnchair  only what build.py needs
#   tools/fetch_third_party.sh spd_dump   only the flashing tool (needs gcc, make and libusb-1.0 headers)
set -euo pipefail
cd "$(dirname "$0")/.."

SPD_REPO=https://github.com/ilyakurdyukov/spreadtrum_flash.git
SPD_COMMIT=3d0582579f3521f35a4937b2e871312e4dd6c308
LAWN_URL=https://github.com/LawnchairLauncher/lawnchair/releases/download/1.2.0.1884/Lawnchair-1.2.0.1884.apk
LAWN_SHA256=47525c98210fe738414ec2d77d170a51f0ced55ed624499ae2ab9cf804d4865d
LAWN=third_party/lawnchair/Lawnchair-1.2.0.1884.apk

fetch_lawnchair() {
	mkdir -p third_party/lawnchair
	if [ ! -f "$LAWN" ]; then
		echo "== Downloading Lawnchair 1.2.0.1884"
		curl -fL --retry 3 -o "$LAWN.part" "$LAWN_URL"
		mv "$LAWN.part" "$LAWN"
	fi
	sha=$(sha256sum "$LAWN" | cut -d' ' -f1)
	[ "$sha" = "$LAWN_SHA256" ] || { echo "$LAWN: wrong SHA-256 $sha (expected $LAWN_SHA256). Delete it and run again."; exit 1; }
	echo "   $LAWN: SHA-256 ok"
}

fetch_spd_dump() {
	local d=third_party/spreadtrum_flash
	if [ ! -d "$d/.git" ]; then
		echo "== Cloning spreadtrum_flash"
		git clone --quiet "$SPD_REPO" "$d"
	fi
	[ "$(git -C "$d" rev-parse HEAD)" = "$SPD_COMMIT" ] || git -C "$d" checkout --quiet "$SPD_COMMIT"
	if git -C "$d" apply --reverse --check "$(pwd)/tools/patches/spd_dump-local.patch" 2>/dev/null; then
		echo "   local patch already applied"
	else
		git -C "$d" apply "$(pwd)/tools/patches/spd_dump-local.patch"
		echo "   applied tools/patches/spd_dump-local.patch"
	fi
	echo "== Building spd_dump"
	make -C "$d" --quiet
	[ -x "$d/spd_dump" ] || { echo "The build did not produce $d/spd_dump"; exit 1; }
	echo "   $d/spd_dump built"
}

case "${1:-all}" in
	lawnchair) fetch_lawnchair ;;
	spd_dump)  fetch_spd_dump ;;
	all)       fetch_lawnchair; fetch_spd_dump ;;
	*)         sed -n '2,12p' "$0"; exit 1 ;;
esac
