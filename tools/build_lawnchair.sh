#!/usr/bin/env bash
# Builds assets/launcher/Lawnchair.apk: Lawnchair 1.2 prepared to be the factory launcher:
# dark theme by default and no icon of its own in the app list.
#
# 1) Dark theme.
# Lawnchair stores the theme in the "pref_theme" preference ("0" light, "1" dark, "2" black) and the
# default value is in the code, not in a resource: an overlay (RRO) cannot change it.
# It is changed in two places, and the rest of the APK is left untouched:
#   - classes.dex: the default "0" of pref_theme becomes "1" (tools/apk_dex_default.py);
#   - res/xml/launcher_theme_preferences.xml: the theme selector also declares defaultValue=0, and
#     Android SAVES that value the first time the screen is opened if none is set yet
#     (Preference.dispatchSetInitialValue). Without the fix, opening "Theme" would restore the light theme.
#
# 2) No icon of its own. The main activity declares, besides the HOME category (home screen),
# the LAUNCHER category, which is why Lawnchair lists itself as one more app ("Lawnchair").
# A factory launcher (Launcher3, Samsung's) does not have it. In AndroidManifest.xml that
# category becomes MONKEY, which the same filter already declares: it has no effect and the filter
# remains valid. This also affects the FakeLauncher alias, which ships disabled.
#
# Since the content changes, the original signature is no longer valid and the APK is signed with
# keys/overlay.jks; as it is a /system app, Android accepts the signature change and keeps its data.
# The theme can still be changed from the Lawnchair settings.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
src="$root/third_party/lawnchair/Lawnchair-1.2.0.1884.apk"
key="$root/keys/overlay.jks"
out="$root/assets/launcher/Lawnchair.apk"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
echo "47525c98210fe738414ec2d77d170a51f0ced55ed624499ae2ab9cf804d4865d  $src" | sha256sum -c --quiet
[ -f "$key" ] || { echo "missing $key (created by tools/build_overlays.sh)" >&2; exit 1; }
mkdir -p "$(dirname "$out")"
python3 -I "$root/tools/apk_dex_default.py" "$src" "$tmp/u.apk" pref_theme 0 1
xml=res/xml/launcher_theme_preferences.xml
unzip -p "$tmp/u.apk" "$xml" > "$tmp/prefs.orig.xml"
python3 -I "$root/tools/axml_patch.py" "$tmp/prefs.orig.xml" "$tmp/prefs.xml" 'defaultValue@pref_theme:int:0=int:1:1'
unzip -p "$tmp/u.apk" AndroidManifest.xml > "$tmp/manifest.orig.xml"
python3 -I "$root/tools/axml_retag.py" "$tmp/manifest.orig.xml" "$tmp/manifest.xml" \
     android.intent.category.LAUNCHER android.intent.category.MONKEY
python3 -I "$root/tools/apk_replace.py" "$tmp/u.apk" "$xml=$tmp/prefs.xml" "AndroidManifest.xml=$tmp/manifest.xml"
zipalign -f 4 "$tmp/u.apk" "$tmp/a.apk"
apksigner sign --ks "$key" --ks-pass pass:android --key-pass pass:android --ks-key-alias overlay \
     --v1-signing-enabled true --v2-signing-enabled true --out "$out" "$tmp/a.apk"
apksigner verify "$out" >/dev/null
rm -f "$out.idsig"
echo "$(basename "$out"): $(stat -c %s "$out") bytes, sha256 $(sha256sum "$out" | cut -c1-16)"
