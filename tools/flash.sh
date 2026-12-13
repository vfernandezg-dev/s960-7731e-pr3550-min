#!/usr/bin/env bash
# Backup and flashing of the PR3550 tablet with spd_dump (Spreadtrum download mode).
#
#   tools/flash.sh backup               reads the NV partitions, boot, recovery, vbmeta and logo from the tablet
#   tools/flash.sh write <stage>        makes system and vendor match out/<stage>/ and verifies it by read-back
#   tools/flash.sh write original       restores system and vendor from the original firmware
#   tools/flash.sh write <stage> full   same, but writing the full images (~25 min)
#   DRY=1 tools/flash.sh write <stage>  only shows what it would write, without touching the tablet
#   tools/flash.sh verify <stage>       reads back all of system and vendor and compares them (read-only, ~8 min)
#   tools/flash.sh logo                 writes the custom boot logo (assets/brand/logo.bmp)
#   tools/flash.sh logo original        restores the factory logo (backup/logo.bin)
#   tools/flash.sh compare [spl]        read-only: compares bootloader, modem and GNSS partitions with the .pac
#   tools/flash.sh state                shows which stage is recorded as verified on the tablet
#   tools/flash.sh reset                takes the tablet out of download mode if a session was left unfinished
#
# How to enter download mode: with the tablet powered on and USB debugging enabled, the script
# does it (adb reboot autodloader). If it does not boot: power it off, start the script and
# connect the USB cable while holding down a volume key.
#
# This script only writes system and vendor and, with the logo command, the logo partition (the
# image the bootloader draws at power-on). It never touches bootloaders, boot, vbmeta or NV partitions.
# spd_dump asks you to type "yes" before each write: you give that confirmation in the terminal.
#
# Differential writes: work/device_state records which image (stage and sha256) has been
# verified by read-back on each partition. If that image is still on disk unchanged, only the
# blocks that differ are written (seconds instead of ~20 min). After writing, the written data
# is read back in the same session and the new stage is recorded only if it matches. If no state
# is recorded, or the base image is no longer the same, the full image is written and read back.
#
# Quirks of this tablet's bootloader (Spreadtrum u-boot 2015.07, verified by
# disassembling it):
#  - In autodloader mode it does not run the FDLs sent to it: it accepts them and uses its own u-boot.
#  - It has only 3 packet buffers and loses one for each command it does not know. With two lost,
#    reads return zeros. That is why partition_list (command 0x2d, not supported) is NOT used
#    and each session is a single spd_dump invocation.
#  - It supports disable_transcode and advertises it; it is the mode the official tool uses.
#  - Packets of 64 KiB at most (including header): never use blocks larger than 0xf000.
#  - When writing a sparse image it does not erase the partition and skips the DONT_CARE ranges.
#  - Reading the persist partition fails (error 0x84): the test tablet has none. It is never written.
#  - third_party/spreadtrum_flash carries a local patch (tools/patches/spd_dump-local.patch):
#    it fixes the response check when writing, allows time at the start and at the end of the
#    write, and adds "strict_read 1" (an incomplete read ends the session).
#  - With Android running, this tablet's adb link drops in bursts (USB protocol errors
#    on the PC). No error has been seen in download mode; even so, every write is
#    preceded by a test read and followed by a read-back of what was written.
set -euo pipefail
root="$(cd "$(dirname "$0")/.." && pwd)"
spd="$root/third_party/spreadtrum_flash/spd_dump"
pac="$root/extracted/pac"
bk="$root/backup"
state="$root/work/device_state"
rb="$root/work/readback"
parts=(system vendor)
declare -A psize=([system]=1350M [vendor]=200M)   # size of each partition

