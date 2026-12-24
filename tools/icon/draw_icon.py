"""Draws the app icon (a white dumbbell on the app blue) at every size it is used.

    pip install cairocffi && python tools/icon/draw_icon.py
"""
import math
from pathlib import Path

import cairocffi as cairo

S = 1024  # design size; each output is drawn scaled, so it stays sharp
SIZES = (("app/static/icons/apple-touch-icon.png", 180), ("app/static/icons/icon-192.png", 192),
         ("app/static/icons/icon-512.png", 512), ("icon.png", 128), ("logo.png", 250))


def rgb(h):
    h = h.lstrip("#")
    return int(h[0:2], 16) / 255, int(h[2:4], 16) / 255, int(h[4:6], 16) / 255


def rounded(c, x, y, w, h, r):
    c.new_sub_path()
    c.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    c.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    c.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    c.arc(x + r, y + r, r, math.pi, 1.5 * math.pi)
    c.close_path()


def draw(c):
    g = cairo.LinearGradient(0, 0, S, S)
    g.add_color_stop_rgb(0, *rgb("#3b82ee"))
    g.add_color_stop_rgb(1, *rgb("#1f5cc4"))
    c.set_source(g)
    c.paint()
    # Dumbbell at 45 degrees, inside the maskable safe zone (80% circle)
    c.translate(S / 2, S / 2)
    c.rotate(-math.pi / 4)
    c.set_source_rgb(1, 1, 1)
    rounded(c, -230, -34, 460, 68, 34)            # handle
    c.fill()
    for side in (-1, 1):                          # big inner plate, small outer plate
        rounded(c, side * 170 - (88 if side < 0 else 0), -170, 88, 340, 36)
        c.fill()
        rounded(c, side * 270 - (64 if side < 0 else 0), -115, 64, 230, 28)
        c.fill()


def main():
    gym = Path(__file__).resolve().parents[2] / "gym"
    for path, n in SIZES:
        surf = cairo.ImageSurface(cairo.FORMAT_ARGB32, n, n)
        c = cairo.Context(surf)
        c.scale(n / S, n / S)
        draw(c)
        surf.write_to_png(str(gym / path))


if __name__ == "__main__":
    main()
