#!/usr/bin/env python3
"""Boot identity of the firmware: emblem, bootloader logo and boot animation.

Usage: brand.py preview <output.png>           sheet with the three concepts (to choose from)
       brand.py build <concept> <output_dir>   generates logo.bmp, bootanimation.zip and previews
       concepts: inti (sun), chakana (stepped Andean cross), orbita (ring and dot)

The emblems carry no text and are symmetric under a 90-degree rotation: they read the same with
the tablet in portrait as in landscape (the factory logo was rotated to be read in landscape).

logo.bmp keeps exactly the format of the factory logo (800x1280, 8 bits, 131-color palette,
same file size): only the palette and the pixels change, so the bootloader processes it
the same way as the original.
"""
import math
import os
import struct
import sys
import zipfile

import cairo
from PIL import Image, ImageChops

W, H = 800, 1280           # screen in its native orientation
EMBLEM = 360               # side of the emblem box, in screen pixels
FPS = 24
TAU = 2 * math.pi

PALETTES = {
    "inti":    {"a": (1.00, 0.76, 0.18), "b": (0.96, 0.42, 0.10)},   # amber -> orange
    "chakana": {"a": (1.00, 0.70, 0.22), "b": (0.84, 0.25, 0.16)},   # gold -> terracotta
    "orbita":  {"a": (1.00, 1.00, 1.00), "b": (0.62, 0.70, 0.80)},   # white -> bluish gray
}


def ease(t):
    """Smoothing (ease in and out) for t in [0, 1]."""
    t = max(0.0, min(1.0, t))
    return t * t * (3 - 2 * t)


def gradient(ctx, s, pal, alpha=1.0):
    """Centered radial gradient (looks the same with the tablet in portrait or landscape)."""
    g = cairo.RadialGradient(0, 0, 0, 0, 0, s * 0.42)
    g.add_color_stop_rgba(0, *pal["a"], alpha)
    g.add_color_stop_rgba(1, *pal["b"], alpha)
    ctx.set_source(g)


# ---------------------------------------------------------------- emblems
# Each function draws centered on (0, 0) inside a box of side s.
# grow in [0, 1] is the intro progress (0 = nothing, 1 = complete); phase in [0, 1) the loop cycle.

def draw_inti(ctx, s, grow=1.0, phase=0.0):
    pal = PALETTES["inti"]
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    # central disc
    r0 = 0.150 * s * ease(grow * 2.0)
    if r0 > 0:
        gradient(ctx, s, pal)
        ctx.arc(0, 0, r0, 0, TAU)
        ctx.fill()
    # 16 rays, alternating long and short; a wave travels around the ring during the loop
    n = 16
    for i in range(n):
        appear = ease(grow * 2.4 - 0.5 - 0.9 * i / n)          # they appear one after another
        if appear <= 0:
            continue
        long_ray = i % 2 == 0
        wave = 0.5 + 0.5 * math.cos(TAU * (phase - i / n * 4))   # four rotating crests
        r1 = 0.225 * s
        base = 0.150 if long_ray else 0.085
        r2 = r1 + s * (base + 0.030 * wave) * appear
        ang = TAU * i / n - TAU / 4
        gradient(ctx, s, pal, 0.55 + 0.45 * wave if not long_ray else 1.0)
        ctx.set_line_width(s * (0.034 if long_ray else 0.026))
        ctx.move_to(r1 * math.cos(ang), r1 * math.sin(ang))
        ctx.line_to(r2 * math.cos(ang), r2 * math.sin(ang))
        ctx.stroke()


def draw_chakana(ctx, s, grow=1.0, phase=0.0):
    pal = PALETTES["chakana"]
    u = s * 0.066                      # side of one cell; the cross spans 11 cells
    gap = u * 0.14
    cells = []
    for x in range(-5, 6):
        for y in range(-5, 6):
            ax, ay = abs(x), abs(y)
            inside = (ax <= 1 and ay <= 5) or (ax <= 5 and ay <= 1) or (ax <= 3 and ay <= 3)
            if inside and not (ax <= 1 and ay <= 1):          # central gap for the ring
                cells.append((max(ax, ay) + 0.3 * min(ax, ay), x, y))
    cells.sort()
    top = cells[-1][0]
    for ring, x, y in cells:
        appear = ease(grow * 2.2 - 1.2 * ring / top)           # grows from the center outwards
        if appear <= 0:
            continue
        shimmer = 0.5 + 0.5 * math.cos(TAU * (phase - ring / top))   # wave moving out from the center
        size = (u - gap) * (0.6 + 0.4 * appear)
        gradient(ctx, s, pal, appear * (0.70 + 0.30 * shimmer))
        ctx.rectangle(x * u - size / 2, y * u - size / 2, size, size)
        ctx.fill()
    r = 0.062 * s * ease(grow * 2.5)
    if r > 0:
        gradient(ctx, s, pal)
        ctx.set_line_width(s * 0.026)
        ctx.arc(0, 0, r, 0, TAU)
        ctx.stroke()


