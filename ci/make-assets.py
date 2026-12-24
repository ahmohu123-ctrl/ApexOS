#!/usr/bin/env python3
"""Draws every APEX image asset used by the image.

usage: make-assets.py ICONDIR WALLPAPER MARK_PNG PLYMOUTH_DIR

Everything is drawn from primitives: no licensed artwork is shipped.
"""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
NAVY = (8, 11, 22)
GREEN = (47, 191, 113)

# app tiles: (name, tile colour, glyph colour, glyph kind)
APPS = [
    ("terminal", (35, 39, 51), (232, 236, 242), "prompt"),
    ("browser", (59, 130, 246), (255, 255, 255), "globe"),
    ("files", (37, 99, 235), (255, 255, 255), "folder"),
    ("settings", (58, 65, 82), (226, 232, 240), "gear"),
    ("code", (37, 99, 235), (255, 255, 255), "code"),
    ("notes", (245, 196, 69), (58, 45, 10), "lines"),
    ("mail", (59, 130, 246), (255, 255, 255), "mail"),
    ("monitor", (47, 191, 113), (10, 30, 18), "pulse"),
    ("photos", (239, 77, 122), (255, 255, 255), "photo"),
    ("music", (224, 80, 107), (255, 255, 255), "note"),
    ("calc", (74, 81, 96), (232, 236, 242), "grid"),
    ("minecraft", (76, 175, 80), (255, 255, 255), "cross"),
    ("apex", GREEN, (255, 255, 255), "letter"),
]


def rounded(size, radius, fill):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, size - 1, size - 1], radius=radius, fill=fill)
    return img


