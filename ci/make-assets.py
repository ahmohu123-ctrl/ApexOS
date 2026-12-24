#!/usr/bin/env python3
"""Draws every APEX image asset used by the image.

usage: make-assets.py WALLPAPER MARK_PNG PLYMOUTH_DIR THEME_DIR

Everything is drawn from primitives: no licensed artwork is shipped.
"""
import math
import os
import sys

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H = 1920, 1080
NAVY = (8, 11, 22)
GREEN = (47, 191, 113)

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


BAR_W, BAR_H, FRAMES = 420, 3, 20


def make_plymouth(pdir, mark_path):
    """The boot splash: the mark, a thin track, and one frame per 5% of progress."""
    Image.new("RGB", (1920, 1080), NAVY).save(os.path.join(pdir, "bg.png"))
    m = Image.open(mark_path).convert("RGBA")
    h = 300
    w = int(m.size[0] * h / m.size[1])
    m.resize((w, h), Image.LANCZOS).save(os.path.join(pdir, "logo.png"))

    track = Image.new("RGBA", (BAR_W, BAR_H), (255, 255, 255, 26))
    track.save(os.path.join(pdir, "track.png"))

    for i in range(FRAMES):
        filled = max(1, int(BAR_W * (i + 1) / FRAMES))
        bar = Image.new("RGBA", (BAR_W, BAR_H), (0, 0, 0, 0))
        d = ImageDraw.Draw(bar)
        d.rounded_rectangle([0, 0, filled - 1, BAR_H - 1], radius=BAR_H // 2, fill=GREEN + (235,))
        bar.save(os.path.join(pdir, "bar_%02d.png" % i))
    print("plymouth: ok, %d frames" % FRAMES)



# --- xfwm4 theme: dark rounded frame, Windows-style controls on the right ---
TH, RAD, BORD = 30, 10, 1
TITLE_ACTIVE = (20, 20, 28, 255)
TITLE_INACTIVE = (16, 16, 24, 255)
FRAME_ACTIVE = (43, 43, 56, 255)
FRAME_INACTIVE = (32, 32, 42, 255)

BUTTONS = {
    "close": ((224, 80, 107), (176, 58, 82), (58, 58, 68), "cross"),
    "maximize": ((47, 191, 113), (32, 150, 86), (58, 58, 68), "square"),
    "hide": ((74, 81, 96), (56, 62, 74), (58, 58, 68), "minus"),
}


def frame_corner(w, h, radius, fill, border, corners):
    """A titlebar end piece: rounded on the named corners, flat elsewhere."""
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    big = Image.new("RGBA", (w * 3, h * 3), (0, 0, 0, 0))
    d = ImageDraw.Draw(big)
    x0, y0 = w, h
    d.rounded_rectangle([x0, y0, x0 + w, y0 + h], radius=radius, fill=fill, outline=border, width=BORD)
    big = big.crop((x0, y0, x0 + w, y0 + h))
    img.alpha_composite(big)
    d = ImageDraw.Draw(img)
    # square off the edges that meet the rest of the frame
    if "r" in corners:
        d.rectangle([w - 1, 0, w, h], fill=fill)
        d.line([(w - 1, BORD), (w - 1, h)], fill=fill)
    if "b" in corners:
        d.rectangle([0, h - 1, w, h], fill=fill)
    return img


def button(kind, state):
    colour, pressed, inactive, glyph_kind = BUTTONS[kind]
    fill = pressed if state == "pressed" else (colour if state != "inactive" else inactive)
    size = 20
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([1, 1, size - 2, size - 2], fill=fill + (255,))
    g = (255, 255, 255, 235) if state != "inactive" else (200, 205, 215, 140)
    c = size / 2
    if glyph_kind == "cross":
        d.line([(c - 3.5, c - 3.5), (c + 3.5, c + 3.5)], fill=g, width=2)
        d.line([(c + 3.5, c - 3.5), (c - 3.5, c + 3.5)], fill=g, width=2)
    elif glyph_kind == "minus":
        d.line([(c - 4, c), (c + 4, c)], fill=g, width=2)
    elif glyph_kind == "square":
        if state == "toggled":
            d.rectangle([c - 3, c - 3, c + 3, c + 3], outline=g, width=2)
        else:
            d.rectangle([c - 4, c - 3.5, c + 3.5, c + 4], outline=g, width=2)
    return img


def make_xfwm4(themedir):
    d = os.path.join(themedir, "xfwm4")
    os.makedirs(d, exist_ok=True)
    for suffix, title, frame in (("active", TITLE_ACTIVE, FRAME_ACTIVE),
                                 ("inactive", TITLE_INACTIVE, FRAME_INACTIVE)):
        frame_corner(RAD, TH, RAD, title, frame, "lb").save(os.path.join(d, "top-left-%s.png" % suffix))
        frame_corner(RAD, TH, RAD, title, frame, "rb").save(os.path.join(d, "top-right-%s.png" % suffix))
        for n in range(1, 6):
            strip = Image.new("RGBA", (1, TH), title)
            ImageDraw.Draw(strip).point((0, 0), fill=frame)
            strip.save(os.path.join(d, "title-%d-%s.png" % (n, suffix)))
        Image.new("RGBA", (1, 1), frame).save(os.path.join(d, "left-%s.png" % suffix))
        Image.new("RGBA", (1, 1), frame).save(os.path.join(d, "right-%s.png" % suffix))
        Image.new("RGBA", (1, 1), frame).save(os.path.join(d, "bottom-%s.png" % suffix))
        frame_corner(RAD, BORD, RAD, frame, frame, "tl").save(os.path.join(d, "bottom-left-%s.png" % suffix))
        frame_corner(RAD, BORD, RAD, frame, frame, "tr").save(os.path.join(d, "bottom-right-%s.png" % suffix))

    for kind in BUTTONS:
        button(kind, "active").save(os.path.join(d, "%s-active.png" % kind))
        button(kind, "inactive").save(os.path.join(d, "%s-inactive.png" % kind))
        button(kind, "pressed").save(os.path.join(d, "%s-pressed.png" % kind))
    for state in ("active", "inactive"):
        button("maximize", "toggled").save(os.path.join(d, "maximize-toggled-%s.png" % state))

    with open(os.path.join(d, "themerc"), "w") as fh:
        fh.write("""active_text_color=#e9eef7
inactive_text_color=#8b93a6
title_alignment=center
title_vertical_offset_active=1
title_vertical_offset_inactive=1
button_offset=8
button_spacing=6
full_width_title=true
maximized_offset=0
shadow_delta_height=0
shadow_delta_width=0
shadow_delta_x=0
shadow_delta_y=-3
shadow_opacity=50
""")
    print("xfwm4 theme:", d)


def main():
    wallpaper, mark, pdir, themedir = sys.argv[1:5]
    make_wallpaper(wallpaper, mark)
    make_plymouth(pdir, mark)
    make_xfwm4(themedir)


if __name__ == "__main__":
    main()