def draw_orbita(ctx, s, grow=1.0, phase=0.0):
    pal = PALETTES["orbita"]
    ctx.set_line_cap(cairo.LINE_CAP_ROUND)
    r = 0.300 * s
    sweep = TAU * ease(grow * 1.3)
    if sweep > 0:
        gradient(ctx, s, pal)
        ctx.set_line_width(s * 0.022)
        ctx.arc(0, 0, r, -TAU / 4, -TAU / 4 + sweep)
        ctx.stroke()
    a = ease(grow * 2 - 1)
    if a > 0:
        ang = TAU * phase - TAU / 4
        ctx.set_source_rgba(*pal["a"], a)
        ctx.arc(r * math.cos(ang), r * math.sin(ang), s * 0.050, 0, TAU)
        ctx.fill()
        ctx.set_source_rgba(*pal["a"], a)
        ctx.arc(0, 0, s * 0.060, 0, TAU)
        ctx.fill()


CONCEPTS = {"inti": draw_inti, "chakana": draw_chakana, "orbita": draw_orbita}
NAMES = {"inti": "A - Inti (sun)", "chakana": "B - Chakana (Andean cross)", "orbita": "C - Orbita (ring and dot)"}


def render(concept, size, grow=1.0, phase=0.0, canvas=None):
    """Emblem on black. canvas=(width, height) centers it on a larger canvas."""
    cw, ch = canvas or (size, size)
    surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, cw, ch)
    ctx = cairo.Context(surf)
    ctx.set_source_rgb(0, 0, 0)
    ctx.paint()
    ctx.translate(cw / 2, ch / 2)
    CONCEPTS[concept](ctx, size, grow, phase)
    surf.flush()
    return Image.frombuffer("RGBA", (cw, ch), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")


# ---------------------------------------------------------------- outputs

def preview(path):
    cell = 420
    sheet = Image.new("RGB", (cell * 3, cell * 2), "black")
    for i, c in enumerate(CONCEPTS):
        sheet.paste(render(c, 300, canvas=(cell, cell)), (i * cell, 0))
        # second row: three moments of the intro
        strip = Image.new("RGB", (cell, cell), "black")
        for j, g in enumerate((0.30, 0.55, 0.80)):
            strip.paste(render(c, 120, grow=g, canvas=(cell // 3, cell)), (j * (cell // 3), 0))
        sheet.paste(strip, (i * cell, cell))
    sheet.save(path)


def write_logo(concept, template, out):
    """8-bit BMP with the same header as the factory logo."""
    with open(template, "rb") as f:
        tpl = f.read()
    if tpl[:2] != b"BM":
        sys.exit("the template is not a BMP")
    size, _, _, offbits = struct.unpack_from("<IHHI", tpl, 2)
    hdr, w, h, planes, bpp, comp, _, _, _, used, _ = struct.unpack_from("<IiiHHIIiiII", tpl, 14)
    if (hdr, w, h, planes, bpp, comp) != (40, W, H, 1, 8, 0) or size != len(tpl) or offbits != 54 + 4 * used:
        sys.exit("unexpected template format")
    img = render(concept, EMBLEM, canvas=(W, H))
    pal_img = img.quantize(colors=used, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE)
    pal = pal_img.getpalette()[: used * 3]
    pal += [0] * (used * 3 - len(pal))
    table = b"".join(bytes((pal[i * 3 + 2], pal[i * 3 + 1], pal[i * 3], 0)) for i in range(used))
    rows = pal_img.tobytes()
    if max(rows) >= used:
        sys.exit("palette index out of range")
    bottom_up = b"".join(rows[y * W:(y + 1) * W] for y in range(H - 1, -1, -1))
    data = tpl[:54] + table + bottom_up
    if len(data) != len(tpl):
        sys.exit("the generated logo is not the same size as the factory one")
    with open(out, "wb") as f:
        f.write(data)
    return Image.open(out).convert("RGB")


def write_bootanimation(concept, out, frames_dir=None):
    """bootanimation.zip: an intro part (played once) and a looping part. Uncompressed."""
    intro, loop = 24, 48
    # The first frame is the complete emblem, same as the bootloader logo: that way the switch
    # from the logo to the animation is not noticeable. The "intro" is a pulse running through it.
    parts = {"part0": [], "part1": []}
    for i in range(intro):
        t = i / intro
        # a brief rest and then a "breath": the rays retract in a sweep and open out again
        grow = 1.0 if t < 0.2 else 1.0 - 0.6 * math.sin(math.pi * (t - 0.2) / 0.8) ** 2
        parts["part0"].append(render(concept, EMBLEM, grow=grow, phase=0.0))
    for i in range(loop):
        parts["part1"].append(render(concept, EMBLEM, phase=i / loop))
    desc = f"{EMBLEM} {EMBLEM} {FPS}\np 1 0 part0\np 0 0 part1\n"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo("desc.txt", (2020, 1, 1, 0, 0, 0)), desc)
        for part, frames in parts.items():
            for i, im in enumerate(frames):
                tmp = os.path.join(os.path.dirname(out), "_frame.png")
                im.save(tmp, optimize=True)
                with open(tmp, "rb") as f:
                    z.writestr(zipfile.ZipInfo(f"{part}/{i:03d}.png", (2020, 1, 1, 0, 0, 0)), f.read())
                os.unlink(tmp)
    return parts


def write_wallpaper(out, size=1024):
    """Default wallpaper: dark radial gradient with a very faint warm glow.

    Square and radial, so the crop is the same in portrait and in landscape. The factory one
    is 2880x2560 (29 MB once decoded, which SystemUI keeps in memory); this one, 4 MB.
    Since it is a smooth gradient, scaling it up to full screen is not noticeable.
    """
    surf = cairo.ImageSurface(cairo.FORMAT_RGB24, size, size)
    ctx = cairo.Context(surf)
    g = cairo.RadialGradient(size / 2, size / 2, 0, size / 2, size / 2, size * 0.72)
    g.add_color_stop_rgb(0.00, 0.170, 0.112, 0.062)     # very dark amber
    g.add_color_stop_rgb(0.35, 0.098, 0.068, 0.046)
    g.add_color_stop_rgb(0.70, 0.043, 0.036, 0.032)
    g.add_color_stop_rgb(1.00, 0.020, 0.020, 0.020)
    ctx.set_source(g)
    ctx.paint()
    surf.flush()
    img = Image.frombuffer("RGBA", (size, size), bytes(surf.get_data()), "raw", "BGRA", 0, 1).convert("RGB")
    # fine grain so that the gradient does not band on a 6-bit panel
    noise = Image.effect_noise((size, size), 3.0).convert("RGB")
    img = ImageChops.add(img, noise, 1.0, -128)
    img.save(out, quality=92, subsampling=0)
    return img


def build(concept, outdir):
    os.makedirs(outdir, exist_ok=True)
    root = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
    logo = write_logo(concept, os.path.join(root, "extracted", "pac", "s8631e_1g.bmp"),
                      os.path.join(outdir, "logo.bmp"))
    logo.resize((W // 2, H // 2), Image.LANCZOS).save(os.path.join(outdir, "preview_logo.png"))
    parts = write_bootanimation(concept, os.path.join(outdir, "bootanimation.zip"))
    seq = parts["part0"][::4] + parts["part1"][::8]
    sheet = Image.new("RGB", (EMBLEM // 2 * 6, EMBLEM // 2 * 2), "black")
    for i, im in enumerate(seq[:12]):
        sheet.paste(im.resize((EMBLEM // 2, EMBLEM // 2), Image.LANCZOS), ((i % 6) * EMBLEM // 2, (i // 6) * EMBLEM // 2))
    sheet.save(os.path.join(outdir, "preview_animation.png"))
    gif = parts["part0"] + parts["part1"] * 2
    gif[0].save(os.path.join(outdir, "preview_animation.gif"), save_all=True, append_images=gif[1::2][:120],
                duration=2000 // FPS, loop=0)
    wp = write_wallpaper(os.path.join(outdir, "wallpaper.jpg"))
    wp.resize((400, 400), Image.LANCZOS).save(os.path.join(outdir, "preview_wallpaper.png"))
    for n in ("logo.bmp", "bootanimation.zip", "wallpaper.jpg"):
        print(f"{n}: {os.path.getsize(os.path.join(outdir, n))} bytes")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "preview":
        preview(sys.argv[2])
    elif len(sys.argv) == 4 and sys.argv[1] == "build" and sys.argv[2] in CONCEPTS:
        build(sys.argv[2], sys.argv[3])
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
