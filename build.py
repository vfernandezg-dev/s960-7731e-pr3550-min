#!/usr/bin/env python3
"""Build the system/vendor images of a stage from the original firmware images.

Usage:  python3 -I build.py <stage> [--pac]
        stages: 1, 2, 3a, 3b, 4, 5, 6, 7, 8, 9, 10   (each one includes all earlier ones)
        --pac: also build the complete .pac of that stage (system, vendor and, from stage 6
               on, the custom boot logo)

Always starts from extracted/raw/*.ext4.img (which are never modified), applies
config/remove.txt, config/services_off.txt, config/props.txt and the patches of the stage,
verifies the result and writes the flashable sparse images to out/<stage>/ together with a
MANIFEST.txt listing every change.

Author: vfernandezg.  Co-author: Claude (Anthropic).  See AUTHORS.
"""
import hashlib
import os
import re
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(ROOT, "tools"))
from ext4_edit import Image, edit_props  # noqa: E402

STAGES = ["1", "2", "3a", "3b", "4", "5", "6", "7", "8", "9", "10"]
# Title of the rebuilt .pac, shown by the vendor's download tool as "<alias> : <product version>".
# The stock strings describe the unmodified firmware, so a rebuilt package gets its own.
VERSION = "1.0"
PAC_ALIAS = "PR3550_1280X800"


def pac_product_version(stage):
    what = VERSION if stage == STAGES[-1] else f"stage {stage}"
    return f"pr3550-min {what} S960-7731e-V2.0 Android 8.1"


def pac_file_name(stage):
    what = VERSION if stage == STAGES[-1] else f"stage{stage}"
    return f"pr3550-min-{what}-S960-7731e-V2.0.pac"
PARTS = ("system", "vendor")
RAW = {p: os.path.join(ROOT, "extracted", "raw", f"{p}.ext4.img") for p in PARTS}
SPARSE = {p: os.path.join(ROOT, "extracted", "pac", f"{p}.img") for p in PARTS}


def parse_config(name, upto):
    rows = []
    with open(os.path.join(ROOT, "config", name)) as f:
        for n, line in enumerate(f, 1):
            body, _, why = line.partition("#")
            body = body.strip()
            if not body:
                continue
            parts = body.split(None, 2 if name == "remove.txt" else 3)
            stage, part = parts[0], parts[1]
            if stage not in STAGES or part not in PARTS:
                sys.exit(f"config/{name}:{n}: unknown stage or partition: {body}")
            if STAGES.index(stage) <= STAGES.index(upto):
                rows.append((stage, part, parts[2:], why.strip()))
    return rows


# ---- patches that are more than a deletion or a property ------------------------------
def patch_supl(images, notes):
    """A-GPS: Chinese SUPL server -> Google's."""
    img = images["vendor"]
    old = img.read("/etc/supl.xml").decode("utf-8")
    new = old.replace('VALUE="supl.qxwz.com"', 'VALUE="supl.google.com"')
    if new == old:
        sys.exit("supl.xml: supl.qxwz.com not found")
    img.write_file("/etc/supl.xml", new.encode("utf-8"))
    notes["vendor"].append("edited /etc/supl.xml: SERVER-ADDRESS supl.qxwz.com -> supl.google.com")


def _add(images, notes, part, path, src, like, why, sha256=None, stage="6"):
    """Copy a file from the PC into the image (new file: attributes of `like`; existing: keeps its own)."""
    with open(os.path.join(ROOT, src), "rb") as f:
        data = f.read()
    got = hashlib.sha256(data).hexdigest()
    if sha256 and got != sha256:
        sys.exit(f"{src}: sha256 {got} is not the expected one ({sha256})")
    existed = images[part].exists(path)
    images[part].write_file(path, data, like=like)
    notes[part].append(f"{'replaced' if existed else 'added'} {path} ({len(data)} bytes, sha256 {got[:16]}, from {src})   [stage {stage}] {why}")


# Official APK from github.com/LawnchairLauncher/lawnchair (release 1.2.0.1884), signed by its author
# (certificate SHA-256 47ac9263...256120a7). It is the last version that works on Android 8.1.
# Not stored in this repository: tools/fetch_third_party.sh downloads it and checks this hash.
LAWNCHAIR = ("third_party/lawnchair/Lawnchair-1.2.0.1884.apk",
             "47525c98210fe738414ec2d77d170a51f0ced55ed624499ae2ab9cf804d4865d")
