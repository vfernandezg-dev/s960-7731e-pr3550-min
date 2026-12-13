#!/usr/bin/env bash
# Captures the tablet state over adb into reports/<stage>/ and prints a summary.
# Usage: tools/measure.sh <stage>    (e.g. 00-baseline, 01-marker, 02-debloat)
set -u
stage="${1:?usage: measure.sh <stage>}"
root="$(cd "$(dirname "$0")/.." && pwd)"
out="$root/reports/$stage"
mkdir -p "$out"

# The adb link can drop in the middle of a command. Each command ends with a marker; if the
# marker does not arrive, the output is incomplete and the command is retried (up to 5 times).
sh() {
  local try res
  for try in 1 2 3 4 5; do
    res=$(timeout "${T:-60}" adb shell "$1; echo __end__" 2>&1 | tr -d '\r')
    if [ "$res" = __end__ ] || [ "${res##*$'\n'}" = __end__ ]; then
      printf '%s' "${res%__end__}"; return 0
    fi
    timeout 30 adb wait-for-device >/dev/null 2>&1
  done
  echo "measure.sh: the command did not complete over adb: $1" >&2
  return 1
}
failed=0
cap() { local f="$1"; shift; sh "$1" > "$out/$f" || failed=1; }

timeout 60 adb wait-for-device >/dev/null 2>&1 || { echo "No tablet found over adb (is USB debugging enabled and authorized?)"; exit 1; }

# Same conditions for every stage: boot completed, SETTLE seconds since boot (300 by
# default), screen on and showing the launcher. To compare stages, measure right after
# a boot; the summary shows how long the tablet had been up.
settle="${SETTLE:-300}"
until [ "$(sh 'getprop sys.boot_completed')" = 1 ]; do sh 'sleep 3' >/dev/null; done
# Boot events drop out of the log after a few minutes: they are saved before waiting.
cap bootevents.txt     'logcat -b events -d -v time | grep -E "boot_progress|sf_stop_bootanim|wm_boot_animation_done"'
up=$(sh 'cut -d. -f1 /proc/uptime')
[ "${up:-0}" -lt "$settle" ] && echo "Waiting until $settle s have passed since boot ($up so far)..."
# in short steps, so that an adb dropout does not interrupt the wait
while [ "${up:-0}" -lt "$settle" ]; do
  sh "sleep $(( settle - up < 10 ? settle - up : 10 ))" >/dev/null
  up=$(sh 'cut -d. -f1 /proc/uptime')
done
sh 'input keyevent 224; wm dismiss-keyguard; input keyevent 3; sleep 5' >/dev/null
cap uptime.txt         'cat /proc/uptime'

cap meminfo.txt        'cat /proc/meminfo'
cap swaps.txt          'cat /proc/swaps; echo; cat /proc/loadavg'
cap getprop.txt        'getprop'
cap ps.txt             'ps -A -o PID,PPID,USER,RSS,VSZ,NAME'
T=120 cap dumpsys_meminfo.txt 'dumpsys meminfo -S'   # -S: also reports what each process has in zram
cap top.txt            'top -b -n 1 | head -n 45'
cap cpuinfo.txt        'dumpsys cpuinfo'
cap packages.txt       'pm list packages -f'
cap packages_disabled.txt 'pm list packages -d'
cap features.txt       'pm list features'
cap services.txt       'service list'
cap sensors.txt        'dumpsys sensorservice'
cap location.txt       'dumpsys location'
cap df.txt             'df -h'
cap init_services.txt  'getprop | grep -E "^\[init\.svc\."'
T=90 cap logcat_errors.txt 'logcat -d -v time *:E | tail -n 3000'
cap storage.txt        'ls /storage; echo; sm list-volumes all 2>/dev/null'
cap camera.txt         'dumpsys media.camera | head -40'
cap display.txt        'wm size; wm density; dumpsys display | grep -E "mBaseDisplayInfo|PhysicalDisplayInfo" | head -4'

