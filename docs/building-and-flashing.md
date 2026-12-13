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
| `pr3550-min-<version>-S960-7731e-V2.0.pac` | With `--pac`: the stock `.pac` with `system`, `vendor` and, from stage 6, the boot logo replaced, and with its own package title. For a stage other than the last one, `<version>` is `stage<N>` |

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

## 6. Flash the rebuilt `.pac`

`out/10/pr3550-min-1.0-S960-7731e-V2.0.pac` is the stock `.pac` with three files replaced. On
the PC, the builder reproduces the stock `.pac` byte for byte when nothing is replaced, and the
rebuilt file unpacks again with the expected sizes and checksums.

A stage 10 `.pac` was installed once on the test unit with the vendor's Windows tool
(ResearchDownload R24.0.0003, default options): the tool finished with `Passed` after 184 s, its
last step being `Persist`, and the tablet was in use afterwards. The tablet's partitions were
not read back from Linux after that install, so two things are unconfirmed: that the `persist`
partition now exists, and that the calibration data came through unchanged.

Unlike `tools/flash.sh`, the Windows tool rewrites the partition table, the bootloaders and
every image, and erases all data. Leave its options at their defaults: the `.pac` asks it to
preserve the calibration partitions. Keep your `backup/` folder regardless.

### What you need on the Windows PC

The download tool and its USB driver are Unisoc software. They are not part of this repository
and are not redistributed here; they are usually obtained from the device vendor or from
firmware sites, often repacked. The tester's copies were:

| Package | Contents | Size | SHA-256 |
|---|---|---|---|
| `SPD_Driver_R4.24.2705.zip` | USB driver 4.24.27.145, dated 2024-07-01 | 8,929,184 bytes | `68395b1dd1e96c8458606a29e222ad4905e3ad22d1085ab6be42f867fba5db7c` |
| `SPD_Research_Tool_R24.0.0003.zip` | ResearchDownload R24.0.0003 | 5,949,077 bytes | `90fcb038386aca2087b977b653684d88b10c068e2413bb62dcfe5c31878c55e2` |

A zip from another source has a different checksum even when the programs inside are the same,
so compare the files that matter:

| File inside the zip | Size | SHA-256 |
|---|---|---|
| `ResearchDownload.exe` | 3,048,960 bytes | `3ec4de9a64660127bbb2c46d52649903bc26ada31edbc1a4b9607872a93c163f` |
| `DriverSetup.exe` | 1,937,920 bytes | `542793889aadbdb3f2aa3f7abf897e0a0848a5b7af60ee15bc1a756a2bdadbbe` |
| `Drivers/amd64/sprdvcom.sys` | 50,272 bytes | `fdf3ea4d0183d5d4415e93bc4ccf7319976abb37e3646027beef6fbbd775ef4d` |

On Windows, `certutil -hashfile <file> SHA256` prints the checksum. The driver files are signed:
their catalogs name the Microsoft Windows Hardware Compatibility Publisher, and Windows checks
that when it installs them. `ResearchDownload.exe` and `DriverSetup.exe` carry no signature, so
a checksum is the only way to tell one copy from another.

### Steps

1. Install the USB driver (`DriverSetup.exe` in the driver package).
2. Start `ResearchDownload.exe` and load the `.pac`. The window title must show the package
   title given below.
3. Change no option and untick no file.
4. Press start. The tool waits for the device.
5. Put the tablet in download mode: from Android, `adb reboot autodloader`, which is how it was
   always entered from Linux. With the tablet off, holding a volume key while plugging the cable
   in should also work; that was not tried from Linux.
6. Keep the cable connected until the tool shows `Passed`. The screen stays black meanwhile. The
   first boot afterwards takes longer than usual.

The tool shows the package title in its window as `<alias> : <product version>`. `build.py`
writes its own (`PR3550_1280X800 : pr3550-min 1.0 S960-7731e-V2.0 Android 8.1` for the final
stage) in place of the stock strings; the product name, which the tool matches against the
configuration inside the `.pac`, is left alone.

The package installed in the test above was built from an earlier commit. It still carried the
stock title, and its credits file (`/system/etc/pr3550-release.txt`) had other wording and the
previous repository address. A package built from the current code has not been loaded in the
tool. The title changes only those two header strings and the header checksum.

Two builds of the same stage are not bit-identical: the filesystem timestamps change on every
run (the superblock write time, the times of the files the build adds and the deletion times of
the ones it removes). Compared block by block, nothing else differed between two builds of the
same code.

Before installing, check from Linux that the tablet already holds the same low-level firmware
the `.pac` would write. Both commands only read:

```sh
tools/flash.sh compare       # second-stage bootloader, secure monitor, trusted OS, modem, DSP, GNSS
tools/flash.sh compare spl   # first-stage loader, in a session of its own
```

On the test unit all twelve were byte-identical, as were `boot`, `recovery` and `vbmeta`. If any
of them differs on yours, the tablet was not built from this firmware and the `.pac` should not
be installed on it.

On the test unit the partition table had no `persist` partition, which the `.pac` defines in the
middle of the table. If the vendor tool repartitions, every partition after it moves; the `.pac`
contains an image for each of them.

After a Windows install `tools/flash.sh` no longer knows what the tablet holds. Delete
`work/device_state` (or run `tools/flash.sh verify <stage>`, which reads both partitions back and
records the result) before the next `write`, so that it does not compute a delta against a stale
base.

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
