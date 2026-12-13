# How it works

Notes on the method, on what Android 8.1 does and does not allow, and on what was found on the
test tablet. The scripts carry the details in their header comments; this is the overview.

## Editing the stock images in place

The firmware uses Android Verified Boot 2.0 and the bootloader is locked, so a rebuilt `system`
image would normally be rejected. On this firmware three things make in-place editing possible:

- The kernel is built without dm-verity, and the device tree mounts `system` and `vendor` with
  no verification flag. Nothing checks the *content* of those partitions at boot.
- The AVB hashtree and footer sit after the filesystem, at the end of each partition. The edits
  keep those bytes exactly as shipped.
- `boot` and `vbmeta` are not touched at all.

Stage 1 exists to test this with a harmless change (the build label). The tablet booted, and at
every later stage it still reported `ro.boot.verifiedbootstate=green` with the bootloader locked.

The filesystems are edited without root using `debugfs` (`tools/ext4_edit.py`): files are
removed, added or replaced with their owner, mode and SELinux label set explicitly, and the
result must pass `e2fsck -fn`. `tools/img2simg.py` then writes a sparse image with the same
conventions as the vendor's: `RAW` chunks for blocks in use, `DONT_CARE` for free ones, and the
partition tail copied from the stock image.

`tools/pac_build.py` rebuilds the `.pac` container (format `BP_R1.0.0`): it replaces files,
fixes sizes and offsets and recomputes the two CRC16 values. With nothing replaced it reproduces
the stock file byte for byte, which is how the format handling was validated. It can also
replace the two header strings the vendor's download tool shows as the package title (alias and
product version); `build.py` uses that so a rebuilt package does not present itself as the stock
one.

## Flashing only what changed

`tools/flash.sh` drives `spd_dump` in Spreadtrum download mode. Because the bootloader skips
`DONT_CARE` chunks and does not erase the partition first, a sparse image that marks only the
changed blocks as `RAW` updates a 1.3 GB partition in seconds (`tools/simg_delta.py`).

Safeguards around every write:

- `work/device_state` records which image was last verified on each partition, by SHA-256. A
  delta is only used when that exact image is still on disk.
- Each session starts with a test read and ends with a read-back of every range written. The new
  state is recorded only if the read-back matches.
- `spd_dump` asks for a typed `yes` before each partition.

The bootloader's download mode has quirks that cost time to find. It ignores the loaders sent to
it and uses its own; it has three packet buffers and loses one for every command it does not
know, after which reads return zeros; and packets are limited to 64 KiB. They are listed at the
top of `tools/flash.sh`. The local patch for `spd_dump` makes writes check each reply from the
device, which the upstream tool did not do at the pinned commit.

## Theming Android 8.1 without the platform key

SystemUI and Settings are signed with the vendor's platform key, so they cannot be replaced. The
theme is done with static runtime resource overlays in `/vendor/overlay`, which Android trusts
because of where they are installed. What was learned along the way:

- Overlays that target the framework (`android`) are applied natively at boot. Overlays for
  other packages are applied later by the overlay manager.
- That is too late for `SettingsProvider`, which reads its defaults once, on first boot. An
  overlay for its default animation scales had no effect and was removed in stage 9. The default
  the window manager actually reads is a framework value, and it exists only for app transitions.
- An overlay cannot add resources of its own: Android 8.1 drops every entry that does not
  replace one in the target. Everything is a literal value or a framework reference.
- Replacing a layout requires a file compiled against the target app's resource identifiers.
  The build takes the app's own compiled layout and patches attributes in the binary XML
  (`tools/axml_patch.py`).
- This firmware ignores overlays installed over adb, so a theme change can only be tested by
  flashing.
- Night mode is switched on by default through a framework value, and the framework's
  settings-style themes are redefined as dark for night mode. Android 8.1 computes notification
  colors for a light background, so notifications are left alone.

Declaring the tablet Wi-Fi only (`ro.radio.noril`) exposed a vendor bug: two SystemUI layouts use
a custom carrier-text view that crashes on a configuration change when there is no radio. The
SystemUI overlay replaces both layouts with that view turned into a plain `LinearLayout`.

