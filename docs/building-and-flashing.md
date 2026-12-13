# Building and flashing

This guide goes from a fresh clone to a tablet running the final stage. Read
[the compatibility section of the README](../README.md#will-it-work-on-your-tablet) first: the
tools only accept one exact firmware file, and everything was tested on a single unit.

## 1. Requirements

A Linux machine with about 8 GB of free disk space and these packages (Debian/Ubuntu names):

```sh
sudo apt install python3 e2fsprogs gcc make git curl libusb-1.0-0-dev adb
```

| Needed for | Tools |
|---|---|
| Unpacking and building | `python3`, `debugfs`, `e2fsck`, `dumpe2fs` (e2fsprogs) |
| `--pac` | `gcc` (builds a small CRC helper on first use) |
| Flashing from Linux | `gcc`, `make`, `git`, libusb-1.0 headers, `adb` |
| Rebuilding overlays or the launcher (optional) | `aapt`, `apksigner`, `zipalign`, `keytool`, `unzip` |
| Regenerating the logo and animation (optional) | Python packages `pycairo` and `Pillow` |

Development was done on Ubuntu 26.04 with e2fsprogs 1.47 and Python 3.14.

## 2. Unpack the stock firmware

```sh
tools/prepare.sh /path/to/S960-7731e-V2.0.pac
```

The script checks the file's size and SHA-256, then creates:

- `extracted/pac/`: the 26 images inside the `.pac`, as shipped;
- `extracted/raw/system.ext4.img` and `vendor.ext4.img`: the two filesystems, expanded;
- two APKs copied out of the system image, used only when rebuilding overlays.

Nothing under `extracted/` is ever modified. Every build starts again from these files.

## 3. Fetch the third-party pieces

```sh
tools/fetch_third_party.sh
```

This downloads the official Lawnchair 1.2.0.1884 APK (checked against a pinned SHA-256) and
clones, patches and builds `spd_dump`. If you only want to build images and not flash from Linux,
`tools/fetch_third_party.sh lawnchair` is enough.

## 4. Build

```sh
python3 -I build.py 10 --pac
```

Stages are `1 2 3a 3b 4 5 6 7 8 9 10`; each one includes all the earlier ones. For every stage
the script copies the pristine images to `work/`, applies the three lists in `config/` and the
stage's patches, and then verifies the result:

- `e2fsck -fn` must report a clean filesystem;
- the tail of each partition (the AVB hashtree and footer) must be byte-identical to the stock one;
- the sparse image is expanded again and must still pass `e2fsck`.

The output goes to `out/<stage>/`:

| File | Content |
|---|---|
| `system.img`, `vendor.img` | Flashable sparse images |
| `MANIFEST.txt` | Every change in the stage, with its stage number and reason |
| `S960-7731e-V2.0-min<stage>.pac` | With `--pac`: the stock `.pac` with `system`, `vendor` and, from stage 6, the boot logo replaced |

Two builds of the same stage are not byte-identical, because `debugfs` stamps the current time on
the inodes it touches. The content is the same.

### Changing what gets built

- **Locale and time zone:** the `ro.product.locale` and `persist.sys.timezone` lines in
  `config/props.txt`.
- **Keeping an app or a service:** delete its line from `config/remove.txt` or
  `config/services_off.txt`. Each line states why it is there.
- **Theme:** edit `overlays/` and run `tools/build_overlays.sh`. The launcher is rebuilt with
  `tools/build_lawnchair.sh`, and the logo and boot animation with `tools/brand.py`.

`build.py` pins the SHA-256 of every prebuilt file it installs. The first run of
`tools/build_overlays.sh` generates a signing key of your own in `keys/`, so the files it produces
will not match those pins: update the hashes in `build.py` after rebuilding. Android 8.1 does not
check which key a preinstalled overlay is signed with, so any key works.

## 5. Flash from Linux

This is the route that was tested. `tools/flash.sh` writes only `system`, `vendor` and `logo`. It
never writes bootloaders, `boot`, `vbmeta` or the calibration partitions.

### Before you start

1. Install the udev rule so that `spd_dump` can reach the device without root:

   ```sh
   sudo cp tools/80-spreadtrum.rules /etc/udev/rules.d/
   sudo udevadm control --reload
   ```

2. On the tablet, enable USB debugging and authorize the computer (tick "Always allow").
3. Connect the tablet directly to the computer. The script puts it into download mode by itself
   with `adb reboot autodloader`.

### Steps

```sh
tools/flash.sh backup            # 1. read-only: calibration, boot, recovery, vbmeta, logo -> backup/
tools/flash.sh verify original   # 2. read-only, ~8 min: confirms the tablet holds the stock images
DRY=1 tools/flash.sh write 10    # 3. shows what would be written, without touching the tablet
tools/flash.sh write 10          # 4. writes system and vendor, then reads them back
tools/flash.sh logo              # 5. writes the boot logo, then reads it back
```

1. **Back up.** `backup/` holds the radio calibration and the Wi-Fi and Bluetooth addresses of
   *your* unit. They cannot be regenerated. Copy the folder somewhere safe and never publish it.
2. **Verify.** If the tablet's `system` and `vendor` match the stock images, the script records
   that, and step 4 only has to write the blocks that differ (a few MiB instead of 1.5 GB). If
   they do not match, stop: your tablet does not run the firmware this project was built against.
3. **Dry run.** Prints the exact `spd_dump` command. With `DRY=1` no command reaches the tablet.
4. **Write.** `spd_dump` asks you to type `yes` before each partition. Do not disconnect until it
   finishes. Before writing, the script reads 16 MiB as a link test and aborts if that fails;
   after writing, it reads back what it wrote and records the new state only if it matches.
5. **Logo.** Stored in its own partition, outside verified boot. The new file keeps exactly the
   format of the stock one.

On the test unit the stages were written one at a time, each as a delta from the previous one. A
direct jump from the stock images to stage 10 uses the same mechanism but was not exercised as a
single write. A full-image write (`write <stage> full`) was never needed and is untested.

### After flashing

The tablet boots with your data intact. The build number in Settings ends in `-min10`.

The new defaults (language, time zone, night mode, the launcher's permission) only apply to a
device without data, so finish with a factory reset from **Settings > System > Reset options**.
Back up anything you need first.

### Going back

```sh
tools/flash.sh write original    # stock system and vendor
tools/flash.sh logo original     # stock boot logo, from backup/
```

Any earlier stage you have built can be written the same way (`tools/flash.sh write 8`).

### If a session fails

- `tools/flash.sh reset` takes the tablet out of download mode.
- `tools/flash.sh verify <stage>` tells you, read-only, what the partitions contain now.
- If the tablet no longer boots into Android, power it off, start the script and connect the USB
  cable while holding a volume key. This manual way into download mode was never tested on the
  test unit.

## 6. Flash the rebuilt `.pac` (untested)

`out/10/S960-7731e-V2.0-min10.pac` is the stock `.pac` with three files replaced. It was checked
on the PC only: the builder reproduces the stock `.pac` byte for byte when nothing is replaced,
and the rebuilt file unpacks again with the expected sizes and checksums.

Installing it with the vendor's Windows tool (ResearchDownload or UpgradeDownload) has not been
tried. Unlike `tools/flash.sh`, that tool rewrites the partition table, the bootloaders and every
image, and erases all data. Leave its options at their defaults: the `.pac` asks it to preserve
the calibration partitions. Keep your `backup/` folder regardless.

Before trying it, check from Linux that the tablet already holds the same low-level firmware
the `.pac` would write. Both commands only read:

```sh
tools/flash.sh compare       # second-stage bootloader, secure monitor, trusted OS, modem, DSP, GNSS
tools/flash.sh compare spl   # first-stage loader, in a session of its own
```

On the test unit all twelve were byte-identical, as were `boot`, `recovery` and `vbmeta`. If any
of them differs on yours, the tablet was not built from this firmware and the `.pac` should not
be installed on it.

On the test unit the partition table has no `persist` partition, which the `.pac` defines in the
middle of the table. If the vendor tool repartitions, every partition after it moves; the `.pac`
contains an image for each of them.

## 7. Checking the result

```sh
adb shell getprop ro.build.display.id        # VA110_T1_191010-min10
adb shell getprop ro.boot.verifiedbootstate  # green
adb shell getprop ro.pr3550.version          # 1.0
tools/check_ui.sh 10                          # status, overlays, screenshots -> reports/ui/
tools/measure.sh 10-final                     # memory, processes, boot time -> reports/10-final/
python3 -I tools/report.py                    # comparison table -> reports/summary.md
```

`reports/` can contain your device's serial number, account names and network names. It is
ignored by git for that reason.
