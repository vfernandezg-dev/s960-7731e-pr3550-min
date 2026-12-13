# pr3550-min: minimal Android 8.1 firmware for the S960-7731E-V2.0 tablet

Tools and configuration that turn the stock Android 8.1 firmware of the **S960-7731E-V2.0**
tablet board (Unisoc SC7731E, sold as the TRILCE PR3550) into a lean, dark-themed system with a
clean launcher, by editing the stock images in place.

No root, no bootloader unlock and no re-signing are involved. `boot` and `vbmeta` are never
touched, verified boot stays green, and Google Play keeps reporting the device as certified.

<p>
  <img src="docs/img/home.png" width="260" alt="Home screen of the finished firmware">
  <img src="assets/brand/preview_animation.gif" width="260" alt="Boot animation">
</p>

*Left: the home screen at stage 8 on the test tablet (WhatsApp was installed by the tester).
Right: the boot animation.*

> **This repository contains no firmware.** The stock firmware is proprietary, so you need your
> own copy of `S960-7731e-V2.0.pac`. The tools here unpack it, apply the changes and rebuild a
> flashable `.pac`. See [NOTICE.md](NOTICE.md).

## What changes

| | Stock firmware | pr3550-min 1.0 |
|---|---|---|
| Installed packages | 136 as measured (one installed by the tester) | 94 on a clean install of stage 8 |
| Free space in `/system` | 17 MiB | 466 MiB |
| Memory profile | Android Go (`low_ram`), although the board has 2 GB | Normal Android 8.1 |
| Screen density | 213 dpi, phone-style layouts | 160 dpi, 10" tablet layouts |
| Launcher | Launcher3 Go | Lawnchair 1.2, built in as the only launcher |
| Theme | Light | Night mode by default: Settings, quick settings, launcher |
| Boot logo and animation | Vendor and "Android Go edition" | Custom emblem, no text |
| Default locale and time zone | `ru-RU`, Moscow | `es-PE`, Lima (one line each to change) |
| Telephony | Dialer, SMS, SIM tools, dual-SIM stack | Removed; device declared Wi-Fi only |
| Debug and factory services | Running | Disabled |

What stays exactly as shipped: bootloaders, `boot`, `recovery`, `vbmeta`, the modem and all
calibration (NV) partitions, the kernel, the Google core (Play Services, Play Store, Chrome as
the WebView engine) and the device identity (`DEXP VA110`), which is what Google certifies.