LAWNCHAIR_PERMS = b"""<?xml version="1.0" encoding="utf-8"?>
<!-- The only privileged permission Lawnchair requests: binding widgets without asking, like the factory launcher. -->
<permissions>
    <privapp-permissions package="ch.deletescape.lawnchair">
        <permission name="android.permission.BIND_APPWIDGET"/>
    </privapp-permissions>
</permissions>
"""


def patch_launcher(images, notes):
    """Lawnchair as the system launcher (Launcher3Go is removed through config/remove.txt)."""
    img = images["system"]
    img.mkdir("/priv-app/Lawnchair", like="/priv-app/Settings")
    _add(images, notes, "system", "/priv-app/Lawnchair/Lawnchair.apk", LAWNCHAIR[0], "/priv-app/Settings/Settings.apk",
         "system launcher", LAWNCHAIR[1])
    img.write_file("/etc/permissions/privapp-permissions-lawnchair.xml", LAWNCHAIR_PERMS,
                   like="/etc/permissions/privapp-permissions-platform.xml")
    notes["system"].append("added /etc/permissions/privapp-permissions-lawnchair.xml: BIND_APPWIDGET for Lawnchair   [stage 6]")


def patch_brand(images, notes):
    """Custom boot animation (tools/brand.py) instead of the DEXP one."""
    _add(images, notes, "system", "/media/bootanimation.zip", "assets/brand/bootanimation.zip", None,
         "custom boot animation (Inti emblem); previously the DEXP logo")


# Prebuilt, signed files and their SHA-256. assets/overlays/ and assets/launcher/ hold the current
# output of tools/build_overlays.sh and tools/build_lawnchair.sh; assets/stage6/ and assets/stage7/
# hold the versions flashed at those stages that later stages replace, so that every stage can
# still be rebuilt with the files that were validated on the device.
# tools/build_overlays.sh produces the same bytes as long as the sources in overlays/ and the
# signing key do not change. If you rebuild them with your own key, update the hashes below.
# The images themselves are not byte-identical between builds because debugfs stamps the current
# time on the inodes (checked: only a few blocks differ, in timestamps). The images actually
# flashed are the ones in out/<stage>/; tools/flash.sh starts from them to write only differences.
OVERLAY_LIKE = "/overlay/framework-res__auto_generated_rro.apk"
OVERLAYS_6 = (
    ("Pr3550Android.apk", "assets/stage6/Pr3550Android.apk",
     "7847b43354176811a46b7c7f208a4dee55fed4e558264b51acb84d218f8a453c",
     "amber accent color and dark default wallpaper (1024x1024 instead of 2880x2560: 4 MB in memory instead of 29)"),
    ("Pr3550SystemUI.apk", "assets/stage6/Pr3550SystemUI.apk",
     "63d60155b02a2bca6fc15c743dadb602b0f98608dbdba27b26a6cf5a5217689f",
     "quick settings and volume panel always dark"),
    ("Pr3550SettingsProvider.apk", "assets/overlays/Pr3550SettingsProvider.apk",
     "d0e16dc6d29261425f38469a5cfae78021b3b1f9b1161011e244b17aafb5578a",
     "window and transition animations at 0.5x by default (turned out to have no effect; removed in stage 9)"),
)


def patch_overlays(images, notes):
    """Static theme overlays (tools/build_overlays.sh). Android applies them by itself at boot."""
    for name, src, sha, why in OVERLAYS_6:
        _add(images, notes, "vendor", f"/overlay/{name}", src, OVERLAY_LIKE, why, sha)


