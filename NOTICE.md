# Third-party notices

The code, configuration, overlay sources, emblem, boot logo and boot animation in this repository
are original work released under the MIT license (see `LICENSE`). The items below are not.

## The base firmware is not included

This project modifies the stock firmware `S960-7731e-V2.0.pac`. That file, and everything
extracted from or built out of it (the images in `extracted/`, `out/` and any rebuilt `.pac`),
contains proprietary software from Google, Unisoc and the device vendors. None of it is in this
repository and none of it is covered by the MIT license. You need your own copy of the firmware;
`tools/prepare.sh` checks its SHA-256 and unpacks it locally.

## Lawnchair (GPL-3.0)

`assets/launcher/Lawnchair.apk` and `assets/stage7/Lawnchair.apk` are modified builds of
[Lawnchair](https://github.com/LawnchairLauncher/lawnchair) 1.2.0.1884, which is licensed under
the GNU General Public License v3.0. They remain under that license.

- **Corresponding source:** the upstream repository at tag `1.2.0.1884`. The upstream binary is
  the release asset `Lawnchair-1.2.0.1884.apk`
  (SHA-256 `47525c98210fe738414ec2d77d170a51f0ced55ed624499ae2ab9cf804d4865d`).
- **Modifications:** made directly on that binary, not on the source, by `tools/build_lawnchair.sh`
  (which uses `tools/apk_dex_default.py`, `tools/axml_patch.py`, `tools/axml_retag.py` and
  `tools/apk_replace.py`). Running that script on the upstream APK reproduces them:
  - the default value of the `pref_theme` preference is changed from light to dark, in
    `classes.dex` and in `res/xml/launcher_theme_preferences.xml`;
  - in `assets/launcher/Lawnchair.apk` only, the `LAUNCHER` category is removed from the manifest,
    so that the launcher does not list itself as an app.
- **Signature:** because the content changed, both files are signed with this project's own key
  instead of the upstream one.

## spreadtrum_flash (public domain)

`tools/flash.sh` drives `spd_dump` from
[ilyakurdyukov/spreadtrum_flash](https://github.com/ilyakurdyukov/spreadtrum_flash), released into
the public domain. It is not included: `tools/fetch_third_party.sh` clones commit
`3d0582579f3521f35a4937b2e871312e4dd6c308`, applies `tools/patches/spd_dump-local.patch` and
builds it. The patch makes writes check every reply from the device, allows more time at the
start and end of a write, and adds a strict read mode.

## Layouts taken from the firmware's own apps

An Android 8.1 overlay can only replace a layout with a file compiled against the target app's
resource identifiers, so three of the prebuilt overlays carry modified copies of layout files
from the firmware's Settings and SystemUI packages (AOSP layouts as shipped by the vendor):

- `overlays/systemui/prebuilt-layout/keyguard_status_bar.xml` and `status_bar_expanded.xml`,
  compiled layouts from SystemUI with two view tags renamed. They are packed into
  `assets/overlays/Pr3550SystemUI.apk`.
- The Settings layouts listed in `overlays/settings/layout-patches.txt`, with a few color
  attributes changed. They are not stored as files here; they are inside
  `assets/overlays/Pr3550Settings.apk` and `assets/stage7/Pr3550Settings.apk`.

## Android

The overlays replace resources of the Android Open Source Project framework (Apache-2.0) by
name and reference its public resource identifiers. Android, Google Play and Chrome are
trademarks of Google LLC. This project is not affiliated with Google, Unisoc, DEXP, DIGMA or
the Lawnchair project.