[ -x "$spd" ] || { echo "Missing $spd (build it with make in third_party/spreadtrum_flash)"; exit 1; }
if [ "$(id -u)" != 0 ] && ! grep -qs 'idVendor}=="1782"' /etc/udev/rules.d/*.rules 2>/dev/null; then
  cat <<'EOF'
There is no udev rule for download mode (USB 1782:4d00). Create it once with:

  echo 'SUBSYSTEMS=="usb", ATTRS{idVendor}=="1782", ATTRS{idProduct}=="4d00", MODE="0666", TAG+="uaccess"' | sudo tee /etc/udev/rules.d/80-spd.rules
  sudo udevadm control --reload-rules

and run this script again.
EOF
  exit 1
fi

# Load addresses taken from sp7731e_1h10.xml (FDL1 0x50002E00, FDL2 0x9EFFFE00).
# Block size: 0xf000 for reading (measured: 3.6 MiB/s versus 1.1 MiB/s with 0x3000, identical
# data) and 0x3000 for writing, which is the conservative value from the spd_dump example.
pre=(--wait 300 keep_charge 1
     fdl "$pac/fdl1-sign.bin" 0x50002e00 fdl "$pac/fdl2-sign.bin" 0x9efffe00
     disable_transcode)
rd=(blk_size "${BLK:-0xf000}")
wr=(blk_size "${BLK:-0x3000}")

# Enters download mode: over adb if the tablet is powered on and authorized, by hand otherwise.
enter_download() {
  # DRY=1 must never reach the tablet, whatever the command (verify and backup have no preview of
  # their own: without this they would run for real).
  if [ -n "${DRY:-}" ]; then echo "DRY: the tablet is not touched; this command does nothing else in a dry run."; exit 0; fi
  local try
  if timeout 15 adb wait-for-device 2>/dev/null; then
    echo ">> Rebooting the tablet into download mode over adb (adb reboot autodloader)."
    for try in 1 2 3 4 5; do   # the adb link can drop just as the command is sent
      timeout 20 adb reboot autodloader 2>/dev/null && return 0
      timeout 15 adb wait-for-device 2>/dev/null || break
    done
    echo ">> Could not send the command over adb."
  fi
  echo ">> Power off the tablet and connect it over USB while holding down a volume key."
}

# work/device_state: one line "<partition>=<stage> <sha256 of the full image>".
state_line() { { grep -s "^$1=" "$state" || true; } | tail -n 1 | cut -d= -f2-; }
state_id()   { local l; l=$(state_line "$1"); l=${l%% *}; echo "${l:-unknown}"; }
state_sum()  { local l; l=$(state_line "$1"); case "$l" in *" "*) echo "${l##* }" ;; *) echo - ;; esac; }
state_set()  { # <partition> <stage> [sha256]
  mkdir -p "$(dirname "$state")"
  { grep -sv "^$1=" "$state" || true; echo "$1=$2${3:+ $3}"; } > "$state.tmp"
  mv "$state.tmp" "$state"
}
sum_of() { sha256sum "$1" | cut -d' ' -f1; }
# Full image of a partition in a stage, and the name it is recorded under. A stage that
# does not change a partition ships no image: that partition is the original one.
stage_id()  { if [ "$1" != original ] && [ -f "$root/out/$1/$2.img" ]; then echo "$1"; else echo original; fi; }
stage_img() { if [ "$(stage_id "$1" "$2")" = original ]; then echo "$pac/$2.img"; else echo "$root/out/$1/$2.img"; fi; }
check_stage() {
  [ "$1" = original ] || [ -f "$root/out/$1/system.img" ] || [ -f "$root/out/$1/vendor.img" ] \
    || { echo "Stage $1 does not exist (out/$1/ is missing; build it with: python3 -I build.py $1)"; exit 1; }
}
clean_rb() { local part="$1"; rm -f "${rb:?}/${part:?}".*; }
# Appends to reads[] the read-back of the ranges that a sparse image writes.
add_run_reads() { # <partition> <image>
  local part="$1" n off len
  while read -r n off len; do
    reads+=(read_part "$part" "$off" "$len" "$rb/$part.$n")
  done < <(python3 -I "$root/tools/simg_ranges.py" list "$2")
}
session_failed() {
  cat <<EOF

The session with the tablet did not finish cleanly. No new state has been recorded.
  - If the tablet is still in download mode:  tools/flash.sh reset
  - To find out what it contains now:         tools/flash.sh verify <stage>   (read-only)
  - To leave it in a known state:             tools/flash.sh write <stage> full
EOF
  exit 1
}

case "${1:-}" in
backup)
  mkdir -p "$bk"
  r() { reads+=(read_part "$1" 0 "$2" "$bk/$1.bin"); }
  reads=()
  r vbmeta 1M; r vbmeta_bak 1M; r prodnv 5M; r miscdata 1M
  r w_fixnv1 1M; r w_fixnv2 1M; r w_runtimenv1 1M; r w_runtimenv2 1M
  r boot 35M; r recovery 35M; r logo 1M
  enter_download
  "$spd" "${pre[@]}" "${rd[@]}" "${reads[@]}" reset
  echo
  ( cd "$bk" && sha256sum -- *.bin > SHA256SUMS )   # the logo command checks logo.bin against this
  echo "== Backup saved in backup/"
  ls -la "$bk"
  echo "== Comparison with the PAC (if they match, the tablet carries exactly this firmware)"
  for p in vbmeta:vbmeta.IMG boot:boot.img recovery:recovery.img; do
    a="$bk/${p%%:*}.bin"; b="$pac/${p##*:}"
    n=$(stat -c %s "$b"); [ "$(stat -c %s "$a")" -lt "$n" ] && n=$(stat -c %s "$a")
    if cmp -s -n "$n" "$a" "$b"; then echo "   ${p%%:*}: matches"; else echo "   ${p%%:*}: DIFFERS from the PAC"; fi
  done
  for p in w_fixnv1 w_fixnv2 prodnv; do
    [ -s "$bk/$p.bin" ] && ! cmp -s -n "$(stat -c %s "$bk/$p.bin")" "$bk/$p.bin" /dev/zero \
      && echo "   $p: has data" || echo "   $p: EMPTY or unreadable; do not flash until you have checked it"
  done
  echo "The tablet reboots into Android on its own."
  ;;
write)
  stage="${2:?usage: flash.sh write <stage>|original [full]}"
  mode="${3:-delta}"
  check_stage "$stage"
  for p in w_fixnv1 w_fixnv2 prodnv vbmeta boot; do
    [ -s "$bk/$p.bin" ] || { echo "Missing backup/$p.bin: run 'tools/flash.sh backup' first"; exit 1; }
  done
  mkdir -p "$rb" "$root/work/delta"
  writes=(); reads=(); w_part=(); w_id=(); w_sum=(); w_img=(); w_kind=()
  echo "== Stage $stage (working out what needs to be written; this takes a moment)"
  for part in "${parts[@]}"; do
    id=$(stage_id "$stage" "$part"); tgt=$(stage_img "$stage" "$part"); tsum=$(sum_of "$tgt")
    cur=$(state_id "$part"); csum=$(state_sum "$part")
    # The base image is only valid if it is exactly the one that was verified on the tablet.
    base=""
    if [ "$mode" != full ] && [ "$cur" != unknown ] && [ "$(stage_id "$cur" "$part")" = "$cur" ]; then
      b=$(stage_img "$cur" "$part")
      [ "$(sum_of "$b")" = "$csum" ] && base="$b"
    fi
    if [ -n "$base" ] && [ "$csum" = "$tsum" ]; then
      echo "   $part: the tablet already has '$id' (verified); left untouched"
      continue
    fi
    clean_rb "$part"
    if [ -n "$base" ]; then
      img="$root/work/delta/$part-$cur-to-$id.img"; kind=delta
      rm -f "$img"
      python3 -I "$root/tools/simg_delta.py" "$base" "$tgt" "$img" | sed 's/^/   /'
      [ -s "$img" ] || { echo "Could not generate the delta image for $part"; exit 1; }
      echo "   $part: writing only the differences from '$cur' to '$id'"
      add_run_reads "$part" "$img"
    else
      img="$tgt"; kind=full
      echo "   $part: full image of '$id', $(( $(stat -c %s "$img") >> 20 )) MiB (previous state: $cur)"
      reads+=(read_part "$part" 0 "${psize[$part]}" "$rb/$part.bin")
    fi
    writes+=(write_part "$part" "$img")
    w_part+=("$part"); w_id+=("$id"); w_sum+=("$tsum"); w_img+=("$img"); w_kind+=("$kind")
  done
  if [ ${#writes[@]} = 0 ]; then echo "Nothing to write."; exit 0; fi
  if [ "$stage" != original ] && [ -f "$root/out/$stage/MANIFEST.txt" ]; then
    echo "   (details of the changes in out/$stage/MANIFEST.txt)"
  fi
  if [ -n "${DRY:-}" ]; then
    echo; echo "DRY: the tablet is not touched. Command that would be run:"
    printf '  spd_dump'; printf ' %s' "${pre[@]}" "${wr[@]}" "${writes[@]}" "${rd[@]}"
    echo " <${#reads[@]} read-back arguments> reset"
    exit 0
  fi
  echo
  echo ">> spd_dump will ask you to type yes before each partition. Do not disconnect until it finishes."
  echo ">> It writes at about 1 MiB/s and then reads back what was written to verify it (3.6 MiB/s)."
  # Before the first write, 16 MiB of the partition are read in download mode. With
  # strict_read, if that read does not arrive complete spd_dump stops there and writes nothing.
  test_size=$((16 << 20)); test_file="$rb/link-test.bin"; rm -f "$test_file"
  cp "$state" "$state.before" 2>/dev/null || : > "$state.before"
  for part in "${w_part[@]}"; do state_set "$part" unknown; done
  enter_download
  if ! "$spd" "${pre[@]}" strict_read 1 "${rd[@]}" read_part "${w_part[0]}" 0 "$test_size" "$test_file" \
       "${wr[@]}" "${writes[@]}" "${rd[@]}" "${reads[@]}" reset; then
    if [ "$(stat -c %s "$test_file" 2>/dev/null || echo 0)" -lt "$test_size" ]; then
      cp "$state.before" "$state"
      echo
      echo "The USB link test in download mode failed BEFORE writing: nothing has been written"
      echo "and the recorded state is unchanged. If the tablet is still in download mode: tools/flash.sh reset"
      echo "Reconnect the cable (or try another port or another cable) and try again."
      exit 1
    fi
    session_failed
  fi
  rm -f "$test_file" "$state.before"
  echo
  rc=0
  for i in "${!w_part[@]}"; do
    part="${w_part[i]}"
    echo "== $part"
    if [ "${w_kind[i]}" = delta ]; then
      python3 -I "$root/tools/simg_ranges.py" check "${w_img[i]}" "$rb/$part" && ok=1 || ok=0
    else
      python3 -I "$root/tools/verify_dump.py" "${w_img[i]}" "$rb/$part.bin" && ok=1 || ok=0
    fi
    if [ $ok = 1 ]; then
      state_set "$part" "${w_id[i]}" "${w_sum[i]}"
      echo "   written and verified: $part = '${w_id[i]}'"
    else
      rc=1
      echo "   THE READ-BACK DOES NOT MATCH. Retry with:  tools/flash.sh write $stage full"
    fi
    clean_rb "$part"
  done
  [ $rc = 0 ] && echo "Done. The tablet is rebooting. Once it has booted:  tools/measure.sh <stage>"
  exit $rc
  ;;
verify)
  stage="${2:?usage: flash.sh verify <stage>|original}"
  check_stage "$stage"
  mkdir -p "$rb"
  reads=()
  for part in "${parts[@]}"; do
    clean_rb "$part"
    reads+=(read_part "$part" 0 "${psize[$part]}" "$rb/$part.bin")
  done
  enter_download
  "$spd" "${pre[@]}" strict_read 1 "${rd[@]}" "${reads[@]}" reset || session_failed
  rc=0
  for part in "${parts[@]}"; do
    img=$(stage_img "$stage" "$part")
    echo "== $part"
    if python3 -I "$root/tools/verify_dump.py" "$img" "$rb/$part.bin"; then
      state_set "$part" "$(stage_id "$stage" "$part")" "$(sum_of "$img")"
    else
      rc=1; state_set "$part" unknown
    fi
    clean_rb "$part"
  done
  echo "Recorded state: system=$(state_id system) vendor=$(state_id vendor)"
  exit $rc
  ;;
readcheck)
  # Read-only test: reads back the ranges that a sparse image would write and compares them.
  part="${2:?usage: flash.sh readcheck <partition> <image.img>}"; img="${3:?missing image}"
  [ -n "${psize[$part]:-}" ] || { echo "Unsupported partition: $part"; exit 1; }
  mkdir -p "$rb"; clean_rb "$part"
  reads=(); add_run_reads "$part" "$img"
  enter_download
  "$spd" "${pre[@]}" strict_read 1 "${rd[@]}" "${reads[@]}" reset || session_failed
  rc=0
  python3 -I "$root/tools/simg_ranges.py" check "$img" "$rb/$part" || rc=1
  clean_rb "$part"
  exit $rc
  ;;
logo)
  # The logo partition (1 MiB) holds a raw BMP that the bootloader draws at power-on. It is not
  # part of verified boot: vbmeta only covers boot, recovery, system, vendor and the modem.
  # The new logo must have the same header and the same size as the factory one (800x1280,
  # 8 bits, 131 colors): that way the bootloader treats it exactly the same. The rest of the
  # partition is filled with what was already there, so a full, known 1 MiB is written.
  which="${2:-custom}"; size=$((1 << 20))
  [ "$(stat -c %s "$bk/logo.bin" 2>/dev/null || echo 0)" = "$size" ] \
    || { echo "Missing backup/logo.bin (1 MiB): run 'tools/flash.sh backup' first"; exit 1; }
  grep -qs "^$(sum_of "$bk/logo.bin")  " "$bk/SHA256SUMS" \
    || { echo "backup/logo.bin does not match backup/SHA256SUMS: not using it as the reference"; exit 1; }
  mkdir -p "$rb"; new="$root/work/logo-to-write.bin"
  if [ "$which" = original ]; then
    cp "$bk/logo.bin" "$new"
  elif [ "$which" = custom ]; then
    src="$root/assets/brand/logo.bmp"; factory="$pac/s8631e_1g.bmp"
    [ -s "$src" ] || { echo "Missing $src (generate it with: python3 tools/brand.py build inti assets/brand)"; exit 1; }
    n=$(stat -c %s "$factory")
    cmp -s -n "$n" "$factory" "$bk/logo.bin" || { echo "The logo in the backup is not the factory one; check it first"; exit 1; }
    [ "$(stat -c %s "$src")" = "$n" ] || { echo "The new logo is not the same size as the factory one ($n bytes)"; exit 1; }
    cmp -s -n 54 "$src" "$factory" || { echo "The BMP header of the new logo is not identical to the factory one"; exit 1; }
    { cat "$src"; tail -c +"$((n + 1))" "$bk/logo.bin"; } > "$new"
  else
    echo "usage: flash.sh logo [original]"; exit 1
  fi
  [ "$(stat -c %s "$new")" = "$size" ] || { echo "The image to write is not 1 MiB in size"; exit 1; }
  nsum=$(sum_of "$new")
  if [ "$(state_sum logo)" = "$nsum" ]; then echo "The tablet already has the '$which' logo (verified); left untouched."; exit 0; fi
  echo "== Boot logo: '$which' (1 MiB, sha256 ${nsum:0:16})"
  if [ -n "${DRY:-}" ]; then
    echo "DRY: the tablet is not touched. Command that would be run:"
    printf '  spd_dump'; printf ' %s' "${pre[@]}" strict_read 1 "${rd[@]}" read_part logo 0 1M logo.before "${wr[@]}" write_part logo "$new" "${rd[@]}" read_part logo 0 1M logo.after reset; echo
    exit 0
  fi
  echo ">> spd_dump will ask you to type yes. Do not disconnect until it finishes (a few seconds)."
  rm -f "$rb/logo.before" "$rb/logo.after"
  enter_download
  # The partition is read first (link test: if it does not arrive complete, nothing is written).
  if ! "$spd" "${pre[@]}" strict_read 1 "${rd[@]}" read_part logo 0 1M "$rb/logo.before" \
       "${wr[@]}" write_part logo "$new" "${rd[@]}" read_part logo 0 1M "$rb/logo.after" reset; then
    if [ "$(stat -c %s "$rb/logo.before" 2>/dev/null || echo 0)" -lt "$size" ]; then
      echo; echo "The test read failed BEFORE writing: nothing has been written."
      echo "If the tablet is still in download mode: tools/flash.sh reset"; exit 1
    fi
    state_set logo unknown
    echo; echo "The session did not finish cleanly. Run 'tools/flash.sh logo' again or restore the factory one with 'tools/flash.sh logo original'."
    exit 1
  fi
  if cmp -s "$new" "$rb/logo.after"; then
    state_set logo "$which" "$nsum"
    echo "   written and verified: logo = '$which'. The tablet is rebooting."
    rm -f "$rb/logo.before" "$rb/logo.after"
  else
    state_set logo unknown
    echo "   THE READ-BACK DOES NOT MATCH what was written. Run the command again; to restore the factory one: tools/flash.sh logo original"
    exit 1
  fi
  ;;
compare)
  # Read-only. Reads the partitions that a full .pac install rewrites but this script never
  # touches (second-stage bootloader, secure monitor, trusted OS, modem, DSP, GNSS, fastboot
  # logo) and compares each with the file the .pac would write there. If they all match, the
  # vendor's Windows tool would put back what the tablet already holds in those partitions.
  # "compare spl" does the same for the first-stage loader alone, in its own session: it lives
  # in the eMMC boot area, not in a named partition, and this bootloader may refuse to read it.
  # <partition>:<size to read>:<file in the .pac>   (from the <File> list of sp7731e_1h10.xml)
  map=(uboot:1M:u-boot-sign.bin sml:1M:sml.bin trustos:6M:trustos.bin
       w_modem:16M:SC9600_pike2_pubcp_PLD_base_nv_modem.dat w_deltanv:1M:pike2_pubcp_PLD_base_nv_deltanv.bin
       w_gdsp:10M:PIKE2_DM_DSP.bin pm_sys:1M:pike2_cm4.bin gpsgl:1M:gnssmodem.bin gpsbd:1M:gnssbdmodem.bin
       wcnmodem:10M:PM_pike2_cm4.bin fbootlogo:1M:s8631e_1g_fast.bmp)
  [ "${2:-}" = spl ] && map=(splloader:4M:splloader.bin)
  cmpdir="$rb/compare"; mkdir -p "$cmpdir"
  reads=()
  for m in "${map[@]}"; do
    IFS=: read -r p sz f <<< "$m"
    [ -s "$pac/$f" ] || { echo "Missing $pac/$f"; exit 1; }
    rm -f "${cmpdir:?}/${p:?}.bin"
    reads+=(read_part "$p" 0 "$sz" "$cmpdir/$p.bin")
  done
  if [ -n "${DRY:-}" ]; then
    echo "DRY: the tablet is not touched. Command that would be run:"
    printf '  spd_dump'; printf ' %s' "${pre[@]}" strict_read 1 "${rd[@]}" "${reads[@]}" reset; echo; exit 0
  fi
  enter_download
  "$spd" "${pre[@]}" strict_read 1 "${rd[@]}" "${reads[@]}" reset || session_failed
  rc=0
  echo "== Comparison with the files in the .pac"
  for m in "${map[@]}"; do
    IFS=: read -r p sz f <<< "$m"
    n=$(stat -c %s "$pac/$f")
    if [ "$(stat -c %s "$cmpdir/$p.bin" 2>/dev/null || echo 0)" -lt "$n" ]; then echo "   $p: NOT READ"; rc=1
    elif cmp -s -n "$n" "$pac/$f" "$cmpdir/$p.bin"; then echo "   $p: identical to $f ($n bytes)"
    else echo "   $p: DIFFERS from $f"; rc=1
    fi
  done
  echo "The tablet reboots into Android on its own."
  exit $rc
  ;;
state)
  echo "system=$(state_id system) vendor=$(state_id vendor) logo=$(l=$(state_id logo); [ "$l" = unknown ] && echo "factory (untouched)" || echo "$l")"
  ;;
reset)
  # The reset command carries no data, so it works whether or not transcode is disabled.
  "$spd" --wait 20 reset
  ;;
*)
  sed -n '2,22p' "$0"; exit 1 ;;
esac