STAGE_7 = (
    ("vendor", "/overlay/Pr3550Android.apk", "assets/stage7/Pr3550Android.apk",
     "2ee6815fe37f10f24508911ad3d105680fdfc57090b69dac7a4918b4a3f4d84b", OVERLAY_LIKE,
     "in addition: night mode enabled by default and the framework's settings-style themes dark in night mode"),
    ("vendor", "/overlay/Pr3550SystemUI.apk", "assets/overlays/Pr3550SystemUI.apk",
     "4aab7db915febb05e73ce8cfdc9527367f6e6f241c1451c22fab23cb8fa64ed9", OVERLAY_LIKE,
     "in addition: the two CarrierTextLayout views become LinearLayout (they crashed SystemUI on a night-mode"
     " or font-size change on a tablet declared Wi-Fi only)"),
    ("vendor", "/overlay/Pr3550Settings.apk", "assets/stage7/Pr3550Settings.apk",
     "f77d2b49561b45b80c7a86aabc75f83d62bfdbd46256698e72641926ca4ddfdd", OVERLAY_LIKE,
     "Settings colors and layouts that assumed a light background, in night mode only"),
    # Lawnchair with "pref_theme" = dark by default; same APK except for 1 byte of code, one default value and the signature
    ("system", "/priv-app/Lawnchair/Lawnchair.apk", "assets/stage7/Lawnchair.apk",
     "a1d9d3665bee87d0330253ed6164b39e1b86813db46786c7260e2b10f8b4fcd1", None,
     "Lawnchair with the dark theme by default; signed with the project key"),
)


def patch_dark(images, notes):
    """Stage 7: dark mode for the system, Settings and Lawnchair, and the fix for the SystemUI crash."""
    for part, path, src, sha, like, why in STAGE_7:
        _add(images, notes, part, path, src, like, why, sha, stage="7")


# Lawnchair asks for the storage permission on every start until it has it (Launcher.onCreate,
# Android 8.1+ only: it needs it to read the wallpaper). A factory launcher must not show that
# prompt, so the permission is granted by default the same way Google grants its own: with an
# exception file in /system/etc/default-permissions. Android applies it on the first boot after a
# data wipe (or after installing the .pac); on a tablet that already has data it does not change
# what the user answered. fixed="false": it can be revoked from Settings.
LAWNCHAIR_GRANTS = b"""<?xml version="1.0" encoding="utf-8"?>
<!-- Permissions granted by default to the system launcher (Lawnchair): it reads the wallpaper. -->
<exceptions>
    <exception package="ch.deletescape.lawnchair">
        <permission name="android.permission.READ_EXTERNAL_STORAGE" fixed="false"/>
        <permission name="android.permission.WRITE_EXTERNAL_STORAGE" fixed="false"/>
    </exception>
</exceptions>
"""


def patch_native_launcher(images, notes):
    """Stage 8: Lawnchair behaves like a factory launcher, with no prompts and no app entry of its own."""
    _add(images, notes, "system", "/priv-app/Lawnchair/Lawnchair.apk", "assets/launcher/Lawnchair.apk", None,
         "Lawnchair no longer declares itself a launchable app (LAUNCHER category), like a factory launcher; otherwise as in stage 7",
         "41b3a10ff2a953958d92f42e8c646530ae6de61b4eda0e0c5b0ffbbded6071a7", stage="8")
    images["system"].write_file("/etc/default-permissions/default-permissions-pr3550.xml", LAWNCHAIR_GRANTS,
                                like="/etc/default-permissions/default-permissions-google.xml")
    notes["system"].append("added /etc/default-permissions/default-permissions-pr3550.xml: storage granted by default to Lawnchair,"
                           " so that it does not ask on first boot   [stage 8]")
    _add(images, notes, "vendor", "/overlay/Pr3550Settings.apk", "assets/overlays/Pr3550Settings.apk", OVERLAY_LIKE,
         "the suggestion card drawn by another app is white again (in stage 7 its dark text was unreadable)",
         "6660854adbcafd1faea8cce408e843e63ab8f41faf95bbcf24bc52564fdd0f84", stage="8")


def patch_transitions(images, notes):
    """Stage 9: 0.5x transitions by default through the mechanism that works; the no-op overlay is removed.

    The SettingsProvider overlay of stage 6 (def_window_animation_scale / def_window_transition_scale at 50 %)
    had no effect: checked after a factory reset on stage 8 (scales at 1.0). SettingsProvider reads those values
    only once, when it creates its database on first boot, before the overlay manager has applied overlays that
    do not target "android"; and it stores them in a table the window manager no longer reads. The default the
    window manager does read lives in the framework and exists only for transitions.
    """
    _add(images, notes, "vendor", "/overlay/Pr3550Android.apk", "assets/overlays/Pr3550Android.apk", OVERLAY_LIKE,
         "in addition: app transitions at 0.5x by default (config_appTransitionAnimationDurationScaleDefault)",
         "00a0af601ca9707c0bebdba5841d0d05f6efae4160e2148709a06f5c75f40b0e", stage="9")
    done, missing = images["vendor"].remove(["/overlay/Pr3550SettingsProvider.apk"])
    if missing:
        sys.exit(f"vendor: {missing} was not there")
    notes["vendor"].append("deleted /overlay/Pr3550SettingsProvider.apk   [stage 9] it had no effect (see patch_transitions in build.py)")