python3 -I - "$out" <<'EOF' | tee "$out/summary.txt"
import re, sys, os
out = sys.argv[1]
rd = lambda n: open(os.path.join(out, n), errors='replace').read()
mi = dict(re.findall(r'^(\w+):\s+(\d+) kB', rd('meminfo.txt'), re.M))
mb = lambda k: int(mi.get(k, 0)) // 1024
print(f"Total RAM {mb('MemTotal')} MB | free {mb('MemFree')} MB | available {mb('MemAvailable')} MB | "
      f"cache {mb('Cached')} MB | swap used {mb('SwapTotal') - mb('SwapFree')}/{mb('SwapTotal')} MB")
print('Load:', rd('swaps.txt').strip().splitlines()[-1])
print(f"Time since boot: {int(float(rd('uptime.txt').split()[0]))} s")
ps = [l.split(None, 5) for l in rd('ps.txt').splitlines()[1:] if l.strip()]
ps = [p for p in ps if len(p) == 6]
user = [p for p in ps if p[1] != '2' and p[0] != '2']
print(f"Processes: {len(ps)} in total, {len(user)} in user space")
svc = re.findall(r'\[init\.svc\.([^\]]+)\]: \[(\w+)\]', rd('init_services.txt'))
run = [s for s, st in svc if st == 'running']
print(f"Init services: {len(run)} running out of {len(svc)}")
dm = rd('dumpsys_meminfo.txt')
m = re.search(r'Total PSS by process:\n(.*?)\n\n', dm, re.S)
if m:
    rows = re.findall(r'^\s*([\d,]+)K: (\S+) \(pid (\d+)', m.group(1), re.M)
    tot = sum(int(k.replace(',', '')) for k, _, _ in rows)
    print(f"Total process PSS: {tot // 1024} MB in {len(rows)} processes. The 25 largest:")
    for k, name, pid in rows[:25]:
        print(f"   {int(k.replace(',', '')) // 1024:>5} MB  {name}")
for key in ('Total RAM', 'Free RAM', 'Used RAM', 'Lost RAM', 'ZRAM'):
    mm = re.search(rf'^\s*{key}:.*$', dm, re.M)
    if mm: print(' ', mm.group(0).strip())
be = dict(re.findall(r'(boot_progress_\w+|sf_stop_bootanim|wm_boot_animation_done)\(\s*\d+\): \[?(\d+)', rd('bootevents.txt')))
if be:
    print('Boot (ms since kernel start):', ', '.join(f"{k.replace('boot_progress_', '')}={v}" for k, v in be.items()))
pk = rd('packages.txt').count('package:')
print(f"Installed packages: {pk}")
gp = dict(re.findall(r'^\[([^\]]+)\]: \[(.*)\]$', rd('getprop.txt'), re.M))
print(f"Build: {gp.get('ro.build.display.id')} | fingerprint {gp.get('ro.build.fingerprint')}")
print(f"Verified boot: {gp.get('ro.boot.verifiedbootstate')} | bootloader locked: {gp.get('ro.boot.flash.locked')} | "
      f"low_ram={gp.get('ro.config.low_ram')} | noril={gp.get('ro.radio.noril', '-')} | "
      f"locale {gp.get('persist.sys.locale') or gp.get('ro.product.locale')} | time zone {gp.get('persist.sys.timezone')}")
le = rd('logcat_errors.txt')
fatal = re.findall(r'FATAL EXCEPTION.*|Process: (\S+), PID', le)
procs = sorted(set(p for p in re.findall(r'Process: ([\w.:]+), PID', le)))
print(f"App crashes in the log: {le.count('FATAL EXCEPTION')}" + (f" ({', '.join(procs)})" if procs else ''))
restarting = sorted(s for s, st in svc if st == 'restarting')
if restarting:
    print('Init services restarting:', ', '.join(restarting))
EOF
[ "$failed" = 0 ] || echo "WARNING: some captures were left incomplete by adb dropouts; repeat the measurement."
echo "Saved to reports/$stage/"
