#!/usr/bin/env bash
# UI check after flashing a stage: status, overlays, launcher, night mode and screenshots.
#
# Usage: tools/check_ui.sh <prefix>       saves the screenshots to reports/ui/<prefix>-*.png
#
# No lasting changes to the tablet: opens screens, takes screenshots, returns to the home screen.
# The font size change test (the one that used to crash SystemUI) restores the previous value.
set -uo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
A="$root/tools/adbr.sh"
pre="${1:?usage: check_ui.sh <prefix>}"
out="$root/reports/ui"; mkdir -p "$out"

shot() {  # shot <name>: screenshot with retries (the adb link drops out in bursts)
  local f="$out/$pre-$1.png" try
  for try in 1 2 3 4 5; do
    "$A" "screencap -p /sdcard/.pr3550-shot.png" >/dev/null 2>&1
    if timeout 60 adb pull /sdcard/.pr3550-shot.png "$f" >/dev/null 2>&1 && [ "$(head -c 4 "$f" | od -An -c | tr -d ' ')" = '211PNG' ]; then
      echo "  screenshot $f"; "$A" "rm -f /sdcard/.pr3550-shot.png" >/dev/null 2>&1; return 0
    fi
    timeout 30 adb wait-for-device >/dev/null 2>&1
  done
  echo "  screenshot $1: FAILED"; return 1
}
open() { "$A" "$1" >/dev/null 2>&1; "$A" "sleep ${2:-3}" >/dev/null 2>&1; }

timeout 120 adb wait-for-device
echo "== status"
"$A" 'echo "build        : $(getprop ro.build.display.id)"
      echo "boot         : $(getprop ro.boot.verifiedbootstate)  locked=$(getprop ro.boot.flash.locked)"
      echo "fingerprint  : $(getprop ro.build.fingerprint)"
      echo "night mode   : $(cmd uimode night 2>&1 | head -n 1)  (ui_night_mode=$(settings get secure ui_night_mode))"
      echo "home screen  : $(cmd package resolve-activity --brief -c android.intent.category.HOME -a android.intent.action.MAIN | tail -n 1)"
      echo "launchers    : $(pm list packages | grep -iE "launcher|lawnchair" | tr "\n" " ")"
      echo "ultra saving : ro.sys.pwctl.ultrasaving=$(getprop ro.sys.pwctl.ultrasaving)"'
echo "== home screen candidates (HOME)"
"$A" 'cmd package query-activities --brief -c android.intent.category.HOME -a android.intent.action.MAIN 2>/dev/null | grep / '
echo "== overlays"
"$A" 'cmd overlay list 2>&1 | grep -B1 -E "pr3550" '
echo "== Lawnchair signature and origin"
"$A" 'dumpsys package ch.deletescape.lawnchair | grep -E "codePath|versionName|pkgFlags|signatures" | head -n 5'
echo "== package manager warnings about Lawnchair"
"$A" 'logcat -d -b system -b main 2>/dev/null | grep -iE "signature changed|lawnchair.*(fail|error)" | tail -n 4'

echo "== screenshots"
open 'input keyevent KEYCODE_WAKEUP; wm dismiss-keyguard; input keyevent KEYCODE_HOME' 3;          shot home
open 'input swipe 400 1100 400 300 250' 3;                                                          shot drawer
open 'input keyevent KEYCODE_HOME; am start -n ch.deletescape.lawnchair/.settings.ui.SettingsActivity' 4; shot lawnchair-settings
open 'am start -a android.settings.SETTINGS --activity-clear-task' 4;                               shot settings
open 'am start -a android.settings.WIFI_SETTINGS' 4;                                                shot settings-wifi
open 'am start -a android.settings.DISPLAY_SETTINGS' 4;                                             shot settings-display
open 'am start -a android.settings.MANAGE_APPLICATIONS_SETTINGS' 5;                                 shot settings-apps
open 'am start -a android.settings.APPLICATION_DETAILS_SETTINGS -d package:com.android.chrome' 4;   shot settings-app
open 'am start -a android.settings.BLUETOOTH_SETTINGS' 4;                                           shot settings-bluetooth
open 'am start -a android.settings.DATE_SETTINGS' 4;                                                shot settings-date
open 'am start -a android.settings.DEVICE_INFO_SETTINGS' 4;                                         shot settings-about
open 'am start -a android.settings.SOUND_SETTINGS' 4;                                               shot settings-sound
open 'input keyevent KEYCODE_HOME; cmd statusbar expand-settings' 3;                                shot quick-settings
open 'cmd statusbar collapse; am start -n com.android.vending/.AssetBrowserActivity' 8;             shot play
open 'input keyevent KEYCODE_HOME' 2

echo "== SystemUI on a configuration change (it used to crash)"
"$A" 'p0=$(pidof com.android.systemui); f0=$(settings get system font_scale); [ "$f0" = null ] && f0=1.0
      settings put system font_scale 1.15; sleep 6; p1=$(pidof com.android.systemui)
      settings put system font_scale $f0; sleep 6; p2=$(pidof com.android.systemui)
      echo "pid before=$p0 after change=$p1 after restore=$p2  font size=$(settings get system font_scale)"
      [ "$p0" = "$p1" ] && [ "$p1" = "$p2" ] && echo "SystemUI did not crash" || echo "SystemUI HAS RESTARTED"'
echo "== logged crashes"
"$A" 'logcat -d -b crash -v brief 2>/dev/null | grep -E "FATAL EXCEPTION|Process: |Caused by|NullPointer" | tail -n 12'