# Internal project credits. Not shown on any screen: a text file inside /system plus the
# ro.pr3550.* properties from config/props.txt (read them with `getprop ro.pr3550.author`).
RELEASE = b"""pr3550-min 1.0
Minimal firmware for the S960-7731E-V2.0 tablet (Unisoc SC7731E, Android 8.1)

Author:     vfernandezg
Co-author:  Claude (Anthropic)
Date:       2026-12-13
Source:     https://github.com/vfernandezg-dev/s960-7731e-pr3550-min

Base: S960-7731e-V2.0.pac (system DEXP VA110_T1_191010, vendor DIGMA Optima 1028 3G).
Changes from the base:
- no third-party preloaded apps, factory tools or telephony UI
- normal Android 8.1 profile instead of Go, density 160, Peruvian Spanish and Lima time by default
- Lawnchair as the system launcher, dark theme, custom boot logo and boot animation
boot, vbmeta and the certified device identity (DEXP VA110) are not modified.

Third-party software added:
- Lawnchair 1.2.0.1884 (github.com/LawnchairLauncher/lawnchair, GPL-3.0), modified: dark theme by
  default and no LAUNCHER category in its manifest; re-signed for that reason. The scripts that
  apply those changes are in the source repository above.
"""


def patch_credits(images, notes):
    """Stage 10: internal project credits."""
    images["system"].write_file("/etc/pr3550-release.txt", RELEASE, like="/etc/default-permissions/default-permissions-google.xml")
    notes["system"].append("added /etc/pr3550-release.txt: version, authors and summary of changes (not shown on screen)   [stage 10]")


PATCHES = {"2": [patch_supl], "6": [patch_launcher, patch_brand, patch_overlays], "7": [patch_dark], "8": [patch_native_launcher], "9": [patch_transitions], "10": [patch_credits]}


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode:
        sys.exit(f"FAILED: {' '.join(cmd)}\n{p.stdout}{p.stderr}")
    return p.stdout.strip()