## A launcher that behaves like a factory one

Lawnchair 1.2.0.1884 is the last release that runs on Android 8.1; the 15 beta crashes on start.
Installing its APK is not enough for it to feel built in, so:

- it lives in `/system/priv-app`, with the one privileged permission it needs
  (`BIND_APPWIDGET`) declared in `/system/etc/permissions`;
- the stock launcher is removed, which leaves it as the only home app and therefore the default;
- its storage permission is granted through `/system/etc/default-permissions`, the mechanism
  Google's own apps use, so it never prompts on first boot;
- the `LAUNCHER` category is removed from its manifest, so it does not list itself as an app;
- its default theme is changed to dark. That default lives in the code, out of reach of an
  overlay, so `tools/apk_dex_default.py` changes the constant in `classes.dex`.

The last two changes modify the APK, which is therefore re-signed. `tools/build_lawnchair.sh`
reproduces them from the upstream file.

## Findings on the test unit

- **2 GB of RAM treated as 1 GB.** The firmware sets `ro.config.low_ram=true`, inherited from
  the 1 GB tablets it was ported from. `MemTotal` on the device is 1,966,488 kB.
- **The tablet holds exactly this firmware.** Both bootloader stages, the secure monitor, the
  trusted OS, the modem, the DSP and the GNSS and connectivity firmware were read from the unit
  and are byte-identical to the files in the `.pac`, as are `boot`, `recovery` and `vbmeta`.
- **Mixed firmware.** `system` identifies as DEXP VA110 and `vendor` as DIGMA Optima 1028 3G.
  `recovery` carries a device tree for a different board variant than `boot`; it still boots.
- **No `persist` partition.** The `.pac` defines 32 partitions and the tablet had 31. Android
  stores the OEM-unlock switch and factory-reset protection there, so neither worked on this
  unit as delivered. Installing the full `.pac` with the vendor's Windows tool is expected to
  create it; after the one install done so far this was not checked on the device.
- **Unstable adb link.** With Android running, the adb connection drops in bursts. The cause was
  not found. Download mode showed no errors. `tools/adbr.sh` and `tools/measure.sh` retry.
- **Chrome is the WebView engine**, which is why it stays.

## Measurements

Taken with `tools/measure.sh` five minutes after a clean reboot. Memory in MB. "System floor" is
native processes plus `system_server` plus persistent apps, the part that depends on the firmware
and not on what the user has open.

| | Stage 2 | 3a | 3b | 4 | 5 | 6 | 8 | 8, after a factory reset |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Boot to home screen (s) | 21.1 | 21.0 | 20.2 | 20.3 | 20.8 | 21.2 | 21.5 | 20.8 |
| System floor | 357 | 339 | 356 | 342 | 368 | 371 | 348 | 323 |
| Available memory | 1412 | 1414 | 1420 | 1395 | 1366 | 1397 | 1379 | 1364 |
| User-space processes | 102 | 95 | 82 | 97 | 95 | 94 | 95 | 94 |
| Init services running | 70 | 65 | 63 | 64 | 64 | 64 | 64 | 64 |
| Installed packages | 115 | 115 | 102 | 100 | 100 | 103 | 103 | 94 |

How to read it:

- Each column is a single run. Differences of 10 to 15 MB in the floor between runs of the same
  image are normal, so the memory rows show no reliable saving.
- The stock firmware and stage 1 were measured with an earlier method (no reboot, no fixed
  wait) and are left out because they are not comparable. The stock firmware had 136 packages
  (one of them installed by the tester) and 70 init services.
- Until the factory reset the tablet carried the tester's apps and data. The last column is the
  only one from a device without them.
- During the stage 3b run the Play Store was updating Chrome.
- Stages 7, 9 and 10 were not measured.

## What was ruled out

A newer Android version was considered and not attempted. The kernel is a 32-bit 4.4.83 with no
source available, and the GPU, Wi-Fi and Bluetooth drivers are modules built for exactly that
kernel. A generic system image would also lose the certified device identity that keeps Google
Play working without registration.
