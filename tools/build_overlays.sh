#!/usr/bin/env bash
# Builds and signs the theme overlays (RRO) from overlays/ -> assets/overlays/*.apk
#
# All overlays are static (android:isStatic): they go in /vendor/overlay and Android applies them
# only at boot. They cannot be tested on the tablet without flashing: the overlay manager of this
# firmware (8.1 security patch) ignores overlays installed over adb ("only pre-installed
# overlays supported"), even though the installation itself reports no error.
#
# Two ways to include layouts, which aapt cannot compile here because their identifiers belong to
# the original app:
#   overlays/<dir>/prebuilt-layout/<name>.xml     precompiled layout; replaces res/layout/<name>.xml
#   overlays/<dir>/layout-patches.txt             rules for tools/axml_patch.py: the layout is taken from
#                                                 the original app, patched and added as layout-night
#
# An overlay cannot use resources of its own that do not replace one of the app's: Android 8.1 drops
# the overlay's types that are not in the idmap. That is why everything is literal values, framework
# references or XML copied from the original app.
#
# The key in keys/overlay.jks is generated on first use. It protects nothing: Android 8.1 does not
# check which key the preinstalled overlays in /vendor/overlay are signed with; it only requires them
# to be signed. The key is kept so that the signature does not change from one build to the next.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
fw="$root/extracted/system/framework/framework-res.apk"
key="$root/keys/overlay.jks"
out="$root/assets/overlays"
tmp="$(mktemp -d)"; trap 'rm -rf "$tmp"' EXIT
mkdir -p "$out" "$root/keys"
[ -f "$key" ] || keytool -genkeypair -keystore "$key" -storepass android -keypass android -alias overlay \
    -keyalg RSA -keysize 2048 -validity 10950 -dname "CN=PR3550 overlays" >/dev/null 2>&1

# build <dir in overlays/> <package> <target package> <priority> <output file> [<apk of the target app>]
build() {
  local dir="$1" pkg="$2" target="$3" prio="$4" dst="$5" tapk="${6:-}"
  local w="$tmp/$dir"; rm -rf "$w"; mkdir -p "$w/patched"
  cp -r "$root/overlays/$dir/res" "$w/res"
  cat > "$w/AndroidManifest.xml" <<XML
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="$pkg">
    <overlay android:targetPackage="$target" android:priority="$prio" android:isStatic="true"/>
</manifest>
XML
  # patched layouts for night mode: generated now and added after aapt (see below)
  local night=() name rules
  if [ -f "$root/overlays/$dir/layout-patches.txt" ]; then
    [ -f "$tapk" ] || { echo "$dir: layout-patches.txt needs the APK of the target app" >&2; exit 1; }
    mkdir -p "$w/res/layout-night"
    while read -r name rules; do
      case "$name" in ''|'#'*) continue ;; esac
      [ "$(unzip -Z1 "$tapk" | grep -cE "^res/layout[^/]*/$name\\.xml$")" = 1 ] \
        || { echo "$dir: $name has configuration variants; layout-night would not cover them" >&2; exit 1; }
      unzip -p "$tapk" "res/layout/$name.xml" > "$w/patched/$name.orig.xml"
      # shellcheck disable=SC2086
      python3 -I "$root/tools/axml_patch.py" "$w/patched/$name.orig.xml" "$w/patched/$name.xml" $rules >/dev/null
      printf '%s\n' '<?xml version="1.0" encoding="utf-8"?>' \
        '<View xmlns:android="http://schemas.android.com/apk/res/android" android:layout_width="0dp" android:layout_height="0dp"/>' \
        > "$w/res/layout-night/$name.xml"
      night+=("$name")
    done < "$root/overlays/$dir/layout-patches.txt"
  fi
  aapt package -f -M "$w/AndroidManifest.xml" -S "$w/res" -I "$fw" \
       --min-sdk-version 27 --target-sdk-version 27 --version-code 1 --version-name 1.0 -F "$w/u.apk" >/dev/null
  local args=() f entry
  # precompiled layouts (see overlays/<dir>/prebuilt-layout/): they replace the placeholders
  if [ -d "$root/overlays/$dir/prebuilt-layout" ]; then
    for f in "$root/overlays/$dir/prebuilt-layout"/*.xml; do args+=("res/layout/$(basename "$f")=$f"); done
  fi
  for name in "${night[@]}"; do
    # aapt appends the version suffix to the qualifier (layout-night-v8): look up the actual path
    entry="$(unzip -Z1 "$w/u.apk" | grep -E "^res/layout-night[^/]*/$name\\.xml$")"
    args+=("$entry=$w/patched/$name.xml")
  done
  [ "${#args[@]}" = 0 ] || python3 -I "$root/tools/apk_replace.py" "$w/u.apk" "${args[@]}"
  zipalign -f 4 "$w/u.apk" "$w/a.apk"
  apksigner sign --ks "$key" --ks-pass pass:android --key-pass pass:android --ks-key-alias overlay \
       --min-sdk-version 27 --v1-signing-enabled true --v2-signing-enabled true --out "$dst" "$w/a.apk"
  apksigner verify --min-sdk-version 27 "$dst" >/dev/null
  rm -f "$dst.idsig"
  echo "$(basename "$dst"): $(stat -c %s "$dst") bytes  package=$pkg  target=$target  priority=$prio${night:+  night layouts=${#night[@]}}"
}

build android          pr3550.overlay.android          android                         5 "$out/Pr3550Android.apk"
build systemui         pr3550.overlay.systemui         com.android.systemui            5 "$out/Pr3550SystemUI.apk"
build settingsprovider pr3550.overlay.settingsprovider com.android.providers.settings  5 "$out/Pr3550SettingsProvider.apk"
build settings         pr3550.overlay.settings         com.android.settings            5 "$out/Pr3550Settings.apk" \
      "$root/extracted/system/priv-app/Settings/Settings.apk"