def main():
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if len(args) != 1 or args[0] not in STAGES:
        sys.exit(__doc__)
    stage, want_pac = args[0], "--pac" in sys.argv
    work, out = os.path.join(ROOT, "work"), os.path.join(ROOT, "out", stage)
    os.makedirs(work, exist_ok=True)
    os.makedirs(out, exist_ok=True)

    images, notes, changed = {}, {p: [] for p in PARTS}, set()
    for p in PARTS:
        dst = os.path.join(work, f"{p}.ext4.img")
        shutil.copyfile(RAW[p], dst)
        images[p] = Image(dst)
    free0 = {p: images[p].free_blocks() for p in PARTS}

    # 1) deletions
    for p in PARTS:
        rows = [(r[2][0], r[3], r[0]) for r in parse_config("remove.txt", stage) if r[1] == p]
        if not rows:
            continue
        done, missing = images[p].remove([r[0] for r in rows])
        if missing:
            sys.exit(f"{p}: paths in config/remove.txt that do not exist in the image: {missing}")
        notes[p] += [f"deleted {path}   [stage {st}] {why}" for path, why, st in rows]
        changed.add(p)

    # 1b) services that no longer start on their own
    off = {}
    for st, p, rest, why in parse_config("services_off.txt", stage):
        off.setdefault((p, rest[0]), []).append((rest[1], st, why))
    for (p, path), svcs in off.items():
        lines = images[p].read(path).decode("utf-8").split("\n")
        for name, st, why in svcs:
            idx = [i for i, l in enumerate(lines) if re.match(rf"^service\s+{re.escape(name)}\s", l)]
            if len(idx) != 1:
                sys.exit(f"{p}{path}: expected one definition of service {name}, found {len(idx)}")
            j = idx[0] + 1
            block = []
            while j < len(lines) and (lines[j].startswith((" ", "\t")) or not lines[j].strip()):
                block.append(lines[j].strip())
                j += 1
            if "disabled" in block:
                sys.exit(f"{p}{path}: service {name} is already disabled; remove its entry from services_off.txt")
            lines.insert(idx[0] + 1, "    disabled")
            notes[p].append(f"{path}: service {name} -> disabled   [stage {st}] {why}")
        images[p].write_file(path, "\n".join(lines).encode("utf-8"))
        changed.add(p)

    # 2) properties (grouped by file; the highest stage wins)
    props = {}
    for st, p, rest, why in parse_config("props.txt", stage):
        path, kv = rest
        k, _, v = kv.partition("=")
        props.setdefault((p, path), {})[k] = v
    for (p, path), kv in props.items():
        old = images[p].read(path).decode("utf-8")
        new, ch = edit_props(old, kv)
        if ch:
            images[p].write_file(path, new.encode("utf-8"))
            notes[p] += [f"{path}: {c}" for c in ch]
            changed.add(p)

    # 3) patches
    for st in STAGES[:STAGES.index(stage) + 1]:
        for fn in PATCHES.get(st, []):
            before = {p: len(notes[p]) for p in PARTS}
            fn(images, notes)
            changed |= {p for p in PARTS if len(notes[p]) != before[p]}

    # 4) verify and package
    manifest = [f"Stage {stage}", "Author: vfernandezg.  Co-author: Claude (Anthropic).", ""]
    for p in PARTS:
        if p not in changed:
            manifest += [f"== {p}: unchanged from the original firmware; no need to flash it", ""]
            os.unlink(images[p].path)
            continue
        rc, text = images[p].fsck()
        if rc != 0:
            sys.exit(f"{p}: e2fsck -fn returned {rc}:\n{text}")
        free1 = images[p].free_blocks()
        dst = os.path.join(out, f"{p}.img")
        info = run([sys.executable, "-I", os.path.join(ROOT, "tools", "img2simg.py"), images[p].path, SPARSE[p], RAW[p], dst])
        # round trip: the sparse image, expanded with zeros where nothing is written, must still be a clean ext4
        rt = os.path.join(work, f"{p}.roundtrip.img")
        run([sys.executable, "-I", os.path.join(ROOT, "tools", "simg2img.py"), dst, rt])
        rc2, text2 = Image(rt).fsck()
        os.unlink(rt)
        if rc2 != 0:
            sys.exit(f"{p}: the re-expanded sparse image does not pass e2fsck:\n{text2}")
        manifest += [f"== {p}: {len(notes[p])} changes, free space {free0[p] >> 20} MiB -> {free1 >> 20} MiB",
                     f"   {os.path.relpath(dst, ROOT)}: {os.path.getsize(dst)} bytes",
                     f"   e2fsck clean; {info.split(': ', 1)[-1]}", ""]
        manifest += [f"   {n}" for n in notes[p]] + [""]
    if want_pac and changed:
        pac = os.path.join(out, pac_file_name(stage))
        over = [f"{p}.img={os.path.join(out, p + '.img')}" for p in sorted(changed)]
        if STAGES.index(stage) >= STAGES.index("6"):
            # the logo painted by the bootloader (logo partition): the same file tools/flash.sh logo writes.
            # The fastboot one (s8631e_1g_fast.bmp) is left as shipped: that partition was not tested on the tablet.
            over.append(f"s8631e_1g.bmp={os.path.join(ROOT, 'assets', 'brand', 'logo.bmp')}")
        title = [f"--alias={PAC_ALIAS}", f"--product-version={pac_product_version(stage)}"]
        run([sys.executable, "-I", os.path.join(ROOT, "tools", "pac_build.py"), os.path.join(ROOT, "S960-7731e-V2.0.pac"),
             os.path.join(ROOT, "extracted", "pac"), pac] + over + title)
        manifest += [f"== pac: {os.path.relpath(pac, ROOT)} ({os.path.getsize(pac)} bytes)",
                     "   same as the original .pac except for: " + ", ".join(o.split("=", 1)[0] for o in over),
                     f"   package title: {PAC_ALIAS} : {pac_product_version(stage)}", ""]
    text = "\n".join(manifest)
    with open(os.path.join(out, "MANIFEST.txt"), "w") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    main()