def glyph(kind, size, colour):
    """A simple white-ish mark for the middle of a tile."""
    s = size
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = colour + (255,)
    w = max(2, s // 12)
    m = s * 0.28
    if kind == "prompt":
        d.line([(m, s * 0.36), (s * 0.46, s * 0.5), (m, s * 0.64)], fill=c, width=w, joint="curve")
        d.line([(s * 0.54, s * 0.66), (s - m, s * 0.66)], fill=c, width=w)
    elif kind == "globe":
        d.ellipse([m, m, s - m, s - m], outline=c, width=w)
        d.line([(s / 2, m), (s / 2, s - m)], fill=c, width=w)
        d.line([(m, s / 2), (s - m, s / 2)], fill=c, width=w)
        d.arc([m, s * 0.30, s - m, s * 0.70], 0, 360, fill=c, width=w)
    elif kind == "folder":
        d.rounded_rectangle([m, s * 0.34, s - m, s - m], radius=s // 14, outline=c, width=w)
        d.line([(m, s * 0.40), (s * 0.52, s * 0.40), (s * 0.58, s * 0.30), (s - m, s * 0.30)], fill=c, width=w, joint="curve")
    elif kind == "gear":
        d.ellipse([s * 0.34, s * 0.34, s * 0.66, s * 0.66], outline=c, width=w)
        for i in range(8):
            a = math.pi * i / 4
            x1, y1 = s / 2 + math.cos(a) * s * 0.18, s / 2 + math.sin(a) * s * 0.18
            x2, y2 = s / 2 + math.cos(a) * s * 0.30, s / 2 + math.sin(a) * s * 0.30
            d.line([(x1, y1), (x2, y2)], fill=c, width=w)
    elif kind == "code":
        d.line([(s * 0.40, s * 0.34), (m, s * 0.5), (s * 0.40, s * 0.66)], fill=c, width=w, joint="curve")
        d.line([(s * 0.60, s * 0.34), (s - m, s * 0.5), (s * 0.60, s * 0.66)], fill=c, width=w, joint="curve")
    elif kind == "lines":
        for i, y in enumerate((0.36, 0.50, 0.64)):
            d.line([(m, s * y), (s - m if i < 2 else s * 0.62, s * y)], fill=c, width=w)
    elif kind == "mail":
        d.rounded_rectangle([m, s * 0.36, s - m, s * 0.66], radius=s // 16, outline=c, width=w)
        d.line([(m, s * 0.38), (s / 2, s * 0.54), (s - m, s * 0.38)], fill=c, width=w, joint="curve")
    elif kind == "pulse":
        d.line([(m, s * 0.56), (s * 0.40, s * 0.56), (s * 0.48, s * 0.36),
                (s * 0.58, s * 0.68), (s * 0.66, s * 0.56), (s - m, s * 0.56)],
               fill=c, width=w, joint="curve")
    elif kind == "photo":
        d.rounded_rectangle([m, s * 0.34, s - m, s * 0.68], radius=s // 16, outline=c, width=w)
        d.ellipse([s * 0.36, s * 0.40, s * 0.46, s * 0.50], fill=c)
        d.line([(m + 3, s * 0.64), (s * 0.44, s * 0.50), (s * 0.58, s * 0.62), (s - m - 3, s * 0.52)],
               fill=c, width=w, joint="curve")
    elif kind == "note":
        d.ellipse([s * 0.30, s * 0.58, s * 0.44, s * 0.70], fill=c)
        d.line([(s * 0.43, s * 0.64), (s * 0.43, s * 0.32), (s * 0.70, s * 0.28)], fill=c, width=w)
        d.ellipse([s * 0.60, s * 0.52, s * 0.74, s * 0.64], fill=c)
    elif kind == "grid":
        for x in (0.34, 0.50, 0.66):
            for y in (0.34, 0.50, 0.66):
                d.rounded_rectangle([s * x - 4, s * y - 4, s * x + 4, s * y + 4], radius=2, fill=c)
    elif kind == "cross":
        d.line([(s * 0.30, s * 0.30), (s * 0.70, s * 0.70)], fill=c, width=w + 1)
        d.line([(s * 0.70, s * 0.30), (s * 0.30, s * 0.70)], fill=c, width=w + 1)
    elif kind == "letter":
        f = None
        for path in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
                     "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"):
            if os.path.exists(path):
                f = ImageFont.truetype(path, int(s * 0.58))
                break
        text = "A"
        if f:
            bb = d.textbbox((0, 0), text, font=f)
            d.text(((s - (bb[2] - bb[0])) / 2 - bb[0], (s - (bb[3] - bb[1])) / 2 - bb[1]),
                   text, font=f, fill=c)
    return img


def make_icons(outdir):
    for size in (48, 64, 128, 256):
        d = os.path.join(outdir, str(size), "apps")
        os.makedirs(d, exist_ok=True)
        for name, tile, glyph_colour, kind in APPS:
            radius = int(size * 0.24)
            img = rounded(size, radius, tile + (255,))
            g = glyph(kind, size, glyph_colour)
            img.alpha_composite(g)
            # a 1px light rim, the same on every tile
            rim = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            ImageDraw.Draw(rim).rounded_rectangle(
                [0, 0, size - 1, size - 1], radius=radius, outline=(255, 255, 255, 34), width=max(1, size // 64))
            img.alpha_composite(rim)
            img.save(os.path.join(d, f"apex-{name}.png"))
    # index so the icon theme resolves apex-* names
    for size in (48, 64, 128, 256):
        d = os.path.join(outdir, str(size), "apps")
        with open(os.path.join(d, "index.theme"), "w") as fh:
            fh.write("[Icon Theme]\nDirectories=.\n\n[.]\nSize=%d\nType=Fixed\n" % size)


def wave(size, y0, amp, phase, colour, alpha, thickness, blur=44):
    w, h = size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    top, bottom = [], []
    for x in range(0, w + 8, 8):
        t = x / w
        y = (y0 + amp * math.sin(2 * math.pi * (t * 0.9 + phase))
             + amp * 0.42 * math.sin(2 * math.pi * (t * 2.1 + phase * 1.6)))
        top.append((x, y))
        bottom.append((x, y + thickness))
    d.polygon(top + bottom[::-1], fill=colour + (alpha,))
    layer = layer.filter(ImageFilter.GaussianBlur(blur))
    mask = Image.new("L", size, 0)
    md = ImageDraw.Draw(mask)
    for x in range(w):
        t = x / w
        md.line([(x, 0), (x, h)], fill=int(255 * min(1.0, min(t, 1 - t) * 2.2)))
    r, g, b, a = layer.split()
    layer.putalpha(Image.new("L", size, 0) if False else __import__("PIL.ImageChops", fromlist=["x"]).multiply(a, mask))
    return layer


def make_wallpaper(out, mark_path):
    canvas = Image.new("RGB", (W, H), NAVY)
    layers = [
        wave((W, H), H * 0.58, 96, 0.10, (22, 42, 88), 235, 430),
        wave((W, H), H * 0.70, 78, 0.52, (38, 66, 138), 200, 340),
        wave((W, H), H * 0.44, 120, 0.82, (54, 44, 120), 150, 300),
        wave((W, H), H * 0.84, 62, 0.28, (16, 32, 70), 240, 320),
        wave((W, H), H * 0.30, 70, 0.40, (28, 34, 88), 110, 240),
        wave((W, H), H * 0.94, 44, 0.66, (44, 74, 150), 150, 260),
    ]
    for layer in layers:
        canvas = Image.alpha_composite(canvas.convert("RGBA"), layer).convert("RGB")

    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    cx, cy, r = W // 2, int(H * 0.42), 520
    for i in range(r, 0, -6):
        gd.ellipse([cx - i, cy - i, cx + i, cy + i], fill=(70, 150, 240, int(30 * (1 - i / r) ** 2)))
    glow = glow.filter(ImageFilter.GaussianBlur(80))
    canvas = Image.alpha_composite(canvas.convert("RGBA"), glow).convert("RGB")

    mark = Image.open(mark_path).convert("RGBA")
    mh = 300
    mw = int(mark.size[0] * mh / mark.size[1])
    mark = mark.resize((mw, mh), Image.LANCZOS)
    canvas.paste(mark, (W // 2 - mw // 2, cy - mh // 2), mark)
    canvas.save(out, optimize=True)
    print("wallpaper:", out)


def make_plymouth(pdir, mark_path):
    Image.new("RGB", (1920, 1080), NAVY).save(os.path.join(pdir, "bg.png"))
    m = Image.open(mark_path).convert("RGBA")
    h = 340
    w = int(m.size[0] * h / m.size[1])
    m.resize((w, h), Image.LANCZOS).save(os.path.join(pdir, "logo.png"))
    print("plymouth: ok")


def main():
    icondir, wallpaper, mark, pdir = sys.argv[1:5]
    make_icons(icondir)
    make_wallpaper(wallpaper, mark)
    make_plymouth(pdir, mark)


if __name__ == "__main__":
    main()
