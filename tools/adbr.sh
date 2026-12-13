#!/usr/bin/env bash
# adb shell with retries: this tablet's adb link drops in bursts.
# Usage: tools/adbr.sh '<command>'   The output is only accepted if the end marker arrives.
for try in 1 2 3 4 5 6 7 8; do
  out=$(timeout "${T:-60}" adb shell "$1; echo __end__" 2>&1 | tr -d '\r')
  if [ "$out" = __end__ ] || [ "${out##*$'\n'}" = __end__ ]; then
    printf '%s' "${out%__end__}"; exit 0
  fi
  timeout 30 adb wait-for-device >/dev/null 2>&1
done
echo "adbr: no complete response over adb: $1" >&2; exit 1