Memory use at idle does not drop much. Android, `system_server` and Play Services set the floor,
and the measured differences between stages are within the noise of a single run. What you get is
fewer packages and processes, more storage, tablet layouts and a cleaner system. The numbers are
in [docs/how-it-works.md](docs/how-it-works.md#measurements).

## Will it work on your tablet?

Only if all of this is true:

- The board is silk-screened `S960-7731E-V2.0` (10.1" 1280x800 panel, 2 GB RAM, 16 GB storage).
- It runs, and boots with, exactly this firmware:

  ```
  S960-7731e-V2.0.pac   1,660,130,384 bytes
  SHA-256  f72e4cd367444e5fba6e4723e1912c85415868b3a10660038c0c9796545227f4
  ```

`tools/prepare.sh` refuses any other file. Everything here was developed and tested on **one**
physical unit. Flashing firmware can leave a device unable to boot; you do this at your own risk.

## Quick start

On a Linux machine with `python3`, `e2fsprogs` (`debugfs`, `e2fsck`, `dumpe2fs`), `gcc`, `make`,
`git`, `curl`, the libusb-1.0 development headers and `adb`:

```sh
git clone https://github.com/vfernandezg-dev/s960-7731e-pr3550-min.git
cd s960-7731e-pr3550-min
tools/prepare.sh /path/to/S960-7731e-V2.0.pac   # verify and unpack the stock firmware
tools/fetch_third_party.sh                      # Lawnchair APK and the spd_dump flashing tool
python3 -I build.py 10 --pac                    # build the final stage and its .pac
```

The result is in `out/10/`: `system.img`, `vendor.img`, `MANIFEST.txt` (every change, with its
reason) and `pr3550-min-1.0-S960-7731e-V2.0.pac`.

There are two ways to install it:

- **From Linux with `tools/flash.sh`** (the route used for every stage). It writes only
  `system`, `vendor` and `logo`, only the blocks that differ, and reads back everything it wrote.
- **With the rebuilt `.pac`** and the vendor's Windows tool (ResearchDownload / UpgradeDownload).
  Done once on the test unit. It rewrites every partition and erases all data.

Both are described step by step in [docs/building-and-flashing.md](docs/building-and-flashing.md).
Read it before connecting the tablet.

## Stages

The build is cumulative: stage *N* contains every earlier stage. Each one was flashed to the
tablet, booted and checked before the next was written, and any stage can still be rebuilt.

| Stage | Change |
|---|---|
| 1 | Build label only. Proves that the bootloader accepts an edited `system`. |
| 2 | Preinstalled apps removed; `es-PE` and Lima by default; A-GPS server set to Google's. |
| 3a | Debug logging and factory-test services no longer start. |
| 3b | Telephony apps removed; device declared Wi-Fi only. |
| 4 | Normal memory profile instead of Android Go (`ro.config.low_ram=false`). |
| 5 | Screen density 213 to 160. |
| 6 | Lawnchair as the system launcher, boot animation, accent color, wallpaper, dark quick settings. |
| 7 | Night mode by default, dark Settings, dark launcher, fix for a SystemUI crash. |
| 8 | Launcher behaves like a factory one: no permission prompt, no app entry of its own. |
| 9 | App transitions at 0.5x by default. |
| 10 | Internal credits (a text file and three properties; nothing on screen). |

Every removal, disabled service and property lives in three plain-text lists, each line with its
stage and its reason: [`config/remove.txt`](config/remove.txt),
[`config/services_off.txt`](config/services_off.txt) and [`config/props.txt`](config/props.txt).
To keep something, delete its line and rebuild.

## What was tested, and what was not

Tested on the device, stage by stage:

- Boot to the home screen, verified boot state `green`, bootloader still locked, build
  fingerprint unchanged, no app crashes in the log.
- Play Store reporting the device as Play Protect certified (checked at stages 2, 3b and 5 to 10).
- Wi-Fi with Internet access, audio, both cameras detected.
- A read-only comparison of the tablet's bootloader stages, modem, DSP and GNSS firmware with
  the files in the `.pac` (`tools/flash.sh compare`): all identical.
- A factory reset on stage 8: setup wizard in Spanish, `es-PE`, Lima time, night mode, Lawnchair
  as the default home with its permission already granted.
- Installing a rebuilt stage 10 `.pac` with the vendor's Windows tool (ResearchDownload
  R24.0.0003): the tool finished with `Passed` after 184 s and the tablet was in use afterwards.
  That package was built from an earlier commit; see the last item below.

Not tested:

- The state of the tablet after that Windows install was not read back from Linux: whether the
  tool created the `persist` partition and kept the calibration data is unconfirmed.
- A `.pac` built from the current code in the Windows tool. The one installed differs from it
  in three things: it carried the stock package title (two header strings and the header
  checksum), its credits file had other wording and the previous repository address, and its
  filesystem timestamps, which change on every build.
- A full-image write with `tools/flash.sh`. Every write so far was a block delta.
- A factory reset on stages 9 and 10. They were flashed over the reset stage 8.
- A GPS position fix and Bluetooth pairing. Both services start; neither was exercised.
- Entering download mode with the hardware keys. It was always entered with `adb reboot autodloader`.

Known limits:

- Android 8.1 has no system-wide dark mode. Notifications, a few Settings sub-screens, the file
  picker and permission dialogs stay light.
- Only app transitions are sped up. Android 8.1 has no configurable default for the other two
  animation scales.
- The fastboot-mode logo is left as shipped.
- The modem on the test unit works. Telephony is switched off by choice; to keep it, remove the
  stage `3b` lines from the three lists (not tested).

## Repository layout

```
build.py              builds the images of a stage from the unpacked stock firmware
config/               what is removed, disabled and changed, one line each, with the reason
overlays/             sources of the theme overlays
assets/               prebuilt overlays, the modified launcher, boot logo and boot animation
tools/                unpacking, ext4 editing, sparse images, .pac rebuild, flashing, measuring
docs/                 build and flashing guide, how it works, findings and measurements
```

## Credits and license

Written by **vfernandezg**, with **Claude (Anthropic)** as co-author. See [AUTHORS](AUTHORS).

The project's own code and assets are under the [MIT license](LICENSE). The bundled launcher is
a modified build of Lawnchair and stays under GPL-3.0; that and the other third-party pieces are
described in [NOTICE.md](NOTICE.md).

This project is not affiliated with Google, Unisoc, DEXP, DIGMA or the Lawnchair project.
